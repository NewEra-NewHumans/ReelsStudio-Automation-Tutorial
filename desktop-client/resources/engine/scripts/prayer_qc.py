#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 8 prayer-scroll head/mid/tail QC frame extractor & CRF-28 preview encoder (100% Python 3 stdlib).

- Computes safe non-black head/mid/tail timestamps inside `(0, duration_sec)`.
- Extracts `<prefix>_qc_head.png`, `<prefix>_qc_mid.png`, `<prefix>_qc_tail.png`.
- Transcodes `<prefix>_预览版.mp4` (`-c:v libx264 -crf 28 -maxrate 1800k -bufsize 3600k`)
  and validates dual audio/video streams and size `<= max_preview_mb`.
- Writes `<prefix>_qc_report.json`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any


def _find_bin(name: str) -> str:
    found = shutil.which(name)
    return found if found else name


def _extract_duration_from_probe(probe_obj: dict[str, Any]) -> float | None:
    if not isinstance(probe_obj, dict):
        return None
    cands: list[Any] = []
    fmt = probe_obj.get("format")
    if isinstance(fmt, dict):
        cands.append(fmt.get("duration"))
    for st in probe_obj.get("streams") or []:
        if isinstance(st, dict):
            cands.append(st.get("duration"))
    for val in cands:
        if val is not None and str(val).strip() != "":
            try:
                num = float(val)
                if math.isfinite(num) and num > 0:
                    return num
            except (TypeError, ValueError):
                continue
    return None


def _probe_video_json(video_path: Path, ffprobe_bin: str) -> dict[str, Any]:
    ffprobe = _find_bin(ffprobe_bin)
    proc = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "stream=index,codec_type,codec_name,width,height,r_frame_rate,avg_frame_rate,duration",
            "-show_entries",
            "format=filename,duration,size",
            "-of",
            "json",
            str(video_path),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed on {video_path} (exit {proc.returncode}): {proc.stderr}")
    return json.loads(proc.stdout or "{}")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def compute_qc_timestamps(duration_sec: float) -> dict[str, float]:
    """Compute head, mid, and tail QC sampling timestamps strictly inside `(0, duration_sec)`."""
    dur = float(duration_sec)
    if not math.isfinite(dur) or dur <= 0.0:
        raise ValueError(f"duration_sec must be > 0, got {duration_sec!r}")

    margin = min(1.5, dur * 0.10)
    head = min(margin, dur * 0.25)
    mid = dur * 0.50
    tail = max(mid + (dur - mid) * 0.50, dur - margin)
    tail = min(tail, dur - min(0.05, dur * 0.02))

    ndigits = 3 if dur >= 0.1 else 6
    head_r = round(head, ndigits)
    mid_r = round(mid, ndigits)
    tail_r = round(tail, ndigits)
    if not (0.0 < head_r < mid_r < tail_r < dur):
        head_r = round(dur * 0.10, 6)
        mid_r = round(dur * 0.50, 6)
        tail_r = round(dur * 0.90, 6)

    return {"head": head_r, "mid": mid_r, "tail": tail_r}


def build_frame_extract_ffmpeg_cmd(
    video_path: str | Path,
    timestamp_sec: float,
    out_png: str | Path,
    *,
    ffmpeg_bin: str = "ffmpeg",
) -> list[str]:
    ts = float(timestamp_sec)
    if not math.isfinite(ts) or ts < 0.0:
        raise ValueError(f"timestamp_sec must be >= 0, got {timestamp_sec!r}")
    return [
        str(ffmpeg_bin),
        "-y",
        "-v",
        "error",
        "-ss",
        f"{ts:.3f}",
        "-i",
        str(video_path),
        "-frames:v",
        "1",
        str(out_png),
    ]


def build_preview_ffmpeg_cmd(
    video_path: str | Path,
    preview_out: str | Path,
    *,
    crf: int = 28,
    ffmpeg_bin: str = "ffmpeg",
) -> list[str]:
    """Build FFmpeg command for CRF-28 (~1.8Mbps maxrate) chat-preview MP4."""
    return [
        str(ffmpeg_bin),
        "-y",
        "-v",
        "error",
        "-i",
        str(video_path),
        "-c:v",
        "libx264",
        "-crf",
        str(int(crf)),
        "-maxrate",
        "1800k",
        "-bufsize",
        "3600k",
        "-preset",
        "veryfast",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-movflags",
        "+faststart",
        str(preview_out),
    ]


def run_prayer_qc(
    video_path: str | Path,
    out_dir: str | Path,
    prefix: str,
    *,
    crf: int = 28,
    max_preview_mb: float = 40.0,
    ffmpeg_bin: str = "ffmpeg",
    ffprobe_bin: str = "ffprobe",
    dry_run: bool = False,
) -> dict[str, Any]:
    vid_p = Path(video_path)
    out_p = Path(out_dir)
    clean_prefix = str(prefix or "").strip()
    if not clean_prefix:
        raise ValueError("--prefix must be non-empty")
    out_p.mkdir(parents=True, exist_ok=True)

    head_png = out_p / f"{clean_prefix}_qc_head.png"
    mid_png = out_p / f"{clean_prefix}_qc_mid.png"
    tail_png = out_p / f"{clean_prefix}_qc_tail.png"
    preview_mp4 = out_p / f"{clean_prefix}_预览版.mp4"
    report_json = out_p / f"{clean_prefix}_qc_report.json"

    eff_ffmpeg = str(ffmpeg_bin) if dry_run else _find_bin(ffmpeg_bin)

    if dry_run:
        dur = 45.0
        for cand in (vid_p.with_suffix(".probe.json"), Path(f"{vid_p}.probe.json")):
            if cand.is_file():
                try:
                    parsed_dur = _extract_duration_from_probe(json.loads(cand.read_text(encoding="utf-8-sig")))
                    if parsed_dur is not None:
                        dur = parsed_dur
                        break
                except Exception:
                    pass
        ts_map = compute_qc_timestamps(dur)
        frame_cmds = {
            tag: build_frame_extract_ffmpeg_cmd(vid_p, ts_map[tag], path, ffmpeg_bin=eff_ffmpeg)
            for tag, path in (("head", head_png), ("mid", mid_png), ("tail", tail_png))
        }
        preview_cmd = build_preview_ffmpeg_cmd(vid_p, preview_mp4, crf=crf, ffmpeg_bin=eff_ffmpeg)
        report = {
            "dry_run": True,
            "prefix": clean_prefix,
            "source_video": str(vid_p),
            "duration_sec": round(dur, 4),
            "timestamps": ts_map,
            "frames": {
                "head": {"path": str(head_png), "timestamp_sec": ts_map["head"]},
                "mid": {"path": str(mid_png), "timestamp_sec": ts_map["mid"]},
                "tail": {"path": str(tail_png), "timestamp_sec": ts_map["tail"]},
            },
            "preview_video": str(preview_mp4),
            "crf": int(crf),
            "max_preview_mb": float(max_preview_mb),
            "frame_cmds": frame_cmds,
            "preview_cmd": preview_cmd,
        }
        report_json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return report

    if not vid_p.is_file():
        raise FileNotFoundError(f"Input video not found: {vid_p}")

    src_probe = _probe_video_json(vid_p, ffprobe_bin)
    dur = _extract_duration_from_probe(src_probe)
    if dur is None or dur <= 0.0:
        raise RuntimeError(f"Source video missing valid duration: {vid_p}")

    ts_map = compute_qc_timestamps(dur)
    frame_targets = [("head", head_png), ("mid", mid_png), ("tail", tail_png)]
    frame_info: dict[str, dict[str, Any]] = {}
    for tag, png_path in frame_targets:
        fcmd = build_frame_extract_ffmpeg_cmd(vid_p, ts_map[tag], png_path, ffmpeg_bin=eff_ffmpeg)
        fproc = subprocess.run(fcmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if fproc.returncode != 0 or not png_path.is_file() or png_path.stat().st_size == 0:
            raise RuntimeError(f"Failed extracting QC {tag} frame (exit {fproc.returncode}): {fproc.stderr}")
        frame_info[tag] = {
            "path": str(png_path),
            "timestamp_sec": ts_map[tag],
            "size_bytes": png_path.stat().st_size,
            "sha256": _sha256_file(png_path),
        }

    preview_cmd = build_preview_ffmpeg_cmd(vid_p, preview_mp4, crf=crf, ffmpeg_bin=eff_ffmpeg)
    pproc = subprocess.run(preview_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if pproc.returncode != 0 or not preview_mp4.is_file() or preview_mp4.stat().st_size == 0:
        raise RuntimeError(f"Preview CRF-{crf} transcode failed (exit {pproc.returncode}): {pproc.stderr}")

    prev_probe = _probe_video_json(preview_mp4, ffprobe_bin)
    v_st = next((s for s in (prev_probe.get("streams") or []) if s.get("codec_type") == "video"), None)
    a_st = next((s for s in (prev_probe.get("streams") or []) if s.get("codec_type") == "audio"), None)
    if v_st is None or a_st is None:
        raise RuntimeError(f"Preview video missing video or audio stream: {preview_mp4}")

    prev_dur = _extract_duration_from_probe(prev_probe)
    if prev_dur is None or prev_dur <= 0.0:
        raise RuntimeError(f"Preview video missing valid duration: {preview_mp4}")

    size_bytes = preview_mp4.stat().st_size
    size_mb = size_bytes / (1024.0 * 1024.0)
    if size_mb > float(max_preview_mb):
        raise RuntimeError(f"Preview video size {size_mb:.2f}MB exceeds limit {float(max_preview_mb):.2f}MB")

    report = {
        "dry_run": False,
        "passed": True,
        "prefix": clean_prefix,
        "source_video": str(vid_p),
        "duration_sec": round(dur, 4),
        "timestamps": ts_map,
        "frames": frame_info,
        "preview_video": str(preview_mp4),
        "preview_duration_sec": round(prev_dur, 4),
        "preview_size_bytes": size_bytes,
        "preview_size_mb": round(size_mb, 3),
        "max_preview_mb": float(max_preview_mb),
        "has_video_stream": True,
        "has_audio_stream": True,
        "crf": int(crf),
        "preview_cmd": preview_cmd,
    }
    report_json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Extract head/mid/tail QC frames and transcode CRF-28 preview MP4 for prayer-scroll pipeline"
    )
    ap.add_argument("--video", required=True, help="Input final MP4 path")
    ap.add_argument("--out-dir", required=True, help="Output directory for QC PNGs and preview MP4")
    ap.add_argument("--prefix", required=True, help="Output filename prefix (e.g. P01)")
    ap.add_argument("--crf", type=int, default=28, help="Preview x264 CRF (default: 28)")
    ap.add_argument("--max-preview-mb", type=float, default=40.0, help="Max preview MP4 size in MB (default: 40)")
    ap.add_argument("--ffmpeg", default="ffmpeg")
    ap.add_argument("--ffprobe", default="ffprobe")
    ap.add_argument("--dry-run", action="store_true", help="Write planned QC report without running ffmpeg/ffprobe")
    args = ap.parse_args(argv)

    res = run_prayer_qc(
        args.video,
        args.out_dir,
        args.prefix,
        crf=args.crf,
        max_preview_mb=args.max_preview_mb,
        ffmpeg_bin=args.ffmpeg,
        ffprobe_bin=args.ffprobe,
        dry_run=bool(args.dry_run),
    )
    if args.dry_run:
        print(
            f"PRAYER_QC_DRY_RUN prefix={res['prefix']} dur={res['duration_sec']:.3f}s "
            f"ts={res['timestamps']}"
        )
    else:
        print(
            f"PRAYER_QC_PASS prefix={res['prefix']} dur={res['preview_duration_sec']:.3f}s "
            f"preview_mb={res['preview_size_mb']:.2f}MB -> {res['preview_video']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
