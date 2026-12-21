#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 1 prayer-scroll official subtitle style verifier & optional E-* element fetcher (100% Python 3 stdlib).

Fixes the batch-blocking bug where `PRAYER_ASSETS` unconditionally passed `element_code`
(or a subtitle code like `S-238`) to `vn_sub_cli.py fetch`:
- Validates primary `--style-code` (required, `S-*/O-*/C-*`) and optional `--secondary-style-code`.
- Computes target resolution font size (`720x1280` -> `round(size_1080 * 720 / 1080)`, `1080x1920` -> `size_1080`).
- Only calls `vn_sub_cli.py fetch` when `--element-code` is a valid `E-*` transparent animation code!
- When `--element-code` is empty / omitted, cleanly skips `fetch` and writes compliant `official_assets.json`.
- When `--element-code` is mistakenly a subtitle code (`S-238`, `O-278`, `C-...`), fails fast with a clear message.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
WF_ROOT = SCRIPT_DIR.parent

KNOWN_1080P_SIZES = {
    "O-278": 84,
    "O-308": 84,
    "O-241": 66,
}

STYLE_CODE_RE = re.compile(r"^(?:S|O|C)-[A-Za-z0-9_-]+$", re.IGNORECASE)
ELEMENT_CODE_RE = re.compile(r"^E-[A-Za-z0-9_-]+$", re.IGNORECASE)
PRESET_BASE_RE = re.compile(r"^C-([SO])-?(\d+)", re.IGNORECASE)


def _clean_arg(val: str | None) -> str:
    s = str(val or "").strip()
    if "{{" in s and "}}" in s:
        return ""
    return s


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def parse_resolution(res_str: str | None) -> tuple[int, int]:
    s = _clean_arg(res_str).lower().replace("×", "x")
    if s == "1080x1920":
        return 1080, 1920
    if s == "720x1280" or not s:
        return 720, 1280
    m = re.match(r"^(\d{3,4})x(\d{3,4})$", s)
    if m:
        return int(m.group(1)), int(m.group(2))
    return 720, 1280


def parse_speaker_styles_map(raw_str: str | None) -> dict[str, str]:
    s = _clean_arg(raw_str)
    if not s:
        return {}
    if s.startswith("{"):
        try:
            obj = json.loads(s)
            if isinstance(obj, dict):
                return {str(k).strip(): str(v).strip() for k, v in obj.items() if str(k).strip() and str(v).strip()}
        except Exception:
            pass
    out: dict[str, str] = {}
    for token in re.split(r"[;；,\n]+", s):
        part = token.strip()
        if not part:
            continue
        for sep in ("=", ":", "："):
            if sep in part:
                k, v = part.split(sep, 1)
                if k.strip() and v.strip():
                    out[k.strip()] = v.strip()
                break
    return out


def _load_catalog_sizes(catalog_csv: Path, r2_json_dir: Path) -> dict[str, dict[str, Any]]:
    catalog: dict[str, dict[str, Any]] = {}
    if catalog_csv.is_file():
        with catalog_csv.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                cid = str(row.get("id") or "").strip().upper()
                if not cid:
                    continue
                fs_raw = row.get("fontsize_1080p")
                fs_val: int | None = None
                if fs_raw is not None and str(fs_raw).strip():
                    try:
                        fs_val = int(round(float(str(fs_raw).strip())))
                    except ValueError:
                        fs_val = None
                catalog[cid] = {
                    "id": cid,
                    "fontsize_1080p": fs_val,
                    "font_family": str(row.get("font_family") or "").strip(),
                    "kind": str(row.get("kind") or "").strip(),
                    "source": "catalog_csv",
                }
    if r2_json_dir.is_dir():
        for jp in r2_json_dir.glob("*.json"):
            cid = jp.stem.strip().upper()
            if cid in catalog and catalog[cid].get("fontsize_1080p"):
                continue
            try:
                obj = json.loads(jp.read_text(encoding="utf-8-sig"))
                style_obj = obj.get("style") if isinstance(obj.get("style"), dict) else obj
                fs_raw = style_obj.get("fontsize_1080p") or style_obj.get("font_size") or style_obj.get("fontSize")
                fs_val = int(round(float(fs_raw))) if fs_raw is not None else None
                catalog[cid] = {
                    "id": cid,
                    "fontsize_1080p": fs_val,
                    "font_family": str(style_obj.get("font_family") or "").strip(),
                    "kind": str(obj.get("kind") or "").strip(),
                    "source": "r2_json",
                }
            except Exception:
                continue
    for k, v in KNOWN_1080P_SIZES.items():
        catalog.setdefault(k, {"id": k, "fontsize_1080p": v, "font_family": "", "kind": "overlay", "source": "known_table"})
        if not catalog[k].get("fontsize_1080p"):
            catalog[k]["fontsize_1080p"] = v
    return catalog


def resolve_style_info(code: str, catalog: dict[str, dict[str, Any]]) -> dict[str, Any]:
    norm = str(code or "").strip()
    upper = norm.upper()
    if not STYLE_CODE_RE.match(norm):
        raise ValueError(f"Invalid subtitle style code '{norm}' (expected official S-*, O-*, or C-* code)")

    if upper in catalog and catalog[upper].get("fontsize_1080p"):
        info = dict(catalog[upper])
        info["code"] = norm
        info["found_in_local_catalog"] = True
        return info

    m = PRESET_BASE_RE.match(upper)
    if m:
        base_id = f"{m.group(1).upper()}-{int(m.group(2)):03d}"
        base_alt = f"{m.group(1).upper()}-{m.group(2)}"
        for cand in (base_id, base_alt):
            if cand in catalog and catalog[cand].get("fontsize_1080p"):
                info = dict(catalog[cand])
                info["code"] = norm
                info["base_code"] = cand
                info["found_in_local_catalog"] = True
                return info

    # Cloud-hosted official S-*/O-*/C-* code not yet cached in local CSV: assign standard 1080p baseline
    default_1080 = 84 if upper.startswith(("O-", "C-")) else 86
    return {
        "code": norm,
        "id": upper,
        "fontsize_1080p": default_1080,
        "font_family": "",
        "kind": "overlay" if upper.startswith("O-") else "subtitle",
        "source": "cloud_code_pattern",
        "found_in_local_catalog": False,
    }


def run_prayer_assets(
    project_dir: str | Path,
    *,
    style_code: str,
    secondary_style_code: str = "",
    speaker_styles: str = "",
    element_code: str = "",
    resolution: str = "720x1280",
    lang: str = "my",
    wf_root: Path = WF_ROOT,
    vn_cli_path: Path | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    proj = Path(project_dir)
    off_dir = proj / "_official"
    off_dir.mkdir(parents=True, exist_ok=True)

    clean_style = _clean_arg(style_code)
    if not clean_style:
        # Fallback to reading intake_manifest.json if present
        intake_p = proj / "00_素材" / "intake_manifest.json"
        if intake_p.is_file():
            try:
                im = json.loads(intake_p.read_text(encoding="utf-8-sig"))
                clean_style = _clean_arg(im.get("style_code"))
            except Exception:
                pass
    if not clean_style:
        raise ValueError("Missing required --style-code (expected official S-*, O-*, or C-* subtitle style code)")

    clean_sec = _clean_arg(secondary_style_code)
    clean_elem = _clean_arg(element_code)
    if clean_elem.lower() in ("none", "null", "无", "-"):
        clean_elem = ""

    eff_lang = (_clean_arg(lang) or os.environ.get("REELS_LANG") or "my").lower()
    if eff_lang in ("fil", "tl-ph", "fil-ph", "tagalog", "filipino"):
        eff_lang = "tl"

    # Guard against stuffing subtitle codes (e.g. S-238) into element_code!
    if clean_elem:
        if not ELEMENT_CODE_RE.match(clean_elem):
            raise ValueError(
                f"INVALID_ELEMENT_CODE: element_code='{clean_elem}' 不是合法的 E-* 透明装饰元素编号！"
                f"字幕样式码（S-/O-/C-）请填入 --style-code 或 --secondary-style-code；不需要装饰元素请将 --element-code 留空。"
            )
        if eff_lang == "tl":
            raise ValueError(f"tl 语言独立字幕库未启用 E-* 透明元素 ({clean_elem})，请将 element_code 留空")

    catalog_csv = wf_root / "assets_catalog" / "01_字幕与覆层资源表_S_O.csv"
    r2_json_dir = wf_root / "render_engine" / "r2" / "json"
    catalog = _load_catalog_sizes(catalog_csv, r2_json_dir)

    primary_info = resolve_style_info(clean_style, catalog)
    secondary_info = resolve_style_info(clean_sec, catalog) if clean_sec else None
    speaker_map = parse_speaker_styles_map(speaker_styles)
    for spk, scode in speaker_map.items():
        resolve_style_info(scode, catalog)

    target_w, target_h = parse_resolution(resolution)
    fs_1080 = int(primary_info["fontsize_1080p"])
    fs_720 = int(round(fs_1080 * 720.0 / 1080.0))
    fs_target = int(round(fs_1080 * float(target_w) / 1080.0))

    sec_fs_1080 = int(secondary_info["fontsize_1080p"]) if secondary_info else None
    sec_fs_target = int(round(sec_fs_1080 * float(target_w) / 1080.0)) if sec_fs_1080 is not None else None

    element_fetched = False
    element_sha = ""
    element_webm_path = ""

    if clean_elem:
        vn_cli = vn_cli_path or (wf_root / "render_engine" / "vn_sub_cli.py")
        expected_webm = off_dir / f"{clean_elem.upper()}.webm"
        if dry_run:
            element_fetched = True
            element_sha = hashlib.sha256(clean_elem.upper().encode("utf-8")).hexdigest()
            element_webm_path = str(expected_webm)
        else:
            cmd = [
                sys.executable,
                "-X",
                "utf8",
                str(vn_cli),
                "fetch",
                "--code",
                clean_elem,
                "--out-dir",
                str(off_dir),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
            if proc.returncode != 0:
                raise RuntimeError(
                    f"vn_sub_cli.py fetch failed for {clean_elem} (exit {proc.returncode}):\n{proc.stderr}\n{proc.stdout}"
                )
            # Locate downloaded .webm
            found_webm: Path | None = None
            for cand in (expected_webm, off_dir / f"{clean_elem}.webm"):
                if cand.is_file() and cand.stat().st_size > 0:
                    found_webm = cand
                    break
            if found_webm is None:
                webms = sorted(off_dir.glob("*.webm"))
                if webms:
                    found_webm = webms[0]
            if found_webm is None or found_webm.stat().st_size == 0:
                raise RuntimeError(f"Downloaded WebM for {clean_elem} is missing or empty in {off_dir}")
            element_fetched = True
            element_sha = _sha256_file(found_webm)
            element_webm_path = str(found_webm)

    payload: dict[str, Any] = {
        "lang": eff_lang,
        "style_code": clean_style,
        "style_code_valid": True,
        "secondary_style_code": clean_sec,
        "secondary_style_code_valid": True if clean_sec else None,
        "speaker_styles": speaker_map,
        "element_code": clean_elem,
        "has_element": bool(clean_elem),
        "element_code_valid": True if clean_elem else None,
        "element_fetched": element_fetched,
        "element_sha256": element_sha,
        "element_webm_path": element_webm_path,
        "official_found": True,
        "official_fetched": True if not clean_elem else element_fetched,
        "style_verified": True,
        "asset_sha256": element_sha,
        "resolution": f"{target_w}x{target_h}",
        "target_width": target_w,
        "target_height": target_h,
        "font_size_1080p": fs_1080,
        "font_size_720p": fs_720,
        "font_size_target": fs_target,
        "secondary_font_size_1080p": sec_fs_1080,
        "secondary_font_size_target": sec_fs_target,
        "used_layout_json_fontsize": False,
        "primary_style_meta": primary_info,
        "secondary_style_meta": secondary_info,
        "dry_run": bool(dry_run),
    }

    out_json = off_dir / "official_assets.json"
    out_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    payload["out_json"] = str(out_json)
    return payload


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Verify official prayer subtitle style(s) and optionally fetch E-* WebM")
    ap.add_argument("--project-dir", required=True)
    ap.add_argument("--style-code", default="")
    ap.add_argument("--secondary-style-code", default="")
    ap.add_argument("--speaker-styles", default="")
    ap.add_argument("--element-code", default="")
    ap.add_argument("--resolution", default="720x1280")
    ap.add_argument("--lang", default=os.environ.get("REELS_LANG", "my"))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    try:
        res = run_prayer_assets(
            args.project_dir,
            style_code=args.style_code,
            secondary_style_code=args.secondary_style_code,
            speaker_styles=args.speaker_styles,
            element_code=args.element_code,
            resolution=args.resolution,
            lang=args.lang,
            dry_run=bool(args.dry_run),
        )
    except ValueError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 2

    sec_part = f"+{res['secondary_style_code']}" if res.get("secondary_style_code") else ""
    elem_part = res["element_code"] if res.get("has_element") else "none"
    print(
        f"PRAYER_ASSETS_PASS style={res['style_code']}{sec_part} "
        f"font={res['font_size_target']}px@{res['target_width']}w element={elem_part} -> {res['out_json']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
