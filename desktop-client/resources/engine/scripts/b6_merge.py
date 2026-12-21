#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Merge B1..B5 outputs against locked SRT and rules/*.json into srt_master.json & 语义总表.csv.

v2.0 rules:
- Scripture card duration follows the verse/overlay length naturally (NO 4-7s cap!).
- Keyword highlights have NO density cap (user preference).
- Propagates rhythm template_id and source_size/base_scale metadata.
"""
import argparse
import csv
import json
import math
import os
import re
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from rhythm_template import DEFAULT_TEMPLATES_DIR, load_template, resolve_rhythm_config
from verify_lock import verify_against_lock


CSV_HEADERS = [
    "序号",
    "开始",
    "结束",
    "原文（只读）",
    "段落",
    "句子角色",
    "关键词",
    "字幕S编号",
    "重点字效果",
    "特效",
    "音效",
    "经文卡（O编号/底图/时间）",
    "标题",
    "BGM备注",
    "被裁掉的项目及原因",
]


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def intervals_overlap(a0: float, a1: float, b0: float, b1: float) -> bool:
    return max(a0, b0) < min(a1, b1) - 1e-6


def _detect_sibling_wh(locked_dir: Path, b_dir: Path, default: tuple[int, int] = (1080, 1920)) -> tuple[int, int]:
    candidates = [
        b_dir.resolve().parent / "01_A粗剪" / "clips.json",
        locked_dir.resolve().parent / "01_A粗剪" / "clips.json",
        b_dir.resolve().parent / "01_A粗剪" / "keeps.json",
        locked_dir.resolve().parent / "01_A粗剪" / "keeps.json",
    ]
    seen: set[Path] = set()
    for cand in candidates:
        if cand in seen or not cand.is_file():
            continue
        seen.add(cand)
        try:
            data = json.loads(cand.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        w = int(data.get("width") or 0)
        h = int(data.get("height") or 0)
        if (w < 360 or h < 360) and isinstance(data.get("clips"), list) and data["clips"]:
            w = int(data["clips"][0].get("width") or 0)
            h = int(data["clips"][0].get("height") or 0)
        if w >= 360 and h >= 360:
            return w, h
    return default


def _parse_size_wh(source_size: str | None, default: tuple[int, int] = (1080, 1920)) -> tuple[int, int]:
    if not source_size:
        return default
    m = re.match(r"^\s*(\d+)\s*[xX×]\s*(\d+)\s*$", str(source_size))
    if not m:
        return default
    w, h = int(m.group(1)), int(m.group(2))
    if w < 360 or h < 360:
        return default
    return w, h


def merge_b_outputs(
    locked_dir: Path,
    b_dir: Path,
    rules_dir: Path,
    out_dir: Path,
    *,
    template_id: str = "",
    templates_dir: Path | None = None,
) -> dict:
    ok_lock, errs_lock = verify_against_lock(locked_dir)
    if not ok_lock:
        raise RuntimeError("Lock check failed: " + "; ".join(errs_lock))

    b_files = [
        "b1_structure.json",
        "b2_style.json",
        "b3_fx.json",
        "b4_scripture.json",
        "b5_title_bgm.json",
    ]
    for fn in b_files:
        ok, errs = verify_against_lock(locked_dir, b_dir / fn)
        if not ok:
            raise RuntimeError(f"Lock verification failed for {fn}: " + "; ".join(errs))

    manifest = load_json(locked_dir / "SRT_LOCKED.sha256")
    locked_cues = manifest["cues"]
    fps = int(manifest.get("fps", 30))

    b1 = load_json(b_dir / "b1_structure.json")
    b2 = load_json(b_dir / "b2_style.json")
    b3 = load_json(b_dir / "b3_fx.json")
    b4 = load_json(b_dir / "b4_scripture.json")
    b5 = load_json(b_dir / "b5_title_bgm.json")

    b3_fps = int(b3.get("fps") or fps)
    if b3_fps != fps:
        raise ValueError(
            f"FPS mismatch between SRT_LOCKED.sha256 ({fps}fps) and b3_fx.json ({b3_fps}fps); "
            "re-lock SRT with matching --fps/--keeps/--clips"
        )

    explicit_tpl_id = str(template_id or "").strip()
    eff_tpl_id = str(explicit_tpl_id or b3.get("template_id") or "").strip()
    tpl = load_template(eff_tpl_id, templates_dir, required=bool(explicit_tpl_id)) if eff_tpl_id else None
    rcfg = resolve_rhythm_config(tpl)
    b6_explicit = rcfg["b6_explicit_keys"]
    b6_tpl = rcfg["b6_density"]

    density_rules = load_json(rules_dir / "密度规则.json")["rules"]
    prio_list = density_rules.get("priority_order", ["经文卡", "金句", "钩子", "重点", "普通"])
    prio_rank = {name: idx for idx, name in enumerate(prio_list)}

    def _pick_b6(key: str, default_val):
        if tpl is not None and key in b6_explicit:
            return b6_tpl[key]
        return density_rules.get(key, b6_tpl.get(key, default_val))

    fx_win = float(_pick_b6("fx_window_sec", 8))
    fx_max = int(_pick_b6("fx_max_per_window", 1))
    hook_win = float(_pick_b6("hook_window_sec", 3))
    hook_max_fx = int(_pick_b6("hook_max_fx", 2))
    sfx_min_gap = float(_pick_b6("sfx_min_gap_sec", 3))
    sfx_avg_int = float(_pick_b6("sfx_avg_interval_sec", 6))
    sc_min_gap = float(_pick_b6("scripture_min_gap_sec", 30))
    sc_dur_mode = str(density_rules.get("scripture_duration_mode", "auto_by_verse_length"))
    sc_hides = bool(density_rules.get("scripture_hides_subs_and_fx", True))
    # Top title PNG overlay is permanently cancelled across both pipelines
    title_sec = 0.0
    bgm_lift_db = float(rcfg["bgm"]["lift_in_prayer_or_card_db"])

    dropped_items = []
    warnings: list[str] = []
    cue_drops: dict[int, list[str]] = {c["index"]: [] for c in locked_cues}

    # 1. Arbitrate scripture cards (B4) — NO max duration cap when auto_by_verse_length
    kept_cards = []
    last_card_start = -1e9
    for card in sorted(b4.get("cards", []), key=lambda x: x["start_sec"]):
        dur = float(card["end_sec"]) - float(card["start_sec"])
        c_idx = int(card["cue_start"])
        if dur <= 0:
            reason = f"裁掉经文卡 {card['card_id']}: 非正时长 {dur:.2f}s"
            dropped_items.append({"type": "scripture", "cue_index": c_idx, "id": card["card_id"], "reason": reason})
            cue_drops.setdefault(c_idx, []).append(reason)
            continue
        if sc_dur_mode != "auto_by_verse_length":
            sc_min = float(density_rules.get("scripture_min_dur_sec", 0))
            sc_max = float(density_rules.get("scripture_max_dur_sec", 999))
            if dur < sc_min - 1e-6 or dur > sc_max + 1e-6:
                reason = f"裁掉经文卡 {card['card_id']}: 时长 {dur:.2f}s 超出 [{sc_min},{sc_max}]s"
                dropped_items.append({"type": "scripture", "cue_index": c_idx, "id": card["card_id"], "reason": reason})
                cue_drops.setdefault(c_idx, []).append(reason)
                continue
        if float(card["start_sec"]) - last_card_start < sc_min_gap - 1e-6:
            has_explicit_spec = bool(str(card.get("o_code") or "").strip() and str(card.get("bg_id") or "").strip())
            force_keep = bool(card.get("force_keep"))
            if has_explicit_spec or force_keep:
                gap_sec = float(card["start_sec"]) - last_card_start
                warn_msg = (
                    f"警告保留经文卡 {card['card_id']}: 距上一张仅 {gap_sec:.2f}s (< {sc_min_gap}s)，"
                    "因已显式指定 o_code+bg_id 或 force_keep=True 予保留"
                )
                warnings.append(warn_msg)
                dropped_items.append({
                    "type": "scripture_warning",
                    "cue_index": c_idx,
                    "id": card["card_id"],
                    "reason": warn_msg,
                })
                cue_drops.setdefault(c_idx, []).append(warn_msg)
            else:
                reason = f"裁掉经文卡 {card['card_id']}: 距上一张不足 {sc_min_gap}s"
                dropped_items.append({"type": "scripture", "cue_index": c_idx, "id": card["card_id"], "reason": reason})
                cue_drops.setdefault(c_idx, []).append(reason)
                continue
        last_card_start = float(card["start_sec"])
        kept_cards.append(card)

    def in_kept_card(s_sec: float, e_sec: float) -> dict | None:
        for kc in kept_cards:
            if intervals_overlap(s_sec, e_sec, float(kc["start_sec"]), float(kc["end_sec"])):
                return kc
        return None

    b1_map = {int(c["index"]): c for c in b1["cues"]}
    b2_map = {int(c["index"]): c for c in b2["cues"]}
    cue_sec_map = {c["index"]: (float(c["start_sec"]), float(c["end_sec"])) for c in locked_cues}

    # 2. Arbitrate FX events (B3)
    raw_events = list(b3.get("events", []))
    candidate_fx = []
    for ev in raw_events:
        c_idx = int(ev["cue_index"])
        s_sec = ev["start_f"] / fps
        e_sec = ev["end_f"] / fps
        sec_type = b1_map.get(c_idx, {}).get("section_type", "")
        is_focus_fx = ev["motion_type"] != "静止定帧" or ev.get("flash_type") is not None

        if sec_type == "祷告" and (is_focus_fx or ev.get("sfx_role")):
            reason = f"祷告段禁用特效/音效 ({ev['motion_type']}/{ev.get('sfx_role')})"
            dropped_items.append({"type": "fx_or_sfx", "cue_index": c_idx, "reason": reason})
            cue_drops.setdefault(c_idx, []).append(reason)
            ev = {**ev, "motion_type": "静止定帧", "zoom_from": 1.0, "zoom_to": 1.0,
                  "flash_type": None, "flash_center_f": None, "sfx_role": None, "sfx_file": None, "sfx_frame": None}
            is_focus_fx = False

        card_hit = in_kept_card(s_sec, e_sec)
        if sc_hides and card_hit and is_focus_fx:
            reason = f"经文卡 {card_hit['card_id']} 时段隐藏重点特效 ({ev['motion_type']})"
            dropped_items.append({"type": "fx", "cue_index": c_idx, "reason": reason})
            cue_drops.setdefault(c_idx, []).append(reason)
            ev = {**ev, "motion_type": "静止定帧", "zoom_from": 1.0, "zoom_to": 1.0, "flash_type": None, "flash_center_f": None}
            is_focus_fx = False

        candidate_fx.append((ev, is_focus_fx, s_sec))

    kept_hook_times: list[float] = []
    kept_reg_times: list[float] = []
    indexed_cands = list(enumerate(candidate_fx))
    indexed_cands.sort(key=lambda item: (prio_rank.get(item[1][0].get("priority_role", "普通"), 99), item[1][2]))

    final_events_by_pos: dict[int, dict] = {}
    for pos, (ev, is_focus, s_sec) in indexed_cands:
        if not is_focus:
            final_events_by_pos[pos] = ev
            continue
        c_idx = int(ev["cue_index"])
        if s_sec < hook_win - 1e-6:
            if len(kept_hook_times) < hook_max_fx:
                kept_hook_times.append(s_sec)
                final_events_by_pos[pos] = ev
            else:
                reason = f"开场 {hook_win}s 内重点特效超 {hook_max_fx} 个上限，按优先级裁掉 ({ev['motion_type']})"
                dropped_items.append({"type": "fx", "cue_index": c_idx, "reason": reason})
                cue_drops.setdefault(c_idx, []).append(reason)
                final_events_by_pos[pos] = {**ev, "motion_type": "静止定帧", "zoom_from": 1.0, "zoom_to": 1.0, "flash_type": None, "flash_center_f": None}
        else:
            if fx_max <= 0:
                reason = f"常规窗口重点特效上限为 {fx_max}，裁掉 ({ev['motion_type']})"
                dropped_items.append({"type": "fx", "cue_index": c_idx, "reason": reason})
                cue_drops.setdefault(c_idx, []).append(reason)
                final_events_by_pos[pos] = {**ev, "motion_type": "静止定帧", "zoom_from": 1.0, "zoom_to": 1.0, "flash_type": None, "flash_center_f": None}
            else:
                conflicts = sum(1 for kt in kept_reg_times if abs(s_sec - kt) < fx_win - 1e-6)
                if conflicts < fx_max:
                    kept_reg_times.append(s_sec)
                    final_events_by_pos[pos] = ev
                else:
                    reason = (
                        f"{fx_win}s 窗口已有更高优先级重点特效，裁掉 ({ev['motion_type']})"
                        if fx_max == 1
                        else f"{fx_win}s 窗口重点特效超 {fx_max} 个上限，裁掉 ({ev['motion_type']})"
                    )
                    dropped_items.append({"type": "fx", "cue_index": c_idx, "reason": reason})
                    cue_drops.setdefault(c_idx, []).append(reason)
                    final_events_by_pos[pos] = {**ev, "motion_type": "静止定帧", "zoom_from": 1.0, "zoom_to": 1.0, "flash_type": None, "flash_center_f": None}

    ordered_events = [final_events_by_pos[i] for i in range(len(candidate_fx))]

    # 3. Arbitrate SFX spacing & average density
    sfx_cands = []
    for pos, ev in enumerate(ordered_events):
        if ev.get("sfx_role") and ev.get("sfx_frame") is not None:
            s_t = ev["sfx_frame"] / fps
            c_idx = int(ev["cue_index"])
            c_s, c_e = cue_sec_map[c_idx]
            card_hit = in_kept_card(c_s, c_e)
            if sc_hides and card_hit and ev.get("sfx_role") != "page_flip":
                reason = f"经文卡 {card_hit['card_id']} 时段裁掉非翻书音效 ({ev['sfx_role']})"
                dropped_items.append({"type": "sfx", "cue_index": c_idx, "reason": reason})
                cue_drops.setdefault(c_idx, []).append(reason)
                ev["sfx_role"] = None
                ev["sfx_file"] = None
                ev["sfx_frame"] = None
                continue
            sfx_cands.append((pos, ev, s_t))

    sfx_cands.sort(key=lambda it: (prio_rank.get(it[1].get("priority_role", "普通"), 99), it[2]))
    total_dur_sec = float(manifest["total_duration_sec"])
    eff_sfx_avg = sfx_avg_int if sfx_avg_int > 0 else 6.0
    max_avg_sfx = max(1, int(math.floor(total_dur_sec / eff_sfx_avg)) + 1)
    kept_sfx_times: list[float] = []
    for pos, ev, s_t in sfx_cands:
        c_idx = int(ev["cue_index"])
        too_close = any(abs(s_t - kt) < sfx_min_gap - 1e-6 for kt in kept_sfx_times)
        over_avg = len(kept_sfx_times) >= max_avg_sfx
        if too_close or over_avg:
            why = f"距已选音效不足 {sfx_min_gap}s" if too_close else f"全片平均音效超每 {sfx_avg_int}s 1个上限"
            reason = f"{why}，裁掉音效 {ev['sfx_role']}"
            dropped_items.append({"type": "sfx", "cue_index": c_idx, "reason": reason})
            cue_drops.setdefault(c_idx, []).append(reason)
            ev["sfx_role"] = None
            ev["sfx_file"] = None
            ev["sfx_frame"] = None
        else:
            kept_sfx_times.append(s_t)

    fx_by_cue: dict[int, list[dict]] = {}
    for ev in ordered_events:
        fx_by_cue.setdefault(int(ev["cue_index"]), []).append(ev)

    # 4. Build merged cues & CSV rows (keywords kept as marked in B2 except inside scripture card)
    title_info = dict(b5["title"])
    title_info["show_end_sec"] = 0
    bgm_info = dict(b5["bgm"])
    tpl_bgm_db = (((tpl or {}).get("rhythm") or {}).get("bgm") or {}).get("relative_db")
    if explicit_tpl_id and tpl is not None and tpl_bgm_db is not None:
        bgm_info["relative_db"] = tpl_bgm_db
    elif bgm_info.get("relative_db") is None:
        bgm_info["relative_db"] = rcfg["bgm"]["relative_db"]
    title_sec_lbl = str(int(title_sec)) if title_sec.is_integer() else f"{title_sec:g}"
    lift_lbl = str(int(bgm_lift_db)) if bgm_lift_db.is_integer() else f"{bgm_lift_db:g}"
    merged_cues = []
    for lc in locked_cues:
        idx = lc["index"]
        s_sec = float(lc["start_sec"])
        e_sec = float(lc["end_sec"])
        sec_type = b1_map[idx]["section_type"]
        s_role = b1_map[idx]["sentence_role"]
        st = b2_map[idx]
        kw = st.get("keyword", "")
        kw_fx = st.get("keyword_effect", "无")

        card_hit = in_kept_card(s_sec, e_sec)
        if sc_hides and card_hit and kw:
            reason = f"经文卡 {card_hit['card_id']} 时段隐藏底部重点字 ({kw})"
            dropped_items.append({"type": "keyword", "cue_index": idx, "reason": reason})
            cue_drops[idx].append(reason)
            kw = ""
            kw_fx = "经文卡期间隐藏"

        evs = fx_by_cue.get(idx, [])
        fx_notes = [
            f"{e['motion_type']}({e['zoom_from']}->{e['zoom_to']})" + (f"+{e['flash_type']}" if e.get("flash_type") else "")
            for e in evs
        ]
        sfx_notes = [
            f"{e['sfx_role']}@{e['sfx_frame']}f({e.get('sfx_db', -6)}dB)"
            + ("[需Zapsplat署名]" if e.get("requires_zapsplat_attribution") else "")
            for e in evs if e.get("sfx_role")
        ]
        sc_note = (
            f"{card_hit.get('mode', '')} {card_hit.get('o_code', '')} 底图{card_hit.get('bg_id', '')} "
            f"({card_hit.get('reference', '')} | {card_hit['start_sec']}~{card_hit['end_sec']}s)"
            if card_hit else ""
        )
        t_note = (
            f"{title_info['title_text']} (0-{title_sec_lbl}s PNG)"
            if title_sec > 0 and intervals_overlap(s_sec, e_sec, 0.0, title_sec)
            else ""
        )
        lift_suffix = f"/+{lift_lbl}dB抬升" if ((sec_type == "祷告" or card_hit) and bgm_lift_db > 0) else ""
        b_note = f"{Path(bgm_info['track_path']).name} ({bgm_info['relative_db']}dB{lift_suffix})"
        drop_str = "；".join(cue_drops[idx])

        merged_cues.append({
            "index": idx,
            "start_tc": lc["start_tc"],
            "end_tc": lc["end_tc"],
            "start_sec": s_sec,
            "end_sec": e_sec,
            "start_f": lc["start_f"],
            "end_f": lc["end_f"],
            "text": lc["text"],
            "section_type": sec_type,
            "sentence_role": s_role,
            "keyword": kw,
            "s_code": st.get("s_code", b2["main_s_code"]),
            "keyword_effect": kw_fx,
            "fx_note": " | ".join(fx_notes) if fx_notes else "静止定帧(1.0)",
            "sfx_note": " | ".join(sfx_notes),
            "scripture_note": sc_note,
            "title_note": t_note,
            "bgm_note": b_note,
            "dropped_reason": drop_str,
        })

    fallback_wh = _detect_sibling_wh(locked_dir, b_dir)
    width, height = _parse_size_wh(b3.get("source_size"), default=fallback_wh)
    eff_lang = str(
        manifest.get("lang")
        or b2.get("lang")
        or os.environ.get("REELS_LANG")
        or "my"
    ).strip().lower() or "my"
    master = {
        "video_id": manifest.get("source_file", "video"),
        "lang": eff_lang,
        "srt_sha256": manifest["file_sha256"],
        "fps": fps,
        "width": width,
        "height": height,
        "total_duration_sec": total_dur_sec,
        "total_frames": manifest["total_frames_hint"],
        "template_id": eff_tpl_id or "R-001",
        "main_s_code": b2["main_s_code"],
        **({"combo_pack": b2["combo_pack"]} if b2.get("combo_pack") else {}),
        "face_pivot": b3.get("face_pivot", {"x": 0.5, "y": 0.85}),
        "structure_advice": b1["structure_advice"],
        "title": title_info,
        "bgm": bgm_info,
        "scripture_cards": kept_cards,
        "fx_events": ordered_events,
        "dropped_items": dropped_items,
        "warnings": warnings,
        "cues": merged_cues,
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    master_path = out_dir / "srt_master.json"
    master_path.write_text(json.dumps(master, ensure_ascii=False, indent=2), encoding="utf-8")

    csv_path = out_dir / "语义总表.csv"
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(CSV_HEADERS)
        for mc in merged_cues:
            w.writerow([
                mc["index"], mc["start_tc"], mc["end_tc"], mc["text"],
                mc["section_type"], mc["sentence_role"], mc["keyword"],
                mc["s_code"], mc["keyword_effect"], mc["fx_note"],
                mc["sfx_note"], mc["scripture_note"], mc["title_note"],
                mc["bgm_note"], mc["dropped_reason"],
            ])

    return master


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Merge B1..B5 into srt_master.json and 语义总表.csv")
    ap.add_argument("--locked-dir", required=True)
    ap.add_argument("--b-dir", required=True)
    ap.add_argument("--rules-dir", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--template", default="", help="Rhythm template ID (e.g. R-001) or JSON path")
    ap.add_argument("--templates-dir", default=str(DEFAULT_TEMPLATES_DIR), help="Rhythm FX templates directory")
    args = ap.parse_args(argv)

    master = merge_b_outputs(
        Path(args.locked_dir),
        Path(args.b_dir),
        Path(args.rules_dir),
        Path(args.out_dir),
        template_id=args.template,
        templates_dir=Path(args.templates_dir) if args.templates_dir else None,
    )
    ok, errs = verify_against_lock(Path(args.locked_dir), Path(args.out_dir) / "srt_master.json")
    if not ok:
        print("FAIL:", "; ".join(errs), file=sys.stderr)
        return 1
    sfx_cnt = sum(1 for e in master["fx_events"] if e.get("sfx_role"))
    print(
        f"B6_MERGE PASS: cues={len(master['cues'])}, cards={len(master['scripture_cards'])}, "
        f"sfx={sfx_cnt}, dropped={len(master['dropped_items'])} -> {Path(args.out_dir) / '语义总表.csv'}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
