#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 2 prayer-scroll dynamic background verifier & exact-duration looper (100% Python 3 stdlib).

- Computes consecutive grayscale frame absolute pixel difference (`compute_mean_frame_diff`)
  to reject static images / Ken-Burns impersonation (`mean_frame_diff < min_diff`).
- Loops genuine motion video to exact `tts_dur_sec` via `-stream_loop -1` and explicit
  `-t <dur:.3f>`, scaling/cropping to 720x1280@30fps H.264 (`-an`).
- Writes `bg_diff_metrics.json` and verifies output duration/dimensions/fps with `ffprobe`.
"""
from __future__ import annotations

import argparse
import json
import math
import shutil
import subprocess
import sys
import wave
from pathlib import Path
from typing import Any

SAMPLE_W = 160
SAMPLE_H = 284


def _find_bin(name: str) -> str:
    found = shutil.which(name)
    return found if found else name


def _parse_fps(rate_str: Any) -> float | None:
    if isinstance(rate_str, (int, float)):
        val = float(rate_str)
        return val if math.isfinite(val) and val > 0 else None
    s = str(rate_str or "").strip()
    if not s:
        return None
    if "/" in s:
        num_s, den_s = s.split("/", 1)
        try:
            num, den = float(num_s), float(den_s)
            if den > 0 and math.isfinite(num) and math.isfinite(den):
                return num / den
        except ValueError:
            return None
        return None
    try:
        val = float(s)
        return val if math.isfinite(val) and val > 0 else None
    except ValueError:
        return None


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


def read_target_duration(tts_probe: Path | None, tts_dur: float | None, ffprobe_bin: str = "ffprobe") -> float:
    if tts_dur is not None:
        dur = float(tts_dur)
        if not math.isfinite(dur) or dur <= 0.0:
            raise ValueError(f"--tts-dur must be > 0, got {tts_dur!r}")
        return dur

    if tts_probe is None:
        raise ValueError("One of --tts-probe or --tts-dur is required")

    p = Path(tts_probe)
    if not p.is_file():
        raise FileNotFoundError(f"TTS probe/audio file not found: {p}")

    if p.suffix.lower() == ".json":
        obj = json.loads(p.read_text(encoding="utf-8-sig"))
        dur = _extract_duration_from_probe(obj)
        if dur is None:
            raise ValueError(f"TTS probe JSON lacks positive duration: {p}")
        return dur

    if p.suffix.lower() == ".wav":
        try:
            with wave.open(str(p), "rb") as wf:
                rate = wf.getframerate()
                frames = wf.getnframes()
                if rate > 0 and frames > 0:
                    return frames / float(rate)
        except (wave.Error, EOFError, OSError):
            pass

    ffprobe = _find_bin(ffprobe_bin)
    proc = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type,duration",
            "-of",
            "json",
            str(p),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed on {p} (exit {proc.returncode}): {proc.stderr}")
    dur = _extract_duration_from_probe(json.loads(proc.stdout or "{}"))
    if dur is None:
        raise ValueError(f"ffprobe returned no valid duration for {p}")
    return dur


def compute_mean_frame_diff(frames: list[bytes]) -> float:
    """Compute mean absolute pixel difference across consecutive grayscale frames."""
    if not isinstance(frames, list) or len(frames) < 2:
        return 0.0

    total_diff = 0
    total_pixels = 0
    for i in range(len(frames) - 1):
        f1 = frames[i]
        f2 = frames[i + 1]
        n = min(len(f1), len(f2))
        if n <= 0:
            continue
        if f1[:n] == f2[:n]:
            total_pixels += n
            continue
        pair_diff = 0
        for a, b in zip(f1[:n], f2[:n]):
            pair_diff += a - b if a >= b else b - a
        total_diff += pair_diff
        total_pixels += n

    if total_pixels <= 0:
        return 0.0
    return round(total_diff / float(total_pixels), 6)


def build_sample_frames_ffmpeg_cmd(
    bg_video: str | Path,
    *,
    sample_w: int = SAMPLE_W,
    sample_h: int = SAMPLE_H,
    sample_fps: float = 3.0,
    max_frames: int = 30,
    ffmpeg_bin: str = "ffmpeg",
) -> list[str]:
    """Build FFmpeg command emitting raw 8-bit grayscale frames to stdout for diff analysis."""
    return [
        str(ffmpeg_bin),
        "-v",
        "error",
        "-i",
        str(bg_video),
        "-vf",
        f"scale={int(sample_w)}:{int(sample_h)},fps={sample_fps:g}",
        "-frames:v",
        str(int(max_frames)),
        "-an",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "gray",
        "pipe:1",
    ]


def _parse_resolution_str(res_str: str | None, default_w: int = 720, default_h: int = 1280) -> tuple[int, int]:
    s = str(res_str or "").strip().lower().replace("×", "x")
    if not s or "{{" in s:
        return int(default_w), int(default_h)
    if "x" in s:
        parts = s.split("x", 1)
        try:
            w, h = int(parts[0].strip()), int(parts[1].strip())
            if w > 0 and h > 0:
                return w, h
        except ValueError:
            pass
    return int(default_w), int(default_h)


def _parse_bool_flag(raw: str | bool | None, default: bool = True) -> bool:
    if isinstance(raw, bool):
        return raw
    s = str(raw or "").strip().lower()
    if not s or "{{" in s:
        return default
    if s in ("1", "true", "yes", "on", "是"):
        return True
    if s in ("0", "false", "no", "off", "none", "否"):
        return False
    return default


def build_loop_ffmpeg_cmd(
    bg_video: str | Path,
    out_path: str | Path,
    target_dur_sec: float,
    *,
    width: int = 720,
    height: int = 1280,
    fps: int = 30,
    seamless_mode: str = "direct",
    ffmpeg_bin: str = "ffmpeg",
) -> list[str]:
    """Build FFmpeg command to loop dynamic background video to exact target duration."""
    dur = float(target_dur_sec)
    if not math.isfinite(dur) or dur <= 0.0:
        raise ValueError(f"target_dur_sec must be > 0, got {target_dur_sec!r}")
    w = int(width)
    h = int(height)
    f = int(fps)
    if w <= 0 or h <= 0 or f <= 0:
        raise ValueError(f"Invalid output video spec: {w}x{h}@{f}fps")

    base_scale_crop = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps={f}"
    if str(seamless_mode or "direct").strip().lower() == "pingpong":
        vf_graph = (
            f"[0:v]{base_scale_crop},split=2[fwd][revsrc];"
            f"[revsrc]reverse[rev];"
            f"[fwd][rev]concat=n=2:v=1:a=0,loop=loop=-1:size=32767:start=0,setpts=N/({f}*TB)[vout]"
        )
        return [
            str(ffmpeg_bin),
            "-y",
            "-v",
            "error",
            "-i",
            str(bg_video),
            "-filter_complex",
            vf_graph,
            "-map",
            "[vout]",
            "-t",
            f"{dur:.3f}",
            "-an",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "veryfast",
            "-crf",
            "18",
            "-movflags",
            "+faststart",
            str(out_path),
        ]

    return [
        str(ffmpeg_bin),
        "-y",
        "-v",
        "error",
        "-stream_loop",
        "-1",
        "-i",
        str(bg_video),
        "-t",
        f"{dur:.3f}",
        "-vf",
        base_scale_crop,
        "-an",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-preset",
        "veryfast",
        "-crf",
        "18",
        "-movflags",
        "+faststart",
        str(out_path),
    ]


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


def _resolve_bg_video_path(bg_video: str | Path, project_dir: str | Path | None = None) -> Path:
    raw = str(bg_video or "").strip()
    if raw and "{{" not in raw and not raw.lower().startswith(("http://", "https://")):
        p = Path(raw)
        if p.is_file():
            return p
        if project_dir:
            cand = Path(project_dir) / p
            if cand.is_file():
                return cand
    if project_dir:
        proj = Path(project_dir)
        for rel in (
            "00_素材/bg_motion.mp4",
            "00_素材/背景视频.mp4",
            "00_原片/bg_motion.mp4",
        ):
            cand = proj / rel
            if cand.is_file() and cand.stat().st_size > 0:
                return cand
        for folder in (proj / "00_素材", proj / "00_原片"):
            if folder.is_dir():
                for child in sorted(folder.iterdir()):
                    if child.is_file() and child.suffix.lower() in (".mp4", ".mov", ".webm", ".mkv") and child.stat().st_size > 0:
                        return child
    return Path(raw or "bg_motion.mp4")


def run_bg_loop(
    bg_video: str | Path,
    out_path: str | Path,
    target_dur_sec: float,
    *,
    project_dir: str | Path | None = None,
    metrics_out: str | Path | None = None,
    width: int = 720,
    height: int = 1280,
    fps: int = 30,
    min_diff: float = 0.5,
    loop_lock: bool = True,
    seamless_mode: str = "auto",
    ffmpeg_bin: str = "ffmpeg",
    ffprobe_bin: str = "ffprobe",
    dry_run: bool = False,
) -> dict[str, Any]:
    bg_p = _resolve_bg_video_path(bg_video, project_dir=project_dir)
    out_p = Path(out_path)
    metrics_p = Path(metrics_out) if metrics_out else (out_p.parent / "bg_diff_metrics.json")

    req_mode = str(seamless_mode or "auto").strip().lower()
    planned_mode = "pingpong" if req_mode == "pingpong" else "direct"
    loop_cmd = build_loop_ffmpeg_cmd(
        bg_p,
        out_p,
        target_dur_sec,
        width=width,
        height=height,
        fps=fps,
        seamless_mode=planned_mode,
        ffmpeg_bin=_find_bin(ffmpeg_bin) if not dry_run else str(ffmpeg_bin),
    )

    if dry_run:
        sample_cmd = build_sample_frames_ffmpeg_cmd(bg_p, ffmpeg_bin=str(ffmpeg_bin))
        metrics_p.parent.mkdir(parents=True, exist_ok=True)
        dry_meta = {
            "dry_run": True,
            "bg_video": str(bg_p),
            "out_video": str(out_p),
            "target_duration_sec": round(float(target_dur_sec), 4),
            "width": int(width),
            "height": int(height),
            "target_resolution": f"{int(width)}x{int(height)}",
            "fps": int(fps),
            "min_diff": float(min_diff),
            "loop_lock_requested": bool(loop_lock),
            "seamless_mode_used": planned_mode,
            "mean_frame_diff": None,
            "loop_seam_diff": None,
            "sample_ffmpeg_cmd": sample_cmd,
            "loop_ffmpeg_cmd": loop_cmd,
        }
        metrics_p.write_text(json.dumps(dry_meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return dry_meta

    if not bg_p.is_file():
        raise FileNotFoundError(f"Background video not found: {bg_p}")

    bg_probe = _probe_video_json(bg_p, ffprobe_bin)
    bg_dur = _extract_duration_from_probe(bg_probe) or 0.0
    sample_fps = 3.0 if (bg_dur <= 0.0 or bg_dur >= 2.0) else 10.0

    ff_bin = _find_bin(ffmpeg_bin)
    sample_cmd = build_sample_frames_ffmpeg_cmd(bg_p, sample_fps=sample_fps, ffmpeg_bin=ff_bin)
    sproc = subprocess.run(sample_cmd, capture_output=True)
    if sproc.returncode != 0:
        err_msg = sproc.stderr.decode("utf-8", errors="replace") if sproc.stderr else ""
        raise RuntimeError(f"Failed sampling grayscale frames from {bg_p} (exit {sproc.returncode}): {err_msg}")

    frame_bytes = SAMPLE_W * SAMPLE_H
    raw_buf = sproc.stdout or b""
    usable = (len(raw_buf) // frame_bytes) * frame_bytes
    frames = [raw_buf[i : i + frame_bytes] for i in range(0, usable, frame_bytes)]
    if len(frames) < 2:
        raise RuntimeError(f"Sampled fewer than 2 frames ({len(frames)}) from {bg_p}; cannot verify motion")

    mean_diff = compute_mean_frame_diff(frames)
    if mean_diff < float(min_diff):
        raise ValueError(
            f"Static background rejected: mean_frame_diff={mean_diff:.6f} < min_diff={float(min_diff):.3f} "
            f"(sampled {len(frames)} frames at {SAMPLE_W}x{SAMPLE_H})"
        )

    loop_seam_diff = compute_mean_frame_diff([frames[0], frames[-1]])
    eff_seamless = planned_mode
    if req_mode == "auto" and (not loop_lock) and loop_seam_diff > 18.0 and (bg_dur <= 0.0 or bg_dur <= 20.0):
        eff_seamless = "pingpong"
    if eff_seamless != planned_mode:
        loop_cmd = build_loop_ffmpeg_cmd(
            bg_p,
            out_p,
            target_dur_sec,
            width=width,
            height=height,
            fps=fps,
            seamless_mode=eff_seamless,
            ffmpeg_bin=ff_bin,
        )

    out_p.parent.mkdir(parents=True, exist_ok=True)
    lproc = subprocess.run(loop_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if lproc.returncode != 0 or not out_p.is_file() or out_p.stat().st_size == 0:
        raise RuntimeError(f"Loop FFmpeg render failed (exit {lproc.returncode}): {lproc.stderr}")

    out_probe = _probe_video_json(out_p, ffprobe_bin)
    v_stream = next((s for s in (out_probe.get("streams") or []) if s.get("codec_type") == "video"), None)
    if v_stream is None:
        raise RuntimeError(f"Rendered loop video has no video stream: {out_p}")

    actual_w = int(v_stream.get("width") or 0)
    actual_h = int(v_stream.get("height") or 0)
    r_fps = _parse_fps(v_stream.get("r_frame_rate"))
    avg_fps = _parse_fps(v_stream.get("avg_frame_rate"))
    actual_dur = _extract_duration_from_probe(out_probe)
    if actual_w != int(width) or actual_h != int(height):
        raise RuntimeError(f"Loop video dimensions {actual_w}x{actual_h} != {width}x{height}")
    if r_fps is None or abs(r_fps - float(fps)) > 0.01:
        raise RuntimeError(f"Loop video r_frame_rate {v_stream.get('r_frame_rate')} != {fps}fps")
    if avg_fps is not None and abs(avg_fps - float(fps)) > 0.05:
        raise RuntimeError(f"Loop video avg_frame_rate {v_stream.get('avg_frame_rate')} deviates from {fps}fps")
    if actual_dur is None or actual_dur <= 0.0:
        raise RuntimeError(f"Loop video missing valid duration: {out_p}")

    dur_diff = abs(actual_dur - float(target_dur_sec))
    if dur_diff > 0.15:
        raise RuntimeError(
            f"Loop video duration {actual_dur:.3f}s differs from target {float(target_dur_sec):.3f}s by {dur_diff:.3f}s > 0.15s"
        )

    metrics = {
        "dry_run": False,
        "bg_video": str(bg_p),
        "out_video": str(out_p),
        "sample_width": SAMPLE_W,
        "sample_height": SAMPLE_H,
        "sampled_frames": len(frames),
        "mean_frame_diff": mean_diff,
        "loop_seam_diff": loop_seam_diff,
        "loop_lock_requested": bool(loop_lock),
        "seamless_mode_used": eff_seamless,
        "min_diff": float(min_diff),
        "passed": True,
        "width": actual_w,
        "height": actual_h,
        "target_resolution": f"{actual_w}x{actual_h}",
        "fps": int(fps),
        "r_frame_rate": v_stream.get("r_frame_rate"),
        "avg_frame_rate": v_stream.get("avg_frame_rate"),
        "target_duration_sec": round(float(target_dur_sec), 4),
        "actual_duration_sec": round(actual_dur, 4),
        "duration_diff_sec": round(dur_diff, 4),
        "loop_ffmpeg_cmd": loop_cmd,
    }
    metrics_p.parent.mkdir(parents=True, exist_ok=True)
    metrics_p.write_text(json.dumps(metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return metrics


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Verify genuine dynamic background motion and loop to exact TTS duration (720p/1080p @30fps)"
    )
    ap.add_argument("--bg-video", required=True, help="Source dynamic background video (~10s)")
    ap.add_argument("--project-dir", default="", help="Optional project root directory for local bg_motion.mp4 fallback")
    ap.add_argument("--tts-probe", default="", help="Path to tts_voice.probe.json or TTS audio file")
    ap.add_argument("--tts-dur", type=float, default=None, help="Explicit target duration in seconds")
    ap.add_argument("--out", required=True, help="Output looped MP4 path")
    ap.add_argument("--metrics-out", default="", help="Output bg_diff_metrics.json path (default: <out.parent>/bg_diff_metrics.json)")
    ap.add_argument("--resolution", default="", help="Optional WxH resolution override (720x1280 or 1080x1920)")
    ap.add_argument("--width", type=int, default=720)
    ap.add_argument("--height", type=int, default=1280)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--loop-lock", default="true", help="Whether source clip was generated with first-last frame lock (true/false)")
    ap.add_argument("--seamless-mode", default="auto", help="Loop mode: auto | direct | pingpong")
    ap.add_argument("--min-diff", type=float, default=0.5, help="Minimum consecutive grayscale mean pixel diff (default: 0.5)")
    ap.add_argument("--ffmpeg", default="ffmpeg")
    ap.add_argument("--ffprobe", default="ffprobe")
    ap.add_argument("--dry-run", action="store_true", help="Write planned metrics and skip external ffmpeg/ffprobe")
    args = ap.parse_args(argv)

    eff_w, eff_h = _parse_resolution_str(args.resolution, default_w=args.width, default_h=args.height)
    eff_loop_lock = _parse_bool_flag(args.loop_lock, default=True)

    probe_arg: Path | None = Path(args.tts_probe) if args.tts_probe else None
    if probe_arg is not None and not probe_arg.is_file() and args.project_dir:
        for alt in ("00_素材/tts_voice.probe.json", "00_素材/tts_voice.wav", "00_素材/tts_voice.mp3"):
            cand = Path(args.project_dir) / alt
            if cand.is_file():
                probe_arg = cand
                break

    target_dur = read_target_duration(
        probe_arg,
        args.tts_dur,
        ffprobe_bin=args.ffprobe,
    )
    res = run_bg_loop(
        args.bg_video,
        args.out,
        target_dur,
        project_dir=args.project_dir or None,
        metrics_out=args.metrics_out or None,
        width=eff_w,
        height=eff_h,
        fps=args.fps,
        min_diff=args.min_diff,
        loop_lock=eff_loop_lock,
        seamless_mode=args.seamless_mode,
        ffmpeg_bin=args.ffmpeg,
        ffprobe_bin=args.ffprobe,
        dry_run=bool(args.dry_run),
    )
    if args.dry_run:
        print(
            f"PRAYER_BG_LOOP_DRY_RUN target={res['target_duration_sec']:.3f}s "
            f"spec={res['width']}x{res['height']}@{res['fps']}fps"
        )
    else:
        print(
            f"PRAYER_BG_LOOP_PASS diff={res['mean_frame_diff']:.4f} dur={res['actual_duration_sec']:.3f}s "
            f"target={res['target_duration_sec']:.3f}s -> {res['out_video']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
