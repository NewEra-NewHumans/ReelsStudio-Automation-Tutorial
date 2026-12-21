#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Media intake detailed extractor & immediate risk reporter (100% Python stdlib + local FFmpeg/FFprobe).

Implements `# 视频信息与交付检查规格` Layer 1 contract:
- Group A (Identity): segment_index, verbatim original_filename, local_dir, local_path, unencoded pathurl,
  file_size_bytes, fast_sha256 (head 64KB + tail 64KB + uint64le size) & intake_record_hash.
- Group B (Container & Codec): container, video_codec, codec_profile_level, pixel_format, bit_depth,
  color_space (primaries/transfer/matrix/hdr), dual-checked frame_rate_mode (CFR/VFR), exact frame_rate,
  video_bitrate, audio (codec, sample_rate, channels, bit_depth, track_count, level_mean_db, level_peak_db).
- Group C (Time & Dimensions): duration_seconds (ms precision), total_frames, start_timecode (string + frame),
  width, height, display_width, display_height, sar, dar, rotation, timebase, 1080x1920 full-bleed sequence_spec.
- Group D (Audio Self-Check): RMS valley detection (`rms_v1`) with automatic loudness normalization when mean < -40dB.
- 10 Risk Checks: prompt/warning + auto-fix suggestions only; never blocks or renames original files.
"""
from __future__ import annotations

import argparse
import array
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import statistics
import struct
import subprocess
import sys
from typing import Any

FAST_HASH_CHUNK_BYTES = 65536
SEQUENCE_CANVAS_WIDTH = 1080
SEQUENCE_CANVAS_HEIGHT = 1920
TARGET_ASPECT_9_16 = 9.0 / 16.0

SUPPORTED_MEDIA_EXTS = frozenset({
    ".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".ts", ".mts", ".m2ts", ".flv", ".wmv",
    ".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".aiff", ".aif",
})

DELIVERY_CHECKLIST_SPECS = (
    {"id": 1, "key": "source_identity_tc", "title": "原片逐字原名、路径、起始时间码与入库记录一致", "autoFixHint": "自动改XML引用，不改文件名"},
    {"id": 2, "key": "sequence_full_bleed", "title": "序列1080x1920满幅，V1缩放=1920/原片显示高×100%，无黑边", "autoFixHint": "自动改序列与缩放"},
    {"id": 3, "key": "file_defs_match_probe", "title": "file定义与包内实际文件逐项一致（帧数/宽高/采样率/声道/位深）", "autoFixHint": "按实际参数自动重写定义"},
    {"id": 4, "key": "clip_bounds_valid", "title": "每条clip out ≤ file duration，且end-start=out-in", "autoFixHint": "自动钳回或修时轴并标注"},
    {"id": 5, "key": "a1_reference_mode", "title": "A1分清粗剪单条/原音频分段", "autoFixHint": "自动改引用方式并标注"},
    {"id": 6, "key": "manifest_readme_sync", "title": "包内清单与README一致，README原片名逐字、导入步骤正确", "autoFixHint": "改README/补文件重打"},
    {"id": 7, "key": "bundle_flat_zip_valid", "title": "引用文件除原片外全在包内，zip验包无损坏、平铺无子文件夹", "autoFixHint": "补文件重打"},
    {"id": 8, "key": "davinci_import_sim", "title": "导入模拟：按达芬奇匹配规则（名/路径/时间码/时长/参数）逐文件模拟", "autoFixHint": "修定义再模拟，结果写入标注"},
)


def find_media_tool(tool_name: str) -> str | None:
    found = shutil.which(tool_name)
    if found:
        return found
    exe = f"{tool_name}.exe" if os.name == "nt" else tool_name
    home = Path.home()
    candidates = [
        home / "ffmpeg" / "bin" / exe,
        Path(r"C:\Users\Clara\ffmpeg\bin") / exe,
        Path("/opt/homebrew/bin") / exe,
        Path("/usr/local/bin") / exe,
    ]
    for cand in candidates:
        try:
            if cand.is_file():
                return str(cand)
        except OSError:
            continue
    return None


def compute_fast_sha256(file_path: Path | str) -> tuple[int, str]:
    """Compute cross-platform fast_sha256:<hex> over [head 64KB] + [tail 64KB] + [uint64le size]."""
    p = Path(file_path)
    size = p.stat().st_size
    with p.open("rb") as fh:
        head = fh.read(min(size, FAST_HASH_CHUNK_BYTES))
        tail_offset = max(0, size - FAST_HASH_CHUNK_BYTES)
        fh.seek(tail_offset)
        tail = fh.read(min(size, FAST_HASH_CHUNK_BYTES))
    size_le8 = struct.pack("<Q", size)
    digest = hashlib.sha256(head + tail + size_le8).hexdigest().lower()
    return size, f"fast_sha256:{digest}"


def build_unencoded_file_url(local_dir: str, original_filename: str) -> str:
    """Join local_dir and verbatim original_filename with forward slashes and ZERO percent-encoding."""
    fname = str(original_filename or "").replace("\x00", "")
    d_raw = str(local_dir or "").replace("\x00", "")
    if not d_raw and not fname:
        return ""
    if not d_raw:
        joined = fname.replace("\\", "/")
    else:
        clean_dir = d_raw.replace("\\", "/").rstrip("/")
        clean_name = fname.lstrip("/\\")
        joined = f"{clean_dir}/{clean_name}" if clean_name else clean_dir
    if joined.startswith("file://localhost/"):
        return joined
    if joined.startswith("file:///"):
        return "file://localhost/" + joined[len("file:///"):]
    stripped = joined[1:] if joined.startswith("/") else joined
    return f"file://localhost/{stripped}"


def parse_fraction(raw: Any) -> float | None:
    if isinstance(raw, (int, float)):
        val = float(raw)
        return val if math.isfinite(val) and val > 0 else None
    s = str(raw or "").strip()
    if not s:
        return None
    m = re.match(r"^(\d+(?:\.\d+)?)\s*[:/]\s*(\d+(?:\.\d+)?)$", s)
    if m:
        num, den = float(m.group(1)), float(m.group(2))
        if den > 0 and math.isfinite(num / den) and (num / den) > 0:
            return num / den
        return None
    try:
        val = float(s)
        return val if math.isfinite(val) and val > 0 else None
    except ValueError:
        return None


def normalize_rotation(raw_rot: Any) -> int:
    try:
        n = int(round(float(raw_rot)))
    except (TypeError, ValueError):
        return 0
    mod = ((n % 360) + 360) % 360
    if mod in (0, 90, 180, 270):
        return mod
    return n


def compute_display_dimensions(width: int, height: int, rotation: int = 0, sar: str = "1:1") -> tuple[int, int, float]:
    if width <= 0 or height <= 0:
        return 0, 0, 100.0
    sar_ratio = parse_fraction(sar) or 1.0
    scaled_w = max(1, int(round(width * sar_ratio)))
    rot = normalize_rotation(rotation)
    if rot in (90, 270):
        disp_w, disp_h = height, scaled_w
    else:
        disp_w, disp_h = scaled_w, height
    v1_scale = round((SEQUENCE_CANVAS_HEIGHT / float(disp_h)) * 100.0, 4) if disp_h > 0 else 100.0
    return disp_w, disp_h, v1_scale


def parse_timecode_to_frame(tc_str: str, nominal_fps: int = 30) -> int | None:
    s = str(tc_str or "").strip()
    m = re.match(r"^(\d{2,}):(\d{2}):(\d{2})([:;])(\d{2,3})$", s)
    if not m:
        return None
    tb = max(1, int(nominal_fps or 30))
    hh, mm, ss, ff = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(5))
    return (((hh * 60 + mm) * 60 + ss) * tb) + ff


def frame_to_timecode_string(frame: int, nominal_fps: int = 30, drop_frame: bool = False) -> str:
    tb = max(1, int(nominal_fps or 30))
    f = max(0, int(frame or 0))
    hh = f // (tb * 3600)
    rem_h = f % (tb * 3600)
    mm = rem_h // (tb * 60)
    rem_m = rem_h % (tb * 60)
    ss = rem_m // tb
    ff = rem_m % tb
    sep = ";" if drop_frame else ":"
    return f"{hh:02d}:{mm:02d}:{ss:02d}{sep}{ff:02d}"


def has_special_filename_chars(filename: str) -> bool:
    s = str(filename or "")
    return bool(s and re.search(r"[^A-Za-z0-9._-]", s))


def infer_bit_depth(v_stream: dict[str, Any]) -> int:
    raw_b = v_stream.get("bits_per_raw_sample")
    if raw_b is not None and str(raw_b).strip().isdigit():
        val = int(str(raw_b).strip())
        if val > 0:
            return val
    pix = str(v_stream.get("pix_fmt") or "").lower()
    if any(tok in pix for tok in ("12le", "12be", "p12")):
        return 12
    if any(tok in pix for tok in ("10le", "10be", "p010", "p10")):
        return 10
    return 8


def format_profile_level(v_stream: dict[str, Any]) -> str:
    prof = str(v_stream.get("profile") or "").strip()
    lvl_raw = v_stream.get("level")
    lvl_str = ""
    if lvl_raw is not None and str(lvl_raw).lstrip("-").isdigit():
        lv = int(lvl_raw)
        if lv > 0:
            lvl_str = f"L{lv / 10.0:.1f}" if lv >= 10 and lv < 100 else (f"L{lv / 30.0:.1f}" if lv >= 100 else f"L{lv}")
    if prof and lvl_str:
        return f"{prof}@{lvl_str}"
    return prof or lvl_str


def compute_record_hash(record: dict[str, Any]) -> str:
    """Produce canonical intake_sha256:<hex> identical to JS computeRecordHash()."""
    tc = record.get("start_timecode") or {}
    aud = record.get("audio") or {}
    canonical_payload = {
        "segment_index": int(record.get("segment_index") or 1),
        "original_filename": str(record.get("original_filename") or ""),
        "local_dir": str(record.get("local_dir") or ""),
        "file_size_bytes": int(record.get("file_size_bytes") or 0),
        "content_hash": str(record.get("content_hash") or ""),
        "container": str(record.get("container") or ""),
        "video_codec": str(record.get("video_codec") or ""),
        "frame_rate": str(record.get("frame_rate") or ""),
        "duration_ms": int(round(float(record.get("duration_seconds") or 0.0) * 1000)),
        "total_frames": int(record.get("total_frames") or 0),
        "start_tc": str(tc.get("string") or "00:00:00:00"),
        "start_tc_frame": int(tc.get("frame") or 0),
        "width": int(record.get("width") or 0),
        "height": int(record.get("height") or 0),
        "rotation": int(record.get("rotation") or 0),
        "audio_sr": int(aud.get("sample_rate") or 0),
        "audio_ch": int(aud.get("channels") or 0),
    }
    encoded = json.dumps(canonical_payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return f"intake_sha256:{hashlib.sha256(encoded).hexdigest().lower()}"


def sample_vfr_packet_variance(ffprobe_bin: str, media_path: Path, duration_sec: float) -> tuple[bool, float]:
    """Sample video packet PTS timestamps across start/middle/end windows to detect hidden VFR (CV > 0.05)."""
    intervals = ["%+2"]
    if duration_sec > 8.0:
        mid = max(2.0, duration_sec * 0.5 - 1.0)
        end = max(4.0, duration_sec - 2.5)
        intervals = [f"0%+2,{mid:.2f}%+2,{end:.2f}%+2"]
    cmd = [
        ffprobe_bin, "-v", "error",
        "-protocol_whitelist", "file,pipe",
        "-read_intervals", intervals[0],
        "-select_streams", "v:0",
        "-show_entries", "packet=pts_time,dts_time",
        "-of", "json",
        "-i", str(media_path),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15)
        if proc.returncode != 0 or not proc.stdout:
            return False, 0.0
        data = json.loads(proc.stdout)
        packets = data.get("packets") or []
        pts_list: list[float] = []
        for pkt in packets:
            raw_t = pkt.get("pts_time") if pkt.get("pts_time") is not None else pkt.get("dts_time")
            if raw_t is None:
                continue
            try:
                t_val = float(raw_t)
                if math.isfinite(t_val):
                    pts_list.append(t_val)
            except (TypeError, ValueError):
                continue
        if len(pts_list) < 8:
            return False, 0.0
        pts_list.sort()
        deltas = [pts_list[i] - pts_list[i - 1] for i in range(1, len(pts_list))]
        # Filter out seeks across read_intervals (> 0.5s jump) and zero duplicates
        frame_deltas = [d for d in deltas if 0.002 <= d <= 0.4]
        if len(frame_deltas) < 6:
            return False, 0.0
        mean_d = statistics.fmean(frame_deltas)
        if mean_d <= 0:
            return False, 0.0
        stdev_d = statistics.pstdev(frame_deltas)
        cv = stdev_d / mean_d
        return cv > 0.05, round(cv, 4)
    except Exception:
        return False, 0.0


def analyze_audio_and_valleys(
    ffmpeg_bin: str | None,
    media_path: Path,
    *,
    noise_db: float = -35.0,
    min_duration: float = 0.18,
    big_valley_sec: float = 0.40,
    low_level_threshold_db: float = -40.0,
    target_norm_db: float = -23.0,
) -> dict[str, Any]:
    """Single-pass 16kHz mono s16le decode: measures mean/peak dBFS, auto-normalizes if < -40dB, and extracts rms_v1 valleys."""
    now_iso = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    empty_res: dict[str, Any] = {
        "level_mean_db": None,
        "level_peak_db": None,
        "valley": {
            "method": "rms_v1",
            "version": "1.0",
            "count": 0,
            "generated_at": now_iso,
            "normalized_for_detection": False,
            "intervals": [],
        },
    }
    if not ffmpeg_bin:
        return empty_res

    cmd = [
        ffmpeg_bin, "-nostdin", "-hide_banner", "-v", "error",
        "-protocol_whitelist", "file,pipe",
        "-i", str(media_path),
        "-vn", "-sn", "-dn",
        "-ac", "1", "-ar", "16000", "-f", "s16le", "pipe:1",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=90)
        if proc.returncode != 0 or not proc.stdout:
            return empty_res
        raw = proc.stdout[: (len(proc.stdout) // 2) * 2]
        if len(raw) < 640:
            return empty_res
        samples = array.array("h")
        samples.frombytes(raw)
        if sys.byteorder != "little":
            samples.byteswap()
    except Exception:
        return empty_res

    total_n = len(samples)
    win = 320  # 20ms @ 16kHz
    n_wins = total_n // win
    if n_wins <= 0:
        return empty_res

    win_sq_sums: list[float] = []
    peak_abs = 0
    total_sq = 0.0
    for i in range(n_wins):
        off = i * win
        chunk = samples[off : off + win]
        sq = 0.0
        for s in chunk:
            a = abs(s)
            if a > peak_abs:
                peak_abs = a
            sq += float(s) * float(s)
        win_sq_sums.append(sq)
        total_sq += sq

    full_scale = 32768.0
    overall_rms = math.sqrt(total_sq / float(n_wins * win)) / full_scale
    peak_norm = peak_abs / full_scale
    mean_db = round(20.0 * math.log10(max(overall_rms, 1e-6)), 2)
    peak_db = round(20.0 * math.log10(max(peak_norm, 1e-6)), 2)

    normalized_for_detection = False
    gain_linear = 1.0
    if mean_db < low_level_threshold_db and overall_rms > 1e-6:
        gain_db = min(45.0, target_norm_db - mean_db)
        gain_linear = math.pow(10.0, gain_db / 20.0)
        normalized_for_detection = True

    thresh_linear = math.pow(10.0, noise_db / 20.0)
    win_sec = 0.02
    intervals: list[dict[str, Any]] = []
    in_silence = False
    sil_start_idx = 0

    for idx_w, sq in enumerate(win_sq_sums):
        win_rms = (math.sqrt(sq / float(win)) / full_scale) * gain_linear
        if win_rms < thresh_linear:
            if not in_silence:
                in_silence = True
                sil_start_idx = idx_w
        else:
            if in_silence:
                dur = (idx_w - sil_start_idx) * win_sec
                if dur >= min_duration - 1e-6:
                    s_sec = round(sil_start_idx * win_sec, 3)
                    e_sec = round(idx_w * win_sec, 3)
                    d_sec = round(e_sec - s_sec, 3)
                    intervals.append({
                        "index": len(intervals) + 1,
                        "start": s_sec,
                        "end": e_sec,
                        "duration": d_sec,
                        "category": "大气口" if d_sec >= big_valley_sec else "小气口",
                    })
                in_silence = False

    if in_silence:
        dur = (n_wins - sil_start_idx) * win_sec
        if dur >= min_duration - 1e-6:
            s_sec = round(sil_start_idx * win_sec, 3)
            e_sec = round(total_n / 16000.0, 3)
            d_sec = round(max(0.0, e_sec - s_sec), 3)
            intervals.append({
                "index": len(intervals) + 1,
                "start": s_sec,
                "end": e_sec,
                "duration": d_sec,
                "category": "大气口" if d_sec >= big_valley_sec else "小气口",
            })

    return {
        "level_mean_db": mean_db,
        "level_peak_db": peak_db,
        "valley": {
            "method": "rms_v1",
            "version": "1.0",
            "count": len(intervals),
            "generated_at": now_iso,
            "normalized_for_detection": normalized_for_detection,
            "intervals": intervals,
        },
    }


def evaluate_intake_warnings(record: dict[str, Any]) -> list[dict[str, Any]]:
    """Evaluate all 10 intake risk categories (prompt/warn + auto-fix suggestions, never stop-work)."""
    warnings: list[dict[str, Any]] = []

    if not record.get("readable", True):
        warnings.append({
            "code": "FILE_UNREADABLE",
            "level": "info",
            "message": "文件不存在/无法解码，可选：重新提供、转码后入库、或先跳过该段",
            "options": ["reprovide", "transcode", "skip_segment"],
        })
        return warnings

    has_video = bool(record.get("video_codec")) or (int(record.get("width") or 0) > 0 and int(record.get("height") or 0) > 0)
    if has_video and str(record.get("frame_rate_mode") or "").upper() == "VFR":
        warnings.append({
            "code": "VFR_DETECTED",
            "level": "warn",
            "message": "素材为可变帧率，直接剪会音画漂移，建议先转恒定帧率",
        })

    vcodec = str(record.get("video_codec") or "").lower()
    if vcodec in ("hevc", "h265", "av1"):
        label = "AV1" if vcodec == "av1" else "HEVC"
        warnings.append({
            "code": "CODEC_COMPAT",
            "level": "warn",
            "message": f"{label}编码，达芬奇免费版可能无法解码，建议转H.264或确认Studio版",
        })

    bit_depth = int(record.get("bit_depth") or 8)
    cs = record.get("color_space") or {}
    trc = str(cs.get("transfer") or "").lower()
    is_hdr = bool(cs.get("hdr")) or trc in ("arib-std-b67", "smpte2084", "hlg", "pq")
    if has_video and (bit_depth >= 10 or is_hdr):
        warnings.append({
            "code": "HDR_OR_10BIT",
            "level": "warn",
            "message": "10bit/HDR素材，进SDR时间线会色偏，已标记需色彩管理/转码",
        })

    rot = normalize_rotation(record.get("rotation") or 0)
    if has_video and rot != 0:
        warnings.append({
            "code": "ROTATION_METADATA",
            "level": "warn",
            "message": f"素材带{rot}°旋转标记，实际显示宽高互换，时间线已按显示尺寸处理",
            "auto_fix": "display_dimensions_applied",
        })

    tc = record.get("start_timecode") or {}
    tc_str = str(tc.get("string") or "00:00:00:00").strip()
    tc_frame = int(tc.get("frame") or 0)
    if (tc_str not in ("", "00:00:00:00", "00:00:00;00")) or tc_frame > 0:
        warnings.append({
            "code": "NONZERO_START_TC",
            "level": "info",
            "message": f"原片起始时间码{tc_str}，已写入时间线定义",
            "auto_fix": "timecode_written_to_xml",
        })

    aud = record.get("audio") or {}
    track_count = int(aud.get("track_count") or 0)
    if track_count > 0:
        ch = int(aud.get("channels") or 0)
        sr = int(aud.get("sample_rate") or 0)
        if ch == 1 or (sr > 0 and sr not in (44100, 48000)):
            parts = []
            if ch == 1:
                parts.append("单声道")
            if sr > 0 and sr not in (44100, 48000):
                parts.append(f"{sr}Hz")
            warnings.append({
                "code": "AUDIO_SPEC_ABNORMAL",
                "level": "warn",
                "message": f"音频{'/'.join(parts)}，定义已按实际写，建议统一48kHz立体声",
                "auto_fix": "actual_audio_spec_written",
            })
        mean_db = aud.get("level_mean_db")
        if mean_db is not None and float(mean_db) < -40.0:
            warnings.append({
                "code": "AUDIO_LEVEL_VERY_LOW",
                "level": "warn",
                "message": f"音频电平极低（mean {float(mean_db):.1f}dB），已标准化后再对齐",
                "auto_fix": "loudness_normalized_for_align",
            })

    dw = int(record.get("display_width") or record.get("width") or 0)
    dh = int(record.get("display_height") or record.get("height") or 0)
    if has_video and dw > 0 and dh > 0:
        aspect = dw / float(dh)
        rel_diff = abs(aspect - TARGET_ASPECT_9_16) / TARGET_ASPECT_9_16
        if rel_diff > 0.02:
            warnings.append({
                "code": "NON_9_16",
                "level": "info",
                "message": f"原片{dw}x{dh}非9:16，序列一律1080x1920满幅缩放左右略裁",
                "auto_fix": "full_bleed_1080x1920",
            })
        if dh < 1280:
            warnings.append({
                "code": "LOW_RESOLUTION",
                "level": "info",
                "message": f"原片{dw}x{dh}低清，序列仍1080x1920满幅放大，画质会糊，仅提示",
                "auto_fix": "full_bleed_1080x1920",
            })

    orig_name = str(record.get("original_filename") or "")
    if orig_name and has_special_filename_chars(orig_name):
        warnings.append({
            "code": "SPECIAL_FILENAME_CHARS",
            "level": "info",
            "message": "原片名含特殊字符，时间线逐字引用，请勿在电脑上改名",
            "auto_fix": "verbatim_filename_reference",
        })

    return warnings


def _make_unreadable_record(raw_path: Path | str, segment_index: int = 1) -> dict[str, Any]:
    abs_str = os.path.abspath(str(raw_path))
    local_dir = os.path.dirname(abs_str)
    orig_name = os.path.basename(abs_str)
    ext = Path(orig_name).suffix.lstrip(".").lower()
    now_iso = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    rec: dict[str, Any] = {
        "readable": False,
        "segment_index": int(segment_index),
        "original_filename": orig_name,
        "local_dir": local_dir,
        "local_path": abs_str,
        "pathurl": build_unencoded_file_url(local_dir, orig_name),
        "file_size_bytes": Path(abs_str).stat().st_size if os.path.isfile(abs_str) else 0,
        "content_hash": "",
        "container": ext,
        "video_codec": "",
        "codec_profile_level": "",
        "pixel_format": "",
        "bit_depth": None,
        "color_space": {"primaries": "bt709", "transfer": "bt709", "matrix": "bt709", "hdr": False},
        "frame_rate_mode": "CFR",
        "frame_rate": "30/1",
        "fps_float": 30.0,
        "video_bitrate": None,
        "audio": {
            "codec": "",
            "sample_rate": 0,
            "channels": 0,
            "bit_depth": None,
            "track_count": 0,
            "level_mean_db": None,
            "level_peak_db": None,
        },
        "duration_seconds": 0.0,
        "total_frames": 0,
        "start_timecode": {"string": "00:00:00:00", "frame": 0, "drop_frame": False},
        "width": 0,
        "height": 0,
        "display_width": 0,
        "display_height": 0,
        "sar": "1:1",
        "dar": "9:16",
        "rotation": 0,
        "timebase": "1/30",
        "nominal_timebase": 30,
        "is_ntsc": False,
        "sequence_spec": {"width": SEQUENCE_CANVAS_WIDTH, "height": SEQUENCE_CANVAS_HEIGHT, "v1_scale_percent": 100.0},
        "valley": {
            "method": "rms_v1",
            "version": "1.0",
            "count": 0,
            "generated_at": now_iso,
            "normalized_for_detection": False,
            "intervals": [],
        },
        "intake_warnings": [],
    }
    rec["intake_warnings"] = evaluate_intake_warnings(rec)
    rec["intake_record_hash"] = compute_record_hash(rec)
    return rec


def probe_media_intake(
    media_path: Path | str,
    *,
    segment_index: int = 1,
    ffmpeg_bin: str | None = None,
    ffprobe_bin: str | None = None,
    detect_valleys: bool = True,
    analyze_valleys: bool | None = None,
) -> dict[str, Any]:
    """Extract complete A/B/C/D intake record for a single media file without modifying or renaming it."""
    if analyze_valleys is not None:
        detect_valleys = bool(analyze_valleys)
    abs_str = os.path.abspath(str(media_path))
    p = Path(abs_str)
    if not p.is_file():
        return _make_unreadable_record(abs_str, segment_index=segment_index)

    ffprobe = ffprobe_bin or find_media_tool("ffprobe")
    ffmpeg = ffmpeg_bin or find_media_tool("ffmpeg")
    if not ffprobe:
        return _make_unreadable_record(abs_str, segment_index=segment_index)

    cmd = [
        ffprobe, "-v", "error",
        "-protocol_whitelist", "file,pipe",
        "-show_format", "-show_streams",
        "-of", "json",
        "-i", abs_str,
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        if proc.returncode != 0 or not proc.stdout.strip():
            return _make_unreadable_record(abs_str, segment_index=segment_index)
        probe_data = json.loads(proc.stdout)
    except Exception:
        return _make_unreadable_record(abs_str, segment_index=segment_index)

    streams = probe_data.get("streams") or []
    fmt = probe_data.get("format") or {}
    if not streams and not fmt:
        return _make_unreadable_record(abs_str, segment_index=segment_index)

    v_streams = [s for s in streams if s.get("codec_type") == "video" and (s.get("disposition") or {}).get("attached_pic") != 1]
    a_streams = [s for s in streams if s.get("codec_type") == "audio"]
    d_streams = [s for s in streams if s.get("codec_type") == "data"]
    if not v_streams and not a_streams:
        return _make_unreadable_record(abs_str, segment_index=segment_index)

    vs = v_streams[0] if v_streams else None
    as_ = a_streams[0] if a_streams else None

    file_size, content_hash = compute_fast_sha256(p)
    local_dir = os.path.dirname(abs_str)
    orig_name = os.path.basename(abs_str)
    ext_container = p.suffix.lstrip(".").lower()
    fmt_names = [x.strip().lower() for x in str(fmt.get("format_name") or "").split(",") if x.strip()]
    container = ext_container if (ext_container and (not fmt_names or ext_container in fmt_names or "mp4" in fmt_names)) else (fmt_names[0] if fmt_names else ext_container)

    # Frame rate & VFR dual check
    frame_rate_str = "30/1"
    fps_float = 30.0
    is_vfr = False
    vfr_cv = 0.0
    timebase_str = "1/30"
    v_codec = ""
    profile_lvl = ""
    pix_fmt = ""
    bit_depth: int | None = None
    primaries, transfer, matrix, is_hdr = "bt709", "bt709", "bt709", False
    v_bitrate: int | None = None
    width, height = 0, 0
    sar, dar = "1:1", "9:16"
    rotation = 0

    dur_sec = 0.0
    for cand_d in (fmt.get("duration"), (vs or {}).get("duration"), (as_ or {}).get("duration")):
        if cand_d is not None:
            try:
                dv = float(cand_d)
                if math.isfinite(dv) and dv > 0:
                    dur_sec = dv
                    break
            except (TypeError, ValueError):
                continue

    if vs is not None:
        v_codec = str(vs.get("codec_name") or "").strip().lower()
        profile_lvl = format_profile_level(vs)
        pix_fmt = str(vs.get("pix_fmt") or "").strip().lower()
        bit_depth = infer_bit_depth(vs)

        raw_prim = str(vs.get("color_primaries") or "").strip().lower()
        raw_trc = str(vs.get("color_transfer") or "").strip().lower()
        raw_mat = str(vs.get("color_space") or "").strip().lower()
        primaries = raw_prim if raw_prim and raw_prim != "unknown" else "bt709"
        transfer = raw_trc if raw_trc and raw_trc != "unknown" else "bt709"
        matrix = raw_mat if raw_mat and raw_mat != "unknown" else "bt709"
        is_hdr = transfer in ("arib-std-b67", "smpte2084", "hlg", "pq") or (primaries == "bt2020" and bit_depth >= 10)

        r_rate_raw = str(vs.get("r_frame_rate") or "").strip()
        a_rate_raw = str(vs.get("avg_frame_rate") or "").strip()
        r_fps = parse_fraction(r_rate_raw)
        a_fps = parse_fraction(a_rate_raw)
        if r_fps and a_fps and abs(r_fps - a_fps) > 0.25:
            is_vfr = True
        chosen_raw = a_rate_raw if (a_fps and is_vfr) else (r_rate_raw if r_fps else a_rate_raw)
        chosen_fps = parse_fraction(chosen_raw) or r_fps or a_fps or 30.0
        fps_float = round(chosen_fps, 4)
        frame_rate_str = chosen_raw if (chosen_raw and "/" in chosen_raw and not chosen_raw.endswith("/0")) else f"{int(round(fps_float))}/1"

        pkt_vfr, vfr_cv = sample_vfr_packet_variance(ffprobe, p, dur_sec)
        if pkt_vfr:
            is_vfr = True

        tb_raw = str(vs.get("time_base") or "").strip()
        timebase_str = tb_raw if tb_raw else f"1/{max(1, int(round(fps_float)))}"
        if str(vs.get("bit_rate") or "").isdigit():
            v_bitrate = int(vs["bit_rate"])
        elif str(fmt.get("bit_rate") or "").isdigit():
            v_bitrate = int(fmt["bit_rate"])

        width = int(vs.get("width") or 0)
        height = int(vs.get("height") or 0)
        raw_sar = str(vs.get("sample_aspect_ratio") or "").strip()
        raw_dar = str(vs.get("display_aspect_ratio") or "").strip()
        sar = raw_sar if (raw_sar and raw_sar not in ("0:1", "N/A")) else "1:1"
        dar = raw_dar if (raw_dar and raw_dar not in ("0:1", "N/A")) else (f"{width}:{height}" if width > 0 and height > 0 else "9:16")

        v_tags = vs.get("tags") or {}
        if str(v_tags.get("rotate") or "").lstrip("-").isdigit():
            rotation = normalize_rotation(v_tags["rotate"])
        for sd in vs.get("side_data_list") or []:
            if sd.get("rotation") is not None:
                try:
                    rot_sd = normalize_rotation(sd["rotation"])
                    if rot_sd != 0:
                        rotation = rot_sd
                except Exception:
                    pass

    nominal_tb = max(1, int(round(fps_float)))
    is_ntsc = abs((nominal_tb * 1000.0 / 1001.0) - fps_float) < 0.05

    duration_seconds = round(dur_sec, 3)
    calc_frames = int(round(duration_seconds * fps_float)) if duration_seconds > 0 else 0
    if vs is not None and str(vs.get("nb_frames") or "").isdigit():
        nb = int(vs["nb_frames"])
        if nb > 0:
            if calc_frames <= 0 or abs(nb - calc_frames) <= 2:
                calc_frames = nb
            if duration_seconds <= 0:
                duration_seconds = round(nb / fps_float, 3)
    total_frames = max(0, calc_frames)

    # Start timecode lookup across video stream tags, tmcd data stream tags, and container format tags
    tc_candidates: list[str] = []
    if vs is not None and (vs.get("tags") or {}).get("timecode"):
        tc_candidates.append(str(vs["tags"]["timecode"]).strip())
    for ds in d_streams:
        if (ds.get("tags") or {}).get("timecode"):
            tc_candidates.append(str(ds["tags"]["timecode"]).strip())
    if (fmt.get("tags") or {}).get("timecode"):
        tc_candidates.append(str(fmt["tags"]["timecode"]).strip())

    tc_string = tc_candidates[0] if tc_candidates else "00:00:00:00"
    drop_frame = ";" in tc_string
    tc_frame = parse_timecode_to_frame(tc_string, nominal_tb)
    if tc_frame is None:
        tc_string = "00:00:00:00"
        tc_frame = 0

    disp_w, disp_h, v1_scale = compute_display_dimensions(width, height, rotation, sar)

    # Audio & D-group self-check
    a_codec = ""
    a_sr = 0
    a_ch = 0
    a_bd: int | None = None
    if as_ is not None:
        a_codec = str(as_.get("codec_name") or "").strip().lower()
        if str(as_.get("sample_rate") or "").isdigit():
            a_sr = int(as_["sample_rate"])
        if str(as_.get("channels") or "").isdigit():
            a_ch = int(as_["channels"])
        for b_key in ("bits_per_raw_sample", "bits_per_sample"):
            bv = as_.get(b_key)
            if bv is not None and str(bv).isdigit() and int(bv) > 0:
                a_bd = int(bv)
                break

    now_iso = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    if as_ is not None and detect_valleys:
        audio_analysis = analyze_audio_and_valleys(ffmpeg, p)
    else:
        audio_analysis = {
            "level_mean_db": None,
            "level_peak_db": None,
            "valley": {
                "method": "rms_v1",
                "version": "1.0",
                "count": 0,
                "generated_at": now_iso,
                "normalized_for_detection": False,
                "intervals": [],
            },
        }

    record: dict[str, Any] = {
        "readable": True,
        "segment_index": int(segment_index),
        "original_filename": orig_name,
        "local_dir": local_dir,
        "local_path": abs_str,
        "pathurl": build_unencoded_file_url(local_dir, orig_name),
        "file_size_bytes": file_size,
        "content_hash": content_hash,
        "container": container,
        "video_codec": v_codec,
        "codec_profile_level": profile_lvl,
        "pixel_format": pix_fmt,
        "bit_depth": bit_depth,
        "color_space": {
            "primaries": primaries,
            "transfer": transfer,
            "matrix": matrix,
            "hdr": is_hdr,
        },
        "frame_rate_mode": "VFR" if is_vfr else "CFR",
        "frame_rate": frame_rate_str,
        "fps_float": fps_float,
        "vfr_pts_cv": vfr_cv,
        "video_bitrate": v_bitrate,
        "audio": {
            "codec": a_codec,
            "sample_rate": a_sr,
            "channels": a_ch,
            "bit_depth": a_bd,
            "track_count": len(a_streams),
            "level_mean_db": audio_analysis["level_mean_db"],
            "level_peak_db": audio_analysis["level_peak_db"],
        },
        "duration_seconds": duration_seconds,
        "total_frames": total_frames,
        "start_timecode": {
            "string": tc_string,
            "frame": tc_frame,
            "drop_frame": drop_frame,
        },
        "width": width,
        "height": height,
        "display_width": disp_w,
        "display_height": disp_h,
        "sar": sar,
        "dar": dar,
        "rotation": rotation,
        "timebase": timebase_str,
        "nominal_timebase": nominal_tb,
        "is_ntsc": is_ntsc,
        "sequence_spec": {
            "width": SEQUENCE_CANVAS_WIDTH,
            "height": SEQUENCE_CANVAS_HEIGHT,
            "v1_scale_percent": v1_scale,
        },
        "valley": audio_analysis["valley"],
        "intake_warnings": [],
    }
    record["intake_warnings"] = evaluate_intake_warnings(record)
    record["intake_record_hash"] = compute_record_hash(record)
    return record


def render_intake_report_md(manifest: dict[str, Any]) -> str:
    lines = [
        "# 视频素材入库体检报告",
        "",
        f"- 文件夹：`{manifest.get('folder_name') or '-'}`",
        f"- 本地目录：`{manifest.get('folder_path') or '-'}`",
        f"- 素材段数：{manifest.get('segment_count', 0)} 段",
        f"- 总时长：{manifest.get('total_duration_seconds', 0):.3f}s（共 {manifest.get('total_frames', 0)} 帧）",
        "- 画幅基准：序列统一 `1080x1920` 满幅缩放（原片只读不改名）",
        "",
        "## 逐段规格明细",
        "",
        "| 段序 | 原文件名（逐字） | 编码/帧率 | 显示尺寸 → V1缩放 | 起始时间码 | 时长(帧数) | 音频规格/电平 | 自检波谷 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for seg in manifest.get("segments") or []:
        aud = seg.get("audio") or {}
        mean_str = f"{aud['level_mean_db']:.1f}dB" if aud.get("level_mean_db") is not None else "-"
        aud_str = f"{aud.get('codec') or '无'}/{aud.get('sample_rate') or 0}Hz/{aud.get('channels') or 0}ch ({mean_str})"
        dw = seg.get("display_width") or seg.get("width") or 0
        dh = seg.get("display_height") or seg.get("height") or 0
        scale = (seg.get("sequence_spec") or {}).get("v1_scale_percent", 100.0)
        tc_s = (seg.get("start_timecode") or {}).get("string", "00:00:00:00")
        v_cnt = (seg.get("valley") or {}).get("count", 0)
        lines.append(
            f"| {seg.get('segment_index')} | `{seg.get('original_filename')}` | "
            f"{seg.get('video_codec') or 'audio'}/{seg.get('frame_rate_mode')} {seg.get('frame_rate')} | "
            f"{dw}x{dh} → {scale:.2f}% | `{tc_s}` | "
            f"{seg.get('duration_seconds', 0):.3f}s ({seg.get('total_frames', 0)}f) | {aud_str} | {v_cnt} 处 |"
        )

    warnings = manifest.get("intake_warnings") or []
    lines.extend(["", "## 入库提示与自动修正建议", ""])
    if not warnings:
        lines.append("- 全部素材常规编码与画幅均无特殊风险提示。")
    else:
        for w in warnings:
            tag = "警告" if w.get("level") == "warn" else "提示"
            lines.append(f"- **[{tag} · 段{w.get('segment_index', 1)} `{w.get('original_filename', '')}`]** `{w.get('code')}`：{w.get('message')}")
    lines.append("")
    return "\n".join(lines)


def probe_folder_intake(
    target_path: Path | str,
    *,
    out_dir: Path | str | None = None,
    write_files: bool = True,
    detect_valleys: bool = True,
) -> dict[str, Any]:
    """Scan a single media file or a folder of media files in sorted order (segment_index 1..N)."""
    abs_target = Path(os.path.abspath(str(target_path)))
    ffmpeg = find_media_tool("ffmpeg")
    ffprobe = find_media_tool("ffprobe")

    video_exts = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".ts", ".mts", ".m2ts", ".flv", ".wmv"}
    if abs_target.is_dir():
        folder_path = str(abs_target)
        folder_name = abs_target.name
        cands = [
            f for f in abs_target.iterdir()
            if f.is_file()
            and not f.name.startswith(".")
            and f.suffix.lower() in SUPPORTED_MEDIA_EXTS
            and not re.search(r"(_变音|_\d{8}_\d{6}|-enhanced-v2)$", f.stem, re.IGNORECASE)
        ]
        v_stems = {f.stem.lower() for f in cands if f.suffix.lower() in video_exts}
        media_files = sorted(
            [f for f in cands if not (f.suffix.lower() == ".mp3" and f.stem.lower() in v_stems)],
            key=lambda p: p.name.lower(),
        )
    else:
        folder_path = str(abs_target.parent)
        folder_name = abs_target.parent.name
        media_files = [abs_target]

    eff_out = Path(os.path.abspath(str(out_dir))) if out_dir else Path(folder_path)
    segments: list[dict[str, Any]] = []
    all_warnings: list[dict[str, Any]] = []

    for idx, mf in enumerate(media_files, start=1):
        rec = probe_media_intake(
            mf,
            segment_index=idx,
            ffmpeg_bin=ffmpeg,
            ffprobe_bin=ffprobe,
            detect_valleys=detect_valleys,
        )
        segments.append(rec)
        for w in rec.get("intake_warnings") or []:
            all_warnings.append({
                "segment_index": idx,
                "original_filename": rec["original_filename"],
                **w,
            })
        if write_files:
            eff_out.mkdir(parents=True, exist_ok=True)
            stem = Path(rec["original_filename"]).stem or f"segment_{idx}"
            per_file = eff_out / f"{stem}_intake.json"
            per_file.write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    manifest: dict[str, Any] = {
        "schema_version": "1.0",
        "folder_name": folder_name,
        "folder_path": folder_path,
        "segment_count": len(segments),
        "total_duration_seconds": round(sum(float(s.get("duration_seconds") or 0.0) for s in segments), 3),
        "total_frames": sum(int(s.get("total_frames") or 0) for s in segments),
        "segments": segments,
        "intake_warnings": all_warnings,
    }

    if write_files:
        eff_out.mkdir(parents=True, exist_ok=True)
        (eff_out / "intake_manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        (eff_out / "_入库体检报告.md").write_text(
            render_intake_report_md(manifest),
            encoding="utf-8",
        )

    return manifest


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Extract detailed video/audio intake metadata and immediate risk report")
    ap.add_argument("--input", "-i", required=True, help="Target media file or folder path")
    ap.add_argument("--out-dir", "-o", default="", help="Output directory for *_intake.json and intake_manifest.json")
    ap.add_argument("--no-write", action="store_true", help="Do not write JSON/Markdown files to disk")
    ap.add_argument("--no-valleys", action="store_true", help="Skip audio valley detection")
    ap.add_argument("--json", action="store_true", help="Print manifest JSON to stdout")
    args = ap.parse_args(argv)

    manifest = probe_folder_intake(
        args.input,
        out_dir=args.out_dir or None,
        write_files=not args.no_write,
        detect_valleys=not args.no_valleys,
    )
    if args.json:
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
    else:
        print(render_intake_report_md(manifest))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
