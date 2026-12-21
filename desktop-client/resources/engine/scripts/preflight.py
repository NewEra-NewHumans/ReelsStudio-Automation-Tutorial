#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Project intake preflight gate (W11 · 立项预检脚本).

Checks all 5 mandatory gates before A1/A2/B/C start, writes `00_预检报告.md`, and stops on any failure:
1. Media probe & multi-clip order basis (E6, E15, E18, E32) -> exit 2 if order awaits user confirmation.
2. Assets & fonts (E4 placeholder ban, banned BGM ban, #18 watermark BG ban, mm_text_render + render_engine fonts).
3. Delivery form consistency with line (`koubo` = 合成成片 vs `zimeiti` = 七轨+单件, E33 + demand sheet parser).
4. Rules & workflow version checklist (VERSION.json SHA-256, 23-codepoint linebreak E16/E17, koubo eye-state E26/E27/E31, fixed path E5).
5. Google Drive target folder existence check (strictly read-only — NEVER creates folders).

Exit codes:
- 0: PASS (all checks green)
- 1: FAIL (one or more hard gates failed; pipeline MUST stop)
- 2: PENDING_USER_CONFIRM (multi-clip order requires explicit user confirmation via --order / --order-confirmed)
"""
from __future__ import annotations

import argparse
from contextlib import nullcontext
import csv
from datetime import datetime
import json
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from typing import Any
import xml.etree.ElementTree as ET
import zipfile

_SCRIPT_DIR = Path(__file__).resolve().parent
_WF_ROOT = _SCRIPT_DIR.parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from burmese_linebreak import MAX_BURMESE_CODEPOINTS  # noqa: E402
from build_sfx_catalog import probe_audio_info  # noqa: E402
from compile_setting_from_b3 import compute_base_scale  # noqa: E402
from generate_version import verify_version_manifest  # noqa: E402
from kb_assemble import (  # noqa: E402
    VIDEO_EXTS,
    _load_order_names,
    detect_unsafe_auto_order,
    discover_clips,
    probe_clip,
    sort_discovered_clips,
)
from mm_text_render import (  # noqa: E402
    BURMESE_FONT_BLACKLIST_RE,
    load_font_config,
    resolve_font,
)
from stage_timer import stage  # noqa: E402

PLACEHOLDER_TOKENS = ("placeholder", "standin", "synth_", "dummy")
BANNED_BGM_TOKENS = ("感恩与喜乐 version 2",)
WATERMARK_BG_TOKENS = ("18 dreamina", "dreamina-2025-10-14-5742")
AUDIO_EXTS = {".mp3", ".wav", ".aiff", ".aif", ".m4a", ".aac", ".flac", ".ogg"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
FONT_EXTS = {".ttf", ".otf", ".ttc", ".woff2"}
DEFAULT_FIXED_MEDIA_DIR = "C:\\Users\\Clara\\Desktop\\视频\\02_自媒体剪辑\\"

EYES_CLOSED_CONTRADICTIONS = (
    "睁眼",
    "睜眼",
    "缓缓睁开",
    "緩緩睜開",
    "睁开双眼",
    "睜開雙眼",
    "抬起目光",
    "看向镜头",
    "看向鏡頭",
    "直视镜头",
    "直視鏡頭",
    "看着镜头",
    "看著鏡頭",
    "open eyes",
    "opens eyes",
)

DELIVERY_CANONICAL = {
    "koubo": "合成成片（运镜/闪白/右下角AI水印/音效/BGM/字幕全烧入原生分辨率成片 + 伴随时间线 XML，口播需经 #/review 网页听审音轨核对）",
    "zimeiti": "七轨 + 单件（7 轨 FCP7 XML + 绿背字幕 + 经文卡 + .setting + 编辑分镜表 + 素材包 zip，走达芬奇人工核对）",
}

_XLSX_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
_DRIVE_URL_RE = re.compile(r"(?:/folders/|id=)([A-Za-z0-9_-]{10,})")
_DRIVE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{10,}$")
_ABS_PATH_RE = re.compile(r"^(?:[A-Za-z]:[/\\]|\\\\|/)")


def _has_placeholder(path_or_name: str | Path) -> bool:
    low = Path(path_or_name).name.lower()
    return any(tok in low for tok in PLACEHOLDER_TOKENS)


def _normalize_line(raw: str | None) -> str:
    s = str(raw or "").strip().lower()
    if not s:
        return ""
    if s in {"koubo", "kb", "flow", "flowai", "口播", "口播线", "flow_ai", "00b"}:
        return "koubo"
    if s in {"zimeiti", "zm", "live", "自媒体", "自媒体线", "真人", "真人线", "00a"}:
        return "zimeiti"
    if "口播" in s or "flow" in s or "00b" in s:
        return "koubo"
    if "自媒体" in s or "真人" in s or "00a" in s:
        return "zimeiti"
    raise ValueError(f"Unsupported workflow line {raw!r}; expected 'zimeiti' or 'koubo'")


def _col_letters_to_idx(cell_ref: str) -> int:
    """Convert an Excel cell reference like 'G2' or 'AA15' to a 0-based column index."""
    letters = "".join(ch for ch in str(cell_ref) if ch.isalpha()).upper()
    if not letters:
        return -1
    idx = 0
    for ch in letters:
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


def _read_xlsx_sparse_sheets(xlsx_path: Path) -> dict[str, list[list[str]]]:
    """Read xlsx sheets preserving empty sparse cells via XML r='ColRow' coordinates."""
    with zipfile.ZipFile(xlsx_path, "r") as zf:
        sst: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            sroot = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            sst = ["".join(t.text or "" for t in si.findall(".//m:t", _XLSX_NS)) for si in sroot.findall("m:si", _XLSX_NS)]

        wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
        rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        rel_map = {r.attrib["Id"]: r.attrib["Target"] for r in rels_root}

        sheets: dict[str, list[list[str]]] = {}
        for sh in wb_root.findall(".//m:sheets/m:sheet", _XLSX_NS):
            name = sh.attrib["name"]
            rid = next((v for k, v in sh.attrib.items() if k.endswith("}id") or k == "r:id"), None)
            if not rid or rid not in rel_map:
                continue
            target = rel_map[rid]
            xml_path = target if target.startswith("xl/") else f"xl/{target}"
            sroot = ET.fromstring(zf.read(xml_path))
            rows: list[list[str]] = []
            for row_el in sroot.findall(".//m:sheetData/m:row", _XLSX_NS):
                cells_map: dict[int, str] = {}
                next_col = 0
                for c_el in row_el.findall("m:c", _XLSX_NS):
                    ref = c_el.attrib.get("r", "")
                    col_i = _col_letters_to_idx(ref) if ref else next_col
                    if col_i < 0:
                        col_i = next_col
                    next_col = col_i + 1

                    t_attr = c_el.attrib.get("t", "")
                    if t_attr == "inlineStr":
                        txt = "".join(t.text or "" for t in c_el.findall(".//m:t", _XLSX_NS))
                    elif t_attr == "s":
                        v = c_el.findtext("m:v", default="", namespaces=_XLSX_NS)
                        txt = sst[int(v)] if v.isdigit() and int(v) < len(sst) else v
                    else:
                        txt = c_el.findtext("m:v", default="", namespaces=_XLSX_NS)
                    cells_map[col_i] = txt
                if cells_map and any(v.strip() for v in cells_map.values()):
                    max_c = max(cells_map)
                    rows.append([cells_map.get(ci, "") for ci in range(max_c + 1)])
            sheets[name] = rows
        return sheets


def _find_col(row_dict: dict[str, str], keywords: tuple[str, ...]) -> str:
    for k, v in row_dict.items():
        if any(kw in k for kw in keywords) and str(v).strip():
            return str(v).strip()
    return ""


def parse_demand_sheet(sheet_path: str | Path, video_id: str = "", line: str = "") -> dict[str, Any]:
    """Parse demand sheet (.xlsx / .csv / .tsv / .json) and extract line, video row, and delivery spec."""
    p = Path(sheet_path)
    if not p.is_file():
        raise FileNotFoundError(f"Demand sheet not found: {p}")

    eff_line = _normalize_line(line)
    vid = str(video_id or "").strip()
    suf = p.suffix.lower()

    def _row_has_payload(rd: dict[str, str]) -> bool:
        return any(str(v).strip() for k, v in rd.items() if k not in {"视频编号", "video_id"})

    matched_sheet = ""
    inferred_line = ""
    row_dict: dict[str, str] = {}

    if suf == ".xlsx":
        sheets = _read_xlsx_sparse_sheets(p)
        cand_sheets = []
        if eff_line == "zimeiti" and "00A_需求表_真人线" in sheets:
            cand_sheets = [("00A_需求表_真人线", "zimeiti")]
        elif eff_line == "koubo" and "00B_需求表_FlowAI线" in sheets:
            cand_sheets = [("00B_需求表_FlowAI线", "koubo")]
        else:
            if "00A_需求表_真人线" in sheets:
                cand_sheets.append(("00A_需求表_真人线", "zimeiti"))
            if "00B_需求表_FlowAI线" in sheets:
                cand_sheets.append(("00B_需求表_FlowAI线", "koubo"))
            if not cand_sheets:
                for sname in sheets:
                    inferred = "zimeiti" if "真人" in sname or "自媒体" in sname else ("koubo" if "Flow" in sname or "口播" in sname else "")
                    cand_sheets.append((sname, inferred))

        hits: list[tuple[str, str, dict[str, str]]] = []
        for sname, sline in cand_sheets:
            rows = sheets.get(sname) or []
            if len(rows) < 2:
                continue
            headers = [h.strip() for h in rows[0]]
            for r in rows[1:]:
                rd = {headers[i]: (r[i] if i < len(r) else "") for i in range(len(headers)) if headers[i]}
                row_vid = (rd.get("视频编号") or rd.get("video_id") or (r[0] if r else "")).strip()
                if vid and row_vid == vid:
                    hits.append((sname, sline, rd))
                    break

        if len(hits) == 1:
            matched_sheet, inferred_line, row_dict = hits[0]
        elif len(hits) > 1:
            non_empty = [h for h in hits if _row_has_payload(h[2])]
            if len(non_empty) == 1:
                matched_sheet, inferred_line, row_dict = non_empty[0]
            else:
                raise ValueError(
                    f"Ambiguous video_id {vid!r} matched multiple demand sheets {[h[0] for h in hits]}; pass --line"
                )
        elif cand_sheets and len(cand_sheets) == 1:
            matched_sheet, inferred_line = cand_sheets[0]

    elif suf in {".csv", ".tsv"}:
        delim = "\t" if suf == ".tsv" else ","
        with open(p, "r", encoding="utf-8-sig", newline="") as fh:
            records = list(csv.DictReader(fh, delimiter=delim))
        for rec in records:
            clean = {str(k).strip(): str(v or "").strip() for k, v in rec.items() if k is not None}
            row_vid = clean.get("视频编号") or clean.get("video_id") or ""
            if not vid or row_vid == vid:
                row_dict = clean
                matched_sheet = p.name
                inferred_line = _normalize_line(
                    clean.get("线别") or clean.get("line") or clean.get("需求表类型") or ""
                )
                break

    elif suf == ".json":
        raw = json.loads(p.read_text(encoding="utf-8-sig"))
        rec = None
        if isinstance(raw, list):
            for item in raw:
                if isinstance(item, dict) and (not vid or str(item.get("视频编号") or item.get("video_id") or "") == vid):
                    rec = item
                    break
        elif isinstance(raw, dict):
            if "rows" in raw and isinstance(raw["rows"], list):
                for item in raw["rows"]:
                    if isinstance(item, dict) and (not vid or str(item.get("视频编号") or item.get("video_id") or "") == vid):
                        rec = item
                        break
            else:
                rec = raw
        if rec is None:
            rec = {}
        row_dict = {str(k): str(v) for k, v in rec.items()}
        matched_sheet = p.name
        inferred_line = _normalize_line(
            rec.get("line") or rec.get("线别") or rec.get("需求表类型") or ""
        )
    else:
        raise ValueError(f"Unsupported demand sheet extension: {p.suffix}")

    delivery_spec = _find_col(row_dict, ("交付形态", "交付口径", "delivery_mode", "delivery_spec"))
    return {
        "sheet_path": str(p),
        "sheet_name": matched_sheet,
        "video_id": vid,
        "inferred_line": inferred_line,
        "delivery_spec": delivery_spec,
        "s_code": _find_col(row_dict, ("字幕编号", "s_code", "S编号")),
        "bg_link": _find_col(row_dict, ("经文卡片背景", "bg_link")),
        "o_code": _find_col(row_dict, ("经文卡片字幕", "o_code", "O编号")),
        "audio_link": _find_col(row_dict, ("音频链接", "音频文件", "音频", "audio_url", "audio_link")),
        "denoised_audio_name": _find_col(row_dict, ("降噪音频文件名", "denoised_audio_name")),
        "script_text": _find_col(row_dict, ("原文案", "文案", "script_text", "script")),
        "raw_link": _find_col(row_dict, ("原片视频", "Flow生成視頻", "口播视频", "raw_link")),
        "template_id": _find_col(row_dict, ("特效节奏模板", "template_id")),
        "drive_target": _find_col(row_dict, ("成品链接", "drive_target")),
        "row": row_dict,
    }


def check_delivery_mode(
    line: str,
    delivery_mode: str = "",
    demand_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Enforce E33 line-to-delivery contract: koubo=合成成片, zimeiti=七轨+单件."""
    eff_line = _normalize_line(line)
    if eff_line not in DELIVERY_CANONICAL:
        return {
            "status": "FAIL",
            "line": eff_line,
            "expected": "",
            "actual": str(delivery_mode or ""),
            "errors": ["无法确定制作线别（请传 --line zimeiti|koubo 或提供含线别信息的 --demand-sheet）"],
        }

    expected = DELIVERY_CANONICAL[eff_line]
    errors: list[str] = []

    if demand_info and demand_info.get("inferred_line") and demand_info["inferred_line"] != eff_line:
        errors.append(
            f"E33 线别冲突：需求表（{demand_info.get('sheet_name') or 'demand_sheet'}）指向 "
            f"{demand_info['inferred_line']!r}，与指定线别 {eff_line!r} 不符"
        )

    texts = [
        ("CLI --delivery-mode", str(delivery_mode or "").strip()),
        ("需求表交付字段", str((demand_info or {}).get("delivery_spec") or "").strip()),
    ]
    zimeiti_tokens = ("七轨", "绿背", "分开交付", "单件", "multitrack", "green_sub", "green screen")
    koubo_tokens = ("合成成片", "全烧入", "烧录成片", "burn_in", "composed_final")

    for src_label, txt in texts:
        if not txt:
            continue
        low = txt.lower()
        looks_zimeiti = any(tok in low for tok in zimeiti_tokens)
        looks_koubo = any(tok in low for tok in koubo_tokens)
        if eff_line == "koubo" and looks_zimeiti:
            errors.append(
                f"E33 交付形态冲突（{src_label}={txt!r}）：口播线必须交付「合成成片」，严禁套用七轨/绿背分开交付"
            )
        elif eff_line == "zimeiti" and looks_koubo:
            errors.append(
                f"E33 交付形态冲突（{src_label}={txt!r}）：自媒体线必须交付「七轨 + 单件」，严禁按口播合成成片覆盖"
            )

    return {
        "status": "PASS" if not errors else "FAIL",
        "line": eff_line,
        "expected": expected,
        "actual": str(delivery_mode or (demand_info or {}).get("delivery_spec") or expected),
        "errors": errors,
    }


def probe_audio_media(audio_path: str | Path) -> dict[str, Any]:
    """Probe an audio file via ffprobe, with stdlib WAV/MP3/AIFF fallback."""
    p = Path(audio_path)
    if not p.is_file():
        raise FileNotFoundError(f"Audio file not found: {p}")

    ffprobe_candidates = []
    found = shutil.which("ffprobe")
    if found:
        ffprobe_candidates.append(found)
    try:
        win_ffprobe = Path(r"C:\Users\Clara\ffmpeg\bin\ffprobe.exe")
        if win_ffprobe.is_file() and str(win_ffprobe) not in ffprobe_candidates:
            ffprobe_candidates.append(str(win_ffprobe))
    except OSError:
        pass

    last_err: str = ""
    for bin_path in ffprobe_candidates:
        try:
            proc = subprocess.run(
                [bin_path, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(p)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            if proc.returncode == 0 and proc.stdout.strip().startswith("{"):
                data = json.loads(proc.stdout)
                streams = data.get("streams") or []
                a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
                fmt = data.get("format") or {}
                dur_raw = (a_stream or {}).get("duration") or fmt.get("duration")
                dur_sec = float(dur_raw) if dur_raw not in (None, "", "N/A") else 0.0
                if a_stream is not None and dur_sec > 0:
                    return {
                        "filename": p.name,
                        "duration_sec": round(dur_sec, 4),
                        "acodec": str(a_stream.get("codec_name") or ""),
                        "sample_rate": int(float(a_stream.get("sample_rate") or 0)),
                        "channels": int(a_stream.get("channels") or 0),
                        "has_audio": True,
                        "probe_source": "ffprobe",
                    }
                last_err = "ffprobe 未检测到有效音频流或时长为 0"
            else:
                last_err = (proc.stderr or proc.stdout or "").strip()[-200:]
        except Exception as exc:
            last_err = str(exc)

    fallback = probe_audio_info(p)
    if fallback and float(fallback.get("sec") or 0) > 0:
        return {
            "filename": p.name,
            "duration_sec": round(float(fallback["sec"]), 4),
            "acodec": p.suffix.lower().lstrip("."),
            "sample_rate": int(fallback.get("sr") or 0),
            "channels": int(fallback.get("ch") or 0),
            "has_audio": True,
            "probe_source": "stdlib",
        }
    raise RuntimeError(f"无法探测音频文件 {p.name}: {last_err or '不支持或文件损坏'}")


def _parse_valley_meta(csv_path: str | Path) -> dict[str, Any]:
    """Parse valley CSV header & metadata (原视频文件名/原片总时长/原片总帧数/检测帧率)."""
    p = Path(csv_path)
    text = p.read_text(encoding="utf-8-sig")
    rows = list(csv.DictReader(text.splitlines()))
    if not rows:
        raise ValueError(f"波谷 CSV 为空: {p.name}")
    first = rows[0]
    req_cols = ("原片总时长(s)", "原片总帧数", "检测帧率(fps)", "起点秒数(s)", "终点秒数(s)", "持续时长(s)")
    missing = [c for c in req_cols if c not in first or str(first.get(c) or "").strip() == ""]
    if missing:
        raise ValueError(f"波谷 CSV ({p.name}) 缺少必需列: {', '.join(missing)}")
    return {
        "filename": p.name,
        "media_name": str(first.get("原视频文件名") or "").strip().strip('"'),
        "total_sec": float(first["原片总时长(s)"]),
        "total_frames": int(float(first["原片总帧数"])),
        "fps": int(float(first["检测帧率(fps)"])),
        "valley_count": len(rows),
    }


def _discover_zimeiti_audio_bundle(
    media_inputs: list[str | Path],
    *,
    audio_path: str | Path = "",
    valley_csv: str | Path = "",
    initial_srt: str | Path = "",
) -> tuple[list[Path], Path | None, Path | None]:
    """Find audio files, valley CSV, and initial SRT from explicit flags or 00_原片/ dirs."""
    audios: list[Path] = []
    valleys: list[Path] = []
    srts: list[Path] = []

    if audio_path:
        ap = Path(audio_path)
        if ap.is_file():
            audios.append(ap.resolve())
        elif ap.is_dir():
            audios.extend(sorted(f.resolve() for f in ap.iterdir() if f.is_file() and f.suffix.lower() in AUDIO_EXTS))

    if valley_csv:
        vp = Path(valley_csv)
        if vp.is_file():
            valleys.append(vp.resolve())

    if initial_srt:
        sp = Path(initial_srt)
        if sp.is_file():
            srts.append(sp.resolve())

    for raw_inp in media_inputs:
        p = Path(raw_inp)
        if p.is_file():
            suf = p.suffix.lower()
            if suf in AUDIO_EXTS and p.resolve() not in audios:
                audios.append(p.resolve())
            elif suf == ".csv" and p.resolve() not in valleys:
                valleys.append(p.resolve())
            elif suf == ".srt" and p.resolve() not in srts:
                srts.append(p.resolve())
        elif p.is_dir():
            for f in sorted(p.iterdir()):
                if not f.is_file():
                    continue
                suf = f.suffix.lower()
                rf = f.resolve()
                if suf in AUDIO_EXTS and rf not in audios:
                    audios.append(rf)
                elif suf == ".csv" and rf not in valleys:
                    valleys.append(rf)
                elif suf == ".srt" and rf not in srts:
                    srts.append(rf)

    picked_valley = next(
        (v for v in valleys if "波谷" in v.name or "valley" in v.name.lower()),
        valleys[0] if valleys else None,
    )
    picked_srt = next(
        (s for s in srts if "初始" in s.name or "asr" in s.name.lower() or "raw" in s.name.lower()),
        srts[0] if srts else None,
    )
    return audios, picked_valley, picked_srt


def _discover_zimeiti_script(
    media_inputs: list[str | Path],
    *,
    script_path: str | Path = "",
    project_dir: str | Path | None = None,
    demand_row: dict[str, Any] | None = None,
    allow_placeholder: bool = False,
) -> tuple[dict[str, Any] | None, list[str]]:
    """Find Burmese script text from explicit --script, 00_原片/文案.txt, or demand sheet row."""
    errs: list[str] = []
    txt_cands: list[Path] = []

    if script_path and str(script_path).strip():
        sp = Path(script_path)
        if not sp.is_file():
            errs.append(f"指定的原文案文件不存在: {sp}")
            return None, errs
        if not allow_placeholder and _has_placeholder(sp):
            errs.append(f"原文案文件名命中占位词禁止项 (E4): {sp.name}")
        content = sp.read_text(encoding="utf-8-sig").strip()
        if not content:
            errs.append(f"原文案文件为空: {sp.name}")
            return None, errs
        return {
            "source": "file",
            "filename": sp.name,
            "path": str(sp.resolve()),
            "char_count": len(content),
        }, errs

    scan_dirs: list[Path] = []
    if project_dir:
        pp = Path(project_dir)
        for sub in (pp / "00_原片", pp / "02_A字幕", pp):
            if sub.is_dir() and sub.resolve() not in scan_dirs:
                scan_dirs.append(sub.resolve())

    for raw_inp in media_inputs:
        p = Path(raw_inp)
        if p.is_file() and p.suffix.lower() == ".txt":
            rp = p.resolve()
            if rp not in txt_cands:
                txt_cands.append(rp)
        elif p.is_dir():
            rp = p.resolve()
            if rp not in scan_dirs:
                scan_dirs.insert(0, rp)

    for sdir in scan_dirs:
        for f in sorted(sdir.iterdir()):
            if not f.is_file() or f.suffix.lower() != ".txt":
                continue
            low = f.name.lower()
            if "order" in low or "prompt" in low or "readme" in low:
                continue
            rf = f.resolve()
            if rf not in txt_cands:
                txt_cands.append(rf)

    def _txt_prio(fp: Path) -> tuple[int, str]:
        low = fp.name.lower()
        if fp.name == "文案.txt":
            return (0, fp.name)
        if "文案" in fp.name or "script" in low:
            return (1, fp.name)
        return (2, fp.name)

    if txt_cands:
        txt_cands.sort(key=_txt_prio)
        picked = txt_cands[0]
        if not allow_placeholder and _has_placeholder(picked):
            errs.append(f"原文案文件名命中占位词禁止项 (E4): {picked.name}")
        content = picked.read_text(encoding="utf-8-sig").strip()
        if content:
            return {
                "source": "file",
                "filename": picked.name,
                "path": str(picked),
                "char_count": len(content),
            }, errs
        errs.append(f"原文案文件为空: {picked.name}")

    if demand_row:
        str_row = {str(k): str(v or "") for k, v in demand_row.items()}
        row_script = _find_col(str_row, ("原文案", "文案", "script_text", "script"))
        if row_script:
            return {
                "source": "demand_sheet",
                "filename": "需求表[原文案]",
                "path": "",
                "char_count": len(row_script),
            }, errs

    return None, errs


def check_media_inputs(
    media_inputs: list[str | Path],
    *,
    line: str,
    order_path: str | Path | None = None,
    order_confirmed: bool = False,
    allow_placeholder: bool = False,
    audio_path: str | Path = "",
    valley_csv: str | Path = "",
    initial_srt: str | Path = "",
    source_size: str = "1080x1920",
    script_path: str | Path = "",
    demand_row: dict[str, Any] | None = None,
    project_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Read-only probe of media inputs.

    - `zimeiti` (自媒体真人线): NEVER requires raw `.mp4` video or `初始.srt`. Validates audio file +
      valley CSV (`_波谷明细.csv`) + Burmese script (`文案.txt` / demand-sheet `原文案`);
      `初始.srt` is optional (validated if present, omitted cleanly when using direct denoised audio).
    - `koubo` (口播 Flow AI 线): probes Flow video clips / `.zip` (WxH, fps, duration, frames,
      base_scale) and enforces multi-clip ordering confirmation.
    """
    errors: list[str] = []
    warnings: list[str] = []
    discovered: list[dict[str, Any]] = []
    order_mode = "single_or_cli"

    audio_files_found: list[Path] = []
    valley_found: Path | None = None
    srt_found: Path | None = None
    if line == "zimeiti":
        audio_files_found, valley_found, srt_found = _discover_zimeiti_audio_bundle(
            media_inputs,
            audio_path=audio_path,
            valley_csv=valley_csv,
            initial_srt=initial_srt,
        )

    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        for inp_idx, raw_inp in enumerate(media_inputs):
            p = Path(raw_inp)
            if p.is_dir():
                items = discover_clips(p, extract_root=td / f"ext_{inp_idx}")
                if items:
                    order_list = _load_order_names(Path(order_path)) if order_path else None
                    ordered, omode = sort_discovered_clips(items, order_list=order_list)
                    order_mode = omode
                    discovered.extend(ordered)
            elif p.is_file():
                if p.suffix.lower() == ".zip":
                    zip_dir = td / f"zip_wrap_{inp_idx}"
                    zip_dir.mkdir(parents=True, exist_ok=True)
                    items = discover_clips(p.parent, extract_root=td / f"zext_{inp_idx}")
                    only_this = [it for it in items if it.get("zip_name") == p.name]
                    order_list = _load_order_names(Path(order_path)) if order_path else None
                    ordered, omode = sort_discovered_clips(only_this, order_list=order_list)
                    order_mode = omode
                    discovered.extend(ordered)
                elif p.suffix.lower() in VIDEO_EXTS:
                    discovered.append({
                        "path": p.resolve(),
                        "filename": p.name,
                        "origin": "cli",
                        "mtime": p.stat().st_mtime,
                        "reason": f"命令行第 {len(discovered) + 1} 个指定文件",
                    })
                elif line == "zimeiti" and p.suffix.lower() in (AUDIO_EXTS | {".csv", ".srt", ".txt"}):
                    # Valid zimeiti audio/valley/script/srt input (no raw video required)
                    continue
                else:
                    errors.append(f"原片文件格式不支持: {p.name}")
            else:
                errors.append(f"素材路径不存在: {p}")

        if order_path and len(discovered) > 1 and all(it.get("origin") == "cli" for it in discovered):
            order_list = _load_order_names(Path(order_path))
            discovered, order_mode = sort_discovered_clips(discovered, order_list=order_list)

        # Zimeiti audio + valley CSV + script (+ optional initial SRT) mode (NO raw .mp4 required)
        if line == "zimeiti" and not discovered:
            probed_audios: list[dict[str, Any]] = []
            if not audio_files_found:
                errors.append("自媒体真人线缺少音频文件（请从需求表「音频」栏下载 .wav/.mp3/.m4a 至 00_原片/ 或传 --audio；严禁向用户索要原片视频）")
            else:
                for af in audio_files_found:
                    if not allow_placeholder and _has_placeholder(af):
                        errors.append(f"音频文件名命中占位词禁止项 (E4): {af.name}")
                    try:
                        probed_audios.append(probe_audio_media(af))
                    except Exception as exc:
                        errors.append(f"音频探测失败 ({af.name}): {exc}")

            valley_meta: dict[str, Any] | None = None
            if valley_found is None:
                errors.append("自媒体真人线缺少气口波谷明细文件（_波谷明细.csv，请放至 00_原片/ 或传 --valley）")
            else:
                if not allow_placeholder and _has_placeholder(valley_found):
                    errors.append(f"波谷文件名命中占位词禁止项 (E4): {valley_found.name}")
                try:
                    valley_meta = _parse_valley_meta(valley_found)
                    if not (12 <= valley_meta["fps"] <= 120):
                        errors.append(f"波谷 CSV 检测帧率为 {valley_meta['fps']}fps，要求 12~120fps")
                    if valley_meta["total_frames"] <= 0 or valley_meta["total_sec"] <= 0:
                        errors.append("波谷 CSV 原片总帧数/总时长无效")
                except Exception as exc:
                    errors.append(str(exc))

            srt_info: dict[str, Any] | None = None
            if srt_found is not None:
                if not allow_placeholder and _has_placeholder(srt_found):
                    errors.append(f"初始字幕文件名命中占位词禁止项 (E4): {srt_found.name}")
                srt_text = srt_found.read_text(encoding="utf-8-sig").strip()
                if not srt_text:
                    errors.append(f"初始字幕文件为空: {srt_found.name}")
                else:
                    from srt_lock import parse_srt

                    try:
                        parsed_cues = parse_srt(srt_text)
                    except Exception as exc:
                        parsed_cues = []
                        errors.append(f"初始字幕文件解析失败 ({srt_found.name}): {exc}")
                    else:
                        if not parsed_cues:
                            errors.append(f"初始字幕文件格式无效或无有效字幕条: {srt_found.name}")
                        else:
                            srt_info = {
                                "filename": srt_found.name,
                                "size_bytes": srt_found.stat().st_size,
                                "cue_count": len(parsed_cues),
                            }

            script_info, script_errs = _discover_zimeiti_script(
                media_inputs,
                script_path=script_path,
                project_dir=project_dir,
                demand_row=demand_row,
                allow_placeholder=allow_placeholder,
            )
            errors.extend(script_errs)
            require_script_check = (
                srt_found is None
                or bool(script_path and str(script_path).strip())
                or project_dir is not None
                or demand_row is not None
                or any(Path(m).is_dir() for m in media_inputs)
            )
            if script_info is None and require_script_check and not script_errs:
                errors.append("自媒体真人线缺少原文案（请放至 00_原片/文案.txt、传 --script 或在需求表填写「原文案」）")

            if probed_audios and valley_meta:
                primary_audio_dur = float(probed_audios[0]["duration_sec"])
                v_sec = float(valley_meta["total_sec"])
                diff_sec = abs(primary_audio_dur - v_sec)
                if diff_sec > max(2.0, v_sec * 0.05):
                    warnings.append(
                        f"音频时长 ({primary_audio_dur:.2f}s) 与波谷 CSV 原片总时长 ({v_sec:.2f}s) 相差 {diff_sec:.2f}s，请核对音频与波谷文件是否对应同一条视频"
                    )

            zimeiti_script_text = ""
            if script_info:
                sc_p = str(script_info.get("path") or "").strip()
                if sc_p and Path(sc_p).is_file():
                    zimeiti_script_text = Path(sc_p).read_text(encoding="utf-8-sig").strip()
                elif demand_row:
                    str_row = {str(k): str(v or "") for k, v in demand_row.items()}
                    zimeiti_script_text = _find_col(str_row, ("原文案", "文案", "script_text", "script"))
            zimeiti_audio_dur = float(probed_audios[0]["duration_sec"]) if probed_audios else 0.0
            script_health = (
                check_script_and_audio_health(zimeiti_script_text, audio_duration_sec=zimeiti_audio_dur)
                if zimeiti_script_text
                else None
            )
            if script_health:
                errors.extend(script_health["errors"])
                warnings.extend(script_health["warnings"])

            try:
                bscale = compute_base_scale(source_size or "1080x1920", None)
            except Exception:
                bscale = 1.0

            total_frames = int(valley_meta["total_frames"]) if valley_meta else 0
            total_dur = (
                round(float(valley_meta["total_sec"]), 3)
                if valley_meta
                else (round(float(probed_audios[0]["duration_sec"]), 3) if probed_audios else 0.0)
            )
            return {
                "status": "FAIL" if errors else "PASS",
                "mode": "audio_valley_srt",
                "clip_count": len(probed_audios),
                "clips": [],
                "audio_files": probed_audios,
                "valley_meta": valley_meta,
                "initial_srt": srt_info,
                "script_info": script_info,
                "script_health": script_health,
                "source_size": source_size or "1080x1920",
                "base_scale": bscale,
                "total_frames": total_frames,
                "total_duration_sec": total_dur,
                "order_mode": "audio_valley_srt",
                "needs_user_confirm": False,
                "errors": errors,
                "warnings": warnings,
            }

        if not discovered:
            errors.append("未发现任何可探测的原片视频文件（E6/E15/E18）")
            return {
                "status": "FAIL",
                "mode": "video_clips",
                "clip_count": 0,
                "clips": [],
                "order_mode": order_mode,
                "needs_user_confirm": False,
                "errors": errors,
                "warnings": warnings,
            }

        probed_clips: list[dict[str, Any]] = []
        for idx, item in enumerate(discovered, 1):
            clip_p = Path(item["path"])
            if not allow_placeholder and _has_placeholder(clip_p):
                errors.append(f"原片文件名命中占位词禁止项 (E4): {clip_p.name}")
            try:
                meta = probe_clip(clip_p)
            except Exception as exc:
                errors.append(f"ffprobe 探测失败 ({item['filename']}): {exc}")
                continue
            w, h = int(meta["width"]), int(meta["height"])
            try:
                if line == "koubo":
                    bscale = compute_base_scale(f"{w}x{h}", None, target_w=w, target_h=h)
                else:
                    bscale = compute_base_scale(f"{w}x{h}", None)
            except Exception as exc:
                errors.append(f"base-scale 计算失败 ({item['filename']} {w}x{h}): {exc}")
                bscale = 1.0
            probed_clips.append({
                "index": idx,
                "filename": item["filename"],
                "origin": item["origin"],
                "reason": item["reason"],
                "width": w,
                "height": h,
                "size": f"{w}x{h}",
                "fps": meta["fps"],
                "frames": meta["frames"],
                "duration_sec": meta["duration_sec"],
                "vcodec": meta["vcodec"],
                "has_audio": meta["has_audio"],
                "base_scale": bscale,
            })

    if len(probed_clips) > 1:
        ref = probed_clips[0]
        mismatches = []
        for c in probed_clips[1:]:
            if (c["width"], c["height"]) != (ref["width"], ref["height"]):
                mismatches.append(f"{c['filename']} 分辨率 {c['size']} != {ref['size']}")
            if abs(float(c["fps"]) - float(ref["fps"])) > 0.005:
                mismatches.append(f"{c['filename']} 帧率 {c['fps']} != {ref['fps']}")
        if mismatches:
            detail = "; ".join(mismatches)
            if line == "koubo":
                errors.append(f"E18 口播线多片段规格不一致（无法直接拼接）: {detail}")
            else:
                scales = ", ".join(f"{c['filename']}=base_scale:{c['base_scale']}" for c in probed_clips)
                warnings.append(f"E18 多片段规格不一致，C3 需按片段分别编译 .setting ({scales}): {detail}")

    if line == "koubo" and probed_clips:
        # Soft check: clip count vs script paragraph count mismatch warning
        kb_script_info, _ = _discover_zimeiti_script(
            media_inputs,
            script_path=script_path,
            project_dir=project_dir,
            demand_row=demand_row,
            allow_placeholder=allow_placeholder,
        )
        kb_text = ""
        if kb_script_info:
            info_path = str(kb_script_info.get("path") or "").strip()
            if info_path and Path(info_path).is_file():
                kb_text = Path(info_path).read_text(encoding="utf-8-sig").strip()
            elif demand_row:
                str_row = {str(k): str(v or "") for k, v in demand_row.items()}
                kb_text = _find_col(str_row, ("原文案", "文案", "script_text", "script"))
        kb_script_health = None
        if kb_text:
            kb_total_dur = sum(float(c.get("duration_sec") or 0.0) for c in probed_clips)
            kb_script_health = check_script_and_audio_health(kb_text, audio_duration_sec=kb_total_dur)
            errors.extend(kb_script_health["errors"])
            warnings.extend(kb_script_health["warnings"])
            try:
                from burmese_asr_check import _clean_script_paragraphs

                kb_paras = _clean_script_paragraphs(kb_text)
            except Exception:
                kb_paras = [ln.strip() for ln in kb_text.splitlines() if ln.strip()]
            if kb_paras and len(probed_clips) != len(kb_paras):
                warnings.append(
                    f"口播片段数与文案段数不一致（检测到 {len(probed_clips)} 个片段 vs 文案 {len(kb_paras)} 段，需人工确认是否缺片或存在一段多片）"
                )
        if not order_path and len(probed_clips) > 1:
            is_unsafe, unsafe_reason = detect_unsafe_auto_order(discovered)
            if is_unsafe:
                warnings.append(
                    f"口播多散片排序预警：{unsafe_reason}（进入 KB_ASSEMBLE 前将自动抽音频对照文案排 order.txt，或请提前提供 order.txt）"
                )

    needs_confirm = len(probed_clips) > 1 and not order_path and not order_confirmed
    status = "FAIL" if errors else ("PENDING_USER_CONFIRM" if needs_confirm else "PASS")
    return {
        "status": status,
        "clip_count": len(probed_clips),
        "clips": probed_clips,
        "total_frames": sum(c["frames"] for c in probed_clips),
        "total_duration_sec": round(sum(c["duration_sec"] for c in probed_clips), 3),
        "order_mode": order_mode,
        "needs_user_confirm": needs_confirm,
        "script_health": kb_script_health if line == "koubo" and probed_clips else None,
        "errors": errors,
        "warnings": warnings,
    }


def check_script_and_audio_health(
    script_text: str,
    *,
    audio_duration_sec: float = 0.0,
    lang: str = "my",
    max_exempt_codepoints: int | None = None,
) -> dict[str, Any]:
    """Phase 3.1 minute-1 health check: detect glued no-space sentences (>32 cp) & audio/script duration anomalies."""
    from burmese_linebreak import (
        MAX_BURMESE_EXEMPT_CODEPOINTS,
        count_burmese_codepoints,
        resolve_linebreak_profile,
        sanitize_burmese_raw_input,
        split_burmese_paragraph_to_atoms,
        strip_decorative_emojis,
        strip_trailing_hashtags,
    )

    prof = resolve_linebreak_profile(lang)
    eff_max = int(prof.get("max_codepoints") or 23)
    eff_limit = (
        int(max_exempt_codepoints)
        if max_exempt_codepoints is not None
        else int(prof.get("max_exempt_codepoints") or max(eff_max + 9, MAX_BURMESE_EXEMPT_CODEPOINTS))
    )
    cleaned = strip_trailing_hashtags(strip_decorative_emojis(str(script_text or "")))
    paras = [sanitize_burmese_raw_input(ln).strip() for ln in re.split(r"\r\n|\n|\r", cleaned) if ln.strip()]

    errors: list[str] = []
    warnings: list[str] = []
    glued_atoms: list[dict[str, Any]] = []
    long_word_exempt_atoms: list[dict[str, Any]] = []
    total_non_ws_cp = 0

    for p_idx, para in enumerate(paras, 1):
        # Strip bracketed stage directions (...) / （...） when counting spoken characters
        spoken_para = re.sub(r"[\(（][^)）]{1,120}[\)）]", "", para)
        total_non_ws_cp += count_burmese_codepoints(re.sub(r"\s+", "", spoken_para))
        for atom in split_burmese_paragraph_to_atoms(para, lang=lang):
            at_s = atom.strip()
            if not at_s:
                continue
            cp_len = count_burmese_codepoints(at_s)
            if eff_limit > 0 and cp_len > eff_limit:
                preview = at_s[:48] + ("…" if len(at_s) > 48 else "")
                glued_atoms.append({"paragraph": p_idx, "code_point_length": cp_len, "text": at_s})
                errors.append(
                    f"PREFLIGHT_GLUED_SENTENCE: 文案第 {p_idx} 段存在无空格超长粘连句（{cp_len} 码位 > {eff_limit} 码位真长词上限）：「{preview}」— 请立即让用户补空格/断句后再进入 A2"
                )
            elif eff_max > 0 and cp_len > eff_max:
                long_word_exempt_atoms.append({"paragraph": p_idx, "code_point_length": cp_len, "text": at_s})

    cp_per_sec: float | None = None
    if audio_duration_sec > 15.0 and total_non_ws_cp >= 80:
        cp_per_sec = round(total_non_ws_cp / float(audio_duration_sec), 2)
        if cp_per_sec > 38.0:
            warnings.append(
                f"PREFLIGHT_AUDIO_TOO_SHORT: 音字时长比例异常——音频实测 {audio_duration_sec:.1f}s vs 文案 {total_non_ws_cp} 码位（{cp_per_sec:.1f} 码位/秒，正常约 10–28 码位/秒），疑似音频缺段/漏录（如缺开头或整段），请在第 1 分钟立即核对！"
            )
        elif cp_per_sec < 4.5:
            warnings.append(
                f"PREFLIGHT_AUDIO_TOO_LONG: 音字时长比例异常——音频实测 {audio_duration_sec:.1f}s vs 文案 {total_non_ws_cp} 码位（{cp_per_sec:.1f} 码位/秒，正常约 10–28 码位/秒），疑似错挂他片音轨或音频过长，请在第 1 分钟立即核对！"
            )

    return {
        "status": "FAIL" if errors else ("WARN" if warnings else "PASS"),
        "lang": prof.get("code", "my"),
        "max_exempt_codepoints": eff_limit,
        "paragraph_count": len(paras),
        "total_non_ws_codepoints": total_non_ws_cp,
        "audio_duration_sec": round(float(audio_duration_sec or 0.0), 3),
        "cp_per_sec": cp_per_sec,
        "glued_atoms": glued_atoms,
        "long_word_exempt_atoms": long_word_exempt_atoms,
        "errors": errors,
        "warnings": warnings,
    }


def _collect_files_by_ext(target: str | Path, valid_exts: set[str]) -> list[Path]:
    p = Path(target)
    if p.is_file():
        return [p]
    if p.is_dir():
        return sorted(f for f in p.iterdir() if f.is_file() and f.suffix.lower() in valid_exts)
    return []


def check_assets(
    *,
    wf_root: Path,
    line: str,
    bgm_path: str | Path = "",
    sfx_target: str | Path = "",
    scripture_bg_target: str | Path = "",
    require_scripture_bg: bool | None = None,
    allow_placeholder: bool = False,
) -> dict[str, Any]:
    """Validate formal BGM, SFX, scripture background (line-aware), and bundled/system fonts (E4)."""
    errors: list[str] = []
    warnings: list[str] = []

    # 1. BGM
    bgm_files = _collect_files_by_ext(bgm_path, AUDIO_EXTS) if bgm_path else []
    if not bgm_path:
        errors.append("缺少正式 BGM 输入（请指定 --bgm 或项目 05_C素材/BGM）")
    elif not bgm_files:
        errors.append(f"BGM 路径不存在或未找到有效音频文件: {bgm_path}")
    else:
        for fp in bgm_files:
            low = fp.name.lower()
            if not allow_placeholder and _has_placeholder(fp):
                errors.append(f"E4 禁止占位/合成 BGM 文件名: {fp.name}")
            if any(b in low for b in BANNED_BGM_TOKENS):
                errors.append(f"命中禁用 BGM 曲目: {fp.name}")

    # 2. SFX
    sfx_files = _collect_files_by_ext(sfx_target, AUDIO_EXTS) if sfx_target else []
    if not sfx_target:
        errors.append("缺少正式音效目录/文件（请指定 --sfx-dir 或项目 05_C素材/音效）")
    elif not sfx_files:
        errors.append(f"音效路径不存在或未找到有效音频文件: {sfx_target}")
    else:
        for fp in sfx_files:
            if not allow_placeholder and _has_placeholder(fp):
                errors.append(f"E4 禁止占位/合成音效文件名: {fp.name}")

    # 3. Scripture BG
    need_bg = (line == "zimeiti") if require_scripture_bg is None else bool(require_scripture_bg)
    bg_files = _collect_files_by_ext(scripture_bg_target, IMAGE_EXTS) if scripture_bg_target else []
    if need_bg:
        if not scripture_bg_target:
            errors.append("自媒体线缺少经文卡底图（请指定 --scripture-bg，默认选用定版 #23）")
        elif not bg_files:
            errors.append(f"经文底图路径不存在或非有效图片: {scripture_bg_target}")
    elif scripture_bg_target and not bg_files:
        errors.append(f"指定的经文底图无效: {scripture_bg_target}")

    for fp in bg_files:
        low = fp.name.lower()
        if not allow_placeholder and _has_placeholder(fp):
            errors.append(f"E4 禁止占位经文底图文件名: {fp.name}")
        if any(w in low for w in WATERMARK_BG_TOKENS):
            errors.append(f"禁止默认选用带 Dreamina 水印底图 (#18): {fp.name}")

    # 4. Fonts (mm_text_render roles + render_engine/fonts)
    cfg = load_font_config(wf_root)
    resolved_fonts: dict[str, str | None] = {}
    missing_roles: list[str] = []
    for role in cfg.get("roles", {}):
        fp = resolve_font(role, wf_root=wf_root, required=False)
        if fp is not None and role.startswith("myanmar_") and BURMESE_FONT_BLACKLIST_RE.search(fp.stem):
            errors.append(f"字体角色 {role} 命中 Zawgyi 黑名单: {fp.name}")
            fp = None
        resolved_fonts[role] = str(fp) if fp else None
        if fp is None and role != "emoji":
            missing_roles.append(role)
    if missing_roles:
        errors.append(f"mm_text_render 字体缺失角色: {missing_roles}")

    re_fonts_dir = wf_root / "render_engine" / "fonts"
    re_font_count = (
        sum(1 for f in re_fonts_dir.iterdir() if f.is_file() and f.suffix.lower() in FONT_EXTS)
        if re_fonts_dir.is_dir()
        else 0
    )
    if re_font_count == 0:
        errors.append(f"render_engine/fonts 字体目录缺失或为空: {re_fonts_dir}")

    return {
        "status": "PASS" if not errors else "FAIL",
        "bgm_files": [p.name for p in bgm_files],
        "sfx_count": len(sfx_files),
        "sfx_files": [p.name for p in sfx_files[:10]],
        "scripture_bg_files": [p.name for p in bg_files],
        "scripture_bg_required": need_bg,
        "fonts_resolved": len([v for v in resolved_fonts.values() if v]),
        "fonts_missing": missing_roles,
        "render_engine_fonts_count": re_font_count,
        "errors": errors,
        "warnings": warnings,
    }


EYES_CLOSED_NEGATIONS = (
    "绝不",
    "絕不",
    "不要",
    "切勿",
    "不可",
    "禁止",
    "严禁",
    "嚴禁",
    "切忌",
    "并未",
    "並未",
    "没有",
    "沒有",
    "never ",
    "do not ",
    "don't ",
    "cannot ",
    "not ",
    "no ",
    "without ",
    "不",
    "未",
    "无",
    "無",
    "没",
    "沒",
)


def _find_unnegated_eye_contradictions(text: str) -> list[str]:
    """Return eye-opening phrases that are NOT immediately preceded by a negation token."""
    low = text.lower()
    hits: list[str] = []
    for kw in EYES_CLOSED_CONTRADICTIONS:
        kw_low = kw.lower()
        start = 0
        while True:
            pos = low.find(kw_low, start)
            if pos < 0:
                break
            prefix = low[max(0, pos - 10) : pos]
            if not any(prefix.rstrip().endswith(neg.rstrip()) or prefix.endswith(neg) for neg in EYES_CLOSED_NEGATIONS):
                hits.append(kw)
                break
            start = pos + len(kw_low)
    return hits


def check_eye_state_prompt(
    *,
    line: str,
    eye_state: str = "",
    prompt_file: str | Path | None = None,
    prompt_text: str = "",
) -> dict[str, Any]:
    """Validate koubo Flow prompt eye consistency against E26/E27/E31 rule."""
    eff_eye = (eye_state or ("closed" if line == "koubo" else "n/a")).strip().lower()
    raw_txt = prompt_text
    prompt_src = str(prompt_file or "")
    if prompt_file:
        pf = Path(prompt_file)
        if not pf.is_file():
            return {
                "status": "FAIL",
                "eye_state": eff_eye,
                "prompt_source": prompt_src,
                "rule": "口播提示词睁/闭眼须与原图严格一致（E26/E27/E31）",
                "errors": [f"指定的 --prompt-file 不存在: {pf}"],
            }
        raw_txt = pf.read_text(encoding="utf-8-sig")

    errors: list[str] = []
    if line == "koubo" and eff_eye in {"closed", "闭眼"} and raw_txt:
        hits = _find_unnegated_eye_contradictions(raw_txt)
        if hits:
            errors.append(
                f"E26/E27 闭眼冲突：原图设定为闭眼，但提示词包含睁眼/看镜头描述 {hits}"
            )

    return {
        "status": "PASS" if not errors else "FAIL",
        "eye_state": eff_eye,
        "prompt_source": prompt_src,
        "rule": "提示词睁/闭眼须与原图 100% 一致；闭眼原图全程闭眼、不看镜头（E26/E27/E31）",
        "errors": errors,
    }


def check_rules_and_version(
    *,
    wf_root: Path,
    line: str,
    fixed_media_dir: str = DEFAULT_FIXED_MEDIA_DIR,
    check_fixed_dir_exists: bool = False,
    eye_state: str = "",
    prompt_file: str | Path | None = None,
    prompt_text: str = "",
) -> dict[str, Any]:
    """Verify workflow VERSION.json integrity, 23-char linebreak, fixed local path E5, and eye rule."""
    errors: list[str] = []

    ver_ok, ver_str, ver_drifts = verify_version_manifest(wf_root)
    if not ver_ok:
        errors.extend([f"VERSION drift: {d}" for d in ver_drifts[:10]])

    lb_ok = int(MAX_BURMESE_CODEPOINTS) == 23
    lb_boundaries = " ၊။"
    if not lb_ok:
        errors.append(
            f"E16 断行规则版本不符: MAX_BURMESE_CODEPOINTS={MAX_BURMESE_CODEPOINTS} (要求 23 码位 + 空格/၊/။ + 长单词豁免)"
        )

    eye_res = check_eye_state_prompt(
        line=line,
        eye_state=eye_state,
        prompt_file=prompt_file,
        prompt_text=prompt_text,
    )
    errors.extend(eye_res["errors"])

    fixed_str = str(fixed_media_dir or "").strip()
    if not fixed_str:
        errors.append("E5 固定素材存放路径不能为空")
    elif not _ABS_PATH_RE.match(fixed_str):
        errors.append(f"E5 固定素材存放路径必须为绝对路径，当前为: {fixed_str!r}")
    elif check_fixed_dir_exists and not Path(fixed_str).is_dir():
        errors.append(f"E5 固定素材存放路径在当前机器不存在: {fixed_str}")

    return {
        "status": "PASS" if not errors else "FAIL",
        "version": ver_str,
        "version_ok": ver_ok,
        "linebreak_limit": MAX_BURMESE_CODEPOINTS,
        "linebreak_boundaries": repr(lb_boundaries),
        "eye_rule": eye_res,
        "fixed_media_dir": fixed_str,
        "errors": errors,
    }


def _extract_drive_folder_id(target: str) -> str:
    s = str(target or "").strip()
    m = _DRIVE_URL_RE.search(s)
    if m:
        return m.group(1)
    if _DRIVE_ID_RE.match(s) and "/" not in s and "\\" not in s and ":" not in s:
        return s
    return ""


def check_drive_target(
    target: str,
    *,
    drive_verified_json: str | Path | None = None,
    drive_check_cmd: str = "",
) -> dict[str, Any]:
    """Strictly READ-ONLY check that Drive/local target folder exists (NEVER creates directories/folders)."""
    raw = str(target or "").strip()
    if not raw:
        return {
            "status": "SKIPPED",
            "mode": "deferred_to_deliver",
            "target": "",
            "folder_id": "",
            "read_only": True,
            "warnings": ["未传 --drive-target，立项预检不强制要求，留待交付阶段再建夹或上传 R2"],
            "errors": [],
        }

    folder_id = _extract_drive_folder_id(raw)
    is_url_or_id = bool(folder_id) or raw.lower().startswith(("http://", "https://"))

    # Local directory read-only check
    if not is_url_or_id:
        lp = Path(raw)
        if lp.is_dir():
            return {
                "status": "PASS",
                "mode": "local_dir",
                "target": raw,
                "folder_id": "",
                "read_only": True,
                "errors": [],
            }
        return {
            "status": "FAIL",
            "mode": "local_dir",
            "target": raw,
            "folder_id": "",
            "read_only": True,
            "errors": [f"目标文件夹不存在（严格只查不建）: {raw}"],
        }

    if not folder_id:
        return {
            "status": "FAIL",
            "mode": "drive_url",
            "target": raw,
            "folder_id": "",
            "read_only": True,
            "errors": [f"无法从 Drive 目标链接/字符串解析有效的 folder ID: {raw!r}"],
        }

    # Mode A: explicit pre-fetched Drive API metadata JSON
    if drive_verified_json:
        jp = Path(drive_verified_json)
        if not jp.is_file():
            return {
                "status": "FAIL",
                "mode": "verified_json",
                "target": raw,
                "folder_id": folder_id,
                "read_only": True,
                "errors": [f"--drive-verified-json 文件不存在: {jp}"],
            }
        data = json.loads(jp.read_text(encoding="utf-8-sig"))
        errs: list[str] = []
        if data.get("id") and str(data["id"]) != folder_id:
            errs.append(f"Drive folder ID 不匹配: JSON id={data.get('id')!r} != {folder_id!r}")
        if data.get("trashed") is True:
            errs.append(f"Drive 目标文件夹已在回收站中 (trashed=true): {folder_id}")
        mime = str(data.get("mimeType") or "")
        if mime and mime != "application/vnd.google-apps.folder":
            errs.append(f"Drive 目标不是文件夹 (mimeType={mime!r}): {folder_id}")
        if data.get("exists") is False:
            errs.append(f"Drive 目标文件夹不存在 (exists=false): {folder_id}")
        return {
            "status": "PASS" if not errs else "FAIL",
            "mode": "verified_json",
            "target": raw,
            "folder_id": folder_id,
            "folder_name": str(data.get("name") or ""),
            "read_only": True,
            "errors": errs,
        }

    # Mode B: explicit read-only CLI command template (or local gws / hatch_gws_cli)
    cmd_parts: list[str] | None = None
    mode_name = "drive_cli"
    if drive_check_cmd:
        cmd_str = drive_check_cmd.replace("{folder_id}", folder_id).replace("{target}", raw)
        cmd_parts = shlex.split(cmd_str, posix=(sys.platform != "win32"))
        mode_name = "custom_cmd"
    else:
        gws_bin = shutil.which("gws") or shutil.which("hatch_gws_cli")
        if gws_bin:
            params = json.dumps({"fileId": folder_id, "fields": "id,name,mimeType,trashed"})
            cmd_parts = [gws_bin, "drive", "files", "get", "--params", params]

    if not cmd_parts:
        return {
            "status": "FAIL",
            "mode": "unverified",
            "target": raw,
            "folder_id": folder_id,
            "read_only": True,
            "errors": [
                f"Drive 只读存在性校验未通过：未检测到 gws CLI 凭证且未传入 --drive-verified-json，无法离线确认文件夹 {folder_id} 是否存在（只查不建）"
            ],
        }

    proc = subprocess.run(cmd_parts, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        return {
            "status": "FAIL",
            "mode": mode_name,
            "target": raw,
            "folder_id": folder_id,
            "read_only": True,
            "errors": [f"Drive 只读查询命令失败 (exit {proc.returncode}): {(proc.stderr or proc.stdout).strip()[-400:]}"],
        }
    out_txt = (proc.stdout or "").strip()
    errs = []
    fname = ""
    if out_txt.startswith("{"):
        try:
            meta = json.loads(out_txt)
            fname = str(meta.get("name") or "")
            if meta.get("trashed") is True:
                errs.append(f"Drive 目标文件夹在回收站中 (trashed=true): {folder_id}")
            if meta.get("mimeType") and meta["mimeType"] != "application/vnd.google-apps.folder":
                errs.append(f"Drive 目标不是文件夹 ({meta['mimeType']}): {folder_id}")
        except json.JSONDecodeError:
            pass
    return {
        "status": "PASS" if not errs else "FAIL",
        "mode": mode_name,
        "target": raw,
        "folder_id": folder_id,
        "folder_name": fname,
        "read_only": True,
        "errors": errs,
    }


def render_preflight_report(result: dict[str, Any]) -> str:
    """Format structured preflight results into Markdown `00_预检报告.md`."""
    lines: list[str] = [
        f"# 立项预检报告 · `{result.get('video_id') or '未命名项目'}`",
        "",
        f"- 预检时间：`{result['checked_at']}`",
        f"- 制作线别：`{result['line']}`",
        f"- 总结论：**{result['overall_status']}**（退出码 `{result['exit_code']}`）",
        "",
    ]

    media = result["media"]
    if media.get("mode") == "audio_valley_srt":
        lines.extend([
            f"## 1. 音频 / 波谷 / 初始字幕检查（自媒体真人线免原片）· `{media['status']}`",
            f"- 模式：`audio_valley_srt` | 基准规格：`{media.get('source_size', '1080x1920')}` (`base_scale={media.get('base_scale', 1.0):.4f}`) | 总帧数：`{media.get('total_frames', 0)}` | 总时长：`{media.get('total_duration_sec', 0)}s`",
        ])
        if media.get("audio_files"):
            lines.extend([
                "",
                "| # | 音频文件名 | 编码 | 采样率 | 声道 | 时长(s) | 探测源 |",
                "| ---: | :--- | :--- | ---: | ---: | ---: | :--- |",
            ])
            for idx, af in enumerate(media["audio_files"], 1):
                lines.append(
                    f"| {idx} | `{af['filename']}` | {af.get('acodec', '')} | {af.get('sample_rate', 0)} | "
                    f"{af.get('channels', 0)} | {af.get('duration_sec', 0):.2f} | {af.get('probe_source', '')} |"
                )
        vm = media.get("valley_meta")
        if vm:
            lines.append(
                f"- 波谷 CSV：`{vm['filename']}`（关联原视频名 `{vm['media_name'] or '-'}` | `{vm['fps']}fps` | `{vm['total_frames']}` 帧 / `{vm['total_sec']:.2f}s` | 气口 `{vm['valley_count']}` 条）"
            )
        si = media.get("initial_srt")
        if si:
            lines.append(f"- 初始字幕：`{si['filename']}`（`{si['size_bytes']}` 字节）")
        else:
            lines.append("- 初始字幕: 免提供（将由降噪音频自动提取并与原文案双检对齐）")
        sc = media.get("script_info")
        if sc:
            lines.append(f"- 原文案：`{sc['filename']}`（`{sc['char_count']}` 字符）")
    else:
        lines.extend([
            f"## 1. 原片检查 · `{media['status']}`",
            f"- 片段数：`{media['clip_count']}` | 总帧数：`{media.get('total_frames', 0)}` | 总时长：`{media.get('total_duration_sec', 0)}s` | 排序方式：`{media.get('order_mode')}`",
        ])
        if media["clips"]:
            lines.extend([
                "",
                "| # | 文件名 | 分辨率 | 帧率 | 帧数 | 时长(s) | BaseScale | 排序依据 |",
                "| ---: | :--- | :--- | ---: | ---: | ---: | ---: | :--- |",
            ])
            for c in media["clips"]:
                lines.append(
                    f"| {c['index']} | `{c['filename']}` | {c['size']} | {c['fps']} | {c['frames']} | "
                    f"{c['duration_sec']:.2f} | {c['base_scale']:.4f} | {c['reason']} |"
                )
    if media.get("script_health"):
        sh = media["script_health"]
        rate_txt = f" | 语速比例 `{sh['cp_per_sec']} 码位/秒`" if sh.get("cp_per_sec") is not None else ""
        lines.append(
            f"- 文案与音频 60 秒体检：`{sh['status']}`（非空码位 `{sh['total_non_ws_codepoints']}`{rate_txt} | 无空格超限句 `{len(sh.get('glued_atoms') or [])}` 处 | 真长词豁免 `{len(sh.get('long_word_exempt_atoms') or [])}` 处）"
        )
    if media.get("needs_user_confirm"):
        lines.append("- ⚠️ **待用户确认片段顺序**：多片段输入未提供 `--order` / `--order-confirmed`，请核对上表顺序依据并确认后再执行 A1 拼接（E15/E32）。")
    for w in media.get("warnings", []):
        lines.append(f"- ⚠️ 警告：{w}")
    for e in media.get("errors", []):
        lines.append(f"- ❌ 失败：{e}")
    lines.append("")

    assets = result["assets"]
    lines.extend([
        f"## 2. 素材与字体检查 · `{assets['status']}`",
        f"- BGM：`{', '.join(assets['bgm_files']) or '未找到'}`",
        f"- 音效：`{assets['sfx_count']}` 个（示例：`{', '.join(assets['sfx_files']) or '无'}`）",
        f"- 经文底图（必须={assets['scripture_bg_required']}）：`{', '.join(assets['scripture_bg_files']) or '无'}`",
        f"- 字体：`mm_text_render` 已解析 `{assets['fonts_resolved']}` 角色（缺失：`{assets['fonts_missing']}`）| `render_engine/fonts` 文件数：`{assets['render_engine_fonts_count']}`",
    ])
    for e in assets.get("errors", []):
        lines.append(f"- ❌ 失败：{e}")
    lines.append("")

    dlv = result["delivery"]
    lines.extend([
        f"## 3. 交付形态与需求表检查 · `{dlv['status']}`",
        f"- 线别：`{dlv['line']}`",
        f"- 规定交付形态：{dlv['expected'] or '未知'}",
        f"- 检测口径：{dlv['actual'] or '未指定'}",
    ])
    if result.get("demand_info"):
        di = result["demand_info"]
        lines.append(f"- 需求表：`{di.get('sheet_name') or di.get('sheet_path')}`（H=`{di.get('s_code')}` / J=`{di.get('o_code')}` / L=`{di.get('template_id')}`）")
    for e in dlv.get("errors", []):
        lines.append(f"- ❌ 失败：{e}")
    lines.append("")

    rules = result["rules"]
    eye = rules["eye_rule"]
    lines.extend([
        f"## 4. 规则版本清单 · `{rules['status']}`",
        f"- 工作流版本校验：`v{rules['version']}`（`version_ok={rules['version_ok']}`）",
        f"- 缅语字幕断行规范：`<= {rules['linebreak_limit']}` 码位 + 仅在 `{rules['linebreak_boundaries']}` 断行 + 长单词豁免（E16/E17）",
        f"- 口播眼睛状态规则：`eye_state={eye['eye_state']}` — {eye['rule']}",
        f"- 固定素材存放路径（E5）：`{rules['fixed_media_dir']}`",
    ])
    for e in rules.get("errors", []):
        lines.append(f"- ❌ 失败：{e}")
    lines.append("")

    drv = result["drive"]
    lines.extend([
        f"## 5. Drive 目标文件夹存在性检查（可选 · 交付时建夹/上传）· `{drv['status']}`",
        f"- 校验模式：`{drv['mode']}` | 只读：`{drv['read_only']}`",
        f"- 目标：`{drv['target'] or '未指定（留待交付阶段处理）'}`" + (f"（ID: `{drv['folder_id']}`）" if drv.get("folder_id") else ""),
    ])
    if drv.get("folder_name"):
        lines.append(f"- 文件夹名称：`{drv['folder_name']}`")
    for w in drv.get("warnings", []):
        lines.append(f"- ⚠️ 提示：{w}")
    for e in drv.get("errors", []):
        lines.append(f"- ❌ 失败：{e}")
    lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def run_preflight(
    *,
    wf_root: str | Path = _WF_ROOT,
    project_dir: str | Path | None = None,
    video_id: str = "",
    line: str = "",
    media: list[str | Path] | None = None,
    audio_path: str | Path = "",
    valley_csv: str | Path = "",
    initial_srt: str | Path = "",
    script_path: str | Path = "",
    source_size: str = "1080x1920",
    order_file: str | Path | None = None,
    order_confirmed: bool = False,
    bgm_path: str | Path = "",
    sfx_target: str | Path = "",
    scripture_bg: str | Path = "",
    require_scripture_bg: bool | None = None,
    demand_sheet: str | Path | None = None,
    delivery_mode: str = "",
    fixed_media_dir: str = DEFAULT_FIXED_MEDIA_DIR,
    check_fixed_dir_exists: bool = False,
    eye_state: str = "",
    prompt_file: str | Path | None = None,
    prompt_text: str = "",
    drive_target: str = "",
    drive_verified_json: str | Path | None = None,
    drive_check_cmd: str = "",
    out_report: str | Path | None = None,
    stage_timer_dir: str | Path | None = None,
    allow_placeholder: bool = False,
) -> dict[str, Any]:
    """Run all 5 preflight gates and write `00_预检报告.md`."""
    wf_p = Path(wf_root).resolve()
    proj_p = Path(project_dir).resolve() if project_dir else None
    eff_vid = str(video_id or (proj_p.name if proj_p else "project")).strip()

    ctx = stage("PREFLIGHT", stage_timer_dir) if stage_timer_dir else nullcontext()
    with ctx:
        demand_info: dict[str, Any] | None = None
        demand_errors: list[str] = []
        if demand_sheet:
            try:
                demand_info = parse_demand_sheet(demand_sheet, video_id=eff_vid, line=line)
            except Exception as exc:
                demand_errors.append(f"需求表解析失败: {exc}")

        eff_line = _normalize_line(line) or (demand_info.get("inferred_line", "") if demand_info else "")
        eff_drive = str(drive_target or (demand_info or {}).get("drive_target") or "").strip()

        eff_media = list(media or [])
        if not eff_media and proj_p and (proj_p / "00_原片").is_dir():
            eff_media = [proj_p / "00_原片"]

        eff_bgm = bgm_path or (str(proj_p / "05_C素材" / "BGM") if proj_p and (proj_p / "05_C素材" / "BGM").exists() else "")
        eff_sfx = sfx_target or (str(proj_p / "05_C素材" / "音效") if proj_p and (proj_p / "05_C素材" / "音效").exists() else "")
        eff_bg = scripture_bg or (str(proj_p / "05_C素材" / "经文卡") if proj_p and (proj_p / "05_C素材" / "经文卡").exists() else "")

        media_res = check_media_inputs(
            eff_media,
            line=eff_line or "zimeiti",
            order_path=order_file,
            order_confirmed=order_confirmed,
            allow_placeholder=allow_placeholder,
            audio_path=audio_path,
            valley_csv=valley_csv,
            initial_srt=initial_srt,
            source_size=source_size,
            script_path=script_path,
            demand_row=(demand_info or {}).get("row") if demand_info else None,
            project_dir=proj_p,
        )
        assets_res = check_assets(
            wf_root=wf_p,
            line=eff_line or "zimeiti",
            bgm_path=eff_bgm,
            sfx_target=eff_sfx,
            scripture_bg_target=eff_bg,
            require_scripture_bg=require_scripture_bg,
            allow_placeholder=allow_placeholder,
        )
        delivery_res = check_delivery_mode(eff_line, delivery_mode=delivery_mode, demand_info=demand_info)
        if demand_errors:
            delivery_res["errors"] = demand_errors + delivery_res["errors"]
            delivery_res["status"] = "FAIL"

        rules_res = check_rules_and_version(
            wf_root=wf_p,
            line=eff_line or "zimeiti",
            fixed_media_dir=fixed_media_dir,
            check_fixed_dir_exists=check_fixed_dir_exists,
            eye_state=eye_state,
            prompt_file=prompt_file,
            prompt_text=prompt_text,
        )
        drive_res = check_drive_target(
            eff_drive,
            drive_verified_json=drive_verified_json,
            drive_check_cmd=drive_check_cmd,
        )
        if drive_res.get("status") == "FAIL":
            prev_errs = list(drive_res.get("errors") or [])
            drive_res["status"] = "WARN"
            drive_res["warnings"] = list(drive_res.get("warnings") or []) + [
                f"{e}（立项预检已放行，留待交付阶段再建夹或直传平台 R2）" for e in prev_errs
            ]
            drive_res["errors"] = []

        any_fail = any(
            sec["status"] == "FAIL"
            for sec in (media_res, assets_res, delivery_res, rules_res)
        )
        if any_fail:
            overall_status = "FAIL"
            exit_code = 1
        elif media_res.get("needs_user_confirm"):
            overall_status = "PENDING_USER_CONFIRM"
            exit_code = 2
        else:
            overall_status = "PASS"
            exit_code = 0

        report_data: dict[str, Any] = {
            "checked_at": datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S"),
            "video_id": eff_vid,
            "line": eff_line or "unknown",
            "overall_status": overall_status,
            "exit_code": exit_code,
            "media": media_res,
            "assets": assets_res,
            "delivery": delivery_res,
            "demand_info": demand_info,
            "rules": rules_res,
            "drive": drive_res,
        }

        report_md = render_preflight_report(report_data)
        out_p = Path(out_report) if out_report else ((proj_p / "00_预检报告.md") if proj_p else Path("00_预检报告.md"))
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(report_md, encoding="utf-8")
        report_data["report_path"] = str(out_p)
        report_data["report_md"] = report_md

    return report_data


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="W11 立项预检脚本：原片、素材、交付形态、规则版本与只读 Drive 校验，产出 00_预检报告.md"
    )
    ap.add_argument("--project-dir", default="", help="项目根目录（默认读取 00_原片/ 与输出 00_预检报告.md）")
    ap.add_argument("--video-id", default="", help="视频编号/名称（匹配需求表行及报告标题）")
    ap.add_argument("--line", default="", help="制作线别：zimeiti（自媒体线）或 koubo（口播线）")
    ap.add_argument("--media", nargs="*", default=None, help="口播线原片/目录，或自媒体线 00_原片/ 目录（含音频+波谷CSV+初始SRT，自媒体线免原片视频）")
    ap.add_argument("--audio", default="", help="自媒体线音频文件或目录路径（.wav/.mp3/.m4a，用于音频对字幕与预检）")
    ap.add_argument("--valley", default="", help="自媒体线气口波谷明细 CSV 路径（_波谷明细.csv）")
    ap.add_argument("--initial-srt", default="", help="自媒体线初始字幕文件路径（.srt，可选兼容；留空由降噪音频自动提取）")
    ap.add_argument("--script", default="", help="自媒体线原文案文件路径（如 00_原片/文案.txt；留空自动扫描或读需求表）")
    ap.add_argument("--source-size", default="1080x1920", help="自媒体线无原片时的目标画布规格（默认 1080x1920）")
    ap.add_argument("--order", default="", help="多片段人工确认顺序清单 (.txt/.json)")
    ap.add_argument("--order-confirmed", action="store_true", help="显式确认多片段自动排序顺序")
    ap.add_argument("--bgm", default="", help="正式 BGM 文件或目录路径")
    ap.add_argument("--sfx-dir", default="", help="正式音效目录或文件")
    ap.add_argument("--scripture-bg", default="", help="正式经文背景图路径或目录（自媒体线必填，口播线可选）")
    ap.add_argument("--demand-sheet", default="", help="需求表路径（.xlsx/.csv/.tsv/.json）")
    ap.add_argument("--delivery-mode", default="", help="声明的交付形态（校验 E33 线别不冲突）")
    ap.add_argument("--fixed-media-dir", default=DEFAULT_FIXED_MEDIA_DIR, help="本机固定素材存放路径（E5）")
    ap.add_argument("--check-fixed-dir-exists", action="store_true", help="要求固定路径在当前本机存在")
    ap.add_argument("--eye-state", default="", help="口播人物原图眼睛状态（如 closed / open）")
    ap.add_argument("--prompt-file", default="", help="口播 Flow 描述词文本文件（校验与闭眼状态是否冲突）")
    ap.add_argument("--drive-target", default="", help="Drive 目标文件夹 URL/ID 或本地只读目标目录")
    ap.add_argument("--drive-verified-json", default="", help="只读获取的 Drive 文件夹元数据 JSON（id/mimeType/trashed）")
    ap.add_argument("--drive-check-cmd", default="", help="只读查询 Drive 文件夹的自定义命令模板（含 {folder_id}）")
    ap.add_argument("--out", default="", help="输出预检报告 Markdown 路径（默认 <project-dir>/00_预检报告.md）")
    ap.add_argument("--stage-timer-dir", default="", help="可选项目目录，记录 PREFLIGHT 阶段耗时到交接状态.md")
    ap.add_argument("--allow-placeholder", action="store_true", help="仅测试允许占位词文件名（正式立项勿传）")
    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    res = run_preflight(
        project_dir=args.project_dir or None,
        video_id=args.video_id,
        line=args.line,
        media=args.media,
        audio_path=args.audio,
        valley_csv=args.valley,
        initial_srt=args.initial_srt,
        script_path=args.script,
        source_size=args.source_size,
        order_file=args.order or None,
        order_confirmed=args.order_confirmed,
        bgm_path=args.bgm,
        sfx_target=args.sfx_dir,
        scripture_bg=args.scripture_bg,
        demand_sheet=args.demand_sheet or None,
        delivery_mode=args.delivery_mode,
        fixed_media_dir=args.fixed_media_dir,
        check_fixed_dir_exists=args.check_fixed_dir_exists,
        eye_state=args.eye_state,
        prompt_file=args.prompt_file or None,
        drive_target=args.drive_target,
        drive_verified_json=args.drive_verified_json or None,
        drive_check_cmd=args.drive_check_cmd,
        out_report=args.out or None,
        stage_timer_dir=args.stage_timer_dir or None,
        allow_placeholder=args.allow_placeholder,
    )
    print(f"PREFLIGHT_{res['overall_status']}: exit={res['exit_code']} -> {res['report_path']}")
    return int(res["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
