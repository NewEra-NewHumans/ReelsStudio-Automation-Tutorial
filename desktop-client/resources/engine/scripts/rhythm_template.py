#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Shared rhythm template loader, deep-merger, leave-table helper, and validator (W12).

Pure-stdlib module serving A1/B2/B3/B6/C3/C4/CLI validation for `templates/rhythm_fx/`.
Supports canonical `rhythm_template/2.0` keys (`a1_rough_cut`, `b6_density`, `b2_keywords`)
as well as W12 spec alias subkeys (`a1`, `b6_overrides`, `b2`).
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import sys
from pathlib import Path
from typing import Any

_ROOT_WF = Path(__file__).resolve().parent.parent
DEFAULT_TEMPLATES_DIR = _ROOT_WF / "templates" / "rhythm_fx"
DEFAULT_SCHEMA_PATH = _ROOT_WF / "schemas" / "rhythm_template.schema.json"

REQUIRED_TOP_KEYS = (
    "template_id",
    "name",
    "version",
    "face_pivot_defaults",
    "zoom_presets",
    "flash_presets",
    "sfx_db_defaults",
    "forbidden_sfx_roles",
    "rhythm",
)

REQUIRED_ZOOM_KEYS = (
    "静止定帧",
    "关键帧缓推",
    "跳切变景",
    "关键帧缓拉",
)

MOTION_MIX_KEYS = (
    "关键帧缓推",
    "跳切变景",
    "静止定帧",
    "关键帧缓拉",
)

DEFAULT_RHYTHM: dict[str, Any] = {
    "a1_rough_cut": {
        "pause_min_sec": 0.5,
        "leave_behind_table": [
            {"pause_from": 0.5, "pause_to": 0.8, "leave_sec": 0.28},
            {"pause_from": 0.8, "pause_to": 1.2, "leave_sec": 0.45},
            {"pause_from": 1.2, "pause_to": 1.5, "leave_sec": 0.50},
            {"pause_from": 1.5, "pause_to": 999, "leave_sec": 0.60},
        ],
        "max_cuts_per_60s": 10,
        "keep_emotional_pauses": True,
    },
    "b6_density": {
        "fx_window_sec": 8,
        "fx_max_per_window": 1,
        "hook_window_sec": 3,
        "hook_max_fx": 2,
        "sfx_min_gap_sec": 3,
        "sfx_avg_interval_sec": 6,
        "hit_big_max_count": 3,
        "hit_epic_max_count": 1,
        "scripture_min_gap_sec": 30,
    },
    "b3_motion_mix": {
        "关键帧缓推": 0.35,
        "跳切变景": 0.25,
        "静止定帧": 0.30,
        "关键帧缓拉": 0.10,
        "flash_on_sfx_hit": True,
    },
    "b2_keywords": {
        "keyword_ratio": 0.6,
        "max_keywords_per_cue": 1,
    },
    "bgm": {
        "relative_db": -10,
        "lift_in_prayer_or_card_db": 3,
        "preferred_moods": ["神圣抚慰", "祝福与朗读"],
        "banned_tracks": [],
    },
    "title_sec": 0,
    "section_overrides": {
        "祷告": {"fx_enabled": False, "sfx_enabled": False, "keyword_enabled": False},
        "开场钩子": {"hook_max_fx": 2},
    },
}


def _is_num(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def _is_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def _strip_comment_keys(obj: dict[str, Any]) -> dict[str, Any]:
    return {k: copy.deepcopy(v) for k, v in obj.items() if not str(k).startswith("_")}


def _read_json_dict(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {path}, got {type(data).__name__}")
    return data


def load_template(
    template_id: str | Path | None,
    templates_dir: Path | None = None,
    *,
    required: bool = False,
) -> dict[str, Any] | None:
    """Resolve and load a rhythm template JSON dict.

    Resolution order:
    1. Empty / None `template_id` -> returns `None` when `required=False`, raises `FileNotFoundError` if `required=True`.
    2. Direct `.json` file path (or directory containing `template.json`), absolute or relative to `templates_dir`.
    3. `registry.json` entry matching `id == template_id` (skipping entries with `enabled: false`).
    4. `<templates_dir>/<template_id>/template.json`.
    5. `<templates_dir>/<template_id>_*/template.json` (sorted, first match).
    """
    if template_id is None or str(template_id).strip() == "":
        if required:
            raise FileNotFoundError("Rhythm template ID is empty")
        return None

    tdir = Path(templates_dir) if templates_dir is not None else DEFAULT_TEMPLATES_DIR
    raw_str = str(template_id).strip()
    is_explicit_path = (
        isinstance(template_id, Path)
        or raw_str.lower().endswith(".json")
        or "/" in raw_str
        or "\\" in raw_str
    )

    if is_explicit_path:
        cand = Path(raw_str)
        candidates = [cand]
        if not cand.is_absolute():
            candidates.append(tdir / cand)
        for p in candidates:
            if p.is_file():
                return _read_json_dict(p)
            if p.is_dir() and (p / "template.json").is_file():
                return _read_json_dict(p / "template.json")
        if required:
            raise FileNotFoundError(f"Rhythm template file not found: {template_id}")
        return None

    reg_path = tdir / "registry.json"
    if reg_path.is_file():
        reg = _read_json_dict(reg_path)
        for item in reg.get("templates", []):
            if not isinstance(item, dict):
                continue
            if str(item.get("id", "")).strip() != raw_str:
                continue
            if item.get("enabled", True) is False:
                if required:
                    raise FileNotFoundError(f"Rhythm template {raw_str!r} is disabled in {reg_path}")
                return None
            folder = str(item.get("folder", "")).strip()
            if folder:
                tp = tdir / folder / "template.json"
                if tp.is_file():
                    return _read_json_dict(tp)

    direct_tp = tdir / raw_str / "template.json"
    if direct_tp.is_file():
        return _read_json_dict(direct_tp)

    for glob_tp in sorted(tdir.glob(f"{raw_str}_*/template.json")):
        if glob_tp.is_file():
            return _read_json_dict(glob_tp)

    if required:
        raise FileNotFoundError(f"Rhythm template {raw_str!r} not found under {tdir}")
    return None


def leave_for_from_table(duration: float, table: list[dict[str, Any]] | None = None) -> float:
    """Compute seconds to leave behind for a pause duration from a leave_behind_table.

    Matches half-open intervals `[pause_from, pause_to)`, falling back to the
    first entry if `duration < first.pause_from` and to the last applicable entry
    if `duration >= last.pause_from` (matching `a1_rough_cut.leave_for` identically
    on the default table).
    """
    rows = table if table else DEFAULT_RHYTHM["a1_rough_cut"]["leave_behind_table"]
    ordered = sorted(rows, key=lambda r: (float(r["pause_from"]), float(r["pause_to"])))
    dur = float(duration)
    if dur < float(ordered[0]["pause_from"]):
        return float(ordered[0]["leave_sec"])
    for row in ordered:
        p_from = float(row["pause_from"])
        p_to = float(row["pause_to"])
        if p_from <= dur < p_to:
            return float(row["leave_sec"])
    best = ordered[-1]
    for row in ordered:
        if float(row["pause_from"]) <= dur:
            best = row
    return float(best["leave_sec"])


def _merge_subdict(base: dict[str, Any], *sources: Any) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for src in sources:
        if not isinstance(src, dict):
            continue
        for k, v in src.items():
            if str(k).startswith("_") or v is None:
                continue
            if k == "leave_behind_table" and isinstance(v, list):
                if len(v) > 0:
                    out[k] = [
                        _strip_comment_keys(item) if isinstance(item, dict) else copy.deepcopy(item)
                        for item in v
                    ]
            else:
                out[k] = copy.deepcopy(v)
    return out


def resolve_rhythm_config(tpl: dict[str, Any] | None = None) -> dict[str, Any]:
    """Deep-merge template `rhythm` parameters onto `DEFAULT_RHYTHM`.

    Supports both canonical subkeys (`a1_rough_cut`, `b6_density`, `b2_keywords`)
    and W12 alias subkeys (`a1`, `b6_overrides`, `b2`), ignoring `_`-prefixed comment keys.
    Returns canonical keys plus alias references (`a1`, `b6_overrides`, `b2`),
    `template_id`, and `b6_explicit_keys` (`set[str]`).
    """
    rhythm_keys = (
        "a1_rough_cut",
        "a1",
        "b6_density",
        "b6_overrides",
        "b3_motion_mix",
        "b2_keywords",
        "b2",
        "bgm",
        "title_sec",
        "section_overrides",
    )
    if tpl is None:
        tpl_id = "R-001"
        rhythm_src: dict[str, Any] = {}
    elif isinstance(tpl, dict):
        tpl_id = str(tpl.get("template_id") or "R-001").strip() or "R-001"
        if "rhythm" in tpl:
            raw_r = tpl["rhythm"]
            if raw_r is None:
                rhythm_src = {}
            elif isinstance(raw_r, dict):
                rhythm_src = raw_r
            else:
                raise ValueError(f"template['rhythm'] must be a dict, got {type(raw_r).__name__}")
        elif any(k in tpl for k in rhythm_keys):
            rhythm_src = tpl
        else:
            rhythm_src = {}
    else:
        raise TypeError(f"tpl must be dict or None, got {type(tpl).__name__}")

    a1_resolved = _merge_subdict(
        DEFAULT_RHYTHM["a1_rough_cut"],
        rhythm_src.get("a1"),
        rhythm_src.get("a1_rough_cut"),
    )

    b6_explicit_keys: set[str] = set()
    for alias_key in ("b6_overrides", "b6_density"):
        sub = rhythm_src.get(alias_key)
        if isinstance(sub, dict):
            for k, v in sub.items():
                if not str(k).startswith("_") and v is not None:
                    b6_explicit_keys.add(str(k))
    b6_resolved = _merge_subdict(
        DEFAULT_RHYTHM["b6_density"],
        rhythm_src.get("b6_overrides"),
        rhythm_src.get("b6_density"),
    )

    b3_resolved = _merge_subdict(
        DEFAULT_RHYTHM["b3_motion_mix"],
        rhythm_src.get("b3_motion_mix"),
    )

    b2_resolved = _merge_subdict(
        DEFAULT_RHYTHM["b2_keywords"],
        rhythm_src.get("b2"),
        rhythm_src.get("b2_keywords"),
    )

    bgm_resolved = _merge_subdict(
        DEFAULT_RHYTHM["bgm"],
        rhythm_src.get("bgm"),
    )

    raw_title_sec = rhythm_src.get("title_sec")
    title_sec_resolved = (
        raw_title_sec if _is_num(raw_title_sec) else DEFAULT_RHYTHM["title_sec"]
    )

    sec_resolved = copy.deepcopy(DEFAULT_RHYTHM["section_overrides"])
    raw_sec = rhythm_src.get("section_overrides")
    if isinstance(raw_sec, dict):
        for sec_name, sec_val in raw_sec.items():
            if str(sec_name).startswith("_") or not isinstance(sec_val, dict):
                continue
            clean_sec = _strip_comment_keys(sec_val)
            if isinstance(sec_resolved.get(sec_name), dict):
                sec_resolved[sec_name].update(clean_sec)
            else:
                sec_resolved[sec_name] = clean_sec

    return {
        "template_id": tpl_id,
        "a1_rough_cut": a1_resolved,
        "a1": a1_resolved,
        "b6_density": b6_resolved,
        "b6_overrides": b6_resolved,
        "b6_explicit_keys": b6_explicit_keys,
        "b3_motion_mix": b3_resolved,
        "b2_keywords": b2_resolved,
        "b2": b2_resolved,
        "bgm": bgm_resolved,
        "title_sec": title_sec_resolved,
        "section_overrides": sec_resolved,
    }


def _check_num_bounds(
    errors: list[str],
    path: str,
    val: Any,
    *,
    is_int: bool = False,
    min_val: float | None = None,
    excl_min: float | None = None,
    max_val: float | None = None,
) -> None:
    if is_int:
        if not _is_int(val):
            errors.append(f"{path}: expected integer, got {type(val).__name__} ({val!r})")
            return
    else:
        if not _is_num(val):
            errors.append(f"{path}: expected finite number, got {type(val).__name__} ({val!r})")
            return
    fval = float(val)
    if min_val is not None and fval < min_val:
        errors.append(f"{path}: {val} < minimum {min_val}")
    if excl_min is not None and fval <= excl_min:
        errors.append(f"{path}: {val} <= exclusiveMinimum {excl_min}")
    if max_val is not None and fval > max_val:
        errors.append(f"{path}: {val} > maximum {max_val}")


def _validate_a1_section(errors: list[str], path: str, sec: Any) -> None:
    if not isinstance(sec, dict):
        errors.append(f"{path}: expected object, got {type(sec).__name__}")
        return
    if "pause_min_sec" in sec:
        _check_num_bounds(errors, f"{path}.pause_min_sec", sec["pause_min_sec"], excl_min=0.0)
    if "max_cuts_per_60s" in sec:
        _check_num_bounds(errors, f"{path}.max_cuts_per_60s", sec["max_cuts_per_60s"], is_int=True, min_val=1)
    if "keep_emotional_pauses" in sec and not isinstance(sec["keep_emotional_pauses"], bool):
        errors.append(f"{path}.keep_emotional_pauses: expected boolean")
    if "leave_behind_table" in sec:
        tbl = sec["leave_behind_table"]
        if not isinstance(tbl, list) or len(tbl) == 0:
            errors.append(f"{path}.leave_behind_table: expected non-empty array")
            return
        parsed_ranges: list[tuple[float, float, int]] = []
        for idx, row in enumerate(tbl):
            rp = f"{path}.leave_behind_table[{idx}]"
            if not isinstance(row, dict):
                errors.append(f"{rp}: expected object")
                continue
            for req in ("pause_from", "pause_to", "leave_sec"):
                if req not in row:
                    errors.append(f"{rp}: missing required key {req!r}")
            if "pause_from" in row:
                _check_num_bounds(errors, f"{rp}.pause_from", row["pause_from"], min_val=0.0)
            if "pause_to" in row:
                _check_num_bounds(errors, f"{rp}.pause_to", row["pause_to"], excl_min=0.0)
            if "leave_sec" in row:
                _check_num_bounds(errors, f"{rp}.leave_sec", row["leave_sec"], min_val=0.0)
            if _is_num(row.get("pause_from")) and _is_num(row.get("pause_to")):
                pf = float(row["pause_from"])
                pt = float(row["pause_to"])
                if pt <= pf:
                    errors.append(f"{rp}: pause_to ({pt}) must be > pause_from ({pf})")
                else:
                    parsed_ranges.append((pf, pt, idx))
        if len(parsed_ranges) >= 2:
            parsed_ranges.sort(key=lambda t: (t[0], t[1]))
            for i in range(len(parsed_ranges) - 1):
                cur_pf, cur_pt, cur_i = parsed_ranges[i]
                nxt_pf, _, nxt_i = parsed_ranges[i + 1]
                if nxt_pf < cur_pt:
                    errors.append(
                        f"{path}.leave_behind_table: overlapping intervals [{cur_pf}, {cur_pt}) (idx {cur_i}) "
                        f"and pause_from={nxt_pf} (idx {nxt_i})"
                    )


def _validate_b6_section(errors: list[str], path: str, sec: Any) -> None:
    if not isinstance(sec, dict):
        errors.append(f"{path}: expected object, got {type(sec).__name__}")
        return
    num_ge0 = ("fx_window_sec", "hook_window_sec", "sfx_min_gap_sec", "scripture_min_gap_sec")
    int_ge0 = ("fx_max_per_window", "hook_max_fx", "hit_big_max_count", "hit_epic_max_count")
    for k in num_ge0:
        if k in sec:
            _check_num_bounds(errors, f"{path}.{k}", sec[k], min_val=0.0)
    for k in int_ge0:
        if k in sec:
            _check_num_bounds(errors, f"{path}.{k}", sec[k], is_int=True, min_val=0)
    if "sfx_avg_interval_sec" in sec:
        _check_num_bounds(errors, f"{path}.sfx_avg_interval_sec", sec["sfx_avg_interval_sec"], excl_min=0.0)


def _validate_b2_section(errors: list[str], path: str, sec: Any) -> None:
    if not isinstance(sec, dict):
        errors.append(f"{path}: expected object, got {type(sec).__name__}")
        return
    if "keyword_ratio" in sec:
        _check_num_bounds(errors, f"{path}.keyword_ratio", sec["keyword_ratio"], min_val=0.0, max_val=1.0)
    if "max_keywords_per_cue" in sec:
        _check_num_bounds(errors, f"{path}.max_keywords_per_cue", sec["max_keywords_per_cue"], is_int=True, min_val=0)


def validate_template_dict(data: dict[str, Any], schema_path: Path | None = None) -> tuple[bool, list[str]]:
    """Pure-Python validator for a rhythm_template/2.0 dictionary.

    Returns `(ok, errors)`.
    """
    errors: list[str] = []
    if not isinstance(data, dict):
        return False, [f"Template root must be a JSON object, got {type(data).__name__}"]

    eff_schema_path = Path(schema_path) if schema_path is not None else DEFAULT_SCHEMA_PATH
    required_top = list(REQUIRED_TOP_KEYS)
    if schema_path is not None and not eff_schema_path.is_file():
        errors.append(f"Schema file not found: {eff_schema_path}")
    elif eff_schema_path.is_file():
        try:
            schema_obj = _read_json_dict(eff_schema_path)
            if isinstance(schema_obj.get("required"), list):
                required_top = [str(x) for x in schema_obj["required"]]
        except Exception as exc:
            errors.append(f"Failed to load schema {eff_schema_path}: {exc}")

    for k in required_top:
        if k not in data:
            errors.append(f"Missing required top-level key: {k}")

    for sk in ("template_id", "name", "version"):
        if sk in data and (not isinstance(data[sk], str) or not data[sk].strip()):
            errors.append(f"{sk}: must be a non-empty string")
    if "schema" in data and (not isinstance(data["schema"], str) or not data["schema"].strip()):
        errors.append("schema: must be a non-empty string when present")
    if "_说明" in data and not isinstance(data["_说明"], str):
        errors.append("_说明: must be a string")

    # face_pivot_defaults
    fp = data.get("face_pivot_defaults")
    if "face_pivot_defaults" in data:
        if not isinstance(fp, dict):
            errors.append("face_pivot_defaults: expected object")
        else:
            for req in ("x_default", "y_default"):
                if req not in fp:
                    errors.append(f"face_pivot_defaults: missing required key {req!r}")
                else:
                    _check_num_bounds(errors, f"face_pivot_defaults.{req}", fp[req], min_val=0.0, max_val=1.0)
            if "y_core_range" in fp:
                ycr = fp["y_core_range"]
                if not isinstance(ycr, list) or len(ycr) != 2:
                    errors.append("face_pivot_defaults.y_core_range: expected 2-element [min, max] array")
                else:
                    _check_num_bounds(errors, "face_pivot_defaults.y_core_range[0]", ycr[0], min_val=0.0, max_val=1.0)
                    _check_num_bounds(errors, "face_pivot_defaults.y_core_range[1]", ycr[1], min_val=0.0, max_val=1.0)
                    if _is_num(ycr[0]) and _is_num(ycr[1]) and float(ycr[0]) > float(ycr[1]):
                        errors.append(f"face_pivot_defaults.y_core_range: {ycr[0]} > {ycr[1]}")
            if "y_max_limit" in fp:
                _check_num_bounds(errors, "face_pivot_defaults.y_max_limit", fp["y_max_limit"], min_val=0.0, max_val=1.0)

    # zoom_presets
    zp = data.get("zoom_presets")
    if "zoom_presets" in data:
        if not isinstance(zp, dict):
            errors.append("zoom_presets: expected object")
        else:
            for rk in REQUIRED_ZOOM_KEYS:
                if rk not in zp:
                    errors.append(f"zoom_presets: missing required motion preset {rk!r}")
            for k, v in zp.items():
                if str(k).startswith("_"):
                    continue
                if not isinstance(v, list) or len(v) != 2:
                    errors.append(f"zoom_presets.{k}: expected 2-element [zoom_from, zoom_to] array")
                else:
                    _check_num_bounds(errors, f"zoom_presets.{k}[0]", v[0], min_val=1.0)
                    _check_num_bounds(errors, f"zoom_presets.{k}[1]", v[1], min_val=1.0)

    # flash_presets
    flp = data.get("flash_presets")
    if "flash_presets" in data:
        if not isinstance(flp, dict):
            errors.append("flash_presets: expected object")
        else:
            for k, v in flp.items():
                if str(k).startswith("_"):
                    continue
                if not isinstance(v, dict):
                    errors.append(f"flash_presets.{k}: expected object")
                    continue
                for req in ("half_frames", "denom", "gain_amp", "lift_amp"):
                    if req not in v:
                        errors.append(f"flash_presets.{k}: missing required key {req!r}")
                if "half_frames" in v:
                    _check_num_bounds(errors, f"flash_presets.{k}.half_frames", v["half_frames"], is_int=True, min_val=1)
                if "denom" in v:
                    _check_num_bounds(errors, f"flash_presets.{k}.denom", v["denom"], excl_min=0.0)
                if "gain_amp" in v:
                    _check_num_bounds(errors, f"flash_presets.{k}.gain_amp", v["gain_amp"], min_val=0.0)
                if "lift_amp" in v:
                    _check_num_bounds(errors, f"flash_presets.{k}.lift_amp", v["lift_amp"], min_val=0.0)

    # sfx_db_defaults
    sdb = data.get("sfx_db_defaults")
    if "sfx_db_defaults" in data:
        if not isinstance(sdb, dict):
            errors.append("sfx_db_defaults: expected object")
        else:
            for k, v in sdb.items():
                if str(k).startswith("_"):
                    continue
                _check_num_bounds(errors, f"sfx_db_defaults.{k}", v, min_val=-96.0, max_val=0.0)

    # audio_visual_sync_rules
    if "audio_visual_sync_rules" in data:
        av = data["audio_visual_sync_rules"]
        if not isinstance(av, list) or not all(isinstance(item, str) for item in av):
            errors.append("audio_visual_sync_rules: expected array of strings")

    # forbidden_sfx_roles
    if "forbidden_sfx_roles" in data:
        fsr = data["forbidden_sfx_roles"]
        if not isinstance(fsr, list) or not all(isinstance(item, str) and item.strip() != "" for item in fsr):
            errors.append("forbidden_sfx_roles: expected array of non-empty strings")

    # rhythm
    rhythm = data.get("rhythm")
    if "rhythm" in data:
        if not isinstance(rhythm, dict):
            errors.append("rhythm: expected object")
        else:
            for key in ("a1_rough_cut", "a1"):
                if key in rhythm:
                    _validate_a1_section(errors, f"rhythm.{key}", rhythm[key])
            for key in ("b6_density", "b6_overrides"):
                if key in rhythm:
                    _validate_b6_section(errors, f"rhythm.{key}", rhythm[key])
            if "b3_motion_mix" in rhythm:
                b3m = rhythm["b3_motion_mix"]
                if not isinstance(b3m, dict):
                    errors.append("rhythm.b3_motion_mix: expected object")
                else:
                    for mk in MOTION_MIX_KEYS:
                        if mk in b3m:
                            _check_num_bounds(errors, f"rhythm.b3_motion_mix.{mk}", b3m[mk], min_val=0.0, max_val=1.0)
                    if "flash_on_sfx_hit" in b3m and not isinstance(b3m["flash_on_sfx_hit"], bool):
                        errors.append("rhythm.b3_motion_mix.flash_on_sfx_hit: expected boolean")
            for key in ("b2_keywords", "b2"):
                if key in rhythm:
                    _validate_b2_section(errors, f"rhythm.{key}", rhythm[key])
            if "bgm" in rhythm:
                bgm = rhythm["bgm"]
                if not isinstance(bgm, dict):
                    errors.append("rhythm.bgm: expected object")
                else:
                    if "relative_db" in bgm:
                        _check_num_bounds(errors, "rhythm.bgm.relative_db", bgm["relative_db"], min_val=-96.0, max_val=0.0)
                    if "lift_in_prayer_or_card_db" in bgm:
                        _check_num_bounds(errors, "rhythm.bgm.lift_in_prayer_or_card_db", bgm["lift_in_prayer_or_card_db"], min_val=0.0)
                    for lkey in ("preferred_moods", "banned_tracks"):
                        if lkey in bgm:
                            lv = bgm[lkey]
                            if not isinstance(lv, list) or not all(isinstance(x, str) for x in lv):
                                errors.append(f"rhythm.bgm.{lkey}: expected array of strings")
            if "title_sec" in rhythm:
                _check_num_bounds(errors, "rhythm.title_sec", rhythm["title_sec"], min_val=0.0)
            if "section_overrides" in rhythm:
                so = rhythm["section_overrides"]
                if not isinstance(so, dict):
                    errors.append("rhythm.section_overrides: expected object")
                else:
                    for sec_name, sec_cfg in so.items():
                        if str(sec_name).startswith("_"):
                            continue
                        sp = f"rhythm.section_overrides.{sec_name}"
                        if not isinstance(sec_cfg, dict):
                            errors.append(f"{sp}: expected object")
                            continue
                        for bk in ("fx_enabled", "sfx_enabled", "keyword_enabled", "scripture_enabled"):
                            if bk in sec_cfg and not isinstance(sec_cfg[bk], bool):
                                errors.append(f"{sp}.{bk}: expected boolean")
                        for ik in ("fx_max_per_window", "hook_max_fx", "hit_big_max_count", "hit_epic_max_count", "max_keywords_per_cue"):
                            if ik in sec_cfg:
                                _check_num_bounds(errors, f"{sp}.{ik}", sec_cfg[ik], is_int=True, min_val=0)
                        for nk in ("fx_window_sec", "hook_window_sec", "sfx_min_gap_sec", "scripture_min_gap_sec", "bgm_lift_db", "lift_in_prayer_or_card_db"):
                            if nk in sec_cfg:
                                _check_num_bounds(errors, f"{sp}.{nk}", sec_cfg[nk], min_val=0.0)
                        if "sfx_avg_interval_sec" in sec_cfg:
                            _check_num_bounds(errors, f"{sp}.sfx_avg_interval_sec", sec_cfg["sfx_avg_interval_sec"], excl_min=0.0)
                        if "keyword_ratio" in sec_cfg:
                            _check_num_bounds(errors, f"{sp}.keyword_ratio", sec_cfg["keyword_ratio"], min_val=0.0, max_val=1.0)
                        for dk in ("bgm_relative_db", "relative_db"):
                            if dk in sec_cfg:
                                _check_num_bounds(errors, f"{sp}.{dk}", sec_cfg[dk], min_val=-96.0, max_val=0.0)

    return len(errors) == 0, errors


def validate_all_templates(
    templates_dir: Path | None = None,
    schema_path: Path | None = None,
) -> tuple[bool, list[str], list[str]]:
    """Validate `registry.json`, every enabled registered template, and `_template_skeleton/template.json`.

    Returns `(ok, errors, checked)`.
    """
    tdir = Path(templates_dir) if templates_dir is not None else DEFAULT_TEMPLATES_DIR
    spath = Path(schema_path) if schema_path is not None else DEFAULT_SCHEMA_PATH
    errors: list[str] = []
    checked: list[str] = []

    if not spath.is_file():
        errors.append(f"Schema file not found: {spath}")
        return False, errors, checked
    try:
        _read_json_dict(spath)
    except Exception as exc:
        errors.append(f"Invalid schema JSON {spath}: {exc}")
        return False, errors, checked

    reg_path = tdir / "registry.json"
    if not reg_path.is_file():
        errors.append(f"Missing registry.json: {reg_path}")
    else:
        try:
            reg = _read_json_dict(reg_path)
            checked.append("registry.json")
            if not isinstance(reg.get("schema_version"), str) or not str(reg.get("schema_version")).strip():
                errors.append("registry.json: missing or invalid schema_version")
            default_id = str(reg.get("default_template", "")).strip()
            if not default_id:
                errors.append("registry.json: missing default_template")
            entries = reg.get("templates")
            if not isinstance(entries, list) or len(entries) == 0:
                errors.append("registry.json: templates must be a non-empty array")
            else:
                seen_ids: set[str] = set()
                enabled_ids: set[str] = set()
                for idx, item in enumerate(entries):
                    if not isinstance(item, dict):
                        errors.append(f"registry.json templates[{idx}]: expected object")
                        continue
                    tid = str(item.get("id", "")).strip()
                    folder = str(item.get("folder", "")).strip()
                    tname = str(item.get("name", "")).strip()
                    if not tid or not folder or not tname:
                        errors.append(f"registry.json templates[{idx}]: id, name, folder must be non-empty strings")
                        continue
                    if tid in seen_ids:
                        errors.append(f"registry.json: duplicate template id {tid!r}")
                        continue
                    seen_ids.add(tid)
                    enabled_val = item.get("enabled", True)
                    if not isinstance(enabled_val, bool):
                        errors.append(f"registry.json {tid}: enabled must be boolean")
                        continue
                    if not enabled_val:
                        continue
                    enabled_ids.add(tid)
                    tp = tdir / folder / "template.json"
                    if not tp.is_file():
                        errors.append(f"{tid}: missing template file {tp}")
                        continue
                    try:
                        tpl_data = _read_json_dict(tp)
                    except Exception as exc:
                        errors.append(f"{tid}: invalid JSON in {tp}: {exc}")
                        continue
                    if tpl_data.get("template_id") != tid:
                        errors.append(f"{tid}: template_id={tpl_data.get('template_id')!r} mismatches registry id {tid!r}")
                    ok_t, errs_t = validate_template_dict(tpl_data, schema_path=spath)
                    checked.append(f"{tid} ({folder})")
                    if not ok_t:
                        errors.extend(f"{tid}: {e}" for e in errs_t)
                if default_id and default_id not in enabled_ids:
                    errors.append(f"registry.json: default_template {default_id!r} is not an enabled template")
        except Exception as exc:
            errors.append(f"registry.json: failed to parse ({exc})")

    skel_path = tdir / "_template_skeleton" / "template.json"
    if not skel_path.is_file():
        errors.append(f"_template_skeleton: missing {skel_path}")
    else:
        try:
            skel_data = _read_json_dict(skel_path)
            ok_s, errs_s = validate_template_dict(skel_data, schema_path=spath)
            checked.append("_template_skeleton")
            if not ok_s:
                errors.extend(f"_template_skeleton: {e}" for e in errs_s)
        except Exception as exc:
            errors.append(f"_template_skeleton: invalid JSON ({exc})")

    return len(errors) == 0, errors, checked


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Rhythm template loader, resolver, and validator (rhythm_template/2.0)")
    ap.add_argument("--templates-dir", default=str(DEFAULT_TEMPLATES_DIR), help="Path to templates/rhythm_fx directory")
    ap.add_argument("--schema", default=str(DEFAULT_SCHEMA_PATH), help="Path to rhythm_template.schema.json")
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--check-all", action="store_true", help="Validate registry.json, enabled templates, and _template_skeleton")
    group.add_argument("--validate", default="", metavar="PATH", help="Validate a single template JSON file")
    group.add_argument("--show", default="", metavar="TEMPLATE_ID", help="Load and print resolved rhythm config for template ID/path")
    args = ap.parse_args(argv)

    tdir = Path(args.templates_dir)
    spath = Path(args.schema)

    if args.check_all:
        ok, errors, checked = validate_all_templates(tdir, spath)
        if ok:
            print(f"ALL_TEMPLATES_VALID: checked={len(checked)} ({', '.join(checked)})")
            return 0
        print("TEMPLATES_INVALID:")
        for err in errors:
            print(f"  - {err}")
        return 1

    if args.validate:
        target = Path(args.validate)
        if not target.is_file():
            print(f"TEMPLATE_INVALID: file not found: {target}")
            return 1
        try:
            data = _read_json_dict(target)
        except Exception as exc:
            print(f"TEMPLATE_INVALID: invalid JSON in {target}: {exc}")
            return 1
        ok, errors = validate_template_dict(data, schema_path=spath)
        if ok:
            print(f"TEMPLATE_VALID: {target} (template_id={data.get('template_id')})")
            return 0
        print(f"TEMPLATE_INVALID: {target}")
        for err in errors:
            print(f"  - {err}")
        return 1

    if args.show:
        try:
            tpl = load_template(args.show, tdir, required=True)
        except FileNotFoundError as exc:
            print(f"TEMPLATE_NOT_FOUND: {exc}", file=sys.stderr)
            return 1
        resolved = resolve_rhythm_config(tpl)
        out_payload = {
            "template_id": (tpl or {}).get("template_id"),
            "name": (tpl or {}).get("name"),
            "version": (tpl or {}).get("version"),
            "schema": (tpl or {}).get("schema"),
            "resolved_rhythm": {
                k: (sorted(v) if isinstance(v, set) else v)
                for k, v in resolved.items()
            },
        }
        print(json.dumps(out_payload, ensure_ascii=False, indent=2))
        return 0

    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
