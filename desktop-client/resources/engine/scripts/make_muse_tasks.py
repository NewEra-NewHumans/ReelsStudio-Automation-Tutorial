#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate single-step copy-paste Muse task cards (C1~C4) from srt_master.json."""
import argparse
import json
from pathlib import Path


def generate_tasks(master_path: Path, out_dir: Path, media_dir: str = "", video_name: str = "video") -> list[Path]:
    m = json.loads(master_path.read_text(encoding="utf-8"))
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    tpl_id = m.get("template_id", "R-001")
    eff_prefix = str(video_name or m.get("video_id") or "video").strip().rstrip("_") or "video"

    # C1
    cards = m.get("scripture_cards", [])
    c1_lines = [
        "# Muse 单步任务卡 C1 · 经文卡与滚动片段",
        "",
        f"- 统一输出规格：`1080×1920`, `30fps`, **无音频轨 MP4**（放入 `05_C素材/经文卡/`，统一带任务前缀如 `{eff_prefix}_SC-01.mp4`，严禁裸名 `SC-01.mp4` 防止达芬奇跨任务重链撞名）",
        "- **经文卡不设固定时长上限**：覆层严格随经文文案长度与朗读位置自然运行",
        f"- 渲染命令：`python3 scripts/render_c1_card.py --b4 04_B语义/b4_scripture.json --bg <正式底图> --locked-srt 03_人工核对/SRT_LOCKED.srt --prefix {eff_prefix} --out-dir 05_C素材/经文卡`（默认走官方 `render_engine/vn_sub_cli.py render --code <o_code>`，有网走云端、断网自动读包内 `r2/json/O-*.json`，**严禁 PIL 画蓝框兜底**）",
        f"- 锁定 SHA256：`{m['srt_sha256']}`",
        "",
    ]
    if not cards:
        c1_lines.append("本片无经文卡任务，直接回报 C1 跳过即可。")
    else:
        for c in cards:
            cid = str(c["card_id"])
            card_stem = cid if cid.startswith(f"{eff_prefix}_") else f"{eff_prefix}_{cid}"
            c1_lines.extend([
                f"## 卡片 `{cid}` ({c['mode']})",
                f"- 覆盖时间段：`{c['start_sec']}s` ～ `{c['end_sec']}s`（原声不停）",
                f"- 覆层编号：`{c['o_code']}` | 底图编号：`{c['bg_id']}`",
                f"- 经文出处：`{c['reference']}`",
                f"- 原文内容（一字不改）：`{c['verse_text']}`",
                f"- 输出文件：`05_C素材/经文卡/{card_stem}.mp4`",
                "",
            ])
    c1_p = out_dir / "C1_经文卡任务单.md"
    c1_p.write_text("\n".join(c1_lines), encoding="utf-8")
    written.append(c1_p)

    # C2
    c2_lines = [
        "# Muse 单步任务卡 C2 · 绿背字幕视频",
        "",
        "- **铁律**：严禁修改 `03_人工核对/SRT_LOCKED.srt` 任何一个字符（含组合符码位）与时间戳。",
        f"- 样式编号：`{m['main_s_code']}`",
        "- 背景：`#00FF00` 高饱和纯绿，规格 `1080×1920`, `30fps`",
        "- 优先使用内置官方渲染器：",
        f"  `python3 render_engine/vn_sub_cli.py render --code {m['main_s_code']} --video green_1080x1920_30fps.mp4 --srt 03_人工核对/SRT_LOCKED.srt --out 05_C素材/绿背字幕/subs_green.mp4`",
        "- 离线兜底：`python3 scripts/render_c2_green_subs.py --locked-sha 03_人工核对/SRT_LOCKED.sha256 --master 04_B语义/srt_master.json --keeps 01_A粗剪/keeps.json --out 05_C素材/绿背字幕/subs_green.mp4`",
        "",
    ]
    c2_p = out_dir / "C2_绿背字幕任务单.md"
    c2_p.write_text("\n".join(c2_lines), encoding="utf-8")
    written.append(c2_p)

    # C3
    bgm = m["bgm"]
    zaps = [e for e in m.get("fx_events", []) if e.get("sfx_role") and e.get("requires_zapsplat_attribution")]
    c3_lines = [
        "# Muse 单步任务卡 C3 · 特效 .setting / 正式配乐与音效（顶部标题已永久取消）",
        "",
        "## 1) 达芬奇运镜特效 (.setting)",
        f"- 节奏模板：`{tpl_id}`（`templates/rhythm_fx/`）",
        f"- 运行：`python3 scripts/compile_setting_from_b3.py --b3 04_B语义/b3_fx.json --master 04_B语义/srt_master.json --name {video_name} --template-id {tpl_id} --out-dir 05_C素材/特效`",
        "",
        "## 2) 标题透明 PNG（已永久取消）",
        "- **顶部标题已永久取消**：无需制作 `05_C素材/标题/title.png`，XML V4 轨道保持为空，成片严禁叠加顶部标题。",
        "",
        "## 3) 正式 BGM 与音效文件归集（严禁占位素材）",
        f"- BGM 曲目：`{bgm['track_path']}`（相对人声 `{bgm['relative_db']} dB`，备注：{bgm['duck_note']}）",
        "- 保留音效清单：",
    ]
    for e in m.get("fx_events", []):
        if e.get("sfx_role"):
            c3_lines.append(f"  - 帧 `{e['sfx_frame']}`: `{e['sfx_role']}` (`{e.get('sfx_file', '')}`, `{e.get('sfx_db', -6)}dB`)")
    if zaps:
        c3_lines.append("- **Zapsplat 署名提醒**：成片简介必须添加 `Sound effects obtained from https://www.zapsplat.com`")
    c3_p = out_dir / "C3_特效与标题任务单.md"
    c3_p.write_text("\n".join(c3_lines), encoding="utf-8")
    written.append(c3_p)

    # C4
    mdir_flag = f" --media-dir \"{media_dir}\"" if media_dir else ""
    c4_lines = [
        "# Muse 单步任务卡 C4 · 7 轨 XML 合成、质检、分镜表与素材打包",
        "",
        f"- **防撞名校验**：XML V3 轨道经文卡必须带任务前缀（如 `{eff_prefix}_SC-01.mp4`），严禁裸名 `SC-01.mp4`；打包输出至 `07_成品交付/{eff_prefix}_SC-01.mp4` 与 `{eff_prefix}_达芬奇素材包.zip`。",
        "",
        "按顺序执行以下 4 条脚本命令：",
        f"1. `python3 scripts/build_multitrack_xml.py --keeps 01_A粗剪/keeps.json --master 04_B语义/srt_master.json --assets 05_C素材/assets_manifest.json{mdir_flag} --out 06_合成/成片_多轨.xml`",
        "2. `python3 scripts/verify_multitrack.py 06_合成/成片_多轨.xml --master 04_B语义/srt_master.json --locked-dir 03_人工核对 --out 06_合成/质检单.md`",
        f"3. `python3 scripts/make_storyboard.py --master 04_B语义/srt_master.json --b1 04_B语义/b1_structure.json --b3 04_B语义/b3_fx.json --prefix {eff_prefix} --out-dir 06_合成`",
        f"4. `python3 scripts/pack_delivery.py --project-dir . --prefix {eff_prefix}`",
        "",
    ]
    c4_p = out_dir / "C4_多轨合成任务单.md"
    c4_p.write_text("\n".join(c4_lines), encoding="utf-8")
    written.append(c4_p)

    return written


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Generate C1..C4 Muse task cards")
    ap.add_argument("--master", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--media-dir", default="")
    ap.add_argument("--video-name", default="video")
    args = ap.parse_args(argv)
    files = generate_tasks(Path(args.master), Path(args.out_dir), media_dir=args.media_dir, video_name=args.video_name)
    print(f"TASKS_PASS: generated {len(files)} task cards in {args.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
