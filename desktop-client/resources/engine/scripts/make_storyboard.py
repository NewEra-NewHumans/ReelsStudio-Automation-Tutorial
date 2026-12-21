#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate 5-column 《编辑分镜表》 (Markdown + UTF-8 BOM CSV) from srt_master.json + b1_structure.json + b3_fx.json.

Fixes E9: strictly formats timestamps via divmod as MM:SS.xx (never 00:63.33).
"""
import argparse
import csv
import json
from pathlib import Path


HEADERS = [
    "阶段 / 序号",
    "SRT序号 & 成片精确时间戳",
    "缅文原文 + 中文释义",
    "编辑阅读理解（卡点依据）",
    "画面、文字效果分层 + 音效（含特效精准下刀秒数）",
]


def fmt_mmss(sec: float) -> str:
    if sec < 0:
        sec = 0.0
    total_cs = int(round(sec * 100))
    mins, rem_cs = divmod(total_cs, 6000)
    secs, cs = divmod(rem_cs, 100)
    return f"{mins:02d}:{secs:02d}.{cs:02d}"


def build_storyboard(master_path: Path, b1_path: Path, b3_path: Path, out_dir: Path,
                     prefix: str = "", translations: dict | None = None) -> tuple[Path, Path]:
    m = json.loads(master_path.read_text(encoding="utf-8"))
    b1 = json.loads(b1_path.read_text(encoding="utf-8"))
    b3 = json.loads(b3_path.read_text(encoding="utf-8"))
    fps = int(round(float(m.get("fps") or 30)))
    width = int(m.get("width") or 1080)
    height = int(m.get("height") or 1920)

    cues_by_idx = {int(c["index"]): c for c in m["cues"]}
    fx_by_cue = {}
    for ev in m.get("fx_events", []):
        fx_by_cue.setdefault(int(ev["cue_index"]), []).append(ev)

    cards_by_cue = {}
    for cd in m.get("scripture_cards", []):
        for ci in range(int(cd["cue_start"]), int(cd["cue_end"]) + 1):
            cards_by_cue[ci] = cd

    rows = []
    for sec in b1.get("sections", []):
        sid = sec["section_id"]
        stype = sec["section_type"]
        sc, ec = int(sec["start_cue"]), int(sec["end_cue"])
        c_start = cues_by_idx[sc]
        c_end = cues_by_idx[ec]
        t0 = fmt_mmss(float(c_start["start_sec"]))
        t1 = fmt_mmss(float(c_end["end_sec"]))

        my_lines = []
        for idx in range(sc, ec + 1):
            txt = cues_by_idx[idx]["text"]
            zh = (translations or {}).get(str(idx), "")
            my_lines.append(f"{idx}. {txt}" + (f" ({zh})" if zh else ""))
        col_text = "\n".join(my_lines)

        kws = [cues_by_idx[idx]["keyword"] for idx in range(sc, ec + 1) if cues_by_idx[idx].get("keyword")]
        col_understand = sec.get("summary", stype) + (f"\n核心词: {', '.join(kws)}" if kws else "")

        layer_notes = []
        for idx in range(sc, ec + 1):
            if idx in cards_by_cue:
                cd = cards_by_cue[idx]
                layer_notes.append(
                    f"[V3 经文卡 {cd['card_id']}] {fmt_mmss(cd['start_sec'])}–{fmt_mmss(cd['end_sec'])} "
                    f"{cd['o_code']} 底图{cd['bg_id']} ({cd['reference']})"
                )
                break
        for idx in range(sc, ec + 1):
            for ev in fx_by_cue.get(idx, []):
                sf_t = fmt_mmss(ev["start_f"] / fps)
                ef_t = fmt_mmss(ev["end_f"] / fps)
                part = f"[V1 运镜] @{sf_t}–{ef_t} {ev['motion_type']}({ev['zoom_from']}→{ev['zoom_to']})"
                if ev.get("flash_type") and ev.get("flash_center_f") is not None:
                    part += f" + {ev['flash_type']}@{fmt_mmss(ev['flash_center_f']/fps)}"
                if ev.get("sfx_role") and ev.get("sfx_frame") is not None:
                    part += f" | [A3 音效] {ev['sfx_role']}@{fmt_mmss(ev['sfx_frame']/fps)}({ev.get('sfx_db', -6)}dB)"
                layer_notes.append(part)
        if not layer_notes:
            layer_notes.append("静置定帧(1.0) · 保持纯人声与温和铺底" if stype == "祷告" else "常规字幕呈现")

        rows.append([
            f"段落{sid} · {stype}",
            f"#{sc}–#{ec}\n{t0} – {t1}",
            col_text,
            col_understand,
            "\n".join(layer_notes),
        ])

    out_dir.mkdir(parents=True, exist_ok=True)
    name_prefix = f"{prefix}_" if prefix else ""
    md_path = out_dir / f"{name_prefix}编辑分镜表.md"
    csv_path = out_dir / f"{name_prefix}编辑分镜表.csv"

    md_lines = [
        f"# 编辑分镜表 · {m.get('video_id', 'Video')}",
        "",
        f"- 规格：`{width}×{height}@{fps}fps` | 节奏模板：`{m.get('template_id', 'R-001')}` | BaseScale：`{b3.get('base_scale', 1.0)}` | Pivot：`{m.get('face_pivot')}`",
        "",
        "| " + " | ".join(HEADERS) + " |",
        "| " + " | ".join([":---"] * len(HEADERS)) + " |",
    ]
    for r in rows:
        escaped = [c.replace("|", "\\|").replace("\n", "<br>") for c in r]
        md_lines.append("| " + " | ".join(escaped) + " |")
    md_path.write_text("\n".join(md_lines), encoding="utf-8")

    with open(csv_path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(HEADERS)
        w.writerows(rows)

    return md_path, csv_path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Generate 5-column 编辑分镜表 from srt_master.json")
    ap.add_argument("--master", required=True)
    ap.add_argument("--b1", required=True)
    ap.add_argument("--b3", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--prefix", default="")
    args = ap.parse_args(argv)

    md_p, csv_p = build_storyboard(
        Path(args.master), Path(args.b1), Path(args.b3), Path(args.out_dir), prefix=args.prefix
    )
    print(f"STORYBOARD_PASS: {md_p.name}, {csv_p.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
