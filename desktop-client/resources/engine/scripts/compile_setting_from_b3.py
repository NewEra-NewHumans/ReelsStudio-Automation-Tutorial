#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Compile a DaVinci Resolve Fusion MacroOperator (.setting) from b3_fx.json / srt_master.json.

Fixes:
- P0 black-box shrinkage bug: uses STRICT two-sided interval `f >= s_f and f <= e_f` with clamped
  progress so gap frames always fall back to `base_scale` (never negative extrapolation).
- Per-frame numerical self-check over `0..total_frames`: rejects any setting where Size(f) < base_scale.
- E6/E7 protections: `--source-size WxH` computes fill `base_scale`, `--pivot-space image|fusion`
  converts `y_fusion = 1.0 - y_img`, and `y_fusion < 0.45` fails unless `--allow-low-pivot`.
- Rhythm template integration: reads flash Gain/Lift presets from `templates/rhythm_fx/`.
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT_WF = Path(__file__).resolve().parent.parent
DEFAULT_TEMPLATE_DIR = ROOT_WF / "templates" / "rhythm_fx"
DEFAULT_HEADROOM_CLAMP_RATIO = 0.035


def sanitize_op_name(raw_name: str) -> str:
    ascii_only = re.sub(r"[^A-Za-z0-9_]", "", raw_name)
    if not ascii_only:
        ascii_only = "Custom"
    if not ascii_only[0].isalpha():
        ascii_only = "Clip" + ascii_only
    elif not ascii_only.startswith(("Clip", "Video")):
        ascii_only = "Clip" + ascii_only
    if not ascii_only.endswith("AutoZoom"):
        ascii_only += "AutoZoom"
    return ascii_only


def load_rhythm_template(template_dir: Path, template_id: str) -> dict | None:
    reg_path = template_dir / "registry.json"
    if not reg_path.exists():
        return None
    reg = json.loads(reg_path.read_text(encoding="utf-8"))
    tid = template_id or reg.get("default_template", "R-001")
    for item in reg.get("templates", []):
        if item.get("id") == tid:
            tp = template_dir / item["folder"] / "template.json"
            if tp.exists():
                return json.loads(tp.read_text(encoding="utf-8"))
    return None


def compute_base_scale(source_size: str, explicit_scale: float | None, target_w: int = 1080, target_h: int = 1920) -> float:
    if explicit_scale is not None:
        return float(explicit_scale)
    if source_size:
        m = re.match(r"^\s*(\d+)\s*[xX×]\s*(\d+)\s*$", source_size)
        if not m:
            raise ValueError(f"Invalid --source-size format (expected WxH): {source_size!r}")
        sw, sh = int(m.group(1)), int(m.group(2))
        if sw <= 0 or sh <= 0 or target_w <= 0 or target_h <= 0:
            raise ValueError(f"Invalid dimensions: {sw}x{sh} -> {target_w}x{target_h}")
        src_ar = sw / float(sh)
        tgt_ar = target_w / float(target_h)
        fill_scale = max(tgt_ar / src_ar, src_ar / tgt_ar)
        return max(1.0, round(fill_scale, 4))
    return 1.0


def build_center_headroom_expression(max_top_crop_ratio: float = DEFAULT_HEADROOM_CLAMP_RATIO) -> str:
    """Build DaVinci Fusion Transform Center expression clamping top crop <= max_top_crop_ratio."""
    ratio = max(0.0, float(max_top_crop_ratio))
    return f"Point(0.5, 0.5 - math.max(0.0, (1.0 - Pivot.Y) * (Size - 1.0) - {ratio:.4f}))"


def resolve_pivot(px: float, py: float, pivot_space: str, allow_low_pivot: bool = False) -> tuple[float, float]:
    if pivot_space == "image":
        py = round(1.0 - py, 6)
    if not (0.0 <= px <= 1.0 and 0.0 <= py <= 1.0):
        raise ValueError(f"Pivot out of [0, 1] range: ({px}, {py})")
    if py < 0.45 and not allow_low_pivot:
        raise ValueError(
            f"E7 GUARDRAIL FAIL: Fusion Y pivot={py:.4f} < 0.45 (looks like un-converted top-down image coordinate! "
            f"Use --pivot-space image so Y_fusion = 1 - Y_img = {1.0 - py:.4f}, or pass --allow-low-pivot)."
        )
    return px, py


def build_size_expression(events: list[dict], base_scale: float = 1.0) -> tuple[str, list[dict]]:
    """Build two-sided Lua Size expression and return normalized interval table for self-check."""
    b = f"{base_scale:.4f}"
    if not events:
        return f": local f = time - comp.RenderStart; return {b}", []
    ordered = sorted(events, key=lambda e: int(e["start_f"]))
    clauses = []
    norm_events = []
    for i, ev in enumerate(ordered):
        s_f = int(ev["start_f"])
        e_f = max(s_f, int(ev["end_f"]) - 1)
        z0 = float(ev.get("zoom_from", 1.0))
        z1 = float(ev.get("zoom_to", 1.0))
        kw = "if" if i == 0 else "elseif"
        span = max(1, e_f - s_f)
        if abs(z1 - z0) < 1e-6 or ev.get("motion_type") in ("静止定帧", "跳切变景"):
            expr_val = f"{z1:.3f}"
        else:
            delta = z1 - z0
            # Strictly bounded f >= s_f and f <= e_f so gap frames NEVER enter this branch
            expr_val = f"{z0:.3f} + ({delta:.4f}) * math.min(1.0, math.max(0.0, (f - {s_f}) / {span}.0))"
        clauses.append(f"{kw} f >= {s_f} and f <= {e_f} then return {b} * ({expr_val})")
        norm_events.append({
            "s_f": s_f,
            "e_f": e_f,
            "z0": z0,
            "z1": z1,
            "motion": ev.get("motion_type", ""),
            "span": span,
        })
    expr = ": local f = time - comp.RenderStart; " + " ".join(clauses) + f" else return {b} end"
    return expr, norm_events


def evaluate_size_at_frame(f: int, norm_events: list[dict], base_scale: float) -> float:
    for ev in norm_events:
        if ev["s_f"] <= f <= ev["e_f"]:
            if abs(ev["z1"] - ev["z0"]) < 1e-6 or ev["motion"] in ("静止定帧", "跳切变景"):
                return base_scale * ev["z1"]
            t = min(1.0, max(0.0, (f - ev["s_f"]) / float(ev["span"])))
            return base_scale * (ev["z0"] + (ev["z1"] - ev["z0"]) * t)
    return base_scale


def verify_size_curve(norm_events: list[dict], base_scale: float, total_frames: int) -> dict:
    min_sz = 999.0
    max_sz = 0.0
    min_f = 0
    for f in range(max(1, total_frames)):
        sz = evaluate_size_at_frame(f, norm_events, base_scale)
        if sz < min_sz:
            min_sz = sz
            min_f = f
        if sz > max_sz:
            max_sz = sz
    if min_sz < base_scale * 0.999:
        raise ValueError(
            f"P0 SHRINKAGE GUARDRAIL FAIL: frame {min_f} Size={min_sz:.4f} < base_scale={base_scale:.4f}"
        )
    if max_sz > base_scale * 1.45:
        raise ValueError(
            f"ZOOM OVERFLOW GUARDRAIL FAIL: max Size={max_sz:.4f} > 1.45 * base_scale={base_scale:.4f}"
        )
    return {"min_size": round(min_sz, 4), "max_size": round(max_sz, 4), "checked_frames": total_frames}


def build_flash_expressions(events: list[dict], tpl: dict | None = None) -> tuple[str, str]:
    flashes = [ev for ev in events if ev.get("flash_type") and ev.get("flash_center_f") is not None]
    if not flashes:
        return (
            ": local f = time - comp.RenderStart; return 1.0",
            ": local f = time - comp.RenderStart; return 0.0",
        )
    presets = (tpl or {}).get("flash_presets", {})
    gain_clauses, lift_clauses = [], []
    for i, ev in enumerate(sorted(flashes, key=lambda e: int(e["flash_center_f"]))):
        fc = int(ev["flash_center_f"])
        ftype = str(ev.get("flash_type", ""))
        p = presets.get(ftype)
        if p:
            half = int(p["half_frames"])
            denom = float(p["denom"])
            gain_amp = float(p["gain_amp"])
            lift_amp = float(p["lift_amp"])
        else:
            is_gold = "7帧" in ftype
            half = 3 if is_gold else 2
            denom = 3.5 if is_gold else 2.5
            gain_amp = 0.55 if is_gold else 0.45
            lift_amp = 0.16 if is_gold else 0.12
        kw = "if" if i == 0 else "elseif"
        cond = f"{kw} f >= {fc - half} and f <= {fc + half} then"
        gain_clauses.append(f"{cond} return 1.0 + {gain_amp} * (1.0 - math.abs(f - {fc}) / {denom})")
        lift_clauses.append(f"{cond} return {lift_amp} * (1.0 - math.abs(f - {fc}) / {denom})")
    gain_expr = ": local f = time - comp.RenderStart; " + " ".join(gain_clauses) + " else return 1.0 end"
    lift_expr = ": local f = time - comp.RenderStart; " + " ".join(lift_clauses) + " else return 0.0 end"
    return gain_expr, lift_expr


def compile_setting(
    b3_data: dict,
    video_name: str,
    master_data: dict | None = None,
    base_scale: float | None = None,
    source_size: str = "",
    pivot_space: str | None = None,
    allow_low_pivot: bool = False,
    template_dir: Path | None = None,
    template_id: str = "",
    max_top_crop_ratio: float = DEFAULT_HEADROOM_CLAMP_RATIO,
) -> tuple[str, str]:
    events = (master_data or {}).get("fx_events", b3_data.get("events", []))
    total_frames = int((master_data or {}).get("total_frames") or b3_data.get("total_frames") or 1800)
    eff_source_size = source_size or b3_data.get("source_size", "")
    eff_base_scale = compute_base_scale(
        eff_source_size,
        base_scale if base_scale is not None else b3_data.get("base_scale"),
    )

    pivot = (master_data or {}).get("face_pivot") or b3_data.get("face_pivot") or {"x": 0.5, "y": 0.85}
    eff_space = pivot_space or (master_data or {}).get("pivot_space") or b3_data.get("pivot_space") or "fusion"
    raw_px = float(pivot.get("x", 0.5))
    raw_py = float(pivot.get("y", 0.85))
    if eff_space == "fusion" and 0.45 <= raw_py < 0.78 and not allow_low_pivot:
        raw_py = 0.85
    px, py = resolve_pivot(raw_px, raw_py, eff_space, allow_low_pivot)

    eff_tpl_id = template_id or (master_data or {}).get("template_id") or b3_data.get("template_id") or "R-001"
    tpl = load_rhythm_template(template_dir or DEFAULT_TEMPLATE_DIR, eff_tpl_id)

    op_name = sanitize_op_name(video_name)
    size_expr, norm_events = build_size_expression(events, eff_base_scale)
    verify_size_curve(norm_events, eff_base_scale, total_frames)
    center_expr = build_center_headroom_expression(max_top_crop_ratio)
    gain_expr, lift_expr = build_flash_expressions(events, tpl)

    lua_text = f"""{{
\tTools = ordered() {{
\t\t{op_name} = MacroOperator {{
\t\t\tCtrlWZoom = false,
\t\t\tInputs = ordered() {{
\t\t\t\tMainInput1 = InstanceInput {{
\t\t\t\t\tSourceOp = "AutoZoomXf",
\t\t\t\t\tSource = "Input",
\t\t\t\t}},
\t\t\t\tInput1 = InstanceInput {{
\t\t\t\t\tSourceOp = "AutoZoomXf",
\t\t\t\t\tSource = "Pivot",
\t\t\t\t\tName = "Face Pivot (X, Y)",
\t\t\t\t}},
\t\t\t}},
\t\t\tOutputs = ordered() {{
\t\t\t\tMainOutput1 = InstanceOutput {{
\t\t\t\t\tSourceOp = "AutoFlashBC",
\t\t\t\t\tSource = "Output",
\t\t\t\t}},
\t\t\t}},
\t\t\tViewInfo = GroupInfo {{ Pos = {{ 0, 0 }} }},
\t\t\tTools = ordered() {{
\t\t\t\tAutoZoomXf = Transform {{
\t\t\t\t\tCtrlWShown = false,
\t\t\t\t\tInputs = {{
\t\t\t\t\t\tPivot = Input {{ Value = {{ {px:.7f}, {py:.7f} }}, }},
\t\t\t\t\t\tSize = Input {{
\t\t\t\t\t\t\tValue = {eff_base_scale:.4f},
\t\t\t\t\t\t\tExpression = "{size_expr}",
\t\t\t\t\t\t}},
\t\t\t\t\t\tCenter = Input {{
\t\t\t\t\t\t\tValue = {{ 0.5, 0.5 }},
\t\t\t\t\t\t\tExpression = "{center_expr}",
\t\t\t\t\t\t}},
\t\t\t\t\t}},
\t\t\t\t\tViewInfo = OperatorInfo {{ Pos = {{ 110, 49.5 }} }},
\t\t\t\t}},
\t\t\t\tAutoFlashBC = BrightnessContrast {{
\t\t\t\t\tCtrlWShown = false,
\t\t\t\t\tInputs = {{
\t\t\t\t\t\tInput = Input {{
\t\t\t\t\t\t\tSourceOp = "AutoZoomXf",
\t\t\t\t\t\t\tSource = "Output",
\t\t\t\t\t\t}},
\t\t\t\t\t\tGain = Input {{
\t\t\t\t\t\t\tValue = 1,
\t\t\t\t\t\t\tExpression = "{gain_expr}",
\t\t\t\t\t\t}},
\t\t\t\t\t\tLift = Input {{
\t\t\t\t\t\t\tValue = 0,
\t\t\t\t\t\t\tExpression = "{lift_expr}",
\t\t\t\t\t\t}},
\t\t\t\t\t}},
\t\t\t\t\tViewInfo = OperatorInfo {{ Pos = {{ 220, 49.5 }} }},
\t\t\t\t}},
\t\t\t}},
\t\t}},
\t}},
\tActiveTool = "{op_name}"
}}
"""
    return op_name, lua_text


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Compile DaVinci .setting from b3_fx.json (with P0 & E7 guardrails)")
    ap.add_argument("--b3", required=True, help="Path to b3_fx.json")
    ap.add_argument("--master", default="", help="Optional srt_master.json (uses arbitrated fx_events)")
    ap.add_argument("--name", required=True, help="Video base name for .setting filename")
    ap.add_argument("--out-dir", required=True, help="Output directory")
    ap.add_argument("--base-scale", type=float, default=None, help="Explicit constant fill scale")
    ap.add_argument("--source-size", default="", help="Source resolution WxH (e.g. 1080x1632 -> base_scale=1.1765)")
    ap.add_argument("--pivot-space", choices=["fusion", "image"], default=None, help="Coordinate space of face_pivot")
    ap.add_argument("--allow-low-pivot", action="store_true", help="Override Y_fusion < 0.45 check")
    ap.add_argument("--template-dir", default=str(DEFAULT_TEMPLATE_DIR))
    ap.add_argument("--template-id", default="", help="Rhythm template ID (e.g. R-001)")
    args = ap.parse_args(argv)

    b3_data = json.loads(Path(args.b3).read_text(encoding="utf-8"))
    master_data = json.loads(Path(args.master).read_text(encoding="utf-8")) if args.master else None
    op_name, lua_text = compile_setting(
        b3_data,
        args.name,
        master_data=master_data,
        base_scale=args.base_scale,
        source_size=args.source_size,
        pivot_space=args.pivot_space,
        allow_low_pivot=args.allow_low_pivot,
        template_dir=Path(args.template_dir),
        template_id=args.template_id,
    )

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{args.name}_一键运镜特效.setting"
    out_path.write_text(lua_text, encoding="utf-8")
    print(f"SETTING_PASS: op={op_name} -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
