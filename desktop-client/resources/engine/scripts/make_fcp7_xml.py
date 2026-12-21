#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate a single-track V1+A1 linked FCP7 XML (xmeml v5) from keeps.json.

Upgrades (L4):
- Verbatim original_filename + forward-slash file://localhost/... pathurl with ZERO percent-encoding.
- Hard 1080x1920 full-bleed sequence canvas + automatic V1 scale (1920 / display_height * 100%).
- Supports --intake-json for non-zero start_timecode, exact file parameters, and multi-segment <file> references.
"""
import argparse
import json
import math
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from delivery_checker import (
    _compute_display_height_and_scale,
    load_intake_records,
    set_clip_basic_scale,
)


def qframe(seconds: float, fps: int = 30) -> int:
    return int(math.floor(seconds * fps + 0.5))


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


def format_path_url(media_name: str, media_dir: str = "") -> str:
    raw_name = str(media_name or "").replace("\0", "")
    if media_dir and not (":" in raw_name or raw_name.startswith(("/", "\\"))):
        clean_dir = str(media_dir).replace("\\", "/").rstrip("/")
        fname = raw_name.replace("\\", "/").rsplit("/", 1)[-1]
        full = f"{clean_dir}/{fname}" if clean_dir else fname
    else:
        full = raw_name.replace("\\", "/")
    if full.startswith("file://localhost/"):
        return full
    return "file://localhost/" + full.lstrip("/")


def attach_file(
    ci: ET.Element,
    file_id: str,
    media_name: str,
    dur_f: int,
    fps: int,
    width: int,
    height: int,
    seen_files: set[str],
    media_dir: str = "",
    tc_frame: int = 0,
    tc_string: str = "",
    sample_rate: int = 48000,
    channels: int = 2,
    bit_depth: int = 16,
) -> None:
    if file_id in seen_files:
        ET.SubElement(ci, "file", {"id": file_id})
        return
    seen_files.add(file_id)
    fname = str(media_name).replace("\\", "/").rsplit("/", 1)[-1]
    f = ET.SubElement(ci, "file", {"id": file_id})
    ET.SubElement(f, "name").text = fname
    ET.SubElement(f, "pathurl").text = format_path_url(fname, media_dir)
    rate_el(f, fps)
    ET.SubElement(f, "duration").text = str(dur_f)
    tc_el(f, fps, tc_frame, tc_string=tc_string)
    media = ET.SubElement(f, "media")
    video = ET.SubElement(media, "video")
    sc = ET.SubElement(video, "samplecharacteristics")
    ET.SubElement(sc, "width").text = str(width)
    ET.SubElement(sc, "height").text = str(height)
    ET.SubElement(sc, "pixelaspectratio").text = "Square"
    ET.SubElement(sc, "anamorphic").text = "FALSE"
    ET.SubElement(sc, "fielddominance").text = "none"
    rate_el(sc, fps)
    ET.SubElement(sc, "colordepth").text = "24"
    audio = ET.SubElement(media, "audio")
    asc = ET.SubElement(audio, "samplecharacteristics")
    ET.SubElement(asc, "depth").text = str(bit_depth or 16)
    ET.SubElement(asc, "samplerate").text = str(sample_rate or 48000)
    ET.SubElement(asc, "channelcount").text = str(channels or 2)


def split_keeps_across_segments(keeps: list[list[float]], fps: int, intake_records: list[dict]) -> list[dict]:
    if len(intake_records) <= 1:
        rec = intake_records[0] if intake_records else None
        out = []
        tl = 0
        for i, (s, e) in enumerate(keeps):
            if not (0 <= s < e):
                raise ValueError(f"keep #{i}: bad interval [{s}, {e}]")
            if i and s < keeps[i - 1][1] - 1e-9:
                raise ValueError(f"keep #{i}: overlaps previous keep")
            in_f, out_f = qframe(float(s), fps), qframe(float(e), fps)
            if out_f <= in_f:
                out_f = in_f + 1
            out.append({"seg_idx": 1, "rec": rec, "in_f": in_f, "out_f": out_f, "start_f": tl})
            tl += out_f - in_f
        return out

    seg_spans = []
    cur_off = 0.0
    for idx, rec in enumerate(intake_records, 1):
        dur_s = float(rec.get("duration_seconds") or 0.0)
        tf = int(rec.get("total_frames") or qframe(dur_s, fps))
        if dur_s <= 0 and tf > 0:
            dur_s = tf / float(fps)
        seg_spans.append((idx, rec, cur_off, cur_off + dur_s, tf))
        cur_off += dur_s

    out = []
    tl = 0
    for i, (s, e) in enumerate(keeps):
        if not (0 <= s < e):
            raise ValueError(f"keep #{i}: bad interval [{s}, {e}]")
        if i and s < keeps[i - 1][1] - 1e-9:
            raise ValueError(f"keep #{i}: overlaps previous keep")
        for seg_idx, rec, seg_s, seg_e, seg_tf in seg_spans:
            ov_s = max(float(s), seg_s)
            ov_e = min(float(e), seg_e)
            if ov_e <= ov_s + 1e-6:
                continue
            in_f = max(0, qframe(ov_s - seg_s, fps))
            out_f = qframe(ov_e - seg_s, fps)
            if seg_tf > 0:
                out_f = min(seg_tf, out_f)
            if out_f <= in_f:
                out_f = min(seg_tf, in_f + 1) if seg_tf > in_f else in_f + 1
            out.append({"seg_idx": seg_idx, "rec": rec, "in_f": in_f, "out_f": out_f, "start_f": tl})
            tl += out_f - in_f
    return out


def build(
    keeps_data: dict,
    sequence_name: str = "A1_RoughCut",
    width: int = 1080,
    height: int = 1920,
    media_dir: str = "",
    intake_records: list[dict] | None = None,
) -> tuple[ET.ElementTree, int]:
    fps = int(keeps_data.get("fps", 30))
    seq_w, seq_h = 1080, 1920
    eff_records = list(intake_records or keeps_data.get("segments") or [])
    media_name = (
        eff_records[0]["original_filename"]
        if (eff_records and eff_records[0].get("original_filename"))
        else keeps_data["media_name"]
    )
    keeps = keeps_data["keeps"]
    clip_entries = split_keeps_across_segments(keeps, fps, eff_records)
    total_f = sum(c["out_f"] - c["in_f"] for c in clip_entries)
    default_src_dur_f = max(qframe(float(max(e for _, e in keeps)), fps), total_f)

    xmeml = ET.Element("xmeml", {"version": "5"})
    seq = ET.SubElement(xmeml, "sequence", {"id": "sequence-1"})
    ET.SubElement(seq, "uuid").text = "auto-edit-a1-roughcut-1"
    ET.SubElement(seq, "name").text = sequence_name
    ET.SubElement(seq, "duration").text = str(total_f)
    rate_el(seq, fps)
    tc_el(seq, fps, 0)
    media = ET.SubElement(seq, "media")

    video = ET.SubElement(media, "video")
    fmt = ET.SubElement(video, "format")
    sc = ET.SubElement(fmt, "samplecharacteristics")
    ET.SubElement(sc, "width").text = str(seq_w)
    ET.SubElement(sc, "height").text = str(seq_h)
    ET.SubElement(sc, "pixelaspectratio").text = "Square"
    ET.SubElement(sc, "anamorphic").text = "FALSE"
    ET.SubElement(sc, "fielddominance").text = "none"
    rate_el(sc, fps)
    ET.SubElement(sc, "colordepth").text = "24"
    ET.SubElement(sc, "codec")
    v1 = ET.SubElement(video, "track")
    ET.SubElement(v1, "enabled").text = "TRUE"
    ET.SubElement(v1, "locked").text = "FALSE"

    audio = ET.SubElement(media, "audio")
    ET.SubElement(audio, "numchannels").text = "2"
    ET.SubElement(audio, "channelcount").text = "2"
    afmt = ET.SubElement(audio, "format")
    asc = ET.SubElement(afmt, "samplecharacteristics")
    ET.SubElement(asc, "depth").text = "16"
    ET.SubElement(asc, "samplerate").text = "48000"
    a1 = ET.SubElement(audio, "track")
    ET.SubElement(a1, "enabled").text = "TRUE"
    ET.SubElement(a1, "locked").text = "FALSE"

    seen_files: set[str] = set()
    for idx, entry in enumerate(clip_entries, 1):
        in_f, out_f, start_f = entry["in_f"], entry["out_f"], entry["start_f"]
        end_f = start_f + (out_f - in_f)
        rec = entry["rec"]
        seg_idx = entry["seg_idx"]
        fid = f"file-{seg_idx}"
        seg_name = rec["original_filename"] if (rec and rec.get("original_filename")) else media_name
        seg_dir = media_dir or (rec.get("local_dir", "") if rec else "")
        seg_dur = int(rec.get("total_frames") or 0) if rec else 0
        if seg_dur <= 0:
            seg_dur = max(default_src_dur_f, out_f)
        seg_w = int(rec.get("width") or seq_w) if rec else seq_w
        seg_h = int(rec.get("height") or seq_h) if rec else seq_h
        tc_obj = (rec.get("start_timecode") or {}) if rec else {}
        tc_str = str(tc_obj.get("string") or "00:00:00:00")
        tc_frm = int(tc_obj.get("frame") or 0)
        aud_obj = (rec.get("audio") or {}) if rec else {}
        sr = int(aud_obj.get("sample_rate") or 48000)
        ch = int(aud_obj.get("channels") or 2)
        bd = int(aud_obj.get("bit_depth") or 16)
        _, scale_pct = _compute_display_height_and_scale(rec) if rec else (1920, 100.0)

        for track, cid, mtype_main in ((v1, f"v1-clip-{idx}", "video"), (a1, f"a1-clip-{idx}", "audio")):
            ci = ET.SubElement(track, "clipitem", {"id": cid})
            ET.SubElement(ci, "name").text = str(seg_name).replace("\\", "/").rsplit("/", 1)[-1]
            ET.SubElement(ci, "enabled").text = "TRUE"
            ET.SubElement(ci, "duration").text = str(out_f - in_f)
            rate_el(ci, fps)
            ET.SubElement(ci, "start").text = str(start_f)
            ET.SubElement(ci, "end").text = str(end_f)
            ET.SubElement(ci, "in").text = str(in_f)
            ET.SubElement(ci, "out").text = str(out_f)
            attach_file(
                ci, fid, seg_name, seg_dur, fps, seg_w, seg_h, seen_files, seg_dir,
                tc_frame=tc_frm, tc_string=tc_str, sample_rate=sr, channels=ch, bit_depth=bd,
            )
            if mtype_main == "video" and abs(scale_pct - 100.0) > 0.05:
                set_clip_basic_scale(ci, scale_pct)
            if mtype_main == "audio":
                st = ET.SubElement(ci, "sourcetrack")
                ET.SubElement(st, "mediatype").text = "audio"
                ET.SubElement(st, "trackindex").text = "1"
            for mtype, ref in (("video", f"v1-clip-{idx}"), ("audio", f"a1-clip-{idx}")):
                lnk = ET.SubElement(ci, "link")
                ET.SubElement(lnk, "linkclipref").text = ref
                ET.SubElement(lnk, "mediatype").text = mtype
                ET.SubElement(lnk, "trackindex").text = "1"
                ET.SubElement(lnk, "clipindex").text = str(idx)
    tree = ET.ElementTree(xmeml)
    ET.indent(tree, space="\t")
    return tree, total_f


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build A1 single-track FCP7 XML")
    ap.add_argument("--keeps", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--sequence-name", default="A1_RoughCut")
    ap.add_argument("--media-dir", default="", help="Optional fixed local dir for absolute pathurl")
    ap.add_argument("--intake-json", default="", help="Optional intake.json / intake_manifest.json")
    args = ap.parse_args(argv)
    data = json.loads(Path(args.keeps).read_text(encoding="utf-8"))
    records = load_intake_records(args.intake_json) if args.intake_json else None
    tree, total_f = build(data, args.sequence_name, media_dir=args.media_dir, intake_records=records)
    out_p = Path(args.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    tree.write(out_p, encoding="utf-8", xml_declaration=True)
    print(f"MAKE_FCP7_PASS total_frames={total_f} clips={len(data['keeps'])} out={out_p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
