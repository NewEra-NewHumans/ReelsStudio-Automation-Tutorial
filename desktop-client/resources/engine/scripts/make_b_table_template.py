#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Initialize the unified W9 B1-B5 table template (b_table.tsv + b_meta.json + b_agent_brief.md) from a locked SRT."""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from build_b_from_table import (  # noqa: E402
    BANNED_BGM_TRACK,
    DEFAULT_SFX_CATALOG,
    DEFAULT_TEMPLATES_DIR,
    DEFAULT_ZOOM_PRESETS,
    PLACEHOLDER_TOKENS,
    VALID_FLASH_TYPES,
    VALID_MOTION_TYPES,
    VALID_SCRIPTURE_MODES,
    VALID_SECTION_TYPES,
    VALID_SENTENCE_ROLES,
    VALID_SFX_FILE_MODES,
    _resolve_rhythm_template,
)
from combo_packs import (  # noqa: E402
    format_combo_brief_section,
    resolve_combo_pack,
    resolve_effective_default_s_code,
)
from verify_lock import verify_against_lock  # noqa: E402

ROOT_WF = _SCRIPT_DIR.parent
DEFAULT_MUSIC_CATALOG = ROOT_WF / "assets_catalog" / "music_catalog.json"
BRIEF_FILENAME = "b_agent_brief.md"
_PREFERRED_BGM_FOLDERS = (
    "粉色", "橙色", "金色", "蓝色", "绿色", "夜色", "月色",
    "紫色", "铜色", "生铁色", "血色", "黑色", "灰色", "黄色", "彩色",
)
_DUP_NUM_RE = re.compile(r"\s*\(\d+\)\.[A-Za-z0-9]+$")
_CAT_PREFIX_RE = re.compile(r"^(【[^】]+】)")

TABLE_HEADERS = [
    "序号",
    "原文（只读）",
    "段落类型",
    "句子角色",
    "重点字",
    "重点字效果",
    "S编号",
    "运镜",
    "缩放起",
    "缩放止",
    "闪白",
    "音效角色",
    "经文卡ID",
    "备注",
]


def _detect_project_source_size(locked_dir: Path, out_dir: Path, default: str = "1080x1920") -> str:
    """Auto-read native WxH from sibling 01_A粗剪/clips.json or keeps.json."""
    candidates = [
        out_dir.resolve().parent / "01_A粗剪" / "clips.json",
        locked_dir.resolve().parent / "01_A粗剪" / "clips.json",
        out_dir.resolve().parent / "01_A粗剪" / "keeps.json",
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
            return f"{w}x{h}"
    return default


def _build_meta_skeleton(
    *,
    video_id: str,
    main_s_code: str,
    template_id: str,
    source_size: str = "1080x1920",
    lang: str = "my",
) -> dict:
    """Build the default b_meta.json skeleton for B1-B5 annotation."""
    return {
        "video_id": video_id,
        "lang": lang,
        "template_id": template_id,
        "scripture_duration_mode": "auto_by_verse_length",
        "_hint": (
            "sections 留空 [] 时按 b_table.tsv 连续相同的段落类型自动归并；"
            "若相邻两段同类型需拆分或补充 summary，可填 {section_id, section_type, start_cue, end_cue, summary}。"
        ),
        "sections": [],
        "structure_advice": {
            "hook_strength": "",
            "cta_completeness": "",
            "scripture_timing": "",
            "pacing_review": "",
            "suggestions": [],
        },
        "style": {
            "main_s_code": main_s_code,
            "quote_s_code": "",
            "cta_s_code": "",
        },
        "fx": {
            "source_size": source_size,
            "base_scale": 1.0,
            "pivot_space": "fusion",
            "face_pivot": {"x": 0.5, "y": 0.85},
            "sfx_file_mode": "full",
        },
        "scripture_cards": [],
        "title": {
            "title_text": "",
            "gpt_prompt": "",
            "show_start_sec": 0,
            "show_end_sec": 0,
            "size": source_size,
            "transparent_bg": True,
        },
        "bgm": {
            "track_path": "",
            "mood": "",
            "relative_db": -10,
            "duck_note": "",
            "banned_checked": True,
        },
    }


def _has_placeholder_token(text: str) -> bool:
    low = text.lower()
    return any(tok in low for tok in PLACEHOLDER_TOKENS)


def _is_banned_or_placeholder_bgm(item: dict) -> bool:
    if bool(item.get("banned")):
        return True
    folder = str(item.get("folder") or "").strip()
    name = str(item.get("name") or item.get("track_path") or "").strip()
    track_path = f"{folder}/{name}" if (folder and "/" not in name) else name
    low = track_path.lower()
    if not track_path or BANNED_BGM_TRACK.lower() in low or "感恩与喜乐 version 2" in low:
        return True
    return _has_placeholder_token(low)


def _estimate_bgm_duration_str(item: dict) -> str:
    raw_sec = (
        item.get("duration_sec")
        or item.get("sec")
        or ((item.get("audio_info") or {}).get("sec") if isinstance(item.get("audio_info"), dict) else None)
    )
    if isinstance(raw_sec, (int, float)) and raw_sec > 0:
        return f"{round(float(raw_sec))}s"
    size = item.get("size")
    name = str(item.get("name") or item.get("track_path") or "").lower()
    if isinstance(size, (int, float)) and size > 0:
        bps = 176_400 if name.endswith(".wav") else 24_000
        return f"~{max(15, round(float(size) / bps))}s"
    return "~150s"


def _build_bgm_quick_lines(music_catalog_path: Path, *, max_per_folder: int = 3) -> list[str]:
    if not music_catalog_path.is_file():
        return ["- （未找到 music_catalog.json）"]
    raw = json.loads(music_catalog_path.read_text(encoding="utf-8"))
    items = raw if isinstance(raw, list) else (raw.get("tracks") or raw.get("items") or [])
    valid = [m for m in items if isinstance(m, dict) and not _is_banned_or_placeholder_bgm(m)]
    non_solo = [
        m for m in valid
        if "不适合做背景音乐" not in str(m.get("mood") or "") and str(m.get("folder") or "") != "独奏"
    ]
    pool = non_solo if non_solo else valid
    by_folder: dict[str, list[tuple[int, dict]]] = {}
    for idx, m in enumerate(pool):
        folder = str(m.get("folder") or "").strip()
        by_folder.setdefault(folder, []).append((idx, m))

    ordered_folders = [f for f in _PREFERRED_BGM_FOLDERS if f in by_folder]
    ordered_folders.extend(f for f in by_folder if f not in ordered_folders)

    lines: list[str] = []
    for folder in ordered_folders:
        entries = by_folder[folder]
        ranked = sorted(
            entries,
            key=lambda pair: (
                bool(_DUP_NUM_RE.search(str(pair[1].get("name") or ""))),
                str(pair[1].get("name") or "").lower().endswith(".wav"),
                "Take " in str(pair[1].get("name") or "") or len(str(pair[1].get("name") or "")) > 45,
                " Version 1" in str(pair[1].get("name") or ""),
                pair[0],
            ),
        )
        for _, m in ranked[:max_per_folder]:
            name = str(m.get("name") or m.get("track_path") or "").strip()
            tp = f"{folder}/{name}" if (folder and "/" not in name) else name
            raw_mood = str(m.get("mood") or folder or "通用").strip()
            mood = raw_mood.split("｜", 1)[1].strip() if (folder and raw_mood.startswith(f"{folder}｜")) else raw_mood
            lines.append(f"- `{tp}` | {mood} | {_estimate_bgm_duration_str(m)}")
    return lines or ["- （无可用正式配乐）"]


_FORBIDDEN_SFX_CN_KEYWORDS: dict[str, str] = {
    "laugh": "欢笑",
    "cash_register": "收银机",
    "game_error": "错误提示音",
    "explosion": "剧烈爆炸",
    "tank_gun": "坦克",
}


def _build_sfx_quick_lines(sfx_catalog_path: Path, forbidden_sfx: set[str]) -> list[str]:
    if not sfx_catalog_path.is_file():
        return ["- （未找到 sfx_catalog.json）"]
    sc = json.loads(sfx_catalog_path.read_text(encoding="utf-8"))
    roles = sc.get("roles") if isinstance(sc, dict) else {}
    raw_files = sc.get("files") if isinstance(sc, dict) else []
    blocked_cn = tuple(_FORBIDDEN_SFX_CN_KEYWORDS[r] for r in forbidden_sfx if r in _FORBIDDEN_SFX_CN_KEYWORDS)
    by_cat: dict[str, list[str]] = {}
    for f in raw_files or []:
        if not isinstance(f, dict):
            continue
        fn = str(f.get("filename") or "").strip()
        rel = str(f.get("rel_path") or fn).strip()
        if (
            not fn
            or fn.lower().endswith(".mp4")
            or "重复副本" in fn
            or _has_placeholder_token(rel)
            or any(kw in fn for kw in blocked_cn)
        ):
            continue
        m_cat = _CAT_PREFIX_RE.match(fn)
        cat = m_cat.group(1) if m_cat else ""
        if fn not in by_cat.setdefault(cat, []):
            by_cat[cat].append(fn)

    lines: list[str] = []
    for r_idx, (role, info) in enumerate((roles or {}).items()):
        if role in forbidden_sfx or _has_placeholder_token(role) or not isinstance(info, dict):
            continue
        fn = str(info.get("filename") or "").strip()
        rel = str(info.get("rel_path") or fn).strip()
        if _has_placeholder_token(rel) or _has_placeholder_token(fn):
            continue
        primary = fn if rel.startswith("需要署名：") else (rel or fn or f"{role}.mp3")
        m_cat = _CAT_PREFIX_RE.match(fn)
        cat_pool = [c for c in by_cat.get(m_cat.group(1) if m_cat else "", []) if c != fn]
        alts: list[str] = []
        if cat_pool:
            for k in range(min(2, len(cat_pool))):
                alts.append(cat_pool[(r_idx + k) % len(cat_pool)])
        db_val = float(info.get("db", -6.0))
        zap_tag = ", Zapsplat署名" if info.get("zapsplat") else ""
        alt_part = (" | 同类备选: " + ", ".join(f"`{a}`" for a in alts)) if alts else ""
        lines.append(f"- `{role}` ({db_val:g}dB{zap_tag}): 默认 `{primary}`{alt_part}")
    return lines or ["- （无可用正式音效角色）"]


def _default_main_s_code_for_lang(lang: str = "my") -> str:
    s = str(lang or "").strip().lower()
    if s in ("tl", "fil", "tl-ph", "fil-ph", "tagalog", "filipino"):
        return "S-100"
    return "S-889"


def build_b_agent_brief(
    manifest: dict,
    *,
    video_id: str,
    main_s_code: str = "",
    lang: str = "my",
    template_id: str = "R-001",
    source_size: str = "1080x1920",
    music_catalog_path: Path = DEFAULT_MUSIC_CATALOG,
    sfx_catalog_path: Path = DEFAULT_SFX_CATALOG,
    templates_dir: Path = DEFAULT_TEMPLATES_DIR,
) -> str:
    """Render compact self-contained single-file Muse Agent brief 04_B语义/b_agent_brief.md."""
    cues = manifest.get("cues") or []
    n_cues = len(cues)
    fps = int(manifest.get("fps") or 30)
    last_end = float(cues[-1].get("end_sec", cues[-1].get("end_ms", 0) / 1000.0)) if cues else 0.0
    total_dur = float(manifest.get("total_duration_sec") or last_end)

    tpl = _resolve_rhythm_template(templates_dir, template_id)
    zoom_presets = tpl.get("zoom_presets") or DEFAULT_ZOOM_PRESETS
    forbidden_sfx = set(tpl.get("forbidden_sfx_roles") or [])
    zoom_desc = "、".join(f"`{k}` `{v}`" for k, v in zoom_presets.items())
    sec_enums = " | ".join(f"`{x}`" for x in VALID_SECTION_TYPES)
    role_enums = " | ".join(f"`{x}`" for x in VALID_SENTENCE_ROLES)
    motion_enums = " | ".join(f"`{x}`" for x in VALID_MOTION_TYPES)
    flash_enums = " | ".join(f"`{x}`" for x in VALID_FLASH_TYPES)
    sc_modes = " | ".join(f"`{x}`" for x in VALID_SCRIPTURE_MODES)
    sfx_modes = " | ".join(f"`{x}`" for x in VALID_SFX_FILE_MODES)
    forbid_sfx_str = ", ".join(f"`{x}`" for x in sorted(forbidden_sfx)) or "无"

    cue_lines: list[str] = []
    for c in cues:
        s_sec = float(c.get("start_sec", float(c.get("start_ms", 0)) / 1000.0))
        e_sec = float(c.get("end_sec", float(c.get("end_ms", 0)) / 1000.0))
        d_sec = max(0.0, e_sec - s_sec)
        cue_lines.append(f"#{c['index']} | {s_sec:.2f}s-{e_sec:.2f}s ({d_sec:.2f}s) | {c['text']}")

    bgm_lines = _build_bgm_quick_lines(music_catalog_path)
    sfx_lines = _build_sfx_quick_lines(sfx_catalog_path, forbidden_sfx)
    lang_def_s = _default_main_s_code_for_lang(lang)
    eff_s_code = str(main_s_code or "").strip() or lang_def_s
    combo_pack = resolve_combo_pack(eff_s_code)
    combo_section_lines = format_combo_brief_section(combo_pack) if combo_pack else []
    eff_row_default_s = resolve_effective_default_s_code(eff_s_code, eff_s_code)
    if combo_pack:
        style_redline = (
            f"- **硬红线 3（本片组合字幕套件: {eff_s_code} · 默认成员 {eff_row_default_s}）**："
            f"**⚠️ 需求已指定组合字幕套件 {eff_s_code}，严禁将 `b_meta.json style.main_s_code` 改回或漏填为 `{lang_def_s}`！**"
            f"`b_table.tsv` 的 `S编号` 列默认填 `{eff_row_default_s}`，并按下方「组合字幕套装语义指南」为重点句/经文/问句等逐行切换为对应成员 `S-xxx`。"
        )
    else:
        style_redline = (
            f"- **硬红线 3（本片主字幕样式: {eff_s_code}）**：**⚠️ 需求已指定主字幕样式为 {eff_s_code}，严禁将 b_meta.json style.main_s_code 改回或漏填为 {lang_def_s}！**（普通行 `S编号` 保持 `{eff_s_code}`；未指定主样式时才用默认 `{lang_def_s}` `pos_y=0.72, use_box=false`）。"
            if eff_s_code != lang_def_s
            else f"- **硬红线 3（本片主字幕样式: {eff_s_code}）**：未显式指定主样式时默认胸口无底框字幕 `{lang_def_s}`（`pos_y=0.72, use_box=false`）。"
        )

    parts = [
        f"# B 阶段语义填表极速简报 (`{video_id}`)",
        f"- 节奏模板: `{template_id}` | 本片主字幕样式: {eff_s_code} | 画幅/帧率: `{source_size}@{fps}fps` | 字幕: `{n_cues}` 句 (`{total_dur:.1f}s`)",
        "",
        "## 一、极速填表指令与硬红线",
        "- **零脚本直编闭环**：**严禁写 Python 脚本自动填表或直接生成 `b1..b5_*.json`**。仅直接编辑同目录 `b_table.tsv`（UTF-8 Tab 分隔 **14 列**：保留表头与只读前 2 列 `序号`、`原文（只读）` 原封不动；时间轴已锁在 `SRT_LOCKED.srt` 并见第三节，切勿在 TSV 增删列）与 `b_meta.json`。填完执行 `python3 harness_cli.py autopilot --compact`（离线手动则跑 `build_b_from_table.py` + `b6_merge.py`）即可自动编译提交并连跑 C 阶段。",
        "- **硬红线 1（顶部标题永久取消）**：`b_meta.json` 中 `title.show_end_sec = 0`（保持 `show_start_sec = 0`、`title_text = \"\"`、`gpt_prompt = \"\"`、`transparent_bg = true`，严禁规划顶部标题 PNG）。",
        "- **硬红线 2（防裁头缩放锚点 E7）**：默认 `pivot_space = \"fusion\"`、`face_pivot = {\"x\": 0.5, \"y\": 0.85}`（Fusion 左下原点 `Y_fusion = 1 - Y_image`，`y < 0.45` 触发 `E7 GUARDRAIL` 拦截；若填自上而下图像坐标须设 `pivot_space = \"image\"`）。",
        style_redline,
        "- **硬红线 4（经文卡自然跑完）**：`scripture_duration_mode = \"auto_by_verse_length\"`，经文卡时长随覆层与经文长度自然跑完，不设秒数上限；同一 `经文卡ID` 在 TSV 须占连续行。",
        "- **硬红线 5（重点字子串与祷告净空）**：每句最多 1 个重点字（须为该句 `原文（只读）` 精确逐字子串，不设全片高亮占比上限）；**`段落类型 = 祷告` 严禁填重点字、闪白、音效及非静止运镜/缩放（仅限空或 `静止定帧`、`1.0`）**。",
        *(["", *combo_section_lines] if combo_section_lines else []),
        "",
        "## 二、14 列合法枚举与联动规则（100% 对齐 `build_b_from_table.py`）",
        f"- **表头 14 列**：`{' | '.join(TABLE_HEADERS)}`（第 1–2 列只读，改动1字即报错）。",
        f"- **第 3 列 `段落类型`（必填，10 类）**：{sec_enums}",
        "  - 策略矩阵：`开场钩子`(前3s特效<=2/有音效/必标词/不放卡)；`痛点共鸣`·`故事见证`(中密度/情绪点音效/标词/不放卡)；`经文引入`(优先放卡/入卡配 `page_flip`/标出处)；`讲解阐释`·`应用劝勉`(中低密度/少音效/标词/可放卡)；`转折亮点`(高密度/有音效/必标词)；`祷告`(**零重点字·零特效·零闪白·零音效·不放卡**，BGM 抬 `+3dB`)；`呼召互动CTA`(1个音效如 `bowl`/`amen_correct`/必标如 `အာမင်`)；`结尾祝福`(低密度/无或柔风收尾)。",
        f"- **第 4 列 `句子角色`（必填，6 类）**：{role_enums}（自动映射 B6 优先级 `经文卡 > 金句 > 钩子 > 重点 > 普通`；`CTA` 映射 `重点`）。",
        "- **第 5–6 列 `重点字` / `重点字效果`**：`重点字` 非空须为本行原文精确子串；`重点字效果` 有词填 `高亮放大` 或 `暖金高亮`（留空自动补 `高亮放大`），无词留空或填 `无`。",
        f"- **第 7 列 `S编号`**：匹配 `^(?:S-[0-9]+|K-[0-9]+|C-[A-Z0-9-]+)$`（预填 `{eff_row_default_s}`，留空回退 `b_meta.style.main_s_code` 默认 `S-889`；金句/CTA 或 `K-*` 组合套装逐句按语义填写对应成员 `S-xxx`）。",
        f"- **第 8–10 列 `运镜` / `缩放起` / `缩放止`（动作强度）**：`运镜` 选填 4 类：{motion_enums}（无事件行 8–12 列全空；仅填闪白/音效而 `运镜` 空则自动按 `静止定帧`）。`缩放起`/`缩放止` 留空自动套用 `{template_id}` 预设（{zoom_desc}），亦可手填浮点数。B6 密度窗口：常规 `8s <= 1` 特效（前 `3s <= 2`），音效间隔 `>=3s`（均 `~6s`），`hit_big <= 3`、`hit_epic <= 1`。",
        f"- **第 11 列 `闪白`（选填，2 类）**：{flash_enums}（音画同点：`hit_big`/`ding_list`/`bowl` 建议同句配闪白，触发于 `start_f`）。",
        f"- **第 12 列 `音效角色`（选填）**：仅限 4.2 节合法角色名（禁用：{forbid_sfx_str}）。",
        f"- **第 13 列 `经文卡ID` 与 `b_meta.scripture_cards` 双向必填联动**：经文朗读连续行填同一 ID（如 `SC-01`），并在 `b_meta.scripture_cards` 对应登记 `{{\"card_id\":\"SC-01\", \"mode\":\"Muse_B_静态卡\", \"o_code\":\"O-250\", \"bg_id\":\"#23\", \"reference\":\"书卷 章节:节\", \"verse_text\":\"\"}}`：`mode` 限 {sc_modes}；`o_code` 匹配 `^(?:O-[0-9]+|C-[A-Z0-9-]+)$`（默认 `O-250`，滚屏可选 `O-045`/`O-332`~`O-351`/`C-O333-DYN18-VH1440`）；`bg_id` 默认 `#23`（圣经 `#03/#13/#15/#16/#17/#23`，夜空 `#01/#04~#07/#19/#24/#27/#28`，禁 `#18`）；`reference` 必填非空且严禁自创；`verse_text` 留空由编译器自动拼接连续行原文。",
        "- **第 14 列 `备注` 与 `b_meta` 必填项**：`structure_advice` 必填 `hook_strength`/`cta_completeness`/`scripture_timing`/`pacing_review` 与 `suggestions` 数组（只评结构不改字）；`sections` 默认留空 `[]` 自动按连续同 `段落类型` 归并；`bgm` 从 4.1 节复制 `track_path`，填 `mood`、`relative_db: -10`（`[-96,0]`）、`duck_note`、`banned_checked: true`。",
        "",
        f"## 三、锁定字幕逐句清单 (`SRT_LOCKED.srt`, 共 {n_cues} 句，总时长 {total_dur:.1f}s)",
        *cue_lines,
        "",
        "## 四、正式配乐与音效速查表（已剔除禁用曲）",
        "### 4.1 正式配乐速查（复制 `track_path` 直填 `b_meta.json -> bgm.track_path`）",
        *bgm_lines,
        "",
        "### 4.2 正式音效角色与候选文件速查（填 `b_table.tsv -> 音效角色`）",
        f"> **编译机制**：`b_table.tsv` **只有 `音效角色` 列、无 `音效文件` 列**！填入角色名后，`build_b_from_table.py` 按 `fx.sfx_file_mode`（{sfx_modes}，默认 `full`）**自动绑定下列默认正式文件、标准电平 `sfx_db`、`sfx_frame=start_f` 与署名标记，无需手填文件名**。仅当单句需替换同类备选文件、改电平或跨句设 `end_cue`/`end_f_offset` 时，才在 `b_meta.fx.event_overrides[\"<序号>\"]` 显式写 `{{\"sfx_file\": \"...\"}}`。",
        *sfx_lines,
        "",
    ]
    return "\n".join(parts)


def make_b_table_template(
    locked_dir: str | Path,
    out_dir: str | Path,
    *,
    video_id: str | None = None,
    main_s_code: str | None = None,
    lang: str | None = None,
    template_id: str = "R-001",
    source_size: str | None = None,
    overwrite: bool = False,
    force: bool = False,
    music_catalog_path: str | Path | None = None,
    sfx_catalog_path: str | Path | None = None,
    templates_dir: str | Path | None = None,
) -> tuple[Path, Path]:
    """Verify SRT lock and idempotently ensure b_table.tsv, b_meta.json, and b_agent_brief.md."""
    locked_p = Path(locked_dir)
    out_p = Path(out_dir)
    eff_force = bool(overwrite or force)

    ok_lock, errs_lock = verify_against_lock(locked_p)
    if not ok_lock:
        raise RuntimeError("Lock check failed: " + "; ".join(errs_lock))

    manifest_path = locked_p / "SRT_LOCKED.sha256"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    locked_cues = manifest.get("cues", [])
    if not locked_cues:
        raise ValueError(f"SRT_LOCKED.sha256 contains no cues: {manifest_path}")

    table_path = out_p / "b_table.tsv"
    meta_path = out_p / "b_meta.json"
    brief_path = out_p / BRIEF_FILENAME

    eff_lang = str(lang or manifest.get("lang") or os.environ.get("REELS_LANG") or "my").strip().lower() or "my"
    lang_def_s = _default_main_s_code_for_lang(eff_lang)
    eff_video_id = (
        video_id
        if video_id is not None and str(video_id) != ""
        else str(manifest.get("source_file") or out_p.parent.name or "video")
    )
    eff_s_code = str(main_s_code or "").strip() or lang_def_s
    eff_tpl_id = str(template_id or "R-001").strip() or "R-001"
    eff_source_size = (
        str(source_size).strip()
        if (source_size is not None and str(source_size).strip() != "")
        else _detect_project_source_size(locked_p, out_p)
    )

    eff_table_s_code = resolve_effective_default_s_code(eff_s_code, eff_s_code)
    out_p.mkdir(parents=True, exist_ok=True)
    if eff_force or not table_path.exists():
        with open(table_path, "w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh, delimiter="\t", lineterminator="\n")
            writer.writerow(TABLE_HEADERS)
            for cue in locked_cues:
                writer.writerow([
                    cue["index"],
                    cue["text"],
                    "",
                    "",
                    "",
                    "",
                    eff_table_s_code,
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                ])

    if eff_force or not meta_path.exists():
        meta_obj = _build_meta_skeleton(
            video_id=eff_video_id,
            main_s_code=eff_s_code,
            template_id=eff_tpl_id,
            source_size=eff_source_size,
            lang=eff_lang,
        )
        meta_path.write_text(
            json.dumps(meta_obj, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    elif not brief_path.exists():
        try:
            existing_meta = json.loads(meta_path.read_text(encoding="utf-8-sig"))
            if isinstance(existing_meta, dict):
                if video_id is None and existing_meta.get("video_id"):
                    eff_video_id = str(existing_meta["video_id"])
                style_d = existing_meta.get("style")
                if isinstance(style_d, dict) and style_d.get("main_s_code"):
                    eff_s_code = str(style_d["main_s_code"]).strip() or eff_s_code
                if existing_meta.get("template_id"):
                    eff_tpl_id = str(existing_meta["template_id"]).strip() or eff_tpl_id
                fx_d = existing_meta.get("fx")
                if source_size is None and isinstance(fx_d, dict) and fx_d.get("source_size"):
                    eff_source_size = str(fx_d["source_size"]).strip() or eff_source_size
        except (OSError, ValueError):
            pass

    if eff_force or not brief_path.exists():
        brief_md = build_b_agent_brief(
            manifest,
            video_id=eff_video_id,
            main_s_code=eff_s_code,
            lang=eff_lang,
            template_id=eff_tpl_id,
            source_size=eff_source_size,
            music_catalog_path=Path(music_catalog_path) if music_catalog_path else DEFAULT_MUSIC_CATALOG,
            sfx_catalog_path=Path(sfx_catalog_path) if sfx_catalog_path else DEFAULT_SFX_CATALOG,
            templates_dir=Path(templates_dir) if templates_dir else DEFAULT_TEMPLATES_DIR,
        )
        brief_path.write_text(brief_md, encoding="utf-8", newline="\n")

    return table_path, meta_path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Initialize W9 B1-B5 editable b_table.tsv, b_meta.json, and b_agent_brief.md from SRT_LOCKED"
    )
    ap.add_argument("--locked-dir", required=True, help="Directory containing SRT_LOCKED.srt & SRT_LOCKED.sha256")
    ap.add_argument("--out-dir", required=True, help="Target 04_B语义 output directory")
    ap.add_argument("--video-id", default=None, help="Optional video_id (default: manifest source_file or parent dir name)")
    ap.add_argument("--main-s-code", default="", help="Default subtitle style code (blank falls back to S-889 for my, S-100 for tl)")
    ap.add_argument("--lang", default=os.environ.get("REELS_LANG", ""), help="Language code (my / tl)")
    ap.add_argument("--template", default="R-001", help="Default rhythm FX template ID (default: R-001)")
    ap.add_argument("--source-size", default=None, help="Optional native WxH override (default: auto-read from 01_A粗剪/clips.json or keeps.json)")
    ap.add_argument(
        "--force",
        "--overwrite",
        dest="force",
        action="store_true",
        help="Overwrite existing b_table.tsv / b_meta.json / b_agent_brief.md",
    )
    args = ap.parse_args(argv)

    try:
        table_path, meta_path = make_b_table_template(
            args.locked_dir,
            args.out_dir,
            video_id=args.video_id,
            main_s_code=args.main_s_code or None,
            lang=args.lang or None,
            template_id=args.template,
            source_size=args.source_size,
            force=args.force,
        )
    except Exception as ex:
        print(f"FAIL: {ex}", file=sys.stderr)
        return 1

    brief_path = Path(args.out_dir) / BRIEF_FILENAME
    print(f"B_TABLE_TEMPLATE_PASS: {table_path} + {meta_path} + {brief_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
