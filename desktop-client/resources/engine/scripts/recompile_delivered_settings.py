#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Batch-recompile delivered .setting files using v2.1 bilateral-interval compile_setting_from_b3.py.

Never overwrites existing `<name>_一键运镜特效.setting` files; always outputs `<name>_一键运镜特效_v2.setting`
and reports a frame-by-frame Size diff summary against the previous expression or simulated legacy one-sided curve.
"""
from __future__ import annotations

import argparse
import ast
import json
import math
import re
import sys
from pathlib import Path

ROOT_WF = Path(__file__).resolve().parent.parent
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from compile_setting_from_b3 import (  # noqa: E402
    DEFAULT_TEMPLATE_DIR,
    compile_setting,
    compute_base_scale,
)

SIZE_EXPR_RE = re.compile(
    r'AutoZoomXf\s*=\s*Transform\s*\{[\s\S]*?Size\s*=\s*Input\s*\{[\s\S]*?Expression\s*=\s*"([^"]*)"',
    re.MULTILINE,
)


def extract_size_expression(lua_text: str) -> str:
    """Extract AutoZoomXf Size Expression string from a Fusion .setting file."""
    m = SIZE_EXPR_RE.search(lua_text)
    if m:
        return m.group(1)
    fallback = re.search(r'Size\s*=\s*Input\s*\{[\s\S]*?Expression\s*=\s*"([^"]*)"', lua_text)
    if fallback:
        return fallback.group(1)
    raise ValueError("Could not locate Size Expression inside .setting text")


def build_legacy_onesided_size_expr(events: list[dict], base_scale: float = 1.0) -> str:
    """Reconstruct the pre-fix Muse one-sided `if f <= e_f` Size expression for comparison."""
    b = f"{base_scale:.4f}"
    if not events:
        return f": local f = time - comp.RenderStart; return {b}"
    ordered = sorted(events, key=lambda e: int(e["start_f"]))
    clauses = []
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
            expr_val = f"{z0:.3f} + ({delta:.4f}) * (f - {s_f}) / {span}.0"
        clauses.append(f"{kw} f <= {e_f} then return {b} * ({expr_val})")
    return ": local f = time - comp.RenderStart; " + " ".join(clauses) + f" else return {b} end"


def _eval_num_ast(node: ast.AST, f_val: float) -> float:
    if isinstance(node, ast.Expression):
        return _eval_num_ast(node.body, f_val)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.Name) and node.id == "f":
        return float(f_val)
    if isinstance(node, ast.UnaryOp):
        val = _eval_num_ast(node.operand, f_val)
        if isinstance(node.op, ast.UAdd):
            return +val
        if isinstance(node.op, ast.USub):
            return -val
        raise ValueError(f"Unsupported unary op: {ast.dump(node)}")
    if isinstance(node, ast.BinOp):
        left = _eval_num_ast(node.left, f_val)
        right = _eval_num_ast(node.right, f_val)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            return left / right
        raise ValueError(f"Unsupported binop: {ast.dump(node)}")
    if isinstance(node, ast.Call):
        func_name = ""
        if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.value.id == "math":
            func_name = node.func.attr
        elif isinstance(node.func, ast.Name):
            func_name = node.func.id
        args = [_eval_num_ast(a, f_val) for a in node.args]
        if func_name == "min":
            return min(args)
        if func_name == "max":
            return max(args)
        if func_name == "abs" and len(args) == 1:
            return abs(args[0])
        raise ValueError(f"Unsupported function call: {func_name}")
    raise ValueError(f"Unsupported AST node in Size expression: {ast.dump(node)}")


def _eval_bool_ast(node: ast.AST, f_val: float) -> bool:
    if isinstance(node, ast.Expression):
        return _eval_bool_ast(node.body, f_val)
    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            return all(_eval_bool_ast(v, f_val) for v in node.values)
        if isinstance(node.op, ast.Or):
            return any(_eval_bool_ast(v, f_val) for v in node.values)
        raise ValueError(f"Unsupported BoolOp: {ast.dump(node)}")
    if isinstance(node, ast.Compare):
        left = _eval_num_ast(node.left, f_val)
        for op, comp in zip(node.ops, node.comparators):
            right = _eval_num_ast(comp, f_val)
            if isinstance(op, ast.Lt):
                ok = left < right
            elif isinstance(op, ast.LtE):
                ok = left <= right
            elif isinstance(op, ast.Gt):
                ok = left > right
            elif isinstance(op, ast.GtE):
                ok = left >= right
            elif isinstance(op, ast.Eq):
                ok = math.isclose(left, right)
            elif isinstance(op, ast.NotEq):
                ok = not math.isclose(left, right)
            else:
                raise ValueError(f"Unsupported Compare op: {ast.dump(op)}")
            if not ok:
                return False
            left = right
        return True
    raise ValueError(f"Unsupported condition AST: {ast.dump(node)}")


def eval_lua_size_expr(expr: str, f: int) -> float:
    """Safely evaluate a compiled Lua Size Expression string at frame `f` without dynamic code execution."""
    body = expr.strip()
    body = re.sub(r"^:\s*local\s+f\s*=\s*time\s*-\s*comp\.RenderStart\s*;\s*", "", body)

    if not re.match(r"^(?:if\b|return\b)", body):
        raise ValueError(f"Unsupported Lua expression body: {body[:80]!r}")

    m_const = re.match(r"^return\s+(.+?)\s*$", body)
    if m_const:
        return _eval_num_ast(ast.parse(m_const.group(1), mode="eval"), float(f))

    # Strip trailing `end` and iterate if/elseif/else clauses cleanly
    if not body.endswith("end"):
        raise ValueError(f"Expected 'end' terminator in Lua expression: {body[-40:]!r}")
    inner = body[:-3].strip()

    clause_re = re.compile(r"\b(if|elseif)\s+(.*?)\s+then\s+return\s+(.*?)(?=\s+(?:elseif|else)\b)", re.DOTALL)
    pos = 0
    for m in clause_re.finditer(inner):
        if m.start() != pos:
            gap_txt = inner[pos:m.start()].strip()
            if gap_txt:
                raise ValueError(f"Unexpected token between clauses: {gap_txt!r}")
        cond_str = m.group(2).strip()
        ret_str = m.group(3).strip()
        if _eval_bool_ast(ast.parse(cond_str, mode="eval"), float(f)):
            return _eval_num_ast(ast.parse(ret_str, mode="eval"), float(f))
        pos = m.end()

    tail = inner[pos:].strip()
    m_else = re.match(r"^else\s+return\s+(.+)$", tail)
    if not m_else:
        raise ValueError(f"Missing else clause in Lua expression tail: {tail!r}")
    return _eval_num_ast(ast.parse(m_else.group(1).strip(), mode="eval"), float(f))


def diff_size_curves(
    old_expr: str,
    new_expr: str,
    total_frames: int,
    base_scale: float = 1.0,
    tol: float = 1e-4,
) -> dict:
    """Compare old vs new Lua Size expressions across frames `0..total_frames-1`."""
    n = max(1, int(total_frames))
    old_vals = [eval_lua_size_expr(old_expr, f) for f in range(n)]
    new_vals = [eval_lua_size_expr(new_expr, f) for f in range(n)]

    diff_frames = [f for f in range(n) if abs(old_vals[f] - new_vals[f]) > tol]
    ranges: list[dict] = []
    if diff_frames:
        rs = re_f = diff_frames[0]
        for f in diff_frames[1:]:
            if f == re_f + 1:
                re_f = f
            else:
                mid = (rs + re_f) // 2
                ranges.append({
                    "start_f": rs,
                    "end_f": re_f,
                    "count": re_f - rs + 1,
                    "old_at_start": round(old_vals[rs], 4),
                    "new_at_start": round(new_vals[rs], 4),
                    "old_at_mid": round(old_vals[mid], 4),
                    "new_at_mid": round(new_vals[mid], 4),
                })
                rs = re_f = f
        mid = (rs + re_f) // 2
        ranges.append({
            "start_f": rs,
            "end_f": re_f,
            "count": re_f - rs + 1,
            "old_at_start": round(old_vals[rs], 4),
            "new_at_start": round(new_vals[rs], 4),
            "old_at_mid": round(old_vals[mid], 4),
            "new_at_mid": round(new_vals[mid], 4),
        })

    return {
        "total_frames": n,
        "base_scale": round(base_scale, 4),
        "changed_frames": len(diff_frames),
        "changed_ranges": ranges,
        "old_min_size": round(min(old_vals), 4),
        "old_max_size": round(max(old_vals), 4),
        "new_min_size": round(min(new_vals), 4),
        "new_max_size": round(max(new_vals), 4),
        "old_shrink_frames": sum(1 for v in old_vals if v < base_scale - tol),
        "new_shrink_frames": sum(1 for v in new_vals if v < base_scale - tol),
    }


def recompile_projects(
    projects_dir: Path,
    template_dir: Path = DEFAULT_TEMPLATE_DIR,
    dry_run: bool = False,
) -> list[dict]:
    """Recompile all `<proj>/04_B语义/srt_master.json` into `05_C素材/特效/<名>_一键运镜特效_v2.setting`."""
    projects_dir = Path(projects_dir)
    template_dir = Path(template_dir)
    results: list[dict] = []

    for master_path in sorted(projects_dir.glob("*/04_B语义/srt_master.json")):
        b_dir = master_path.parent
        proj_dir = b_dir.parent
        master_data = json.loads(master_path.read_text(encoding="utf-8"))
        b3_path = b_dir / "b3_fx.json"
        b3_data = json.loads(b3_path.read_text(encoding="utf-8")) if b3_path.is_file() else dict(master_data)

        fx_dir = proj_dir / "05_C素材" / "特效"
        existing_settings = sorted(
            p for p in (fx_dir.glob("*_一键运镜特效.setting") if fx_dir.is_dir() else [])
            if not p.name.endswith("_v2.setting")
        )
        if existing_settings:
            old_path = existing_settings[0]
            name_prefix = old_path.name[:-len("_一键运镜特效.setting")]
            old_expr = extract_size_expression(old_path.read_text(encoding="utf-8"))
            compare_source = old_path.name
        else:
            old_path = None
            name_prefix = proj_dir.name
            events = master_data.get("fx_events", b3_data.get("events", []))
            base_sc = compute_base_scale(
                b3_data.get("source_size", ""),
                b3_data.get("base_scale"),
            )
            old_expr = build_legacy_onesided_size_expr(events, base_sc)
            compare_source = "legacy_onesided_sim"

        op_name, new_lua = compile_setting(
            b3_data,
            name_prefix,
            master_data=master_data,
            template_dir=template_dir,
        )
        new_expr = extract_size_expression(new_lua)
        events = master_data.get("fx_events", b3_data.get("events", []))
        total_frames = int(master_data.get("total_frames") or b3_data.get("total_frames") or 1800)
        eff_base = compute_base_scale(b3_data.get("source_size", ""), b3_data.get("base_scale"))
        summary = diff_size_curves(old_expr, new_expr, total_frames, eff_base)

        out_path = fx_dir / f"{name_prefix}_一键运镜特效_v2.setting"
        if not dry_run:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(new_lua, encoding="utf-8")

        rec = {
            "project": proj_dir.name,
            "op_name": op_name,
            "old_setting": str(old_path) if old_path else None,
            "compare_source": compare_source,
            "out_v2_setting": str(out_path),
            "dry_run": dry_run,
            **summary,
        }
        results.append(rec)
        range_str = ", ".join(
            f"[{r['start_f']}..{r['end_f']}]({r['old_at_mid']}->{r['new_at_mid']})"
            for r in summary["changed_ranges"][:6]
        ) or "none"
        print(
            f"RECOMPILE_V2 [{proj_dir.name}] out={out_path.name} vs={compare_source} "
            f"changed={summary['changed_frames']}/{summary['total_frames']} "
            f"old=[{summary['old_min_size']}..{summary['old_max_size']} shrink={summary['old_shrink_frames']}] "
            f"new=[{summary['new_min_size']}..{summary['new_max_size']} shrink={summary['new_shrink_frames']}] "
            f"ranges={range_str}"
        )
    return results


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="遍历 项目/*/04_B语义/srt_master.json 重新编译 *_一键运镜特效_v2.setting（不覆盖旧文件）"
    )
    ap.add_argument("--projects-dir", default=str(ROOT_WF / "项目"), help="项目根目录 (默认 WF/项目)")
    ap.add_argument("--template-dir", default=str(DEFAULT_TEMPLATE_DIR), help="节奏模板目录 (默认 WF/templates/rhythm_fx)")
    ap.add_argument("--dry-run", action="store_true", help="仅比对输出差异，不写入 *_v2.setting")
    ap.add_argument("--json-out", default="", help="可选导出差异报告 JSON 路径")
    args = ap.parse_args(argv)

    res = recompile_projects(
        Path(args.projects_dir),
        template_dir=Path(args.template_dir),
        dry_run=args.dry_run,
    )
    if args.json_out:
        jp = Path(args.json_out)
        jp.parent.mkdir(parents=True, exist_ok=True)
        jp.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"RECOMPILE_DONE: {len(res)} project(s) processed (dry_run={args.dry_run})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
