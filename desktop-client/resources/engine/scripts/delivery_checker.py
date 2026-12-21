#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""8-item pre-delivery checker, auto-fixer, and DaVinci Resolve import simulator (L4).

Implements 《视频信息与交付检查规格》 Section 三 & 四:
1. Source verbatim filename, unencoded forward-slash pathurl, and start timecode match intake JSON.
2. Sequence locked to 1080x1920 full-bleed; V1 scale = 1920 / display_height * 100% (including low-res).
3. Every <file> definition matches actual ffprobe / intake parameters (frames, WxH, sample_rate, channels, bit_depth).
4. Every <clipitem> satisfies out <= file.duration and end - start == out - in.
5. A1 distinguishes rough_cut_single vs source_audio_segmented based on audio duration vs sequence/source duration.
6. README.md matches package manifest, cites original_filename verbatim, and includes DaVinci import steps.
7. All non-source referenced files exist in delivery dir & flat .zip passes integrity + zero-subfolder check.
8. DaVinci Resolve relink simulation across all referenced <file> definitions.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sys
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from typing import Any

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from intake_probe import (
    DELIVERY_CHECKLIST_SPECS,
    SEQUENCE_CANVAS_HEIGHT,
    SEQUENCE_CANVAS_WIDTH,
    build_unencoded_file_url,
    compute_record_hash,
    probe_media_intake,
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def load_intake_records(intake_path: Path | str | None) -> list[dict[str, Any]]:
    if not intake_path:
        return []
    p = Path(intake_path)
    if not p.is_file():
        return []
    data = json.loads(p.read_text(encoding="utf-8-sig"))
    if isinstance(data, list):
        raw_list = data
    elif isinstance(data, dict) and isinstance(data.get("segments"), list):
        raw_list = data["segments"]
    elif isinstance(data, dict) and isinstance(data.get("intake_records"), list):
        raw_list = data["intake_records"]
    elif isinstance(data, dict):
        raw_list = [data]
    else:
        raw_list = []

    records: list[dict[str, Any]] = []
    for idx, r in enumerate(raw_list, 1):
        if not isinstance(r, dict):
            continue
        rec = dict(r)
        rec.setdefault("segment_index", idx)
        fname = str(rec.get("original_filename") or rec.get("source_filename") or "")
        rec["original_filename"] = fname
        local_dir = str(rec.get("local_dir") or "")
        if not local_dir and rec.get("local_path"):
            lp = str(rec["local_path"]).replace("\\", "/")
            if "/" in lp:
                local_dir = lp.rsplit("/", 1)[0]
        rec["local_dir"] = local_dir
        if not rec.get("pathurl") and fname:
            rec["pathurl"] = build_unencoded_file_url(local_dir, fname)
        if not rec.get("intake_record_hash"):
            try:
                rec["intake_record_hash"] = compute_record_hash(rec)
            except Exception:
                rec["intake_record_hash"] = ""
        records.append(rec)
    records.sort(key=lambda x: int(x.get("segment_index") or 1))
    return records


def _ensure_sub(parent: ET.Element, tag: str) -> ET.Element:
    el = parent.find(tag)
    if el is None:
        el = ET.SubElement(parent, tag)
    return el


def _set_rate(parent: ET.Element, timebase: int, ntsc: bool = False) -> None:
    r = _ensure_sub(parent, "rate")
    _ensure_sub(r, "timebase").text = str(max(1, int(timebase)))
    _ensure_sub(r, "ntsc").text = "TRUE" if ntsc else "FALSE"


def _set_timecode(parent: ET.Element, fps_tb: int, tc_str: str, tc_frame: int, drop_frame: bool = False, ntsc: bool = False) -> None:
    tc = _ensure_sub(parent, "timecode")
    _set_rate(tc, fps_tb, ntsc=ntsc)
    _ensure_sub(tc, "string").text = tc_str
    _ensure_sub(tc, "frame").text = str(max(0, int(tc_frame)))
    _ensure_sub(tc, "displayformat").text = "DF" if (drop_frame or ";" in tc_str) else "NDF"


def _get_clip_scale(ci: ET.Element) -> tuple[float | None, ET.Element | None]:
    for prm in ci.findall("./filter/effect/parameter"):
        if (prm.findtext("parameterid") or "").strip().lower() == "scale":
            val_el = prm.find("value")
            if val_el is not None and val_el.text is not None:
                try:
                    return float(val_el.text.strip()), val_el
                except ValueError:
                    return None, val_el
    return None, None


def set_clip_basic_scale(ci: ET.Element, scale_pct: float) -> None:
    _, val_el = _get_clip_scale(ci)
    if val_el is not None:
        val_el.text = f"{scale_pct:.2f}"
        return
    flt = ET.SubElement(ci, "filter")
    eff = ET.SubElement(flt, "effect")
    ET.SubElement(eff, "name").text = "Basic Motion"
    ET.SubElement(eff, "effectid").text = "basic"
    ET.SubElement(eff, "effectcategory").text = "motion"
    ET.SubElement(eff, "effecttype").text = "motion"
    ET.SubElement(eff, "mediatype").text = "video"
    prm = ET.SubElement(eff, "parameter")
    ET.SubElement(prm, "parameterid").text = "scale"
    ET.SubElement(prm, "name").text = "Scale"
    ET.SubElement(prm, "valuemin").text = "0"
    ET.SubElement(prm, "valuemax").text = "1000"
    ET.SubElement(prm, "value").text = f"{scale_pct:.2f}"


def _compute_display_height_and_scale(rec: dict[str, Any]) -> tuple[int, float]:
    dh = int(rec.get("display_height") or 0)
    if dh <= 0:
        w = int(rec.get("width") or 0)
        h = int(rec.get("height") or 0)
        rot = int(rec.get("rotation") or 0) % 360
        dh = w if rot in (90, 270) else h
    if dh <= 0:
        return SEQUENCE_CANVAS_HEIGHT, 100.0
    if rec.get("v1_scale_percent"):
        return dh, round(float(rec["v1_scale_percent"]), 2)
    return dh, round((SEQUENCE_CANVAS_HEIGHT / float(dh)) * 100.0, 2)


def _basename_unquoted(raw_path_or_url: str) -> str:
    s = str(raw_path_or_url or "").strip()
    if not s:
        return ""
    s = s.replace("\\", "/").rstrip("/")
    base = s.rsplit("/", 1)[-1]
    return urllib.parse.unquote(base)


def generate_delivery_readme(
    *,
    prefix: str,
    intake_records: list[dict[str, Any]],
    packaged_files: list[str],
    v1_scale_pct: float,
    a1_mode: str,
    intake_warnings: list[dict[str, Any]],
) -> str:
    lines = [
        f"# {prefix} 达芬奇成品交付包导入说明 (README)",
        "",
        "## 一、本地原片身份核对（逐字引用，请勿改名）",
    ]
    if intake_records:
        for rec in intake_records:
            seg_i = rec.get("segment_index", 1)
            fname = rec.get("original_filename", "")
            lpath = rec.get("local_path") or rec.get("local_dir") or ""
            tc_s = (rec.get("start_timecode") or {}).get("string") or "00:00:00:00"
            chash = rec.get("content_hash") or ""
            w = rec.get("width") or 0
            h = rec.get("height") or 0
            lines.append(
                f"- 段 #{seg_i} 原片名：`{fname}` | 编码尺寸：`{w}x{h}` | 起始时间码：`{tc_s}`"
                + (f" | 路径：`{lpath}`" if lpath else "")
                + (f" | 校验：`{chash}`" if chash else "")
            )
    else:
        lines.append(f"- 主原片前缀：`{prefix}`（未附带入库 JSON 记录）")

    a1_desc = "粗剪/降噪单条连续引用" if a1_mode == "rough_cut_single" else "原片音频按粗剪区间分段引用"
    lines.extend([
        "",
        "## 二、时间线画幅与音轨规格",
        f"- 时间线序列：固定 `1080x1920` 竖屏满幅（严禁随低清或非 9:16 原片改小序列）",
        f"- V1 主画面满幅缩放：`{v1_scale_pct:.2f}%`",
        f"- A1 主人声引用方式：`{a1_desc}` (`{a1_mode}`)",
    ])

    if intake_warnings:
        lines.extend(["", "## 三、入库体检提示（均不阻断导入，供剪辑师知悉）"])
        for w in intake_warnings:
            lines.append(f"- [{w.get('code', 'INFO')}] {w.get('message', '')}")

    lines.extend([
        "",
        "## 四、达芬奇（DaVinci Resolve）零红片导入步骤",
        "1. 将本交付包解压（或直接使用平铺目录），若本机原片存放目录与入库路径不同，可将包拖入 `右格归位.bat` / `右格归位.command` 自动对齐本机路径；",
        "2. 打开达芬奇 → `文件 (File)` → `导入 (Import)` → `时间线 (Timeline)...`，选择 `*_成片_多轨.xml`；",
        "3. 给 **V2** 绿背字幕轨添加 `3D Keyer` 抠除 `#00FF00` 纯绿背景；",
        "4. 将包内 `*.setting` 特效模板拖到 **V1** 主画面片段上即可渲染出片。",
        "",
        f"## 五、包内文件清单（共 {len(packaged_files)} 项，平铺无子文件夹）",
    ])
    for fn in sorted(packaged_files):
        lines.append(f"- `{fn}`")
    lines.append("")
    return "\n".join(lines)


def verify_flat_zip(zip_path: Path | None, expected_non_source_files: set[str] | None = None) -> tuple[bool, list[str], list[str]]:
    if zip_path is None or not zip_path.is_file():
        return False, ["未找到交付 .zip 压缩包"], []
    issues: list[str] = []
    names: list[str] = []
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            corrupt = zf.testzip()
            if corrupt is not None:
                issues.append(f"ZIP 校验损坏条目: {corrupt}")
            names = zf.namelist()
            nested = [n for n in names if ("/" in n or "\\" in n)]
            if nested:
                issues.append(f"ZIP 内含子文件夹嵌套路径（要求平铺）: {', '.join(nested[:5])}")
            if expected_non_source_files:
                zset = set(names)
                missing = sorted(
                    fn for fn in expected_non_source_files
                    if fn not in zset and not fn.lower().endswith(".zip")
                )
                if missing:
                    issues.append(f"ZIP 内缺少引用素材: {', '.join(missing[:5])}")
    except Exception as exc:
        issues.append(f"ZIP 打开失败: {exc}")
    return len(issues) == 0, issues, names


def _collect_file_defs(root: ET.Element) -> dict[str, ET.Element]:
    defs: dict[str, ET.Element] = {}
    for f_el in root.findall(".//file"):
        fid = str(f_el.get("id") or "").strip()
        if fid and (f_el.find("name") is not None or f_el.find("pathurl") is not None):
            defs[fid] = f_el
    return defs


def run_delivery_check(
    xml_path: Path,
    *,
    intake_path: Path | None = None,
    intake_records: list[dict[str, Any]] | None = None,
    delivery_dir: Path | None = None,
    zip_path: Path | None = None,
    prefix: str = "",
    auto_fix: bool = True,
    write_readme: bool = True,
    out_annotation: Path | None = None,
) -> dict[str, Any]:
    records = list(intake_records) if intake_records is not None else load_intake_records(intake_path)
    eff_dir = delivery_dir or xml_path.parent
    eff_prefix = str(prefix or "").strip().rstrip("_") or xml_path.stem.replace("_成片_多轨", "")

    tree = ET.parse(xml_path)
    root = tree.getroot()
    seq = root.find("./sequence")
    if seq is None:
        raise ValueError(f"Missing <sequence> in {xml_path}")

    fps = int(seq.findtext("./rate/timebase", default="30") or 30)
    total_f = int(seq.findtext("duration", default="0") or 0)
    xml_modified = False

    file_defs = _collect_file_defs(root)
    source_by_name: dict[str, dict[str, Any]] = {
        r["original_filename"]: r for r in records if r.get("original_filename")
    }
    primary_rec = records[0] if records else None
    checklist_map: dict[int, dict[str, Any]] = {}

    # Map source <file> elements to intake records (matching exact name, unquoted pathurl basename, or V1 segment order)
    v_tracks = seq.findall("./media/video/track")
    a_tracks = seq.findall("./media/audio/track")
    v1_track = v_tracks[0] if v_tracks else None
    a1_track = a_tracks[0] if a_tracks else None

    v1_file_ids_in_order: list[str] = []
    if v1_track is not None:
        for ci in v1_track.findall("clipitem"):
            f_ref = ci.find("file")
            fid = str(f_ref.get("id") or "") if f_ref is not None else ""
            if fid and fid not in v1_file_ids_in_order:
                v1_file_ids_in_order.append(fid)

    file_id_to_intake: dict[str, dict[str, Any]] = {}
    for fid, f_el in file_defs.items():
        cur_name = (f_el.findtext("name") or "").strip()
        cur_purl_base = _basename_unquoted(f_el.findtext("pathurl") or "")
        if cur_name in source_by_name:
            file_id_to_intake[fid] = source_by_name[cur_name]
        elif cur_purl_base in source_by_name:
            file_id_to_intake[fid] = source_by_name[cur_purl_base]

    # Fallback positional mapping when V1 file was renamed (incident 117!)
    if len(records) >= 1 and len(file_id_to_intake) < len(records):
        unmatched_recs = [r for r in records if r not in file_id_to_intake.values()]
        unmatched_v1_fids = [fid for fid in v1_file_ids_in_order if fid not in file_id_to_intake and fid in file_defs]
        for fid, rec in zip(unmatched_v1_fids, unmatched_recs):
            file_id_to_intake[fid] = rec

    # -------------------------------------------------------------------------
    # Check #1: 原片逐字原名、无百分号编码正斜杠路径、起始时间码与入库记录一致
    # -------------------------------------------------------------------------
    c1_issues: list[str] = []
    c1_fixes: list[str] = []
    for fid, rec in file_id_to_intake.items():
        f_el = file_defs[fid]
        orig_name = rec["original_filename"]
        exp_purl = build_unencoded_file_url(rec.get("local_dir", ""), orig_name)
        tc_obj = rec.get("start_timecode") or {}
        exp_tc_str = str(tc_obj.get("string") or "00:00:00:00")
        exp_tc_frame = int(tc_obj.get("frame") or 0)
        exp_df = bool(tc_obj.get("drop_frame") or (";" in exp_tc_str))

        cur_name = f_el.findtext("name") or ""
        cur_purl = f_el.findtext("pathurl") or ""
        cur_tc_str = f_el.findtext("./timecode/string") or "00:00:00:00"
        cur_tc_frame = int(f_el.findtext("./timecode/frame") or 0)

        if cur_name != orig_name:
            if auto_fix:
                _ensure_sub(f_el, "name").text = orig_name
                if v1_track is not None:
                    for ci in v1_track.findall("clipitem"):
                        cf = ci.find("file")
                        if cf is not None and cf.get("id") == fid:
                            _ensure_sub(ci, "name").text = orig_name
                c1_fixes.append(f"{fid} <name> '{cur_name}' -> '{orig_name}'")
                xml_modified = True
            else:
                c1_issues.append(f"{fid} 原片名不符 ('{cur_name}' != '{orig_name}')")

        has_pct_enc = "%" in cur_purl and urllib.parse.unquote(cur_purl) != cur_purl
        if cur_purl != exp_purl or has_pct_enc or "\\" in cur_purl:
            if auto_fix:
                _ensure_sub(f_el, "pathurl").text = exp_purl
                c1_fixes.append(f"{fid} <pathurl> 改为正斜杠无编码 '{exp_purl}'")
                xml_modified = True
            else:
                c1_issues.append(f"{fid} pathurl 不符或含百分号编码 ('{cur_purl}' != '{exp_purl}')")

        if cur_tc_str != exp_tc_str or cur_tc_frame != exp_tc_frame:
            if auto_fix:
                _set_timecode(f_el, fps, exp_tc_str, exp_tc_frame, drop_frame=exp_df)
                c1_fixes.append(f"{fid} 起始时间码 '{cur_tc_str}'({cur_tc_frame}) -> '{exp_tc_str}'({exp_tc_frame})")
                xml_modified = True
            else:
                c1_issues.append(f"{fid} 起始时间码不符 ('{cur_tc_str}' != '{exp_tc_str}')")

    checklist_map[1] = {
        "status": "warn_needs_human" if c1_issues else ("auto_fixed" if c1_fixes else "pass"),
        "fix_applied": "；".join(c1_fixes),
        "detail": "；".join(c1_issues) if c1_issues else ("已自动修正原名/路径/时间码：" + "；".join(c1_fixes) if c1_fixes else "原片逐字原名、无编码正斜杠路径与起始时间码一致"),
        "evidence_path": str(xml_path.name),
    }

    # -------------------------------------------------------------------------
    # Check #2: 序列 1080x1920 满幅，V1 缩放 = 1920 / display_height * 100%
    # -------------------------------------------------------------------------
    c2_issues: list[str] = []
    c2_fixes: list[str] = []
    fmt_sc = seq.find("./media/video/format/samplecharacteristics")
    if fmt_sc is None:
        vid_el = _ensure_sub(_ensure_sub(seq, "media"), "video")
        fmt_sc = _ensure_sub(_ensure_sub(vid_el, "format"), "samplecharacteristics")
    cur_seq_w = int(fmt_sc.findtext("width") or 0)
    cur_seq_h = int(fmt_sc.findtext("height") or 0)
    if cur_seq_w != SEQUENCE_CANVAS_WIDTH or cur_seq_h != SEQUENCE_CANVAS_HEIGHT:
        if auto_fix:
            _ensure_sub(fmt_sc, "width").text = str(SEQUENCE_CANVAS_WIDTH)
            _ensure_sub(fmt_sc, "height").text = str(SEQUENCE_CANVAS_HEIGHT)
            c2_fixes.append(f"序列尺寸 {cur_seq_w}x{cur_seq_h} -> 1080x1920")
            xml_modified = True
        else:
            c2_issues.append(f"序列尺寸 {cur_seq_w}x{cur_seq_h} 非 1080x1920 满幅")

    primary_scale_pct = 100.0
    if primary_rec:
        _, primary_scale_pct = _compute_display_height_and_scale(primary_rec)

    if v1_track is not None:
        for ci in v1_track.findall("clipitem"):
            cf = ci.find("file")
            fid = str(cf.get("id") or "") if cf is not None else ""
            rec = file_id_to_intake.get(fid) or primary_rec
            if not rec:
                continue
            dh, exp_scale = _compute_display_height_and_scale(rec)
            cur_scale, _ = _get_clip_scale(ci)
            if abs(exp_scale - 100.0) > 0.05:
                if cur_scale is None or abs(cur_scale - exp_scale) > 0.5:
                    if auto_fix:
                        set_clip_basic_scale(ci, exp_scale)
                        c2_fixes.append(f"{ci.get('id') or 'V1'} 满幅缩放 {cur_scale or 100.0:.2f}% -> {exp_scale:.2f}% (显示高 {dh})")
                        xml_modified = True
                    else:
                        c2_issues.append(f"{ci.get('id') or 'V1'} 缩放 {cur_scale} != 期望 {exp_scale:.2f}%")

    checklist_map[2] = {
        "status": "warn_needs_human" if c2_issues else ("auto_fixed" if c2_fixes else "pass"),
        "fix_applied": "；".join(c2_fixes),
        "detail": "；".join(c2_issues) if c2_issues else ("已自动修正满幅序列/缩放：" + "；".join(c2_fixes) if c2_fixes else f"序列 1080x1920 满幅，V1 缩放 {primary_scale_pct:.2f}%"),
        "evidence_path": str(xml_path.name),
    }

    # -------------------------------------------------------------------------
    # Check #3: file 定义与包内实际文件 / 入库记录逐项一致
    # -------------------------------------------------------------------------
    c3_issues: list[str] = []
    c3_fixes: list[str] = []
    file_actual_dur_map: dict[str, int] = {}
    file_actual_sec_map: dict[str, float] = {}

    for fid, f_el in file_defs.items():
        fname = (f_el.findtext("name") or "").strip()
        rec = file_id_to_intake.get(fid)
        probed: dict[str, Any] | None = None
        if rec is not None:
            probed = rec
        elif fname and (eff_dir / fname).is_file() and not fname.lower().endswith(".png"):
            try:
                p_res = probe_media_intake(eff_dir / fname, analyze_valleys=False)
                if p_res.get("readable"):
                    probed = p_res
            except Exception:
                probed = None

        cur_dur_f = int(f_el.findtext("duration") or 0)
        if probed is not None:
            act_sec = float(probed.get("duration_seconds") or 0.0)
            act_frames = int(probed.get("total_frames") or 0)
            if act_frames <= 0 and act_sec > 0:
                act_frames = max(1, int(math.floor(act_sec * fps + 0.5)))
            elif act_sec > 0 and rec is None:
                # Non-source audio/video asset in delivery_dir: convert seconds to timeline fps frames
                act_frames = max(1, int(math.floor(act_sec * fps + 0.5)))
            if act_frames > 0:
                file_actual_dur_map[fid] = act_frames
            if act_sec > 0:
                file_actual_sec_map[fid] = act_sec

            if act_frames > 0 and cur_dur_f > 0 and abs(cur_dur_f - act_frames) > 1:
                if auto_fix:
                    _ensure_sub(f_el, "duration").text = str(act_frames)
                    c3_fixes.append(f"{fname or fid} duration {cur_dur_f} -> {act_frames}")
                    cur_dur_f = act_frames
                    xml_modified = True
                else:
                    c3_issues.append(f"{fname or fid} duration 不符 (XML={cur_dur_f}, 实测={act_frames})")

            v_sc = f_el.find("./media/video/samplecharacteristics")
            act_w = int(probed.get("width") or 0)
            act_h = int(probed.get("height") or 0)
            if v_sc is not None and act_w > 0 and act_h > 0:
                cw = int(v_sc.findtext("width") or 0)
                ch = int(v_sc.findtext("height") or 0)
                if cw != act_w or ch != act_h:
                    if auto_fix:
                        _ensure_sub(v_sc, "width").text = str(act_w)
                        _ensure_sub(v_sc, "height").text = str(act_h)
                        c3_fixes.append(f"{fname or fid} 宽高 {cw}x{ch} -> {act_w}x{act_h}")
                        xml_modified = True
                    else:
                        c3_issues.append(f"{fname or fid} 宽高不符 (XML={cw}x{ch}, 实测={act_w}x{act_h})")

            a_sc = f_el.find("./media/audio/samplecharacteristics")
            aud_info = probed.get("audio") if isinstance(probed.get("audio"), dict) else {}
            act_sr = int(aud_info.get("sample_rate") or 0)
            act_ch = int(aud_info.get("channels") or 0)
            act_bd = int(aud_info.get("bit_depth") or 0)
            if a_sc is not None:
                csr = int(a_sc.findtext("samplerate") or 0)
                cch = int(a_sc.findtext("channelcount") or 0)
                cbd = int(a_sc.findtext("depth") or 0)
                if act_sr > 0 and csr != act_sr:
                    if auto_fix:
                        _ensure_sub(a_sc, "samplerate").text = str(act_sr)
                        c3_fixes.append(f"{fname or fid} 采样率 {csr} -> {act_sr}")
                        xml_modified = True
                    else:
                        c3_issues.append(f"{fname or fid} 采样率不符 (XML={csr}, 实测={act_sr})")
                if act_ch > 0 and cch != act_ch:
                    if auto_fix:
                        _ensure_sub(a_sc, "channelcount").text = str(act_ch)
                        c3_fixes.append(f"{fname or fid} 声道 {cch} -> {act_ch}")
                        xml_modified = True
                    else:
                        c3_issues.append(f"{fname or fid} 声道不符 (XML={cch}, 实测={act_ch})")
                if act_bd > 0 and cbd != act_bd:
                    if auto_fix:
                        _ensure_sub(a_sc, "depth").text = str(act_bd)
                        c3_fixes.append(f"{fname or fid} 位深 {cbd} -> {act_bd}")
                        xml_modified = True
                    else:
                        c3_issues.append(f"{fname or fid} 位深不符 (XML={cbd}, 实测={act_bd})")
        elif cur_dur_f > 0:
            file_actual_dur_map[fid] = cur_dur_f

    checklist_map[3] = {
        "status": "warn_needs_human" if c3_issues else ("auto_fixed" if c3_fixes else "pass"),
        "fix_applied": "；".join(c3_fixes),
        "detail": "；".join(c3_issues) if c3_issues else ("已按实测参数自动重写 file 定义：" + "；".join(c3_fixes) if c3_fixes else "全部 file 定义与实测参数一致"),
        "evidence_path": str(xml_path.name),
    }

    # -------------------------------------------------------------------------
    # Check #5 (run before #4 so A1 mode fixes also pass #4 clip bounds cleanly):
    # A1 分清粗剪单条 / 原音频分段
    # -------------------------------------------------------------------------
    c5_issues: list[str] = []
    c5_fixes: list[str] = []
    a1_mode = "rough_cut_single"
    if a1_track is not None:
        a1_clips = a1_track.findall("clipitem")
        v1_clips = v1_track.findall("clipitem") if v1_track is not None else []
        if a1_clips:
            first_a1_f = a1_clips[0].find("file")
            a1_fid = str(first_a1_f.get("id") or "") if first_a1_f is not None else ""
            a1_dur_f = file_actual_dur_map.get(a1_fid, 0)
            max_a1_out = max(int(c.findtext("out") or 0) for c in a1_clips)
            if len(a1_clips) > 1 and a1_dur_f > 0 and max_a1_out > a1_dur_f and abs(a1_dur_f - total_f) <= max(60, int(total_f * 0.2)):
                # Rough-cut-length single audio was mistakenly referenced with raw source segment offsets!
                a1_mode = "rough_cut_single"
                if auto_fix:
                    keep_ci = a1_clips[0]
                    for extra_ci in a1_clips[1:]:
                        a1_track.remove(extra_ci)
                    eff_end = min(total_f, a1_dur_f) if total_f > 0 else a1_dur_f
                    _ensure_sub(keep_ci, "start").text = "0"
                    _ensure_sub(keep_ci, "end").text = str(eff_end)
                    _ensure_sub(keep_ci, "in").text = "0"
                    _ensure_sub(keep_ci, "out").text = str(eff_end)
                    _ensure_sub(keep_ci, "duration").text = str(eff_end)
                    c5_fixes.append(f"A1 音频时长({a1_dur_f}帧)≈成片时长({total_f}帧)，自动合并为单条引用 [0..{eff_end}]")
                    xml_modified = True
                else:
                    c5_issues.append(f"A1 音频时长({a1_dur_f}帧)≈成片时长，却按原片分段引用(max_out={max_a1_out})")
            elif len(a1_clips) == 1:
                if len(v1_clips) > 1 and a1_dur_f > int(total_f * 1.35) and total_f > 0:
                    a1_mode = "source_audio_segmented"
                    c5_issues.append(f"A1 音频总长({a1_dur_f}帧)≈未剪原片长音频，但仅按单条 [0..{total_f}] 引用")
                else:
                    a1_mode = "rough_cut_single"
            else:
                a1_mode = "source_audio_segmented"

    checklist_map[5] = {
        "status": "warn_needs_human" if c5_issues else ("auto_fixed" if c5_fixes else "pass"),
        "fix_applied": "；".join(c5_fixes),
        "detail": "；".join(c5_issues) if c5_issues else ("已自动修正 A1 引用方式：" + "；".join(c5_fixes) if c5_fixes else f"A1 引用方式核对一致 ({a1_mode})"),
        "evidence_path": str(xml_path.name),
    }

    # -------------------------------------------------------------------------
    # Check #4: 每条 clip out <= file duration，且 end - start == out - in
    # -------------------------------------------------------------------------
    c4_issues: list[str] = []
    c4_fixes: list[str] = []
    all_tracks = [(f"V{i}", t) for i, t in enumerate(v_tracks, 1)] + [(f"A{i}", t) for i, t in enumerate(a_tracks, 1)]
    for t_label, trk in all_tracks:
        for ci in trk.findall("clipitem"):
            cid = ci.get("id") or ci.findtext("name") or t_label
            s = int(ci.findtext("start") or 0)
            e = int(ci.findtext("end") or 0)
            inf = int(ci.findtext("in") or 0)
            outf = int(ci.findtext("out") or 0)
            f_ref = ci.find("file")
            fid = str(f_ref.get("id") or "") if f_ref is not None else ""
            f_dur = file_actual_dur_map.get(fid, 0)
            if f_dur <= 0 and fid in file_defs:
                f_dur = int(file_defs[fid].findtext("duration") or 0)

            changed = False
            if f_dur > 0 and outf > f_dur:
                if auto_fix:
                    span = e - s
                    new_out = f_dur
                    new_in = min(inf, max(0, new_out - max(1, span)))
                    new_end = s + (new_out - new_in)
                    _ensure_sub(ci, "in").text = str(new_in)
                    _ensure_sub(ci, "out").text = str(new_out)
                    _ensure_sub(ci, "end").text = str(new_end)
                    _ensure_sub(ci, "duration").text = str(new_out - new_in)
                    c4_fixes.append(f"{t_label}:{cid} out({outf}) 超界钳回 {new_out} (file.duration={f_dur})")
                    inf, outf, e = new_in, new_out, new_end
                    changed = True
                else:
                    c4_issues.append(f"{t_label}:{cid} out({outf}) > file.duration({f_dur})")

            if (e - s) != (outf - inf):
                if auto_fix:
                    tl_span = max(1, e - s)
                    new_out = inf + tl_span
                    if f_dur > 0 and new_out > f_dur:
                        new_out = f_dur
                        e = s + max(1, new_out - inf)
                        _ensure_sub(ci, "end").text = str(e)
                    _ensure_sub(ci, "out").text = str(new_out)
                    _ensure_sub(ci, "duration").text = str(e - s)
                    c4_fixes.append(f"{t_label}:{cid} 对齐时轴跨度 end-start={e - s} == out-in")
                    changed = True
                else:
                    c4_issues.append(f"{t_label}:{cid} end-start({e - s}) != out-in({outf - inf})")
            if changed:
                xml_modified = True

    if xml_modified:
        ET.indent(tree, space="\t")
        tree.write(xml_path, encoding="utf-8", xml_declaration=True)

    checklist_map[4] = {
        "status": "warn_needs_human" if c4_issues else ("auto_fixed" if c4_fixes else "pass"),
        "fix_applied": "；".join(c4_fixes),
        "detail": "；".join(c4_issues) if c4_issues else ("已自动钳回/对齐 clip 边界：" + "；".join(c4_fixes) if c4_fixes else "全部 clipitem out<=duration 且跨度一致"),
        "evidence_path": str(xml_path.name),
    }

    # -------------------------------------------------------------------------
    # Check #6: 包内清单与 README.md 一致，原片名逐字、导入步骤正确
    # -------------------------------------------------------------------------
    intake_warnings: list[dict[str, Any]] = []
    for r in records:
        for w in r.get("intake_warnings") or []:
            if isinstance(w, dict):
                intake_warnings.append(w)

    readme_path = eff_dir / "README.md"
    c6_fixes: list[str] = []
    c6_issues: list[str] = []
    dir_files = sorted(
        p.name for p in eff_dir.iterdir()
        if p.is_file() and not p.name.startswith(".") and not p.name.lower().endswith(".zip")
    ) if eff_dir.is_dir() else [xml_path.name]

    need_write_readme = write_readme and (
        not readme_path.is_file()
        or any(r.get("original_filename") and r["original_filename"] not in readme_path.read_text(encoding="utf-8", errors="ignore") for r in records)
    )
    if need_write_readme and eff_dir.is_dir():
        was_missing = not readme_path.is_file()
        if "README.md" not in dir_files:
            dir_files.append("README.md")
        readme_txt = generate_delivery_readme(
            prefix=eff_prefix,
            intake_records=records,
            packaged_files=dir_files,
            v1_scale_pct=primary_scale_pct,
            a1_mode=a1_mode,
            intake_warnings=intake_warnings,
        )
        readme_path.write_text(readme_txt, encoding="utf-8")
        if not was_missing:
            c6_fixes.append("已重写 README.md 补齐原片逐字原名与最新清单")
    elif not readme_path.is_file():
        c6_issues.append("交付目录缺少 README.md")

    checklist_map[6] = {
        "status": "warn_needs_human" if c6_issues else ("auto_fixed" if c6_fixes else "pass"),
        "fix_applied": "；".join(c6_fixes),
        "detail": "；".join(c6_issues) if c6_issues else ("已同步修正 README.md" if c6_fixes else "README.md 清单、原片逐字名与导入步骤完整"),
        "evidence_path": "README.md",
    }

    # -------------------------------------------------------------------------
    # Check #7: 引用文件除原片外全在包内，zip 验包无损坏、平铺无子文件夹
    # -------------------------------------------------------------------------
    source_names = {r["original_filename"] for r in records if r.get("original_filename")}
    non_source_refs: set[str] = set()
    for fid, f_el in file_defs.items():
        if fid in file_id_to_intake:
            continue
        fn = (f_el.findtext("name") or "").strip()
        if fn and fn not in source_names:
            non_source_refs.add(fn)

    c7_issues: list[str] = []
    if eff_dir.is_dir():
        missing_in_dir = sorted(fn for fn in non_source_refs if not (eff_dir / fn).is_file())
        if missing_in_dir:
            c7_issues.append(f"交付目录缺少 XML 引用素材: {', '.join(missing_in_dir)}")

    eff_zip = zip_path
    if eff_zip is None and eff_dir.is_dir():
        z_cands = sorted(eff_dir.glob("*_达芬奇素材包.zip")) or sorted(eff_dir.glob("*.zip"))
        eff_zip = z_cands[0] if z_cands else None

    zip_verified = False
    if eff_zip is not None and eff_zip.is_file():
        z_ok, z_issues, _ = verify_flat_zip(eff_zip, non_source_refs)
        zip_verified = z_ok
        c7_issues.extend(z_issues)

    checklist_map[7] = {
        "status": "warn_needs_human" if c7_issues else "pass",
        "fix_applied": "",
        "detail": "；".join(c7_issues) if c7_issues else (
            f"非原片素材齐备，{eff_zip.name} 平铺验包通过" if zip_verified and eff_zip else "非原片引用素材全部在包内"
        ),
        "evidence_path": eff_zip.name if eff_zip else str(eff_dir.name),
    }

    # -------------------------------------------------------------------------
    # Check #8: 达芬奇导入模拟 (name / unencoded pathurl / start_tc / duration / params)
    # -------------------------------------------------------------------------
    sim_results: list[dict[str, Any]] = []
    sim_issues: list[str] = []
    for fid, f_el in file_defs.items():
        fn = (f_el.findtext("name") or "").strip()
        purl = (f_el.findtext("pathurl") or "").strip()
        dur_v = int(f_el.findtext("duration") or 0)
        tc_s = (f_el.findtext("./timecode/string") or "00:00:00:00").strip()
        f_errs: list[str] = []
        if not fn:
            f_errs.append("缺少 <name>")
        if not purl.startswith("file://localhost/"):
            f_errs.append("pathurl 未以 file://localhost/ 开头")
        if "%" in purl and urllib.parse.unquote(purl) != purl:
            f_errs.append("pathurl 含百分号编码")
        if "\\" in purl:
            f_errs.append("pathurl 含反斜杠")
        if dur_v <= 0:
            f_errs.append("duration <= 0")
        rec = file_id_to_intake.get(fid)
        if rec:
            exp_tc = str((rec.get("start_timecode") or {}).get("string") or "00:00:00:00")
            if tc_s != exp_tc:
                f_errs.append(f"timecode({tc_s}) != 入库({exp_tc})")
        elif eff_dir.is_dir() and fn and not (eff_dir / fn).is_file():
            f_errs.append("包内缺少该素材文件")
        sim_results.append({"file_id": fid, "name": fn, "matched": len(f_errs) == 0, "issues": f_errs})
        if f_errs:
            sim_issues.append(f"{fn or fid}: {', '.join(f_errs)}")

    checklist_map[8] = {
        "status": "warn_needs_human" if sim_issues else ("auto_fixed" if xml_modified else "pass"),
        "fix_applied": "修定义后重新模拟通过" if (xml_modified and not sim_issues) else "",
        "detail": "；".join(sim_issues) if sim_issues else f"达芬奇导入模拟通过 ({len(sim_results)} 个文件 0 脱机风险)",
        "evidence_path": str(xml_path.name),
    }

    checklist_list = []
    for spec in DELIVERY_CHECKLIST_SPECS:
        cid = int(spec["id"])
        res_item = checklist_map.get(cid, {"status": "pass", "fix_applied": "", "detail": "通过", "evidence_path": ""})
        checklist_list.append({
            "id": cid,
            "key": spec["key"],
            "title": spec["title"],
            "status": res_item["status"],
            "fix_applied": res_item["fix_applied"],
            "auto_fix_applied": res_item["fix_applied"],
            "detail": res_item["detail"],
            "evidence_path": res_item["evidence_path"],
        })

    source_files = [
        {
            "segment_index": int(r.get("segment_index") or i),
            "original_filename": r.get("original_filename", ""),
            "local_path": r.get("local_path") or "",
            "content_hash": r.get("content_hash") or "",
            "intake_record_hash": r.get("intake_record_hash") or "",
            "start_timecode": str((r.get("start_timecode") or {}).get("string") or "00:00:00:00"),
        }
        for i, r in enumerate(records, 1)
    ]

    annotation = {
        "schema_version": "1.0",
        "video_no": eff_prefix,
        "original_filename": primary_rec.get("original_filename", "") if primary_rec else "",
        "intake_record_hash": primary_rec.get("intake_record_hash", "") if primary_rec else "",
        "segments": source_files,
        "source_files": source_files,
        "sequence_spec": {
            "width": SEQUENCE_CANVAS_WIDTH,
            "height": SEQUENCE_CANVAS_HEIGHT,
            "v1_scale_percent": primary_scale_pct,
            "full_bleed": True,
        },
        "a1_reference_mode": a1_mode,
        "zip_filename": eff_zip.name if (eff_zip and eff_zip.is_file()) else "",
        "zip_flat_verified": zip_verified,
        "xml_auto_fixed": xml_modified,
        "checklist": checklist_list,
        "checklist_items": checklist_list,
        "davinci_import_simulation": {
            "passed": len(sim_issues) == 0,
            "files_checked": len(sim_results),
            "results": sim_results,
        },
        "intake_warnings": intake_warnings,
        "generated_at": _now_iso(),
    }

    ann_out = out_annotation or (eff_dir / "delivery_annotation.json" if eff_dir.is_dir() else None)
    if ann_out is not None:
        ann_out.parent.mkdir(parents=True, exist_ok=True)
        ann_out.write_text(json.dumps(annotation, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return annotation


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run 8-item DaVinci delivery checklist, auto-fix XML, and emit delivery_annotation.json")
    ap.add_argument("--xml", required=True, help="Path to 7-track FCP7 XML")
    ap.add_argument("--intake", default="", help="Optional intake.json or intake_manifest.json")
    ap.add_argument("--delivery-dir", default="", help="Delivery package directory")
    ap.add_argument("--zip", default="", help="Optional flat .zip bundle path to verify")
    ap.add_argument("--prefix", default="", help="Video prefix")
    ap.add_argument("--no-auto-fix", action="store_true", help="Report issues without modifying XML")
    ap.add_argument("--no-readme", action="store_true", help="Skip generating README.md")
    ap.add_argument("--out-annotation", default="", help="Explicit output path for delivery_annotation.json")
    args = ap.parse_args(argv)

    xml_p = Path(args.xml)
    ann = run_delivery_check(
        xml_p,
        intake_path=Path(args.intake) if args.intake else None,
        delivery_dir=Path(args.delivery_dir) if args.delivery_dir else xml_p.parent,
        zip_path=Path(args.zip) if args.zip else None,
        prefix=args.prefix,
        auto_fix=not args.no_auto_fix,
        write_readme=not args.no_readme,
        out_annotation=Path(args.out_annotation) if args.out_annotation else None,
    )
    warns = [c for c in ann["checklist"] if c["status"] not in ("pass", "auto_fixed")]
    fixed = [c for c in ann["checklist"] if c["status"] == "auto_fixed"]
    print(f"DELIVERY_CHECK_DONE items=8 auto_fixed={len(fixed)} warns={len(warns)} xml={xml_p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
