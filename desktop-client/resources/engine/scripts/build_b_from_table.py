#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build validated B1-B5 JSON artifacts from W9 b_table.tsv + b_meta.json against SRT_LOCKED."""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import json
import math
import os
import re
import sys
from contextlib import nullcontext
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from combo_packs import (  # noqa: E402
    S_OR_COMBO_CODE_RE,
    normalize_cue_s_code,
    resolve_combo_pack,
)
from compile_setting_from_b3 import compute_base_scale, load_rhythm_template, resolve_pivot  # noqa: E402
from stage_timer import stage  # noqa: E402
from verify_lock import verify_against_lock  # noqa: E402

ROOT_WF = _SCRIPT_DIR.parent
DEFAULT_TEMPLATES_DIR = ROOT_WF / "templates" / "rhythm_fx"
DEFAULT_SFX_CATALOG = ROOT_WF / "assets_catalog" / "sfx_catalog.json"

REQUIRED_COLUMNS = (
    "序号",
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
)
TEXT_COLUMN_ALIASES = ("原文（只读）", "原文", "原文(只读)")

VALID_SECTION_TYPES = (
    "开场钩子",
    "痛点共鸣",
    "经文引入",
    "讲解阐释",
    "故事见证",
    "转折亮点",
    "应用劝勉",
    "祷告",
    "呼召互动CTA",
    "结尾祝福",
)
VALID_SENTENCE_ROLES = ("钩子", "普通", "重点", "金句", "经文", "CTA")
VALID_MOTION_TYPES = ("静止定帧", "跳切变景", "关键帧缓推", "关键帧缓拉")
VALID_FLASH_TYPES = ("5帧柔和闪白", "7帧暖金闪白")
VALID_PRIORITY_ROLES = ("经文卡", "金句", "钩子", "重点", "普通")
VALID_SCRIPTURE_MODES = ("Muse_B_静态卡", "Muse_C_滚动片段")
VALID_SFX_FILE_MODES = ("full", "role_ext", "filename")

S_CODE_RE = S_OR_COMBO_CODE_RE
O_CODE_RE = re.compile(r"^(?:O-[0-9]+|C-[A-Z0-9-]+)$")
SIZE_WH_RE = re.compile(r"^\s*(\d+)\s*[xX×]\s*(\d+)\s*$")
BANNED_BGM_TRACK = "感恩与喜乐 Version 2"
PLACEHOLDER_TOKENS = ("placeholder", "dummy", "synth_", "standin")

DEFAULT_ZOOM_PRESETS: dict[str, list[float]] = {
    "静止定帧": [1.0, 1.0],
    "关键帧缓推": [1.0, 1.10],
    "跳切变景": [1.08, 1.12],
    "关键帧缓拉": [1.08, 1.0],
}

B_OUTPUT_FILENAMES = (
    "b1_structure.json",
    "b2_style.json",
    "b3_fx.json",
    "b4_scripture.json",
    "b5_title_bgm.json",
)


def _parse_float(raw: str, *, cue_idx: int, col_name: str) -> float:
    try:
        val = float(raw)
    except ValueError as ex:
        raise ValueError(f"Cue #{cue_idx}: invalid numeric value in {col_name!r}: {raw!r}") from ex
    if not math.isfinite(val):
        raise ValueError(f"Cue #{cue_idx}: non-finite value in {col_name!r}: {raw!r}")
    return val


def _load_tsv_rows(table_path: Path, cues_by_idx: dict[int, dict]) -> list[dict]:
    """Read and validate 13- or 14-column b_table.tsv against locked cue indices and texts."""
    if not table_path.is_file():
        raise FileNotFoundError(f"Missing b_table.tsv: {table_path}")

    with open(table_path, "r", encoding="utf-8-sig", newline="") as fh:
        raw_rows = list(csv.reader(fh, delimiter="\t"))

    non_empty = [(line_no, row) for line_no, row in enumerate(raw_rows, 1) if row]
    if not non_empty:
        raise ValueError(f"b_table.tsv is empty: {table_path}")

    _, header_raw = non_empty[0]
    header = [col.strip() for col in header_raw]
    if len(set(header)) != len(header):
        raise ValueError(f"Duplicate header columns in {table_path}: {header}")

    col_idx: dict[str, int] = {name: i for i, name in enumerate(header)}
    missing = [col for col in REQUIRED_COLUMNS if col not in col_idx]
    if missing:
        raise ValueError(f"Missing required columns in {table_path}: {missing}")

    text_cols = [col for col in TEXT_COLUMN_ALIASES if col in col_idx]
    if len(text_cols) > 1:
        raise ValueError(f"Multiple text columns found in {table_path}: {text_cols}")
    text_col_name = text_cols[0] if text_cols else None

    expected_cols = set(REQUIRED_COLUMNS)
    if text_col_name:
        expected_cols.add(text_col_name)
    unknown = [col for col in header if col not in expected_cols]
    if unknown:
        raise ValueError(f"Unknown columns in {table_path}: {unknown}")

    parsed: list[dict] = []
    seen_indices: set[int] = set()
    for line_no, row in non_empty[1:]:
        if len(row) != len(header):
            raise ValueError(
                f"Row at line {line_no} has {len(row)} columns, expected {len(header)}"
            )
        idx_raw = row[col_idx["序号"]].strip()
        if not idx_raw.isdigit():
            raise ValueError(f"Line {line_no}: invalid 序号 {idx_raw!r}")
        idx = int(idx_raw)
        if idx in seen_indices:
            raise ValueError(f"Duplicate cue index in TSV: #{idx}")
        if idx not in cues_by_idx:
            raise ValueError(f"TSV cue index #{idx} does not exist in SRT_LOCKED.sha256")
        seen_indices.add(idx)

        locked_cue = cues_by_idx[idx]
        if text_col_name is not None:
            raw_text = row[col_idx[text_col_name]]
            if raw_text != "" and raw_text != locked_cue["text"]:
                raise ValueError(
                    f"Cue #{idx} locked subtitle text drift in {text_col_name!r}: "
                    f"TSV={raw_text!r} != LOCKED={locked_cue['text']!r}"
                )

        record = {"序号": idx}
        for col in REQUIRED_COLUMNS[1:]:
            record[col] = row[col_idx[col]].strip()
        parsed.append(record)

    expected_indices = sorted(cues_by_idx)
    actual_indices = [r["序号"] for r in parsed]
    if actual_indices != expected_indices:
        raise ValueError(
            f"TSV cue indices {actual_indices} do not match locked cues {expected_indices} in order"
        )
    return parsed


def _validate_row_enums_and_prayer(
    rows: list[dict],
    cues_by_idx: dict[int, dict],
) -> None:
    """Validate section_type, sentence_role, keyword substring, and prayer-section restrictions."""
    for row in rows:
        idx = row["序号"]
        locked_text = cues_by_idx[idx]["text"]
        sec_type = row["段落类型"]
        s_role = row["句子角色"]

        if sec_type not in VALID_SECTION_TYPES:
            raise ValueError(
                f"Cue #{idx}: invalid 段落类型 {sec_type!r}; expected one of {VALID_SECTION_TYPES}"
            )
        if s_role not in VALID_SENTENCE_ROLES:
            raise ValueError(
                f"Cue #{idx}: invalid 句子角色 {s_role!r}; expected one of {VALID_SENTENCE_ROLES}"
            )

        kw = row["重点字"]
        if kw and kw not in locked_text:
            raise ValueError(
                f"Cue #{idx}: 重点字 {kw!r} is not an exact substring of locked cue {locked_text!r}"
            )

        if sec_type == "祷告":
            if kw != "":
                raise ValueError(
                    f"Cue #{idx} (祷告): prayer section forbids 重点字, got {kw!r}"
                )
            if row["闪白"] != "":
                raise ValueError(
                    f"Cue #{idx} (祷告): prayer section forbids 闪白, got {row['闪白']!r}"
                )
            if row["音效角色"] != "":
                raise ValueError(
                    f"Cue #{idx} (祷告): prayer section forbids 音效角色, got {row['音效角色']!r}"
                )
            if row["运镜"] not in ("", "静止定帧"):
                raise ValueError(
                    f"Cue #{idx} (祷告): prayer section 运镜 must be '' or '静止定帧', got {row['运镜']!r}"
                )
            for zcol in ("缩放起", "缩放止"):
                if row[zcol] != "":
                    zval = _parse_float(row[zcol], cue_idx=idx, col_name=zcol)
                    if abs(zval - 1.0) > 1e-6:
                        raise ValueError(
                            f"Cue #{idx} (祷告): prayer section {zcol} must equal 1.0, got {zval}"
                        )


def _build_explicit_sections(
    clean_sections: list[dict],
    row_by_idx: dict[int, dict],
    n_cues: int,
) -> list[dict]:
    """Validate explicit start_cue/end_cue sections for contiguous 1..N coverage."""
    if not all("start_cue" in s and "end_cue" in s for s in clean_sections):
        raise ValueError(
            "b_meta['sections'] must consistently include start_cue and end_cue on every item"
        )
    sections_out: list[dict] = []
    expected_start = 1
    for sec_pos, sec in enumerate(clean_sections, 1):
        stype = str(sec.get("section_type", "")).strip()
        if stype not in VALID_SECTION_TYPES:
            raise ValueError(
                f"b_meta['sections'][{sec_pos - 1}]: invalid section_type {stype!r}"
            )
        try:
            sc = int(sec["start_cue"])
            ec = int(sec["end_cue"])
        except (TypeError, ValueError) as ex:
            raise ValueError(
                f"b_meta['sections'][{sec_pos - 1}]: invalid start_cue/end_cue"
            ) from ex
        if "section_id" in sec and int(sec["section_id"]) != sec_pos:
            raise ValueError(
                f"b_meta['sections'][{sec_pos - 1}]: section_id={sec['section_id']} expected {sec_pos}"
            )
        if sc != expected_start or sc > ec or ec > n_cues:
            raise ValueError(
                f"b_meta['sections'] must contiguously cover 1..{n_cues}; "
                f"section #{sec_pos} got [{sc}, {ec}], expected start={expected_start}"
            )
        for ci in range(sc, ec + 1):
            tsv_stype = row_by_idx[ci]["段落类型"]
            if tsv_stype != stype:
                raise ValueError(
                    f"Cue #{ci} TSV 段落类型 {tsv_stype!r} != b_meta section #{sec_pos} section_type {stype!r}"
                )
        sections_out.append({
            "section_id": sec_pos,
            "section_type": stype,
            "start_cue": sc,
            "end_cue": ec,
            "summary": str(sec.get("summary", "")),
        })
        expected_start = ec + 1

    if expected_start != n_cues + 1:
        raise ValueError(
            f"b_meta['sections'] does not reach final cue #{n_cues} (ended at #{expected_start - 1})"
        )
    return sections_out


def _build_auto_sections(
    rows: list[dict],
    clean_sections: list[dict],
    summaries_cfg: object,
) -> list[dict]:
    """Auto-group consecutive identical 段落类型 rows and attach optional summaries."""
    auto_spans: list[tuple[str, int, int]] = []
    for row in rows:
        idx = row["序号"]
        stype = row["段落类型"]
        if auto_spans and auto_spans[-1][0] == stype:
            prev_t, prev_s, _ = auto_spans[-1]
            auto_spans[-1] = (prev_t, prev_s, idx)
        else:
            auto_spans.append((stype, idx, idx))

    sections_out: list[dict] = []
    use_clean_summaries = len(clean_sections) == len(auto_spans) and len(clean_sections) > 0
    for sec_pos, (stype, sc, ec) in enumerate(auto_spans, 1):
        summary = ""
        if use_clean_summaries:
            item = clean_sections[sec_pos - 1]
            item_stype = str(item.get("section_type", "")).strip()
            if item_stype and item_stype != stype:
                raise ValueError(
                    f"b_meta['sections'][{sec_pos - 1}] section_type {item_stype!r} != TSV span {stype!r}"
                )
            summary = str(item.get("summary", ""))
        elif isinstance(summaries_cfg, dict):
            for key in (str(sec_pos), f"{sc}-{ec}", stype):
                if key in summaries_cfg and summaries_cfg[key] is not None:
                    summary = str(summaries_cfg[key])
                    break
        elif isinstance(summaries_cfg, list) and len(summaries_cfg) == len(auto_spans):
            summary = str(summaries_cfg[sec_pos - 1] or "")

        sections_out.append({
            "section_id": sec_pos,
            "section_type": stype,
            "start_cue": sc,
            "end_cue": ec,
            "summary": summary,
        })
    return sections_out


def _build_b1_structure(
    rows: list[dict],
    meta: dict,
    *,
    video_id: str,
    srt_sha256: str,
) -> dict:
    """Build and validate B1 structure output from TSV rows and optional meta sections."""
    n_cues = len(rows)
    row_by_idx = {r["序号"]: r for r in rows}

    raw_sections = meta.get("sections") or []
    if not isinstance(raw_sections, list):
        raise ValueError("b_meta['sections'] must be a list")

    clean_sections: list[dict] = []
    for item in raw_sections:
        if not isinstance(item, dict):
            raise ValueError(f"b_meta['sections'] items must be dicts, got {type(item).__name__}")
        non_comment = {k: v for k, v in item.items() if not str(k).startswith("_")}
        if non_comment:
            clean_sections.append(non_comment)

    has_bounds = any("start_cue" in s or "end_cue" in s for s in clean_sections)
    if has_bounds:
        sections_out = _build_explicit_sections(clean_sections, row_by_idx, n_cues)
    else:
        sections_out = _build_auto_sections(rows, clean_sections, meta.get("section_summaries", {}))

    adv_raw = meta.get("structure_advice")
    if adv_raw is None:
        adv_raw = {}
    if not isinstance(adv_raw, dict):
        raise ValueError("b_meta['structure_advice'] must be an object")
    suggestions_raw = adv_raw.get("suggestions", [])
    if not isinstance(suggestions_raw, list):
        raise ValueError("b_meta['structure_advice']['suggestions'] must be a list")

    structure_advice = {
        "hook_strength": str(adv_raw.get("hook_strength", "")),
        "cta_completeness": str(adv_raw.get("cta_completeness", "")),
        "scripture_timing": str(adv_raw.get("scripture_timing", "")),
        "pacing_review": str(adv_raw.get("pacing_review", "")),
        "suggestions": [str(x) for x in suggestions_raw],
    }

    b1_cues = [
        {
            "index": row["序号"],
            "section_type": row["段落类型"],
            "sentence_role": row["句子角色"],
        }
        for row in rows
    ]
    return {
        "video_id": video_id,
        "srt_sha256": srt_sha256,
        "sections": sections_out,
        "cues": b1_cues,
        "structure_advice": structure_advice,
    }


def _build_b2_style(
    rows: list[dict],
    meta: dict,
    *,
    video_id: str,
    srt_sha256: str,
    main_s_code: str | None = None,
) -> dict:
    """Build and validate B2 subtitle style and keyword output."""
    style_cfg = meta.get("style")
    if style_cfg is None:
        style_cfg = {}
    if not isinstance(style_cfg, dict):
        raise ValueError("b_meta['style'] must be an object")

    quote_s_code = str(style_cfg.get("quote_s_code", "")).strip()
    if quote_s_code and not S_CODE_RE.match(quote_s_code):
        raise ValueError(
            f"Invalid style.quote_s_code {quote_s_code!r}; expected ^(?:S-[0-9]+|C-[A-Z0-9-]+)$"
        )

    cta_s_code = str(style_cfg.get("cta_s_code", "")).strip()
    if cta_s_code and not S_CODE_RE.match(cta_s_code):
        raise ValueError(
            f"Invalid style.cta_s_code {cta_s_code!r}; expected ^(?:S-[0-9]+|C-[A-Z0-9-]+)$"
        )

    all_counts: Counter[str] = Counter()
    for row in rows:
        idx = row["序号"]
        raw_sc = row["S编号"]
        if raw_sc:
            if not S_CODE_RE.match(raw_sc):
                raise ValueError(
                    f"Cue #{idx}: invalid S编号 {raw_sc!r}; expected ^(?:S-[0-9]+|C-[A-Z0-9-]+)$"
                )
            all_counts[raw_sc] += 1

    special_codes = {c for c in (quote_s_code, cta_s_code) if c}
    non_special_counts = Counter({k: v for k, v in all_counts.items() if k not in special_codes})
    target_counts = non_special_counts if non_special_counts else all_counts
    dominant_tsv_s_code = target_counts.most_common(1)[0][0] if target_counts else ""

    cli_s_code = str(main_s_code or "").strip()
    meta_s_code = str(style_cfg.get("main_s_code") or "").strip()
    eff_lang_b2 = str(meta.get("lang") or os.environ.get("REELS_LANG") or "my").strip().lower()
    lang_def_s = "S-100" if eff_lang_b2 in ("tl", "fil", "tl-ph", "fil-ph") else "S-889"
    upgrade_template_default_rows = False

    if cli_s_code:
        if not S_CODE_RE.match(cli_s_code):
            raise ValueError(
                f"Invalid --main-s-code {cli_s_code!r}; expected ^(?:S-[0-9]+|C-[A-Z0-9-]+)$"
            )
        if meta_s_code and not S_CODE_RE.match(meta_s_code):
            raise ValueError(
                f"Invalid style.main_s_code {meta_s_code!r}; expected ^(?:S-[0-9]+|C-[A-Z0-9-]+)$"
            )
        if meta_s_code and meta_s_code not in ("S-889", lang_def_s) and meta_s_code.upper() != cli_s_code.upper():
            raise ValueError(
                f"style.main_s_code ({meta_s_code!r}) conflicts with video demand --main-s-code ({cli_s_code!r})"
            )
        eff_main_s_code = cli_s_code
        if meta_s_code in ("", "S-889", lang_def_s) and cli_s_code.upper() not in ("S-889", lang_def_s):
            upgrade_template_default_rows = True
    else:
        if meta_s_code and not S_CODE_RE.match(meta_s_code):
            raise ValueError(
                f"Invalid style.main_s_code {meta_s_code!r}; expected ^(?:S-[0-9]+|C-[A-Z0-9-]+)$"
            )
        if not meta_s_code:
            eff_main_s_code = dominant_tsv_s_code or lang_def_s
        elif (
            meta_s_code in ("S-889", lang_def_s)
            and dominant_tsv_s_code
            and all_counts.get(meta_s_code, 0) == 0
        ):
            eff_main_s_code = dominant_tsv_s_code
        else:
            eff_main_s_code = meta_s_code

    if not S_CODE_RE.match(eff_main_s_code):
        raise ValueError(
            f"Invalid style.main_s_code {eff_main_s_code!r}; expected ^(?:S-[0-9]+|C-[A-Z0-9-]+)$"
        )

    combo_pack = resolve_combo_pack(eff_main_s_code)
    if combo_pack:
        eff_main_s_code = str(combo_pack.get("id") or eff_main_s_code).strip().upper()
    combo_members = {str(m).strip().upper() for m in (combo_pack or {}).get("member_ids") or [] if str(m).strip()}

    b2_cues: list[dict] = []
    for row in rows:
        idx = row["序号"]
        raw_sc = row["S编号"]
        s_code = normalize_cue_s_code(
            raw_sc,
            main_s_code=eff_main_s_code,
            lang_def_s=lang_def_s,
            upgrade_template_default_rows=upgrade_template_default_rows,
        )
        if combo_pack and combo_members and s_code.upper() not in combo_members:
            raise ValueError(
                f"Cue #{idx}: s_code {s_code!r} is not in combo pack {eff_main_s_code} members {sorted(combo_members)}"
            )
        kw = row["重点字"]
        kw_fx = row["重点字效果"]
        if not kw_fx:
            kw_fx = "无" if kw == "" else "高亮放大"
        b2_cues.append({
            "index": idx,
            "s_code": s_code,
            "keyword": kw,
            "keyword_effect": kw_fx,
        })

    out: dict = {
        "video_id": video_id,
        "lang": eff_lang_b2,
        "srt_sha256": srt_sha256,
        "main_s_code": eff_main_s_code,
    }
    if combo_pack:
        out["combo_pack"] = {
            "id": eff_main_s_code,
            "name": combo_pack.get("name") or eff_main_s_code,
            "default_member_id": combo_pack.get("default_member_id") or "",
            "member_ids": list(combo_pack.get("member_ids") or []),
            "layout_policy": combo_pack.get("layout_policy") or {},
        }
    if quote_s_code:
        out["quote_s_code"] = quote_s_code
    if cta_s_code:
        out["cta_s_code"] = cta_s_code
    out["cues"] = b2_cues
    return out


def _resolve_rhythm_template(templates_dir: Path, template_id: str) -> dict:
    """Load rhythm template JSON with graceful fallback when _template or skeleton IDs are passed."""
    tpl = load_rhythm_template(templates_dir, template_id)
    if tpl is not None:
        return tpl

    direct = templates_dir / template_id / "template.json"
    if direct.is_file():
        return json.loads(direct.read_text(encoding="utf-8"))

    if template_id.startswith("_"):
        skel = templates_dir / "_template_skeleton" / "template.json"
        if skel.is_file():
            return json.loads(skel.read_text(encoding="utf-8"))

    for cand in sorted(templates_dir.glob(f"{template_id}*/template.json")):
        if cand.is_file():
            return json.loads(cand.read_text(encoding="utf-8"))

    fallback_r001 = load_rhythm_template(templates_dir, "R-001")
    if fallback_r001 is not None:
        return fallback_r001

    return {
        "template_id": template_id or "R-001",
        "zoom_presets": DEFAULT_ZOOM_PRESETS,
        "sfx_db_defaults": {},
        "forbidden_sfx_roles": [],
    }


def _resolve_sfx_file(role_info: dict, sfx_role: str, mode: str) -> str:
    filename = str(role_info.get("filename") or "")
    full_path = str(role_info.get("full_path") or "")
    if mode == "full":
        return full_path or filename or f"{sfx_role}.mp3"
    if mode == "role_ext":
        ext = Path(filename or full_path).suffix or ".mp3"
        return f"{sfx_role}{ext}"
    if mode == "filename":
        return filename or (Path(full_path).name if full_path else f"{sfx_role}.mp3")
    raise ValueError(f"Unsupported sfx_file_mode {mode!r}; expected one of {VALID_SFX_FILE_MODES}")


def _map_priority_role(row: dict) -> str:
    if row["经文卡ID"]:
        return "经文卡"
    s_role = row["句子角色"]
    if s_role == "经文":
        return "经文卡"
    if s_role == "CTA":
        return "重点"
    if s_role not in VALID_PRIORITY_ROLES:
        raise ValueError(f"Cue #{row['序号']}: cannot map 句子角色 {s_role!r} to priority_role")
    return s_role


def _build_single_fx_event(
    row: dict,
    ov: dict,
    cues_by_idx: dict[int, dict],
    *,
    zoom_presets: dict,
    sfx_roles: dict,
    sfx_db_defaults: dict,
    forbidden_sfx: set[str],
    eff_tpl_id: str,
    eff_sfx_mode: str,
    sfx_catalog_name: str,
) -> dict:
    """Resolve one B3 FX event from a TSV row and optional per-cue override dict."""
    idx = row["序号"]
    cue = cues_by_idx[idx]
    start_f = int(cue["start_f"])
    end_f = int(cue["end_f"])

    motion_type = row["运镜"] or "静止定帧"
    if ov.get("motion_type") is not None:
        motion_type = str(ov["motion_type"])
    if motion_type not in VALID_MOTION_TYPES:
        raise ValueError(
            f"Cue #{idx}: invalid 运镜 {motion_type!r}; expected one of {VALID_MOTION_TYPES}"
        )

    preset_pair = zoom_presets.get(motion_type) or DEFAULT_ZOOM_PRESETS[motion_type]
    zoom_from = (
        _parse_float(row["缩放起"], cue_idx=idx, col_name="缩放起")
        if row["缩放起"] != ""
        else float(preset_pair[0])
    )
    zoom_to = (
        _parse_float(row["缩放止"], cue_idx=idx, col_name="缩放止")
        if row["缩放止"] != ""
        else float(preset_pair[1])
    )

    flash_raw = row["闪白"]
    if flash_raw:
        if flash_raw not in VALID_FLASH_TYPES:
            raise ValueError(
                f"Cue #{idx}: invalid 闪白 {flash_raw!r}; expected one of {VALID_FLASH_TYPES}"
            )
        flash_type: str | None = flash_raw
        flash_center_f: int | None = start_f
    else:
        flash_type = None
        flash_center_f = None

    sfx_raw = row["音效角色"]
    if sfx_raw:
        if sfx_raw in forbidden_sfx:
            raise ValueError(
                f"Cue #{idx}: sfx_role {sfx_raw!r} is forbidden by template {eff_tpl_id!r}"
            )
        if sfx_raw not in sfx_roles:
            raise ValueError(
                f"Cue #{idx}: unknown sfx_role {sfx_raw!r} not in {sfx_catalog_name}"
            )
        role_info = sfx_roles[sfx_raw]
        sfx_role: str | None = sfx_raw
        sfx_db: float | None = float(sfx_db_defaults.get(sfx_raw, role_info.get("db", -6.0)))
        sfx_file: str | None = _resolve_sfx_file(role_info, sfx_raw, eff_sfx_mode)
        sfx_frame: int | None = start_f
        requires_zapsplat = bool(role_info.get("zapsplat", False))
    else:
        sfx_role = None
        sfx_db = None
        sfx_file = None
        sfx_frame = None
        requires_zapsplat = False

    priority_role = _map_priority_role(row)
    note_val = row["备注"]

    if ov.get("start_f") is not None:
        start_f = int(ov["start_f"])
        if flash_type is not None and "flash_center_f" not in ov:
            flash_center_f = start_f
        if sfx_role is not None and "sfx_frame" not in ov:
            sfx_frame = start_f

    if ov.get("end_cue") is not None:
        end_cue_idx = int(ov["end_cue"])
        if end_cue_idx not in cues_by_idx or end_cue_idx < idx:
            raise ValueError(f"Cue #{idx}: event_overrides end_cue={end_cue_idx} invalid")
        end_f = int(cues_by_idx[end_cue_idx]["end_f"])
    if ov.get("end_f_offset") is not None:
        end_f = start_f + int(ov["end_f_offset"])
    if ov.get("end_f") is not None:
        end_f = int(ov["end_f"])

    if start_f < 0 or end_f <= start_f:
        raise ValueError(f"Cue #{idx}: invalid event frame span [{start_f}, {end_f}]")

    if "zoom_from" in ov and ov["zoom_from"] is not None:
        zoom_from = float(ov["zoom_from"])
    if "zoom_to" in ov and ov["zoom_to"] is not None:
        zoom_to = float(ov["zoom_to"])

    if "flash_type" in ov:
        if ov["flash_type"] in (None, ""):
            flash_type = None
            flash_center_f = None
        else:
            ft = str(ov["flash_type"])
            if ft not in VALID_FLASH_TYPES:
                raise ValueError(f"Cue #{idx}: invalid override flash_type {ft!r}")
            flash_type = ft
            if flash_center_f is None:
                flash_center_f = start_f
    if "flash_center_f" in ov:
        flash_center_f = None if ov["flash_center_f"] is None else int(ov["flash_center_f"])

    if "sfx_role" in ov:
        if ov["sfx_role"] in (None, ""):
            sfx_role = None
            sfx_file = None
            sfx_frame = None
            sfx_db = None
            requires_zapsplat = False
        else:
            sr = str(ov["sfx_role"])
            if sr in forbidden_sfx:
                raise ValueError(f"Cue #{idx}: override sfx_role {sr!r} is forbidden")
            if sr not in sfx_roles:
                raise ValueError(f"Cue #{idx}: unknown override sfx_role {sr!r}")
            rinfo = sfx_roles[sr]
            sfx_role = sr
            sfx_db = float(sfx_db_defaults.get(sr, rinfo.get("db", -6.0)))
            sfx_file = _resolve_sfx_file(rinfo, sr, eff_sfx_mode)
            sfx_frame = start_f if sfx_frame is None else sfx_frame
            requires_zapsplat = bool(rinfo.get("zapsplat", False))

    if "sfx_frame" in ov:
        sfx_frame = None if ov["sfx_frame"] is None else int(ov["sfx_frame"])
    if "sfx_db" in ov:
        sfx_db = None if ov["sfx_db"] is None else float(ov["sfx_db"])
    if "sfx_file" in ov:
        sfx_file = None if ov["sfx_file"] is None else str(ov["sfx_file"])
    if "requires_zapsplat_attribution" in ov:
        requires_zapsplat = bool(ov["requires_zapsplat_attribution"])
    if ov.get("priority_role") is not None:
        pr = str(ov["priority_role"])
        if pr not in VALID_PRIORITY_ROLES:
            raise ValueError(f"Cue #{idx}: invalid override priority_role {pr!r}")
        priority_role = pr
    if "note" in ov and ov["note"] is not None:
        note_val = str(ov["note"])

    if row["段落类型"] == "祷告":
        if (
            motion_type != "静止定帧"
            or abs(zoom_from - 1.0) > 1e-6
            or abs(zoom_to - 1.0) > 1e-6
            or flash_type is not None
            or sfx_role is not None
        ):
            raise ValueError(
                f"Cue #{idx} (祷告): prayer section forbids FX/flash/SFX even via event_overrides"
            )

    return {
        "cue_index": idx,
        "start_f": start_f,
        "end_f": end_f,
        "motion_type": motion_type,
        "zoom_from": zoom_from,
        "zoom_to": zoom_to,
        "flash_type": flash_type,
        "flash_center_f": flash_center_f,
        "sfx_role": sfx_role,
        "sfx_file": sfx_file,
        "sfx_frame": sfx_frame,
        "sfx_db": sfx_db,
        "requires_zapsplat_attribution": requires_zapsplat,
        "priority_role": priority_role,
        "note": note_val,
    }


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


def _build_b3_fx(
    rows: list[dict],
    meta: dict,
    manifest: dict,
    cues_by_idx: dict[int, dict],
    *,
    video_id: str,
    srt_sha256: str,
    template_id: str | None,
    templates_dir: Path,
    sfx_catalog_path: Path,
    sfx_file_mode: str | None,
    default_source_size: str = "1080x1920",
    source_size_override: str | None = None,
) -> dict:
    """Build and validate B3 camera/flash/SFX events with E6/E7 guardrails."""
    eff_tpl_id = (
        str(template_id).strip()
        if template_id is not None and str(template_id).strip() != ""
        else str(meta.get("template_id") or "R-001").strip()
    )
    tpl = _resolve_rhythm_template(templates_dir, eff_tpl_id)
    if not sfx_catalog_path.is_file():
        raise FileNotFoundError(f"Missing sfx_catalog.json: {sfx_catalog_path}")
    sfx_catalog = json.loads(sfx_catalog_path.read_text(encoding="utf-8"))
    sfx_roles = sfx_catalog.get("roles", {})

    fx_cfg = meta.get("fx")
    if fx_cfg is None:
        fx_cfg = {}
    if not isinstance(fx_cfg, dict):
        raise ValueError("b_meta['fx'] must be an object")

    pivot_space = str(fx_cfg.get("pivot_space", "fusion")).strip()
    if pivot_space not in {"fusion", "image"}:
        raise ValueError(f"Invalid fx.pivot_space {pivot_space!r}; expected 'fusion' or 'image'")

    raw_pivot = fx_cfg.get("face_pivot")
    if raw_pivot is None:
        raw_pivot = {"x": 0.5, "y": 0.85}
    if not isinstance(raw_pivot, dict) or "x" not in raw_pivot or "y" not in raw_pivot:
        raise ValueError(f"fx.face_pivot must contain x and y, got {raw_pivot!r}")
    px_raw = float(raw_pivot["x"])
    py_raw = float(raw_pivot["y"])

    if pivot_space == "fusion" and py_raw < 0.45:
        raise ValueError(
            f"E7 GUARDRAIL: Fusion face_pivot.y={py_raw:.4f} < 0.45 "
            "(if measured from top-down image space, set pivot_space='image')"
        )
    norm_px, norm_py = resolve_pivot(px_raw, py_raw, pivot_space)

    source_size = (
        str(source_size_override).strip()
        if (source_size_override is not None and str(source_size_override).strip() != "")
        else str(fx_cfg.get("source_size") or default_source_size or "1080x1920").strip()
    )
    m_sz = SIZE_WH_RE.match(source_size)
    if not m_sz:
        raise ValueError(f"Invalid fx.source_size (expected WxH): {source_size!r}")
    sw, sh = int(m_sz.group(1)), int(m_sz.group(2))
    raw_base_scale = fx_cfg.get("base_scale")
    explicit_scale = None if raw_base_scale in (None, "") else float(raw_base_scale)
    if explicit_scale is not None:
        base_scale = explicit_scale
    elif sw > 0 and sh > 0 and abs((sw / float(sh)) - (9.0 / 16.0)) <= 0.01:
        base_scale = 1.0
    else:
        base_scale = compute_base_scale(source_size, None)
    if base_scale < 1.0:
        raise ValueError(f"fx.base_scale must be >= 1.0, got {base_scale}")

    fps = int(fx_cfg.get("fps") or manifest.get("fps") or 30)
    if not (12 <= fps <= 120):
        raise ValueError(f"B3 fps must be in [12, 120] per schema, got {fps}")

    total_frames = int(
        fx_cfg.get("total_frames")
        or manifest.get("total_frames_hint")
        or rows_last_end_f(cues_by_idx)
    )
    if total_frames < 1:
        raise ValueError(f"total_frames must be >= 1, got {total_frames}")

    eff_sfx_mode = (
        sfx_file_mode
        if sfx_file_mode is not None
        else str(fx_cfg.get("sfx_file_mode") or "full").strip()
    )
    if eff_sfx_mode not in VALID_SFX_FILE_MODES:
        raise ValueError(
            f"Invalid sfx_file_mode {eff_sfx_mode!r}; expected one of {VALID_SFX_FILE_MODES}"
        )

    event_overrides = fx_cfg.get("event_overrides") or {}
    if not isinstance(event_overrides, dict):
        raise ValueError("fx.event_overrides must be an object keyed by cue index string")
    for k in event_overrides:
        if not str(k).isdigit() or int(k) not in cues_by_idx:
            raise ValueError(f"fx.event_overrides references unknown cue index {k!r}")

    zoom_presets = tpl.get("zoom_presets") or DEFAULT_ZOOM_PRESETS
    sfx_db_defaults = tpl.get("sfx_db_defaults") or {}
    forbidden_sfx = set(tpl.get("forbidden_sfx_roles") or [])

    events: list[dict] = []
    for row in rows:
        idx = row["序号"]
        ov = event_overrides.get(str(idx))
        has_tsv_fx = any(
            row[col] != "" for col in ("运镜", "缩放起", "缩放止", "闪白", "音效角色")
        )
        if not has_tsv_fx and ov is None:
            continue
        if ov is None:
            ov = {}
        if not isinstance(ov, dict):
            raise ValueError(f"fx.event_overrides[{idx!r}] must be an object")
        events.append(
            _build_single_fx_event(
                row,
                ov,
                cues_by_idx,
                zoom_presets=zoom_presets,
                sfx_roles=sfx_roles,
                sfx_db_defaults=sfx_db_defaults,
                forbidden_sfx=forbidden_sfx,
                eff_tpl_id=eff_tpl_id,
                eff_sfx_mode=eff_sfx_mode,
                sfx_catalog_name=sfx_catalog_path.name,
            )
        )

    out: dict = {
        "video_id": video_id,
        "srt_sha256": srt_sha256,
        "fps": fps,
        "total_frames": total_frames,
        "template_id": eff_tpl_id,
        "source_size": source_size,
        "base_scale": base_scale,
        "pivot_space": "fusion",
        "face_pivot": {"x": round(norm_px, 6), "y": round(norm_py, 6)},
    }
    if fx_cfg.get("face_pivot_note"):
        out["face_pivot_note"] = str(fx_cfg["face_pivot_note"])
    out["events"] = events
    return out


def rows_last_end_f(cues_by_idx: dict[int, dict]) -> int:
    last_idx = max(cues_by_idx)
    return int(cues_by_idx[last_idx]["end_f"])


def _build_b4_scripture(
    rows: list[dict],
    meta: dict,
    cues_by_idx: dict[int, dict],
    *,
    video_id: str,
    srt_sha256: str,
) -> dict:
    """Build and validate B4 scripture cards from contiguous 经文卡ID rows + b_meta."""
    table_groups: dict[str, list[int]] = {}
    for row in rows:
        cid = row["经文卡ID"]
        if cid:
            table_groups.setdefault(cid, []).append(row["序号"])

    for cid, idxs in table_groups.items():
        if max(idxs) - min(idxs) + 1 != len(idxs):
            raise ValueError(
                f"Scripture card {cid!r} must occupy one contiguous block of rows, got cues {idxs}"
            )

    raw_cards = meta.get("scripture_cards")
    if raw_cards is None:
        raw_cards = []
    meta_cards: dict[str, dict] = {}
    if isinstance(raw_cards, list):
        for i, item in enumerate(raw_cards):
            if not isinstance(item, dict):
                raise ValueError(f"scripture_cards[{i}] must be an object")
            cid = str(item.get("card_id", "")).strip()
            if not cid:
                raise ValueError(f"scripture_cards[{i}] is missing card_id")
            if cid in meta_cards:
                raise ValueError(f"Duplicate card_id in b_meta['scripture_cards']: {cid!r}")
            meta_cards[cid] = item
    elif isinstance(raw_cards, dict):
        for k, val in raw_cards.items():
            if not isinstance(val, dict):
                raise ValueError(f"scripture_cards[{k!r}] must be an object")
            cid = str(val.get("card_id") or k).strip()
            if cid in meta_cards:
                raise ValueError(f"Duplicate card_id in b_meta['scripture_cards']: {cid!r}")
            meta_cards[cid] = {**val, "card_id": cid}
    else:
        raise ValueError("b_meta['scripture_cards'] must be a list or dict")

    missing_in_meta = [cid for cid in table_groups if cid not in meta_cards]
    if missing_in_meta:
        raise ValueError(
            f"Scripture card IDs in b_table.tsv missing from b_meta['scripture_cards']: {missing_in_meta}"
        )
    missing_in_table = [cid for cid in meta_cards if cid not in table_groups]
    if missing_in_table:
        raise ValueError(
            f"Scripture card IDs in b_meta['scripture_cards'] missing from b_table.tsv: {missing_in_table}"
        )

    cards_out: list[dict] = []
    ordered_cids = sorted(table_groups, key=lambda cid: min(table_groups[cid]))
    for cid in ordered_cids:
        idxs = table_groups[cid]
        cue_start = min(idxs)
        cue_end = max(idxs)
        mc = meta_cards[cid]

        mode = str(mc.get("mode") or "Muse_B_静态卡").strip()
        if mode not in VALID_SCRIPTURE_MODES:
            raise ValueError(
                f"Scripture card {cid!r}: invalid mode {mode!r}; expected one of {VALID_SCRIPTURE_MODES}"
            )
        o_code = str(mc.get("o_code") or "O-250").strip()
        if not O_CODE_RE.match(o_code):
            raise ValueError(
                f"Scripture card {cid!r}: invalid o_code {o_code!r}; expected ^(?:O-[0-9]+|C-[A-Z0-9-]+)$"
            )
        bg_id = str(mc.get("bg_id") or "#23").strip()
        reference = str(mc.get("reference") or "").strip()
        if not reference:
            raise ValueError(f"Scripture card {cid!r}: reference must be non-empty")

        verse_text = str(mc.get("verse_text") or "")
        if not verse_text.strip():
            verse_text = " ".join(
                cues_by_idx[i]["text"].strip() for i in range(cue_start, cue_end + 1)
            ).strip()

        cards_out.append({
            "card_id": cid,
            "cue_start": cue_start,
            "cue_end": cue_end,
            "start_sec": float(cues_by_idx[cue_start]["start_sec"]),
            "end_sec": float(cues_by_idx[cue_end]["end_sec"]),
            "mode": mode,
            "o_code": o_code,
            "bg_id": bg_id,
            "reference": reference,
            "verse_text": verse_text,
        })

    out: dict = {
        "video_id": video_id,
        "srt_sha256": srt_sha256,
        "duration_mode": str(meta.get("scripture_duration_mode") or "auto_by_verse_length"),
        "cards": cards_out,
    }
    if meta.get("scripture_note"):
        out["note"] = str(meta["scripture_note"])
    return out


def _build_b5_title_bgm(
    meta: dict,
    *,
    video_id: str,
    srt_sha256: str,
    default_size: str = "1080x1920",
) -> dict:
    """Build and validate B5 title PNG + BGM output (enforcing schema rules and E4/banned guards)."""
    title_cfg = meta.get("title")
    if title_cfg is None:
        title_cfg = {}
    if not isinstance(title_cfg, dict):
        raise ValueError("b_meta['title'] must be an object")

    show_start_sec = title_cfg.get("show_start_sec", 0)
    show_end_sec = title_cfg.get("show_end_sec", 0)
    size = str(title_cfg.get("size") or default_size or "1080x1920").strip()
    transparent_bg = title_cfg.get("transparent_bg", True)

    if show_start_sec != 0 or show_end_sec not in (0, 5):
        raise ValueError(
            f"title show window must be [0, 0] or [0, 5] per schema, got [{show_start_sec}, {show_end_sec}]"
        )
    if not SIZE_WH_RE.match(size):
        raise ValueError(f"title.size must match WxH per schema, got {size!r}")
    if transparent_bg is not True:
        raise ValueError(f"title.transparent_bg must be true per schema, got {transparent_bg!r}")

    title_out: dict = {
        "title_text": str(title_cfg.get("title_text", "")),
        "gpt_prompt": str(title_cfg.get("gpt_prompt", "")),
        "show_start_sec": 0,
        "show_end_sec": 0,
        "size": size,
        "transparent_bg": True,
    }
    for k, v in title_cfg.items():
        if k not in title_out:
            title_out[k] = v

    bgm_cfg = meta.get("bgm")
    if bgm_cfg is None:
        bgm_cfg = {}
    if not isinstance(bgm_cfg, dict):
        raise ValueError("b_meta['bgm'] must be an object")

    relative_db = bgm_cfg.get("relative_db", -10)
    if (
        isinstance(relative_db, bool)
        or not isinstance(relative_db, (int, float))
        or not math.isfinite(float(relative_db))
        or not (-96.0 <= float(relative_db) <= 0.0)
    ):
        raise ValueError(f"bgm.relative_db must be a number in [-96, 0] per schema, got {relative_db!r}")

    banned_checked = bgm_cfg.get("banned_checked", True)
    if banned_checked is not True:
        raise ValueError("bgm.banned_checked must be true (confirm banned BGM check passed)")

    track_path = str(bgm_cfg.get("track_path", ""))
    if BANNED_BGM_TRACK in track_path:
        raise ValueError(f"Banned BGM track rejected: {track_path!r}")
    low_track = track_path.lower()
    for tok in PLACEHOLDER_TOKENS:
        if tok in low_track:
            raise ValueError(
                f"E4 GUARDRAIL: placeholder/synthetic BGM track rejected: {track_path!r}"
            )

    bgm_out = {
        "track_path": track_path,
        "mood": str(bgm_cfg.get("mood", "")),
        "relative_db": relative_db,
        "duck_note": str(bgm_cfg.get("duck_note", "")),
        "banned_checked": True,
    }
    return {
        "video_id": video_id,
        "srt_sha256": srt_sha256,
        "title": title_out,
        "bgm": bgm_out,
    }


def build_b_from_table(
    locked_dir: str | Path,
    out_dir: str | Path,
    *,
    table_path: str | Path | None = None,
    meta_path: str | Path | None = None,
    main_s_code: str | None = None,
    template_id: str | None = None,
    templates_dir: str | Path | None = None,
    sfx_catalog_path: str | Path | None = None,
    sfx_file_mode: str | None = None,
    source_size: str | None = None,
    stage_timer_dir: str | Path | None = None,
) -> dict[str, Path]:
    """Validate b_table.tsv + b_meta.json against SRT_LOCKED and write verified b1..b5 JSONs."""
    locked_p = Path(locked_dir)
    out_p = Path(out_dir)
    eff_table = Path(table_path) if table_path else (out_p / "b_table.tsv")
    eff_meta = Path(meta_path) if meta_path else (out_p / "b_meta.json")
    eff_templates_dir = Path(templates_dir) if templates_dir else DEFAULT_TEMPLATES_DIR
    eff_sfx_catalog = Path(sfx_catalog_path) if sfx_catalog_path else DEFAULT_SFX_CATALOG

    ctx = stage("B_TABLE_BUILD", stage_timer_dir) if stage_timer_dir else nullcontext()
    with ctx:
        ok_lock, errs_lock = verify_against_lock(locked_p)
        if not ok_lock:
            raise RuntimeError("Lock check failed: " + "; ".join(errs_lock))

        manifest = json.loads((locked_p / "SRT_LOCKED.sha256").read_text(encoding="utf-8"))
        locked_cues = manifest.get("cues", [])
        if not locked_cues:
            raise ValueError("SRT_LOCKED.sha256 contains no cues")
        srt_sha256 = str(manifest["file_sha256"])
        cues_by_idx = {int(c["index"]): c for c in locked_cues}

        if not eff_meta.is_file():
            raise FileNotFoundError(f"Missing b_meta.json: {eff_meta}")
        meta = json.loads(eff_meta.read_text(encoding="utf-8-sig"))
        if not isinstance(meta, dict):
            raise ValueError(f"b_meta.json must contain a JSON object: {eff_meta}")

        rows = _load_tsv_rows(eff_table, cues_by_idx)
        _validate_row_enums_and_prayer(rows, cues_by_idx)

        video_id = str(
            meta.get("video_id")
            or manifest.get("source_file")
            or out_p.parent.name
            or "video"
        )
        detected_size = _detect_project_source_size(locked_p, out_p)

        b3_payload = _build_b3_fx(
            rows,
            meta,
            manifest,
            cues_by_idx,
            video_id=video_id,
            srt_sha256=srt_sha256,
            template_id=template_id,
            templates_dir=eff_templates_dir,
            sfx_catalog_path=eff_sfx_catalog,
            sfx_file_mode=sfx_file_mode,
            default_source_size=detected_size,
            source_size_override=source_size,
        )

        payloads = {
            "b1_structure.json": _build_b1_structure(
                rows, meta, video_id=video_id, srt_sha256=srt_sha256
            ),
            "b2_style.json": _build_b2_style(
                rows,
                meta,
                video_id=video_id,
                srt_sha256=srt_sha256,
                main_s_code=main_s_code,
            ),
            "b3_fx.json": b3_payload,
            "b4_scripture.json": _build_b4_scripture(
                rows, meta, cues_by_idx, video_id=video_id, srt_sha256=srt_sha256
            ),
            "b5_title_bgm.json": _build_b5_title_bgm(
                meta, video_id=video_id, srt_sha256=srt_sha256, default_size=b3_payload["source_size"]
            ),
        }

        out_p.mkdir(parents=True, exist_ok=True)
        written: dict[str, Path] = {}
        for fn, data in payloads.items():
            dest = out_p / fn
            dest.write_text(
                json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            ok_v, errs_v = verify_against_lock(locked_p, dest)
            if not ok_v:
                raise RuntimeError(f"Lock verification failed for {fn}: " + "; ".join(errs_v))
            written[fn] = dest

    return written


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Compile W9 b_table.tsv + b_meta.json into validated b1..b5 JSON artifacts"
    )
    ap.add_argument("--locked-dir", required=True, help="Directory containing SRT_LOCKED.srt & SRT_LOCKED.sha256")
    ap.add_argument("--table", default=None, help="Path to b_table.tsv (default: <out-dir>/b_table.tsv)")
    ap.add_argument("--meta", default=None, help="Path to b_meta.json (default: <out-dir>/b_meta.json)")
    ap.add_argument("--out-dir", required=True, help="Output directory for b1..b5 JSON files")
    ap.add_argument(
        "--main-s-code",
        default=None,
        help="Optional video-demand main subtitle style code (enforces match & upgrades default S-889)",
    )
    ap.add_argument("--template", default=None, help="Override meta.template_id (only when explicitly passed)")
    ap.add_argument("--templates-dir", default=str(DEFAULT_TEMPLATES_DIR), help="Rhythm FX templates directory")
    ap.add_argument("--sfx-catalog", default=str(DEFAULT_SFX_CATALOG), help="Path to sfx_catalog.json")
    ap.add_argument(
        "--sfx-file-mode",
        choices=list(VALID_SFX_FILE_MODES),
        default=None,
        help="How to populate event sfx_file (default: meta.fx.sfx_file_mode or 'full')",
    )
    ap.add_argument(
        "--source-size",
        default=None,
        help="Optional native WxH override (default: meta.fx.source_size or auto-read from 01_A粗剪/clips.json or keeps.json)",
    )
    ap.add_argument(
        "--stage-timer-dir",
        default=None,
        help="Optional project dir to log B_TABLE_BUILD timing to 交接状态.md",
    )
    args = ap.parse_args(argv)

    try:
        written = build_b_from_table(
            args.locked_dir,
            args.out_dir,
            table_path=args.table,
            meta_path=args.meta,
            main_s_code=args.main_s_code,
            template_id=args.template,
            templates_dir=args.templates_dir,
            sfx_catalog_path=args.sfx_catalog,
            sfx_file_mode=args.sfx_file_mode,
            source_size=args.source_size,
            stage_timer_dir=args.stage_timer_dir,
        )
    except Exception as ex:
        print(f"FAIL: {ex}", file=sys.stderr)
        return 1

    print(f"B_TABLE_BUILD_PASS: generated {len(written)} JSONs -> {args.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
