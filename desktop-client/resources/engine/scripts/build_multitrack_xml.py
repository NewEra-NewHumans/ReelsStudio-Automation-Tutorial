#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build a 7-track DaVinci Resolve FCP7 XML (xmeml v5, dynamic WxH@fps, 00:00:00:00 NDF, empty V4).

v2.0 upgrades:
- Supports --media-dir for Windows/local absolute file://localhost/... pathurls (plus optional bare fallback copy).
- Built-in WAV/MP3/AIFF duration & WAV peak probing + sfx_catalog alignment (start/end/center/peak + offset)
  so pre-silence on SFX like page_flip is automatically skipped/aligned to the hit frame.
"""
import argparse
import json
import math
import re
import struct
import urllib.parse
import xml.etree.ElementTree as ET
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from build_sfx_catalog import ROLE_SPECS, probe_audio_info
from rhythm_template import DEFAULT_TEMPLATES_DIR, load_template, resolve_rhythm_config
from delivery_checker import (
    _compute_display_height_and_scale,
    load_intake_records,
    set_clip_basic_scale,
)
from make_fcp7_xml import split_keeps_across_segments

ROOT_WF = Path(__file__).resolve().parent.parent
DEFAULT_SFX_CATALOG = ROOT_WF / "assets_catalog" / "sfx_catalog.json"


def qframe(seconds: float, fps: int = 30) -> int:
    return int(math.floor(seconds * fps + 0.5))


def quantise_keeps(keeps: list[list[float]], fps: int) -> tuple[list[tuple[int, int, int]], int]:
    clips = []
    tl = 0
    for i, (s, e) in enumerate(keeps):
        if not (0 <= s < e):
            raise ValueError(f"keep #{i}: bad interval [{s}, {e}]")
        if clips and s < keeps[i - 1][1] - 1e-9:
            raise ValueError(f"keep #{i}: overlaps previous keep")
        in_f = qframe(float(s), fps)
        out_f = qframe(float(e), fps)
        if out_f <= in_f:
            out_f = in_f + 1
        clips.append((in_f, out_f, tl))
        tl += out_f - in_f
    return clips, tl


def rate_el(parent: ET.Element, fps: int) -> ET.Element:
    r = ET.SubElement(parent, "rate")
    ET.SubElement(r, "timebase").text = str(fps)
    ET.SubElement(r, "ntsc").text = "FALSE"
    return r


def tc_el(parent: ET.Element, fps: int, frame: int = 0, tc_string: str = "") -> ET.Element:
    tc = ET.SubElement(parent, "timecode")
    rate_el(tc, fps)
    s_val = tc_string.strip() if tc_string else (
        f"{frame // (fps * 3600):02d}:{(frame // (fps * 60)) % 60:02d}:"
        f"{(frame // fps) % 60:02d}:{frame % fps:02d}"
    )
    ET.SubElement(tc, "string").text = s_val
    ET.SubElement(tc, "frame").text = str(frame)
    ET.SubElement(tc, "displayformat").text = "DF" if ";" in s_val else "NDF"
    return tc


def path_url(media_name: str, media_dir: str = "") -> str:
    # Verbatim forward-slash file://localhost/... URL with ZERO percent-encoding
    raw_name = str(media_name or "").replace("\0", "")
    if media_dir and not (":" in raw_name or raw_name.startswith(("/", "\\"))):
        clean_dir = str(media_dir).replace("\\", "/").rstrip("/")
        fname = raw_name.replace("\\", "/").rsplit("/", 1)[-1]
        clean = f"{clean_dir}/{fname}" if clean_dir else fname
    else:
        clean = raw_name.replace("\\", "/")
    if clean.startswith("file://localhost/"):
        return clean
    return "file://localhost/" + clean.lstrip("/")


def _parse_size_tuple(raw: object) -> tuple[int, int] | None:
    if isinstance(raw, (list, tuple)) and len(raw) == 2:
        try:
            w, h = int(raw[0]), int(raw[1])
            if w > 0 and h > 0:
                return w, h
        except (TypeError, ValueError):
            return None
    if isinstance(raw, str):
        m = re.match(r"^\s*(\d+)\s*[xX×]\s*(\d+)\s*$", raw)
        if m:
            w, h = int(m.group(1)), int(m.group(2))
            if w > 0 and h > 0:
                return w, h
    return None


def _probe_png_size(media_name: str, media_dir: str = "") -> tuple[int, int] | None:
    cands: list[Path] = [Path(media_name)]
    if media_dir:
        cands.append(Path(media_dir) / Path(media_name).name)
    for p in cands:
        try:
            if not p.is_file():
                continue
            with p.open("rb") as fh:
                hdr = fh.read(24)
            if len(hdr) >= 24 and hdr[:8] == b"\x89PNG\r\n\x1a\n" and hdr[12:16] == b"IHDR":
                w, h = struct.unpack(">II", hdr[16:24])
                if w > 0 and h > 0:
                    return int(w), int(h)
        except OSError:
            continue
    return None


class FileRegistry:
    def __init__(self, fps: int, width: int, height: int, sample_rate: int = 48000,
                 channels: int = 2, media_dir: str = ""):
        self.fps = fps
        self.width = width
        self.height = height
        self.sample_rate = sample_rate
        self.channels = channels
        self.media_dir = media_dir
        self.seen: dict[tuple[str, str], str] = {}

    def attach(self, ci: ET.Element, media_name: str, dur_f: int, has_video: bool,
               has_audio: bool, is_still: bool = False,
               file_width: int | None = None, file_height: int | None = None,
               tc_frame: int = 0, tc_string: str = "",
               sample_rate: int | None = None, channels: int | None = None,
               bit_depth: int | None = None, media_dir_override: str | None = None):
        eff_dir = self.media_dir if media_dir_override is None else media_dir_override
        key = (f"{eff_dir}::{media_name}", f"{int(has_video)}{int(has_audio)}{int(is_still)}")
        if key in self.seen:
            ET.SubElement(ci, "file", {"id": self.seen[key]})
            return
        fid = f"file-{len(self.seen) + 1}"
        self.seen[key] = fid
        f = ET.SubElement(ci, "file", {"id": fid})
        fname = str(media_name).replace("\\", "/").rsplit("/", 1)[-1]
        ET.SubElement(f, "name").text = fname
        ET.SubElement(f, "pathurl").text = path_url(media_name, eff_dir)
        rate_el(f, self.fps)
        ET.SubElement(f, "duration").text = str(dur_f)
        if not is_still:
            tc_el(f, self.fps, tc_frame, tc_string=tc_string)
        media = ET.SubElement(f, "media")
        if has_video:
            eff_w = int(file_width) if (file_width and int(file_width) > 0) else self.width
            eff_h = int(file_height) if (file_height and int(file_height) > 0) else self.height
            video = ET.SubElement(media, "video")
            sc = ET.SubElement(video, "samplecharacteristics")
            ET.SubElement(sc, "width").text = str(eff_w)
            ET.SubElement(sc, "height").text = str(eff_h)
            ET.SubElement(sc, "pixelaspectratio").text = "Square"
            ET.SubElement(sc, "anamorphic").text = "FALSE"
            ET.SubElement(sc, "fielddominance").text = "none"
            rate_el(sc, self.fps)
            ET.SubElement(sc, "colordepth").text = "24"
        if has_audio:
            audio = ET.SubElement(media, "audio")
            sc = ET.SubElement(audio, "samplecharacteristics")
            ET.SubElement(sc, "depth").text = str(int(bit_depth) if (bit_depth and int(bit_depth) > 0) else 16)
            ET.SubElement(sc, "samplerate").text = str(int(sample_rate) if (sample_rate and int(sample_rate) > 0) else self.sample_rate)
            ET.SubElement(sc, "channelcount").text = str(int(channels) if (channels and int(channels) > 0) else self.channels)


def subtract_intervals(total_f: int, holes: list[tuple[int, int]]) -> list[tuple[int, int]]:
    cur = 0
    kept = []
    for hs, he in sorted(holes):
        hs_c = max(0, min(total_f, hs))
        he_c = max(0, min(total_f, he))
        if hs_c > cur:
            kept.append((cur, hs_c))
        cur = max(cur, he_c)
    if cur < total_f:
        kept.append((cur, total_f))
    return kept


def add_track(parent: ET.Element) -> ET.Element:
    t = ET.SubElement(parent, "track")
    ET.SubElement(t, "enabled").text = "TRUE"
    ET.SubElement(t, "locked").text = "FALSE"
    return t


def add_video_clip(track: ET.Element, cid: str, name: str, fps: int, start_f: int, end_f: int,
                   in_f: int, out_f: int, reg: FileRegistry, src_dur_f: int, is_still: bool = False,
                   file_width: int | None = None, file_height: int | None = None) -> ET.Element:
    ci = ET.SubElement(track, "clipitem", {"id": cid})
    ET.SubElement(ci, "name").text = Path(name).name
    ET.SubElement(ci, "enabled").text = "TRUE"
    ET.SubElement(ci, "duration").text = str(out_f - in_f)
    rate_el(ci, fps)
    ET.SubElement(ci, "start").text = str(start_f)
    ET.SubElement(ci, "end").text = str(end_f)
    ET.SubElement(ci, "in").text = str(in_f)
    ET.SubElement(ci, "out").text = str(out_f)
    reg.attach(
        ci, name, src_dur_f, has_video=True, has_audio=False, is_still=is_still,
        file_width=file_width, file_height=file_height,
    )
    return ci


def add_audio_clip(track: ET.Element, cid: str, name: str, fps: int, start_f: int, end_f: int,
                   in_f: int, out_f: int, reg: FileRegistry, src_dur_f: int, db: float = 0.0,
                   has_video_media: bool = False,
                   tc_frame: int = 0, tc_string: str = "",
                   sample_rate: int | None = None, channels: int | None = None,
                   bit_depth: int | None = None, media_dir_override: str | None = None,
                   file_width: int | None = None, file_height: int | None = None) -> ET.Element:
    ci = ET.SubElement(track, "clipitem", {"id": cid})
    ET.SubElement(ci, "name").text = str(name).replace("\\", "/").rsplit("/", 1)[-1]
    ET.SubElement(ci, "enabled").text = "TRUE"
    ET.SubElement(ci, "duration").text = str(out_f - in_f)
    rate_el(ci, fps)
    ET.SubElement(ci, "start").text = str(start_f)
    ET.SubElement(ci, "end").text = str(end_f)
    ET.SubElement(ci, "in").text = str(in_f)
    ET.SubElement(ci, "out").text = str(out_f)
    reg.attach(
        ci, name, src_dur_f, has_video=has_video_media, has_audio=True, is_still=False,
        file_width=file_width, file_height=file_height,
        tc_frame=tc_frame, tc_string=tc_string,
        sample_rate=sample_rate, channels=channels, bit_depth=bit_depth,
        media_dir_override=media_dir_override,
    )
    st = ET.SubElement(ci, "sourcetrack")
    ET.SubElement(st, "mediatype").text = "audio"
    ET.SubElement(st, "trackindex").text = "1"
    if abs(db) > 1e-6:
        lin = math.pow(10.0, db / 20.0)
        flt = ET.SubElement(ci, "filter")
        eff = ET.SubElement(flt, "effect")
        ET.SubElement(eff, "name").text = "Audio Levels"
        ET.SubElement(eff, "effectid").text = "audiolevels"
        ET.SubElement(eff, "effectcategory").text = "audiolevels"
        ET.SubElement(eff, "effecttype").text = "audiolevels"
        ET.SubElement(eff, "mediatype").text = "audio"
        prm = ET.SubElement(eff, "parameter")
        ET.SubElement(prm, "parameterid").text = "level"
        ET.SubElement(prm, "name").text = "Level"
        ET.SubElement(prm, "valuemin").text = "0"
        ET.SubElement(prm, "valuemax").text = "3.98109"
        ET.SubElement(prm, "value").text = f"{lin:.5f}"
    return ci


def load_sfx_catalog(catalog_path: Path | None = None) -> dict:
    p = catalog_path or DEFAULT_SFX_CATALOG
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8")).get("roles", {})
    return {}


def compute_sfx_placement(ev: dict, fps: int, total_f: int, sfx_file_map: dict,
                          sfx_dur_map: dict, catalog_roles: dict) -> dict | None:
    role = ev["sfx_role"]
    target_f = int(ev["sfx_frame"])
    if target_f >= total_f:
        return None
    spec = catalog_roles.get(role) or ROLE_SPECS.get(role) or {}
    raw_name = sfx_file_map.get(role) or ev.get("sfx_file") or spec.get("full_path") or f"{role}.mp3"

    # Try probing actual audio file if present on disk, else catalog audio_info, else sfx_dur_map
    info = None
    cand_path = Path(raw_name)
    if cand_path.exists() and cand_path.is_file():
        try:
            info = probe_audio_info(cand_path)
        except Exception:
            info = None
    if info is None:
        info = spec.get("audio_info")

    dur_f = int(sfx_dur_map.get(role, 0)) or (max(2, int(info["sec"] * fps)) if info else 45)
    clip_len = min(dur_f, int(spec.get("len", dur_f)))

    align = ev.get("sfx_align") or spec.get("align", "start")
    anchor = None
    if align == "peak":
        peak_sec = info.get("peak_sec") if info else None
        if peak_sec is not None and round(peak_sec * fps) < clip_len:
            anchor = round(peak_sec * fps)
        else:
            align = spec.get("fallback", "start")
    if anchor is None:
        anchor = clip_len if align == "end" else (round(clip_len / 2) if align == "center" else 0)

    offset = int(ev.get("sfx_offset", spec.get("offset", 0)))
    start_f = target_f - anchor + offset
    in_f = 0
    if start_f < 0:
        in_f = -start_f
        start_f = 0
    end_f = min(total_f, start_f + max(2, clip_len - in_f))
    if end_f - start_f < 2:
        return None
    return {
        "name": raw_name,
        "start_f": start_f,
        "end_f": end_f,
        "in_f": in_f,
        "out_f": in_f + (end_f - start_f),
        "src_dur_f": max(dur_f, in_f + (end_f - start_f)),
        "db": float(ev.get("sfx_db", spec.get("db", -6.0))),
    }


def _resolve_card_prefix(assets_data: dict, master_data: dict) -> str:
    raw_p = str(assets_data.get("prefix") or "").strip().rstrip("_")
    if raw_p:
        return raw_p
    seq_n = str(assets_data.get("sequence_name") or "").strip()
    if seq_n:
        stripped = re.sub(r"(?:_(?:7Track|preview))+$", "", seq_n, flags=re.IGNORECASE).strip().rstrip("_")
        if stripped:
            return stripped
    vid = str(master_data.get("video_id") or "").strip()
    if vid:
        cleaned = re.sub(r'[\\/:*?"<>|]+', "_", vid).strip().rstrip("_")
        if cleaned:
            return cleaned
    return ""


def build_multitrack(keeps_data: dict, master_data: dict, assets_data: dict,
                     media_dir: str = "", sfx_catalog_path: Path | None = None,
                     template_id: str = "", templates_dir: Path | None = None,
                     intake_records: list[dict] | None = None) -> tuple[ET.ElementTree, int]:
    fps = int(round(float((keeps_data.get("fps") if isinstance(keeps_data, dict) else 0) or master_data.get("fps") or 30)))
    raw_width = int(
        assets_data.get("width")
        or master_data.get("width")
        or (keeps_data.get("width") if isinstance(keeps_data, dict) else 0)
        or 1080
    )
    raw_height = int(
        assets_data.get("height")
        or master_data.get("height")
        or (keeps_data.get("height") if isinstance(keeps_data, dict) else 0)
        or 1920
    )
    eff_records = list(
        intake_records
        or (assets_data.get("intake_records") if isinstance(assets_data, dict) else None)
        or (keeps_data.get("segments") if isinstance(keeps_data, dict) else None)
        or []
    )
    # Hard canvas rule: whenever intake_records exist or source is non-9:16/low-res (not koubo native 720x1280),
    # sequence is locked to 1080x1920 full-bleed!
    is_koubo_native_720p = (not eff_records) and (raw_width, raw_height) == (720, 1280)
    width = 720 if is_koubo_native_720p else 1080
    height = 1280 if is_koubo_native_720p else 1920
    fallback_v1_scale = round((1920.0 / float(raw_height)) * 100.0, 2) if (not is_koubo_native_720p and raw_height > 0 and raw_height != 1920) else 100.0

    keeps = keeps_data["keeps"] if isinstance(keeps_data, dict) else keeps_data
    v1_entries = split_keeps_across_segments(keeps, fps, eff_records)
    total_f = sum(c["out_f"] - c["in_f"] for c in v1_entries)
    src_v1_dur = max(qframe(float(max(e for _, e in keeps)), fps), total_f)

    explicit_tpl_id = str(template_id or "").strip()
    eff_tpl_id = str(explicit_tpl_id or master_data.get("template_id") or "").strip()
    tpl = load_template(eff_tpl_id, templates_dir, required=bool(explicit_tpl_id)) if eff_tpl_id else None
    rcfg = resolve_rhythm_config(tpl)

    eff_media_dir = media_dir or assets_data.get("media_dir", "") or (eff_records[0].get("local_dir", "") if eff_records else "")

    xmeml = ET.Element("xmeml", {"version": "5"})
    seq = ET.SubElement(xmeml, "sequence", {"id": "sequence-1"})
    ET.SubElement(seq, "uuid").text = "auto-edit-multitrack-1"
    ET.SubElement(seq, "name").text = assets_data.get("sequence_name", "AutoEdit_7Track")
    ET.SubElement(seq, "duration").text = str(total_f)
    rate_el(seq, fps)
    tc_el(seq, fps, 0)
    media = ET.SubElement(seq, "media")

    video = ET.SubElement(media, "video")
    fmt = ET.SubElement(video, "format")
    sc = ET.SubElement(fmt, "samplecharacteristics")
    ET.SubElement(sc, "width").text = str(width)
    ET.SubElement(sc, "height").text = str(height)
    ET.SubElement(sc, "pixelaspectratio").text = "Square"
    ET.SubElement(sc, "anamorphic").text = "FALSE"
    ET.SubElement(sc, "fielddominance").text = "none"
    rate_el(sc, fps)
    ET.SubElement(sc, "colordepth").text = "24"
    ET.SubElement(sc, "codec")

    v1 = add_track(video)
    v2 = add_track(video)
    v3 = add_track(video)
    v4 = add_track(video)

    audio = ET.SubElement(media, "audio")
    ET.SubElement(audio, "numchannels").text = "2"
    ET.SubElement(audio, "channelcount").text = "2"
    afmt = ET.SubElement(audio, "format")
    asc = ET.SubElement(afmt, "samplecharacteristics")
    ET.SubElement(asc, "depth").text = "16"
    ET.SubElement(asc, "samplerate").text = "48000"

    a1 = add_track(audio)
    a2 = add_track(audio)
    a3 = add_track(audio)

    reg = FileRegistry(fps, width, height, media_dir=eff_media_dir)
    main_media = (
        eff_records[0]["original_filename"]
        if (eff_records and eff_records[0].get("original_filename"))
        else assets_data["media_name"]
    )
    a1_audio = str(
        assets_data.get("a1_audio_name")
        or assets_data.get("denoised_audio_name")
        or ""
    ).strip()
    use_separate_a1 = bool(
        a1_audio
        and str(a1_audio).replace("\\", "/").rsplit("/", 1)[-1] != str(main_media).replace("\\", "/").rsplit("/", 1)[-1]
    )

    for idx, entry in enumerate(v1_entries, 1):
        in_f, out_f, start_f = entry["in_f"], entry["out_f"], entry["start_f"]
        end_f = start_f + (out_f - in_f)
        rec = entry["rec"]
        seg_name = rec["original_filename"] if (rec and rec.get("original_filename")) else main_media
        seg_dir = media_dir or assets_data.get("media_dir", "") or (rec.get("local_dir", "") if rec else eff_media_dir)
        seg_dur = int(rec.get("total_frames") or 0) if rec else 0
        if seg_dur <= 0:
            seg_dur = max(src_v1_dur, out_f)
        seg_w = int(rec.get("width") or raw_width) if rec else raw_width
        seg_h = int(rec.get("height") or raw_height) if rec else raw_height
        tc_obj = (rec.get("start_timecode") or {}) if rec else {}
        tc_str = str(tc_obj.get("string") or "00:00:00:00")
        tc_frm = int(tc_obj.get("frame") or 0)
        aud_obj = (rec.get("audio") or {}) if rec else {}
        sr = int(aud_obj.get("sample_rate") or 0) or None
        ch = int(aud_obj.get("channels") or 0) or None
        bd = int(aud_obj.get("bit_depth") or 0) or None
        _, scale_pct = _compute_display_height_and_scale(rec) if rec else (raw_height, fallback_v1_scale)

        ci_v = ET.SubElement(v1, "clipitem", {"id": f"v1-clip-{idx}"})
        ET.SubElement(ci_v, "name").text = str(seg_name).replace("\\", "/").rsplit("/", 1)[-1]
        ET.SubElement(ci_v, "enabled").text = "TRUE"
        ET.SubElement(ci_v, "duration").text = str(out_f - in_f)
        rate_el(ci_v, fps)
        ET.SubElement(ci_v, "start").text = str(start_f)
        ET.SubElement(ci_v, "end").text = str(end_f)
        ET.SubElement(ci_v, "in").text = str(in_f)
        ET.SubElement(ci_v, "out").text = str(out_f)
        reg.attach(
            ci_v,
            seg_name,
            seg_dur,
            has_video=True,
            has_audio=bool((not use_separate_a1) or sr or ch),
            file_width=seg_w,
            file_height=seg_h,
            tc_frame=tc_frm,
            tc_string=tc_str,
            sample_rate=sr,
            channels=ch,
            bit_depth=bd,
            media_dir_override=seg_dir,
        )
        if abs(scale_pct - 100.0) > 0.05:
            set_clip_basic_scale(ci_v, scale_pct)
        if not use_separate_a1:
            for mtype, ref in (("video", f"v1-clip-{idx}"), ("audio", f"a1-clip-{idx}")):
                lnk = ET.SubElement(ci_v, "link")
                ET.SubElement(lnk, "linkclipref").text = ref
                ET.SubElement(lnk, "mediatype").text = mtype
                ET.SubElement(lnk, "trackindex").text = "1"
                ET.SubElement(lnk, "clipindex").text = str(idx)

        a1_src_name = a1_audio if use_separate_a1 else seg_name
        a1_in = in_f if not (use_separate_a1 and len(eff_records) > 1) else start_f
        a1_out = out_f if not (use_separate_a1 and len(eff_records) > 1) else end_f
        a1_dur = max(src_v1_dur, a1_out) if use_separate_a1 else seg_dur
        ci_a = add_audio_clip(
            a1,
            f"a1-clip-{idx}",
            a1_src_name,
            fps,
            start_f,
            end_f,
            a1_in,
            a1_out,
            reg,
            a1_dur,
            0.0,
            has_video_media=not use_separate_a1,
            tc_frame=0 if use_separate_a1 else tc_frm,
            tc_string="00:00:00:00" if use_separate_a1 else tc_str,
            sample_rate=None if use_separate_a1 else sr,
            channels=None if use_separate_a1 else ch,
            bit_depth=None if use_separate_a1 else bd,
            media_dir_override=eff_media_dir if use_separate_a1 else seg_dir,
            file_width=None if use_separate_a1 else seg_w,
            file_height=None if use_separate_a1 else seg_h,
        )
        if not use_separate_a1:
            for mtype, ref in (("video", f"v1-clip-{idx}"), ("audio", f"a1-clip-{idx}")):
                lnk = ET.SubElement(ci_a, "link")
                ET.SubElement(lnk, "linkclipref").text = ref
                ET.SubElement(lnk, "mediatype").text = mtype
                ET.SubElement(lnk, "trackindex").text = "1"
                ET.SubElement(lnk, "clipindex").text = str(idx)

    eff_prefix = _resolve_card_prefix(assets_data, master_data)
    card_holes = []
    card_file_map = assets_data.get("scripture_cards") or {}
    card_size_map = assets_data.get("scripture_card_sizes") or {}
    for c_idx, card in enumerate(master_data.get("scripture_cards", []), 1):
        sf = max(0, qframe(float(card["start_sec"]), fps))
        ef = min(total_f, qframe(float(card["end_sec"]), fps))
        if ef <= sf:
            continue
        card_holes.append((sf, ef))
        cid = str(card["card_id"])
        mapped_name = str(card_file_map.get(cid) or "").strip() if isinstance(card_file_map, dict) else ""
        if mapped_name:
            cid_name = mapped_name
        elif eff_prefix:
            cid_stem = cid if cid.startswith(f"{eff_prefix}_") else f"{eff_prefix}_{cid}"
            cid_name = f"{cid_stem}.mp4"
        else:
            cid_name = f"{cid}.mp4"
        c_sz = _parse_size_tuple(card_size_map.get(cid))
        add_video_clip(
            v3, f"v3-card-{c_idx}", cid_name, fps, sf, ef, 0, ef - sf, reg, ef - sf,
            file_width=c_sz[0] if c_sz else None,
            file_height=c_sz[1] if c_sz else None,
        )

    subs_green = assets_data.get("subs_green_name", "subs_green.mp4")
    sub_sz = _parse_size_tuple(assets_data.get("subs_green_size"))
    for s_idx, (seg_s, seg_e) in enumerate(subtract_intervals(total_f, card_holes), 1):
        add_video_clip(
            v2, f"v2-sub-{s_idx}", subs_green, fps, seg_s, seg_e, seg_s, seg_e, reg, total_f,
            file_width=sub_sz[0] if sub_sz else None,
            file_height=sub_sz[1] if sub_sz else None,
        )

    # Optional V4 top title PNG (default first 4.0s or demand-specified duration).
    # Bottom-right Burmese AI watermark (ai_watermark_my.png) has been permanently cancelled and is never added to tracks.
    title_png_name = str(assets_data.get("title_png_name") or assets_data.get("title_png") or "").strip()

    if title_png_name and total_f > 0:
        raw_title_dur = (
            assets_data.get("title_duration_sec")
            or (master_data.get("title") or {}).get("show_end_sec")
            or 4.0
        )
        try:
            title_dur_sec = float(raw_title_dur)
        except (TypeError, ValueError):
            title_dur_sec = 4.0
        if title_dur_sec <= 0:
            title_dur_sec = 4.0
        title_end_f = min(total_f, max(1, qframe(title_dur_sec, fps)))
        t_sz = _parse_size_tuple(assets_data.get("title_png_size")) or _probe_png_size(title_png_name, eff_media_dir)
        add_video_clip(
            v4, "v4-title-1", title_png_name, fps, 0, title_end_f, 0, title_end_f, reg, title_end_f,
            is_still=True,
            file_width=t_sz[0] if t_sz else None,
            file_height=t_sz[1] if t_sz else None,
        )

    bgm_name = assets_data.get("bgm_name") or Path(master_data["bgm"]["track_path"]).name
    tpl_bgm_db = (((tpl or {}).get("rhythm") or {}).get("bgm") or {}).get("relative_db")
    raw_master_db = (master_data.get("bgm") or {}).get("relative_db")
    if explicit_tpl_id and tpl is not None and tpl_bgm_db is not None:
        bgm_db = float(rcfg["bgm"]["relative_db"])
    elif raw_master_db is not None:
        bgm_db = float(raw_master_db)
    else:
        bgm_db = float(rcfg["bgm"]["relative_db"])
    if bgm_name and total_f > 0:
        add_audio_clip(a2, "a2-bgm-1", bgm_name, fps, 0, total_f, 0, total_f, reg, total_f, bgm_db)

    catalog_roles = load_sfx_catalog(sfx_catalog_path)
    sfx_list = [
        e for e in master_data.get("fx_events", [])
        if e.get("sfx_role") and e.get("sfx_frame") is not None
    ]
    sfx_list.sort(key=lambda e: int(e["sfx_frame"]))
    sfx_file_map = assets_data.get("sfx_files", {})
    sfx_dur_map = assets_data.get("sfx_durations_frames", {})
    planned_sfx = []
    for e in sfx_list:
        ps = compute_sfx_placement(e, fps, total_f, sfx_file_map, sfx_dur_map, catalog_roles)
        if not ps:
            continue
        if planned_sfx and ps["start_f"] < planned_sfx[-1]["end_f"]:
            prev_dur = ps["start_f"] - planned_sfx[-1]["start_f"]
            planned_sfx[-1]["end_f"] = ps["start_f"]
            planned_sfx[-1]["out_f"] = planned_sfx[-1]["in_f"] + prev_dur
        planned_sfx.append(ps)

    for idx, ps in enumerate(planned_sfx, 1):
        if ps["end_f"] - ps["start_f"] < 2:
            continue
        add_audio_clip(
            a3, f"a3-sfx-{idx}", ps["name"], fps,
            ps["start_f"], ps["end_f"], ps["in_f"], ps["out_f"],
            reg, ps["src_dur_f"], ps["db"],
        )

    tree = ET.ElementTree(xmeml)
    ET.indent(tree, space="\t")
    return tree, total_f


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build 7-track DaVinci Resolve FCP7 XML")
    ap.add_argument("--keeps", required=True)
    ap.add_argument("--master", required=True)
    ap.add_argument("--assets", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--media-dir", default="", help="Fixed local media dir for Windows/local absolute pathurl")
    ap.add_argument("--a1-audio", default="", help="Optional denoised A1 audio filename/path (overrides raw video audio on A1)")
    ap.add_argument("--title-png", default="", help="Optional V4 top title PNG filename/path")
    ap.add_argument("--title-duration-sec", type=float, default=0.0, help="Optional V4 title duration in seconds (default 4.0s)")
    ap.add_argument("--sfx-catalog", default="", help="Optional sfx_catalog.json override")
    ap.add_argument("--template", default="", help="Rhythm template ID (e.g. R-001) or JSON path")
    ap.add_argument("--templates-dir", default=str(DEFAULT_TEMPLATES_DIR), help="Rhythm FX templates directory")
    ap.add_argument("--intake-json", default="", help="Optional intake.json / intake_manifest.json (single source of truth)")
    args = ap.parse_args(argv)

    keeps_data = json.loads(Path(args.keeps).read_text(encoding="utf-8"))
    master_data = json.loads(Path(args.master).read_text(encoding="utf-8"))
    assets_data = json.loads(Path(args.assets).read_text(encoding="utf-8"))
    intake_recs = load_intake_records(args.intake_json) if args.intake_json else None
    if args.a1_audio:
        assets_data["a1_audio_name"] = args.a1_audio
    if args.title_png:
        assets_data["title_png_name"] = args.title_png
    if args.title_duration_sec and args.title_duration_sec > 0:
        assets_data["title_duration_sec"] = args.title_duration_sec
    sfx_cat = Path(args.sfx_catalog) if args.sfx_catalog else None
    tpl_dir = Path(args.templates_dir) if args.templates_dir else None

    out_p = Path(args.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    tree, total_f = build_multitrack(
        keeps_data,
        master_data,
        assets_data,
        media_dir=args.media_dir,
        sfx_catalog_path=sfx_cat,
        template_id=args.template,
        templates_dir=tpl_dir,
        intake_records=intake_recs,
    )
    tree.write(out_p, encoding="utf-8", xml_declaration=True)

    # If --media-dir is set, also emit a bare-name backup XML for portable relinking
    eff_dir = args.media_dir or assets_data.get("media_dir", "") or (intake_recs[0].get("local_dir", "") if intake_recs else "")
    if eff_dir:
        bare_recs = [dict(r, local_dir="") for r in intake_recs] if intake_recs else None
        bare_tree, _ = build_multitrack(
            keeps_data,
            master_data,
            {**assets_data, "media_dir": ""},
            media_dir="",
            sfx_catalog_path=sfx_cat,
            template_id=args.template,
            templates_dir=tpl_dir,
            intake_records=bare_recs,
        )
        bare_p = out_p.with_name(out_p.stem + "_裸名备用.xml")
        bare_tree.write(bare_p, encoding="utf-8", xml_declaration=True)

    eff_fps = int(round(float((keeps_data.get("fps") if isinstance(keeps_data, dict) else 0) or master_data.get("fps") or 30)))
    print(f"MULTITRACK_XML_PASS: 7 tracks, total_frames={total_f} ({total_f/max(1, eff_fps):.2f}s@{eff_fps}fps) -> {out_p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
