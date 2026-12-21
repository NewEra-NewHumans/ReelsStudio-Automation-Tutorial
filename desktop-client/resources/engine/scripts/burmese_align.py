#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""BurmaSub Studio v0.1.3 pure-Python acoustic forced alignment & boundary refinement engine.

Ports `model-manager.ts`, `ffmpeg.ts`, `silero-vad.ts`, `mms-aligner.ts`,
`boundary-refiner.ts`, and `align-pipeline.ts` to Python:
- Strict stdlib-only top-level imports (`numpy` and `onnxruntime` are loaded lazily
  inside `_get_np()` / `_get_ort()` so `selftest.py` and `--help` require stdlib only).
- Verified `MODEL_MANIFEST` with atomic `.tmp` + byte-size + SHA-256 model caching.
- 16kHz mono PCM decode via FFmpeg (with pure-stdlib `.wav` fallback) and 20ms/25ms RMS frames.
- Silero VAD v5 ONNX (`512+64=576` window, `[2,1,128]` state) + RMS-only island fallback.
- Meta MMS-FA INT8 ONNX windowed emissions (`30s` + `2s` context + `<star>` token) and
  NumPy-vectorized band-pruned Viterbi CTC forced alignment (`forced_align_ctc`).
- Boundary refiner (`smooth` / `tight` presets, `p15` adaptive noise floor, Silero island
  pause protection, `blocked_intervals_ms` valley guardrail, spoken-paren check, 4-metric QA).
"""
from __future__ import annotations

import argparse
import array
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
import wave
from pathlib import Path
from typing import Any, NamedTuple

_SCRIPT_DIR = Path(__file__).resolve().parent
_WF_ROOT = _SCRIPT_DIR.parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from burmese_text_align import (  # noqa: E402
    count_burmese_syllables,
    prepare_dual_track_line,
)

SAMPLE_RATE = 16000
FRAME_STRIDE_SAMPLES = 320  # 20ms at 16kHz
FRAME_MS = 20
DEFAULT_RMS_FRAME_LEN = 400  # 25ms at 16kHz

ALIGNMENT_PRESETS: dict[str, dict[str, int]] = {
    "smooth": {
        "onset_backtrack_ms": 150,
        "tail_hold_ms": 400,
        "min_gap_ms": 5,
        "bridge_gap_ms": 450,
    },
    "tight": {
        "onset_backtrack_ms": 30,
        "tail_hold_ms": 160,
        "min_gap_ms": 5,
        "bridge_gap_ms": 220,
    },
}

MODEL_MANIFEST: tuple[dict[str, Any], ...] = (
    {
        "key": "mmsModel",
        "relative_path": "mms-fa/model_int8.onnx",
        "size_bytes": 317_341_664,
        "sha256": "2eb5c3d2f6db2ef476aa7a7e1e5800145973e9064eb5292b1b9b8ada1207712a",
        "huggingface_url": (
            "https://huggingface.co/onnx-community/mms-300m-1130-forced-aligner-ONNX/"
            "resolve/main/onnx/model_int8.onnx"
        ),
        "hf_mirror_url": (
            "https://hf-mirror.com/onnx-community/mms-300m-1130-forced-aligner-ONNX/"
            "resolve/main/onnx/model_int8.onnx"
        ),
    },
    {
        "key": "mmsVocab",
        "relative_path": "mms-fa/vocab.json",
        "size_bytes": 351,
        "sha256": "0ff83fc9d044537f7c72d92db15b04917f1e50cada799957963bca61e4305971",
        "huggingface_url": (
            "https://huggingface.co/onnx-community/mms-300m-1130-forced-aligner-ONNX/"
            "resolve/main/vocab.json"
        ),
        "hf_mirror_url": (
            "https://hf-mirror.com/onnx-community/mms-300m-1130-forced-aligner-ONNX/"
            "resolve/main/vocab.json"
        ),
    },
    {
        "key": "sileroVad",
        "relative_path": "silero-vad/model.onnx",
        "size_bytes": 2_243_022,
        "sha256": "a4a068cd6cf1ea8355b84327595838ca748ec29a25bc91fc82e6c299ccdc5808",
        "huggingface_url": (
            "https://huggingface.co/onnx-community/silero-vad/"
            "resolve/main/onnx/model.onnx"
        ),
        "hf_mirror_url": (
            "https://hf-mirror.com/onnx-community/silero-vad/"
            "resolve/main/onnx/model.onnx"
        ),
    },
)


def _get_np():
    import numpy as np  # lazy import: keep module top-level stdlib-only
    return np


def _get_ort():
    import onnxruntime as ort  # lazy import: keep module top-level stdlib-only
    return ort


def _try_get_np():
    try:
        return _get_np()
    except (ImportError, ModuleNotFoundError, OSError):
        return None


def _try_get_ort():
    try:
        return _get_ort()
    except (ImportError, ModuleNotFoundError, OSError):
        return None


def resolve_ffmpeg_path(explicit_path: str | Path | None = None) -> str:
    """Resolve FFmpeg binary: explicit -> FFMPEG_PATH -> PATH -> 'ffmpeg'."""
    for cand in (explicit_path, os.environ.get("FFMPEG_PATH")):
        if cand is not None and str(cand).strip():
            s = str(cand).strip()
            if os.path.isfile(s):
                return s
    found = shutil.which("ffmpeg")
    return found if found else "ffmpeg"


def check_ffmpeg_available(explicit_path: str | Path | None = None) -> dict[str, Any]:
    """Probe whether resolved FFmpeg binary exists and executes `-version`."""
    bin_path = resolve_ffmpeg_path(explicit_path)
    if bin_path == "ffmpeg" and shutil.which("ffmpeg") is None:
        return {"available": False, "path": None}
    try:
        proc = subprocess.run(
            [bin_path, "-version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        ok = proc.returncode == 0
        return {"available": ok, "path": bin_path if ok else None}
    except (OSError, subprocess.SubprocessError):
        return {"available": False, "path": None}


def _safe_dir_exists(path: Path) -> bool:
    try:
        return path.is_dir()
    except OSError:
        return False


def _safe_has_any_model(models_dir: Path) -> bool:
    try:
        if not models_dir.is_dir():
            return False
        return any((models_dir / spec["relative_path"]).is_file() for spec in MODEL_MANIFEST)
    except OSError:
        return False


def resolve_models_dir(models_dir: str | Path | None = None) -> Path:
    """Resolve model cache directory.

    Precedence:
      1. explicit `models_dir`
      2. `BURMASUB_MODELS_DIR` environment variable
      3. `%APPDATA%/BurmaSub Studio/models`
      4. `~/.cache/mm-subtitle-cloud/models`
      5. `<wf_root>/models`
    """
    if models_dir is not None and str(models_dir).strip():
        return Path(models_dir).expanduser().resolve()

    env_dir = os.environ.get("BURMASUB_MODELS_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()

    candidates: list[Path] = []
    appdata = os.environ.get("APPDATA", "").strip()
    if appdata:
        candidates.append(Path(appdata) / "BurmaSub Studio" / "models")
    elif sys.platform == "darwin":
        candidates.append(Path.home() / "Library" / "Application Support" / "BurmaSub Studio" / "models")
    else:
        candidates.append(Path.home() / ".config" / "BurmaSub Studio" / "models")

    cache_models = Path.home() / ".cache" / "mm-subtitle-cloud" / "models"
    wf_models = _WF_ROOT / "models"
    candidates.extend([cache_models, wf_models])

    for cand in candidates:
        if _safe_has_any_model(cand):
            return cand.resolve()

    for cand in candidates:
        if _safe_dir_exists(cand):
            return cand.resolve()

    if _safe_dir_exists(cache_models.parent):
        return cache_models.resolve()

    try:
        cache_models.parent.mkdir(parents=True, exist_ok=True)
        return cache_models.resolve()
    except OSError:
        return wf_models.resolve()


def get_model_paths(models_dir: str | Path | None = None) -> dict[str, Path]:
    """Return resolved Path objects for all model artifacts inside `models_dir`."""
    root = resolve_models_dir(models_dir)
    return {
        "models_dir": root,
        "mms_model_path": root / "mms-fa" / "model_int8.onnx",
        "mms_vocab_path": root / "mms-fa" / "vocab.json",
        "silero_vad_path": root / "silero-vad" / "model.onnx",
    }


def _compute_file_sha256(file_path: Path) -> str:
    h = hashlib.sha256()
    with file_path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _verify_single_artifact(
    models_dir: Path,
    spec: dict[str, Any],
    *,
    verify_sha256: bool = False,
) -> dict[str, Any]:
    rel = spec["relative_path"]
    full_path = models_dir / rel
    expected_size = int(spec["size_bytes"])
    expected_sha = str(spec["sha256"])

    try:
        if not full_path.is_file():
            return {
                "relative_path": rel,
                "path": str(full_path),
                "exists": False,
                "size_bytes": 0,
                "expected_size_bytes": expected_size,
                "size_ok": False,
                "sha256_ok": None,
                "ok": False,
                "reason": f"Missing {rel}",
            }
        actual_size = full_path.stat().st_size
    except OSError as exc:
        return {
            "relative_path": rel,
            "path": str(full_path),
            "exists": False,
            "size_bytes": 0,
            "expected_size_bytes": expected_size,
            "size_ok": False,
            "sha256_ok": None,
            "ok": False,
            "reason": f"Inaccessible {rel}: {exc}",
        }

    size_ok = actual_size == expected_size
    if not size_ok:
        return {
            "relative_path": rel,
            "path": str(full_path),
            "exists": True,
            "size_bytes": actual_size,
            "expected_size_bytes": expected_size,
            "size_ok": False,
            "sha256_ok": None,
            "ok": False,
            "reason": f"Size mismatch for {rel}: got {actual_size}B, expected {expected_size}B",
        }

    sha_ok: bool | None = None
    if verify_sha256:
        try:
            actual_sha = _compute_file_sha256(full_path)
            sha_ok = actual_sha == expected_sha
        except OSError as exc:
            return {
                "relative_path": rel,
                "path": str(full_path),
                "exists": True,
                "size_bytes": actual_size,
                "expected_size_bytes": expected_size,
                "size_ok": True,
                "sha256_ok": False,
                "ok": False,
                "reason": f"SHA-256 read error for {rel}: {exc}",
            }
        if not sha_ok:
            return {
                "relative_path": rel,
                "path": str(full_path),
                "exists": True,
                "size_bytes": actual_size,
                "expected_size_bytes": expected_size,
                "size_ok": True,
                "sha256_ok": False,
                "ok": False,
                "reason": f"SHA-256 mismatch for {rel}: got {actual_sha[:12]}..., expected {expected_sha[:12]}...",
            }

    return {
        "relative_path": rel,
        "path": str(full_path),
        "exists": True,
        "size_bytes": actual_size,
        "expected_size_bytes": expected_size,
        "size_ok": True,
        "sha256_ok": sha_ok,
        "ok": True,
        "reason": None,
    }


def check_aligner_readiness(
    models_dir: str | Path | None = None,
    *,
    verify_sha256: bool = False,
    ffmpeg_path: str | Path | None = None,
) -> dict[str, Any]:
    """Check model artifacts, Python ONNX/NumPy runtime, and FFmpeg availability."""
    resolved_dir = resolve_models_dir(models_dir)
    artifacts: dict[str, dict[str, Any]] = {}
    missing: list[str] = []
    errors: list[str] = []

    for spec in MODEL_MANIFEST:
        info = _verify_single_artifact(resolved_dir, spec, verify_sha256=verify_sha256)
        artifacts[spec["key"]] = info
        if not info["exists"]:
            missing.append(spec["relative_path"])
        if not info["ok"] and info["reason"]:
            errors.append(info["reason"])

    np_mod = _try_get_np()
    ort_mod = _try_get_ort()
    runtime_ready = np_mod is not None and ort_mod is not None
    if ort_mod is None:
        errors.append("onnxruntime is not importable")
    if np_mod is None:
        errors.append("numpy is not importable")

    ffmpeg_info = check_ffmpeg_available(ffmpeg_path)
    models_ready = all(a["ok"] for a in artifacts.values())
    ready = models_ready and runtime_ready

    return {
        "ready": ready,
        "models_ready": models_ready,
        "runtime_ready": runtime_ready,
        "ffmpeg_available": ffmpeg_info["available"],
        "ffmpeg_path": ffmpeg_info["path"],
        "models_dir": str(resolved_dir),
        "artifacts": artifacts,
        "missing": missing,
        "errors": errors,
    }


def _download_file_verified(
    urls: list[str],
    dest_path: Path,
    expected_size: int,
    expected_sha256: str,
    *,
    timeout_sec: int = 120,
) -> None:
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    last_err: Exception | None = None

    for url in urls:
        tmp_path = dest_path.with_name(dest_path.name + f".{os.getpid()}.tmp")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "BurmaSub-Python/0.1.3"})
            h = hashlib.sha256()
            written = 0
            with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                status = getattr(resp, "status", 200)
                if status and int(status) >= 400:
                    raise RuntimeError(f"HTTP {status} from {url}")
                with tmp_path.open("wb") as out_fh:
                    while True:
                        chunk = resp.read(1024 * 1024)
                        if not chunk:
                            break
                        out_fh.write(chunk)
                        h.update(chunk)
                        written += len(chunk)

            if written != expected_size:
                raise RuntimeError(
                    f"Downloaded size mismatch from {url}: got {written}B, expected {expected_size}B"
                )
            actual_sha = h.hexdigest()
            if actual_sha != expected_sha256:
                raise RuntimeError(
                    f"Downloaded SHA-256 mismatch from {url}: got {actual_sha[:12]}..., expected {expected_sha256[:12]}..."
                )
            os.replace(tmp_path, dest_path)
            return
        except Exception as exc:
            last_err = exc
            try:
                if tmp_path.exists():
                    tmp_path.unlink()
            except OSError:
                pass

    raise RuntimeError(f"Failed to download {dest_path.name}: {last_err}")


def ensure_models(
    models_dir: str | Path | None = None,
    auto_download: bool = True,
    prefer_mirror: bool = False,
    *,
    verify_existing_sha256: bool = True,
    timeout_sec: int = 120,
    ffmpeg_path: str | Path | None = None,
) -> dict[str, Any]:
    """Verify required models in `models_dir`, downloading missing/corrupt files atomically."""
    resolved_dir = resolve_models_dir(models_dir)
    downloaded: list[str] = []
    download_errors: list[str] = []

    for spec in MODEL_MANIFEST:
        status = _verify_single_artifact(resolved_dir, spec, verify_sha256=verify_existing_sha256)
        if status["ok"]:
            continue
        if not auto_download:
            continue
        urls = (
            [spec["hf_mirror_url"], spec["huggingface_url"]]
            if prefer_mirror
            else [spec["huggingface_url"], spec["hf_mirror_url"]]
        )
        dest_path = resolved_dir / spec["relative_path"]
        try:
            _download_file_verified(
                urls,
                dest_path,
                int(spec["size_bytes"]),
                str(spec["sha256"]),
                timeout_sec=timeout_sec,
            )
            downloaded.append(spec["relative_path"])
        except Exception as exc:
            download_errors.append(str(exc))

    readiness = check_aligner_readiness(
        resolved_dir,
        verify_sha256=verify_existing_sha256,
        ffmpeg_path=ffmpeg_path,
    )
    readiness["downloaded"] = downloaded
    if download_errors:
        readiness["errors"] = list(dict.fromkeys([*download_errors, *readiness["errors"]]))
    return readiness


def _pcm_bytes_s16le_to_float(raw_bytes: bytes):
    usable = (len(raw_bytes) // 2) * 2
    np = _try_get_np()
    if np is not None:
        if usable == 0:
            return np.zeros(0, dtype=np.float32)
        arr = np.frombuffer(raw_bytes[:usable], dtype="<i2").astype(np.float32)
        arr /= 32768.0
        return arr
    arr_i16 = array.array("h")
    arr_i16.frombytes(raw_bytes[:usable])
    if sys.byteorder != "little":
        arr_i16.byteswap()
    return array.array("f", (x / 32768.0 for x in arr_i16))


def _decode_wav_stdlib(
    wav_path: Path,
    start_sec: float | None = None,
    duration_sec: float | None = None,
):
    with wave.open(str(wav_path), "rb") as wf:
        n_channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        src_rate = wf.getframerate()
        n_frames = wf.getnframes()

        start_frame = 0
        if start_sec is not None and start_sec > 0:
            start_frame = min(n_frames, int(round(start_sec * src_rate)))
        if start_frame > 0:
            wf.setpos(start_frame)

        frames_to_read = n_frames - start_frame
        if duration_sec is not None:
            frames_to_read = min(frames_to_read, max(0, int(round(duration_sec * src_rate))))

        raw = wf.readframes(frames_to_read)

    if not raw or frames_to_read <= 0:
        np = _try_get_np()
        return np.zeros(0, dtype=np.float32) if np is not None else array.array("f")

    if sampwidth == 2:
        arr_i16 = array.array("h")
        usable = (len(raw) // 2) * 2
        arr_i16.frombytes(raw[:usable])
        if sys.byteorder != "little":
            arr_i16.byteswap()
        mono = [
            sum(arr_i16[i * n_channels : (i + 1) * n_channels]) / (n_channels * 32768.0)
            for i in range(len(arr_i16) // n_channels)
        ]
    elif sampwidth == 1:
        mono = [
            sum((b - 128) / 128.0 for b in raw[i * n_channels : (i + 1) * n_channels]) / n_channels
            for i in range(len(raw) // n_channels)
        ]
    elif sampwidth in (3, 4):
        step = sampwidth * n_channels
        total_f = len(raw) // step
        scale = float(1 << (8 * sampwidth - 1))
        mono = []
        for fi in range(total_f):
            acc = 0.0
            base = fi * step
            for ch in range(n_channels):
                off = base + ch * sampwidth
                acc += int.from_bytes(raw[off : off + sampwidth], "little", signed=True) / scale
            mono.append(acc / n_channels)
    else:
        raise ValueError(f"Unsupported WAV sample width: {sampwidth} bytes")

    if src_rate != SAMPLE_RATE and len(mono) > 1:
        out_len = max(1, int(round(len(mono) * SAMPLE_RATE / float(src_rate))))
        resampled: list[float] = []
        ratio = src_rate / float(SAMPLE_RATE)
        last_idx = len(mono) - 1
        for i in range(out_len):
            pos = i * ratio
            lo = int(pos)
            hi = min(last_idx, lo + 1)
            frac = pos - lo
            resampled.append(mono[lo] * (1.0 - frac) + mono[hi] * frac)
        mono = resampled

    np = _try_get_np()
    if np is not None:
        return np.asarray(mono, dtype=np.float32)
    return array.array("f", mono)


def decode_audio_pcm_16k(
    audio_path: str | Path,
    start_sec: float | None = None,
    duration_sec: float | None = None,
    *,
    ffmpeg_path: str | Path | None = None,
):
    """Decode audio/video via FFmpeg into 16kHz mono float32 samples in [-1.0, 1.0].

    Falls back to Python stdlib `wave` ONLY when `ffmpeg` is missing and input is `.wav`.
    """
    src_path = Path(audio_path)
    if not src_path.is_file():
        raise FileNotFoundError(f"Audio/video file not found: {src_path}")

    ffmpeg_bin = resolve_ffmpeg_path(ffmpeg_path)
    cmd = [ffmpeg_bin, "-nostdin", "-threads", "0"]
    if start_sec is not None:
        cmd.extend(["-ss", f"{max(0.0, float(start_sec)):.6f}"])
    cmd.extend(["-i", str(src_path)])
    if duration_sec is not None:
        cmd.extend(["-t", f"{max(0.0, float(duration_sec)):.6f}"])
    cmd.extend(["-vn", "-ar", str(SAMPLE_RATE), "-ac", "1", "-acodec", "pcm_s16le", "-f", "s16le", "-"])

    try:
        proc = subprocess.run(cmd, capture_output=True)
    except FileNotFoundError as exc:
        if src_path.suffix.lower() == ".wav":
            return _decode_wav_stdlib(src_path, start_sec=start_sec, duration_sec=duration_sec)
        raise RuntimeError(f"FFmpeg binary not found: {ffmpeg_bin}") from exc

    if proc.returncode != 0:
        err_tail = proc.stderr.decode("utf-8", errors="replace")[-500:]
        raise RuntimeError(f"FFmpeg decode failed (code {proc.returncode}): {err_tail}")

    return _pcm_bytes_s16le_to_float(proc.stdout)


def _coerce_pcm_to_list(pcm: Any) -> list[float]:
    if isinstance(pcm, (bytes, bytearray, memoryview)):
        raw = bytes(pcm)
        usable = (len(raw) // 2) * 2
        arr_i16 = array.array("h")
        arr_i16.frombytes(raw[:usable])
        if sys.byteorder != "little":
            arr_i16.byteswap()
        return [x / 32768.0 for x in arr_i16]
    if hasattr(pcm, "tolist"):
        vals = pcm.tolist()
        if hasattr(pcm, "dtype") and str(pcm.dtype) in ("int16", "i2"):
            return [float(v) / 32768.0 for v in vals]
        return [float(v) for v in vals]
    return [float(v) for v in pcm]


def _coerce_pcm_numpy(pcm: Any):
    np = _get_np()
    if isinstance(pcm, (bytes, bytearray, memoryview)):
        raw = bytes(pcm)
        usable = (len(raw) // 2) * 2
        if usable == 0:
            return np.zeros(0, dtype=np.float32)
        return (np.frombuffer(raw[:usable], dtype="<i2").astype(np.float32)) / 32768.0
    arr = np.asarray(pcm)
    if arr.ndim > 1:
        arr = arr.reshape(-1)
    if np.issubdtype(arr.dtype, np.integer):
        return arr.astype(np.float32) / 32768.0
    return arr.astype(np.float32, copy=False)


def compute_rms_frames(pcm: Any, sample_rate: int = SAMPLE_RATE) -> list[dict[str, Any]]:
    """Compute 20ms-grid centered 25ms-window RMS frames: `[{time_ms, rms_linear, rms_db, peak_linear}]`."""
    sr = max(1, int(sample_rate))
    stride = max(1, (sr * 20) // 1000)
    frame_len = max(1, (sr * 25) // 1000)
    half_win = frame_len // 2
    half_stride = stride // 2

    np = _try_get_np()
    if np is not None:
        samples = _coerce_pcm_numpy(pcm)
        n = int(samples.shape[0])
        if n == 0:
            return []
        num_frames = max(1, n // stride)
        out: list[dict[str, Any]] = []
        for f in range(num_frames):
            center = f * stride + half_stride
            start = max(0, center - half_win)
            end = min(n, start + frame_len)
            seg = samples[start:end]
            if seg.size == 0:
                rms = 0.0
                peak = 0.0
            else:
                rms = float(np.sqrt(np.mean(seg * seg, dtype=np.float64)))
                peak = float(np.max(np.abs(seg)))
            rms_db = 20.0 * math.log10(max(rms, 1e-6))
            out.append({
                "time_ms": int(round((f * stride * 1000.0) / sr)),
                "rms_linear": rms,
                "rms_db": rms_db,
                "peak_linear": peak,
            })
        return out

    samples_list = _coerce_pcm_to_list(pcm)
    n = len(samples_list)
    if n == 0:
        return []
    num_frames = max(1, n // stride)
    out = []
    for f in range(num_frames):
        center = f * stride + half_stride
        start = max(0, center - half_win)
        end = min(n, start + frame_len)
        count = max(1, end - start)
        sum_sq = 0.0
        peak = 0.0
        for i in range(start, end):
            v = samples_list[i]
            av = -v if v < 0.0 else v
            if av > peak:
                peak = av
            sum_sq += v * v
        rms = math.sqrt(sum_sq / count)
        rms_db = 20.0 * math.log10(max(rms, 1e-6))
        out.append({
            "time_ms": int(round((f * stride * 1000.0) / sr)),
            "rms_linear": rms,
            "rms_db": rms_db,
            "peak_linear": peak,
        })
    return out


def extract_speech_islands(
    speech_probs: Any,
    frame_ms: float = 20.0,
    *,
    start_threshold: float = 0.45,
    end_threshold: float = 0.25,
    min_speech_ms: int = 80,
    merge_gap_ms: int = 120,
    pad_ms: int = 40,
) -> list[dict[str, int]]:
    """Extract contiguous speech islands via hysteresis thresholding + short gap merging."""
    probs = speech_probs.tolist() if hasattr(speech_probs, "tolist") else list(speech_probs)
    n = len(probs)
    if n == 0:
        return []

    raw: list[dict[str, int]] = []
    active = False
    start_idx = 0

    for i, p_raw in enumerate(probs):
        p = float(p_raw)
        if not active and p >= start_threshold:
            active = True
            start_idx = i
        elif active and p < end_threshold:
            active = False
            raw.append({
                "start_ms": int(round(start_idx * frame_ms)),
                "end_ms": int(round(i * frame_ms)),
            })
    if active:
        raw.append({
            "start_ms": int(round(start_idx * frame_ms)),
            "end_ms": int(round(n * frame_ms)),
        })

    merged: list[dict[str, int]] = []
    for seg in raw:
        if merged and seg["start_ms"] - merged[-1]["end_ms"] <= merge_gap_ms:
            merged[-1]["end_ms"] = seg["end_ms"]
        else:
            merged.append(dict(seg))

    total_ms = int(round(n * frame_ms))
    return [
        {
            "start_ms": max(0, seg["start_ms"] - pad_ms),
            "end_ms": min(total_ms, seg["end_ms"] + pad_ms),
        }
        for seg in merged
        if seg["end_ms"] - seg["start_ms"] >= min_speech_ms
    ]


def extract_rms_speech_islands(
    rms_frames: list[dict[str, Any]] | list[float],
    *,
    start_mult: float = 2.2,
    end_mult: float = 1.5,
    min_speech_ms: int = 120,
    merge_gap_ms: int = 220,
    pad_ms: int = 40,
) -> list[dict[str, int]]:
    """Pure stdlib non-ONNX speech island extractor using p15 adaptive noise floor + hysteresis."""
    if not rms_frames:
        return []
    first = rms_frames[0]
    if isinstance(first, dict):
        rms_vals = [float(f.get("rms_linear", 0.0)) for f in rms_frames]
        frame_ms = (
            float(rms_frames[1]["time_ms"] - first["time_ms"])
            if len(rms_frames) >= 2 and "time_ms" in first and "time_ms" in rms_frames[1]
            else 20.0
        )
    else:
        rms_vals = [float(v) for v in rms_frames]
        frame_ms = 20.0

    if not rms_vals:
        return []
    peak = max(rms_vals)
    if peak <= 0.004:
        return []

    sorted_rms = sorted(rms_vals)
    p15 = sorted_rms[min(len(sorted_rms) - 1, int(len(sorted_rms) * 0.15))]
    noise_floor = min(0.03, max(0.002, p15))
    start_thr = max(noise_floor * start_mult, peak * 0.14, 0.012)
    end_thr = max(noise_floor * end_mult, peak * 0.08, 0.008)
    if end_thr > start_thr:
        end_thr = start_thr * 0.7

    return extract_speech_islands(
        rms_vals,
        frame_ms=frame_ms,
        start_threshold=start_thr,
        end_threshold=end_thr,
        min_speech_ms=min_speech_ms,
        merge_gap_ms=merge_gap_ms,
        pad_ms=pad_ms,
    )


def run_silero_vad(
    pcm: Any,
    vad_onnx_path: str | Path,
    *,
    start_threshold: float = 0.45,
    end_threshold: float = 0.25,
    min_speech_ms: int = 80,
    merge_gap_ms: int = 120,
    pad_ms: int = 40,
    intra_op_num_threads: int = 1,
) -> dict[str, Any]:
    """Run Silero VAD v5 ONNX (`512+64=576` float32, state `[2,1,128]`, `sr=16000`) -> 20ms probs & islands."""
    np = _get_np()
    ort = _get_ort()
    samples = _coerce_pcm_numpy(pcm)
    if samples.size == 0:
        return {
            "chunk_probs": [],
            "chunk_ms": 32.0,
            "speech_probs": [],
            "frame_ms": 20.0,
            "speech_islands": [],
        }

    chunk_size = 512
    context_size = 64
    effective_size = chunk_size + context_size  # 576

    sess_opts = ort.SessionOptions()
    sess_opts.intra_op_num_threads = max(1, int(intra_op_num_threads))
    sess_opts.inter_op_num_threads = 1
    sess_opts.log_severity_level = 3
    session = ort.InferenceSession(
        str(vad_onnx_path),
        sess_options=sess_opts,
        providers=["CPUExecutionProvider"],
    )

    num_chunks = max(1, math.ceil(samples.shape[0] / chunk_size))
    chunk_probs: list[float] = []
    state = np.zeros((2, 1, 128), dtype=np.float32)
    context = np.zeros((context_size,), dtype=np.float32)
    sr_arr = np.array(SAMPLE_RATE, dtype=np.int64)

    in_names = [inp.name for inp in session.get_inputs()]
    out_names = [out.name for out in session.get_outputs()]
    in_name = in_names[0] if len(in_names) > 0 else "input"
    state_name = in_names[1] if len(in_names) > 1 else "state"
    sr_name = in_names[2] if len(in_names) > 2 else "sr"

    for c in range(num_chunks):
        start = c * chunk_size
        window_buf = np.zeros((1, effective_size), dtype=np.float32)
        window_buf[0, :context_size] = context
        available = min(chunk_size, max(0, int(samples.shape[0]) - start))
        if available > 0:
            window_buf[0, context_size : context_size + available] = samples[start : start + available]

        outputs = session.run(
            out_names,
            {in_name: window_buf, state_name: state, sr_name: sr_arr},
        )
        prob_val = float(np.asarray(outputs[0]).reshape(-1)[0])
        chunk_probs.append(prob_val)
        state = np.asarray(outputs[1], dtype=np.float32).reshape(2, 1, 128)
        context = window_buf[0, effective_size - context_size :].copy()

    num_frames = max(1, int(samples.shape[0]) // FRAME_STRIDE_SAMPLES)
    chunk_ms = (chunk_size * 1000.0) / SAMPLE_RATE  # 32.0
    frame_ms = (FRAME_STRIDE_SAMPLES * 1000.0) / SAMPLE_RATE  # 20.0
    speech_probs: list[float] = []
    for f in range(num_frames):
        center_ms = (f + 0.5) * frame_ms
        c_idx = min(num_chunks - 1, max(0, int(center_ms // chunk_ms)))
        speech_probs.append(chunk_probs[c_idx])

    islands = extract_speech_islands(
        speech_probs,
        frame_ms=frame_ms,
        start_threshold=start_threshold,
        end_threshold=end_threshold,
        min_speech_ms=min_speech_ms,
        merge_gap_ms=merge_gap_ms,
        pad_ms=pad_ms,
    )
    return {
        "chunk_probs": chunk_probs,
        "chunk_ms": chunk_ms,
        "speech_probs": speech_probs,
        "frame_ms": frame_ms,
        "speech_islands": islands,
    }


def _load_vocab(vocab_or_path: dict[str, int] | str | Path) -> tuple[dict[str, int], list[str], int, int, int]:
    if isinstance(vocab_or_path, (str, Path)):
        raw = json.loads(Path(vocab_or_path).read_text(encoding="utf-8"))
    else:
        raw = dict(vocab_or_path)

    vocab: dict[str, int] = {str(k).lower(): int(v) for k, v in raw.items()}
    if "<star>" in vocab:
        star_id = vocab["<star>"]
        base_vocab_size = len(vocab) - 1
    else:
        base_vocab_size = len(vocab)
        star_id = base_vocab_size
        vocab["<star>"] = star_id

    blank_id = vocab.get("<blank>", 0)
    num_classes = max(base_vocab_size + 1, max(vocab.values()) + 1)
    idx_to_token = ["<unk>"] * num_classes
    for tok, idx in vocab.items():
        if 0 <= idx < num_classes:
            idx_to_token[idx] = tok
    return vocab, idx_to_token, blank_id, star_id, base_vocab_size


def _normalize_waveform_np(samples):
    np = _get_np()
    if samples.size == 0:
        return samples
    s64 = samples.astype(np.float64)
    mean = float(np.mean(s64))
    var = float(np.mean((s64 - mean) ** 2))
    inv_std = 1.0 / math.sqrt(var + 1e-7)
    return ((s64 - mean) * inv_std).astype(np.float32)


def generate_emissions(
    pcm: Any,
    mms_onnx_path: str | Path,
    vocab_path: str | Path,
    *,
    window_seconds: int = 30,
    context_seconds: int = 2,
    normalize_input: bool = False,
    intra_op_num_threads: int | None = None,
) -> dict[str, Any]:
    """Run windowed MMS-FA ONNX inference -> `(T, base_vocab_size + 1)` log-probs with `<star>` at 0.0."""
    np = _get_np()
    ort = _get_ort()

    vocab, idx_to_token, blank_id, star_id, base_vocab_size = _load_vocab(vocab_path)
    samples = _coerce_pcm_numpy(pcm)
    if normalize_input:
        samples = _normalize_waveform_np(samples)

    threads = intra_op_num_threads
    if threads is None:
        threads = max(1, (os.cpu_count() or 2) - 2)

    sess_opts = ort.SessionOptions()
    sess_opts.intra_op_num_threads = max(1, int(threads))
    sess_opts.inter_op_num_threads = 1
    sess_opts.log_severity_level = 3
    session = ort.InferenceSession(
        str(mms_onnx_path),
        sess_options=sess_opts,
        providers=["CPUExecutionProvider"],
    )

    in_name = session.get_inputs()[0].name
    out_name = session.get_outputs()[0].name

    ratio = FRAME_STRIDE_SAMPLES
    window_samples = int(window_seconds) * SAMPLE_RATE
    context_samples = int(context_seconds) * SAMPLE_RATE
    window_frames = window_samples // ratio
    context_frames = context_samples // ratio

    n_samples = int(samples.shape[0])
    num_windows = max(1, math.ceil(max(1, n_samples) / window_samples))
    extension_samples = max(0, num_windows * window_samples - n_samples)
    padded = np.zeros(
        context_samples + n_samples + extension_samples + context_samples,
        dtype=np.float32,
    )
    if n_samples > 0:
        padded[context_samples : context_samples + n_samples] = samples

    chunk_len = window_samples + 2 * context_samples
    total_real_frames = max(1, n_samples // ratio)
    num_classes = base_vocab_size + 1
    emissions = np.full((total_real_frames, num_classes), -100.0, dtype=np.float32)
    emissions[:, star_id] = 0.0

    out_cursor = 0
    for w in range(num_windows):
        slice_start = w * window_samples
        chunk = padded[slice_start : slice_start + chunk_len].reshape(1, chunk_len)
        logits = np.asarray(session.run([out_name], {in_name: chunk})[0], dtype=np.float32)
        t_chunk = int(logits.shape[1])
        c_chunk = min(base_vocab_size, int(logits.shape[2]))

        frames_to_copy = min(
            window_frames,
            total_real_frames - out_cursor,
            max(0, t_chunk - context_frames),
        )
        if frames_to_copy <= 0:
            continue

        sub = logits[0, context_frames : context_frames + frames_to_copy, : int(logits.shape[2])]
        max_v = np.max(sub, axis=-1, keepdims=True)
        log_sum_exp = max_v + np.log(
            np.maximum(np.sum(np.exp(sub - max_v), axis=-1, keepdims=True), 1e-30)
        )
        log_probs_win = sub - log_sum_exp

        emissions[out_cursor : out_cursor + frames_to_copy, :c_chunk] = log_probs_win[:, :c_chunk]
        emissions[out_cursor : out_cursor + frames_to_copy, star_id] = 0.0
        out_cursor += frames_to_copy

    total_duration_ms = (n_samples * 1000.0) / SAMPLE_RATE
    stride_ms = total_duration_ms / total_real_frames if n_samples > 0 else float(FRAME_MS)
    return {
        "log_probs": emissions,
        "emissions": emissions,
        "num_frames": total_real_frames,
        "num_classes": num_classes,
        "base_vocab_size": base_vocab_size,
        "stride_ms": stride_ms,
        "vocab": vocab,
        "idx_to_token": idx_to_token,
        "blank_id": blank_id,
        "star_id": star_id,
    }


class CtcAlignment(NamedTuple):
    path: Any
    scores: Any


def forced_align_ctc(
    log_probs: Any,
    token_ids: Any,
    blank_id: int = 0,
    star_id: int | None = None,
) -> CtcAlignment:
    """Band-pruned Viterbi CTC forced alignment, NumPy-vectorized over the active state band."""
    np = _get_np()
    lp = np.asarray(log_probs, dtype=np.float32)
    if lp.ndim != 2:
        raise ValueError(f"forced_align_ctc: log_probs must be 2D [T, C], got shape {lp.shape}")

    targets = np.asarray(token_ids, dtype=np.int32).reshape(-1)
    L = int(targets.shape[0])
    if L == 0:
        raise ValueError("forced_align_ctc: targets cannot be empty")

    if star_id is not None and int(star_id) == int(lp.shape[1]):
        star_col = np.zeros((lp.shape[0], 1), dtype=np.float32)
        lp = np.concatenate([lp, star_col], axis=1)

    T = int(lp.shape[0])
    R = int(np.sum(targets[1:] == targets[:-1])) if L > 1 else 0
    if T < L + R:
        raise ValueError(f"Targets length too long for CTC: T={T}, L={L}, R={R}")

    S = 2 * L + 1
    state_labels = np.full(S, int(blank_id), dtype=np.int32)
    state_labels[1::2] = targets

    can_skip2 = np.zeros(S, dtype=bool)
    if L > 1:
        diff_prev = targets[1:] != targets[:-1]
        can_skip2[3::2] = diff_prev

    prev_alpha = np.full(S, -np.inf, dtype=np.float64)
    cur_alpha = np.full(S, -np.inf, dtype=np.float64)
    back_steps = np.zeros((T, S), dtype=np.uint8)

    start = 0 if (T - (L + R) > 0) else 1
    end = 1 if S == 1 else 2
    for i in range(start, end):
        prev_alpha[i] = float(lp[0, state_labels[i]])

    for t in range(1, T):
        if T - t <= L + R:
            if start % 2 == 1 and ((start >> 1) + 1 >= L or targets[start >> 1] != targets[(start >> 1) + 1]):
                start += 1
            start += 1
        if t <= L + R:
            if end % 2 == 0 and end < 2 * L and targets[(end >> 1) - 1] != targets[end >> 1]:
                end += 1
            end = min(S, end + 1)

        cur_alpha.fill(-np.inf)
        start_loop = start
        lp_t = lp[t]
        if start == 0:
            cur_alpha[0] = prev_alpha[0] + float(lp_t[blank_id])
            start_loop = 1

        if start_loop < end:
            x0 = prev_alpha[start_loop:end]
            x1 = prev_alpha[start_loop - 1 : end - 1]
            skip_mask = can_skip2[start_loop:end]

            if start_loop >= 2 and np.any(skip_mask):
                x2 = np.where(skip_mask, prev_alpha[start_loop - 2 : end - 2], -np.inf)
                take2 = (x2 > x1) & (x2 > x0)
                take1 = (~take2) & (x1 > x0) & (x1 > x2)
                best = np.where(take2, x2, np.where(take1, x1, x0))
                step = np.where(take2, 2, np.where(take1, 1, 0)).astype(np.uint8)
            elif start_loop == 1 and end > 3 and np.any(skip_mask):
                x2 = np.full(end - 1, -np.inf, dtype=np.float64)
                x2[2:] = np.where(skip_mask[2:], prev_alpha[1 : end - 2], -np.inf)
                take2 = (x2 > x1) & (x2 > x0)
                take1 = (~take2) & (x1 > x0) & (x1 > x2)
                best = np.where(take2, x2, np.where(take1, x1, x0))
                step = np.where(take2, 2, np.where(take1, 1, 0)).astype(np.uint8)
            else:
                take1 = x1 > x0
                best = np.where(take1, x1, x0)
                step = take1.astype(np.uint8)

            back_steps[t, start_loop:end] = step
            cur_alpha[start_loop:end] = best + lp_t[state_labels[start_loop:end]]

        prev_alpha, cur_alpha = cur_alpha, prev_alpha

    last_a = float(prev_alpha[S - 1])
    last_b = float(prev_alpha[S - 2]) if S >= 2 else -math.inf
    ltr_idx = (S - 1) if last_a > last_b else (S - 2 if S >= 2 else 0)

    path = np.empty(T, dtype=np.int32)
    scores = np.empty(T, dtype=np.float32)
    for t in range(T - 1, -1, -1):
        lbl_idx = int(state_labels[ltr_idx])
        path[t] = lbl_idx
        scores[t] = float(lp[t, lbl_idx])
        if t > 0:
            ltr_idx -= int(back_steps[t, ltr_idx])

    return CtcAlignment(path=path, scores=scores)


def _merge_repeats(path: Any, idx_to_token: list[str]) -> list[dict[str, Any]]:
    segments: list[dict[str, Any]] = []
    n = len(path)
    i1 = 0
    while i1 < n:
        p1 = int(path[i1])
        i2 = i1 + 1
        while i2 < n and int(path[i2]) == p1:
            i2 += 1
        segments.append({
            "label_id": p1,
            "label": idx_to_token[p1] if 0 <= p1 < len(idx_to_token) else "<unk>",
            "start": i1,
            "end": i2 - 1,
        })
        i1 = i2
    return segments


def _get_tight_token_spans(
    token_chars_list: list[list[str]],
    segments: list[dict[str, Any]],
    blank_label: str,
) -> list[dict[str, int]]:
    ltr_idx = 0
    tok_idx = 0
    intervals: list[tuple[int, int]] = []
    start_seg = 0

    for seg_idx, seg in enumerate(segments):
        if tok_idx >= len(token_chars_list):
            break
        if seg["label"] == blank_label:
            continue
        cur_token = token_chars_list[tok_idx]
        expected_ltr = cur_token[ltr_idx]
        if seg["label"] != expected_ltr:
            raise ValueError(
                f"Span mismatch at token {tok_idx}: got {seg['label']!r}, expected {expected_ltr!r}"
            )
        if ltr_idx == 0:
            start_seg = seg_idx
        if ltr_idx == len(cur_token) - 1:
            ltr_idx = 0
            tok_idx += 1
            intervals.append((start_seg, seg_idx))
            while tok_idx < len(token_chars_list) and len(token_chars_list[tok_idx]) == 0:
                intervals.append((seg_idx, seg_idx))
                tok_idx += 1
        else:
            ltr_idx += 1

    return [
        {
            "start_frame": segments[s]["start"],
            "end_frame_inclusive": segments[e]["end"],
        }
        for s, e in intervals
    ]


def decode_ctc_greedy_spans(
    log_probs: Any,
    vocab: dict[str, int] | str | Path,
    *,
    stride_ms: float = 20.0,
    blank_id: int | None = None,
    star_id: int | None = None,
) -> dict[str, Any]:
    """Perform frame-wise argmax CTC greedy decoding over `log_probs` (`[T, V]`),
    collapsing consecutive identical tokens and dropping `blank_id` / `star_id`.
    """
    _vocab_map, idx_to_token, resolved_blank_id, resolved_star_id, _ = _load_vocab(vocab)
    eff_blank_id = resolved_blank_id if blank_id is None else int(blank_id)
    eff_star_id = resolved_star_id if star_id is None else int(star_id)

    np = _try_get_np()
    if np is not None:
        lp = np.asarray(log_probs, dtype=np.float32)
        if lp.size == 0 or lp.ndim != 2 or lp.shape[0] == 0 or lp.shape[1] == 0:
            return {"full_roman": "", "tokens": [], "best_frame_lp": []}
        T, V = int(lp.shape[0]), int(lp.shape[1])
        lp_work = lp
        if 0 <= eff_star_id < V and V > 1:
            star_col = lp[:, eff_star_id]
            other_cols = np.delete(lp, eff_star_id, axis=1)
            if (
                bool(np.all(star_col == 0.0))
                and float(np.max(other_cols)) <= 0.0
                and float(np.min(other_cols)) < -1e-6
            ):
                lp_work = lp.copy()
                lp_work[:, eff_star_id] = -np.inf
        best_ids = np.argmax(lp_work, axis=1).tolist()
        best_lps = [round(float(v), 4) for v in np.max(lp_work, axis=1).tolist()]
    else:
        rows = [list(r) for r in log_probs] if log_probs is not None else []
        if not rows or not rows[0]:
            return {"full_roman": "", "tokens": [], "best_frame_lp": []}
        T = len(rows)
        V = len(rows[0])
        mask_star = False
        if 0 <= eff_star_id < V and V > 1:
            all_star_zero = all(float(r[eff_star_id]) == 0.0 for r in rows)
            if all_star_zero:
                other_vals = [float(v) for r in rows for idx_v, v in enumerate(r) if idx_v != eff_star_id]
                if other_vals and max(other_vals) <= 0.0 and min(other_vals) < -1e-6:
                    mask_star = True
        best_ids = []
        best_lps = []
        for r in rows:
            best_idx = 0
            best_val = -math.inf
            for idx_v, val in enumerate(r):
                if mask_star and idx_v == eff_star_id:
                    continue
                fv = float(val)
                if fv > best_val:
                    best_val = fv
                    best_idx = idx_v
            best_ids.append(best_idx)
            best_lps.append(round(best_val, 4))

    tokens: list[dict[str, Any]] = []
    i = 0
    while i < T:
        cur_id = int(best_ids[i])
        j = i + 1
        while j < T and int(best_ids[j]) == cur_id:
            j += 1
        if cur_id != eff_blank_id and cur_id != eff_star_id:
            tok_str = idx_to_token[cur_id] if 0 <= cur_id < len(idx_to_token) else ""
            if tok_str and tok_str not in ("<blank>", "<star>", "<unk>", "-"):
                max_lp = max(best_lps[i:j])
                tokens.append({
                    "token": tok_str,
                    "start_ms": int(round(i * stride_ms)),
                    "end_ms": int(round(j * stride_ms)),
                    "max_lp": round(float(max_lp), 4),
                })
        i = j

    return {
        "full_roman": "".join(t["token"] for t in tokens),
        "tokens": tokens,
        "best_frame_lp": best_lps,
    }


def decode_ctc_window(
    ctc_decode: dict[str, Any] | None,
    start_ms: int,
    end_ms: int,
) -> str:
    """Return the greedy romanized phoneme string spoken within `[start_ms, end_ms]`."""
    if not ctc_decode or not isinstance(ctc_decode, dict):
        return ""
    lo = int(round(float(start_ms)))
    hi = int(round(float(end_ms)))
    if hi <= lo:
        return ""
    tokens = ctc_decode.get("tokens")
    if not isinstance(tokens, list) or not tokens:
        return ""
    win_dur = max(1, hi - lo)
    parts: list[str] = []
    for tok in tokens:
        if not isinstance(tok, dict):
            continue
        ts = int(round(float(tok.get("start_ms", 0))))
        te = int(round(float(tok.get("end_ms", 0))))
        ov = min(te, hi) - max(ts, lo)
        if ov <= 0:
            continue
        tok_dur = max(1, te - ts)
        if ov * 2 >= tok_dur or ov * 2 >= win_dur:
            t_str = str(tok.get("token", ""))
            if t_str:
                parts.append(t_str)
    return "".join(parts)


def align_lines_mms(
    log_probs: Any,
    lines: list[str],
    vocab: dict[str, int] | str | Path,
    *,
    stride_ms: float = 20.0,
    blank_id: int | None = None,
    star_id: int | None = None,
    custom_dict: Any = None,
    star_frequency: str = "segment",
    ignore_parens: bool = True,
    lang: str = "my",
) -> list[dict[str, Any]]:
    """Align subtitle lines onto CTC log-prob emissions while keeping `display_text` verbatim."""
    vocab_map, idx_to_token, resolved_blank_id, resolved_star_id, _ = _load_vocab(vocab)
    eff_blank_id = resolved_blank_id if blank_id is None else int(blank_id)
    eff_star_id = resolved_star_id if star_id is None else int(star_id)
    if "<star>" not in vocab_map:
        vocab_map["<star>"] = eff_star_id
    if 0 <= eff_star_id < len(idx_to_token):
        idx_to_token[eff_star_id] = "<star>"

    prepared_lines: list[dict[str, Any]] = []
    for line_idx, raw in enumerate(lines):
        dual = prepare_dual_track_line(raw, custom_dict=custom_dict, ignore_parens=ignore_parens, lang=lang)
        if star_frequency == "line":
            roman_joined = "".join(dual["roman_words"])
            roman_words = [roman_joined] if roman_joined else []
        else:
            roman_words = list(dual["roman_words"])
        prepared_lines.append({
            "line_index": line_idx,
            **dual,
            "roman_words_effective": roman_words,
        })

    token_chars_list: list[list[str]] = []
    token_meta: list[dict[str, Any]] = []

    if star_frequency in ("segment", "line"):
        for item in prepared_lines:
            for w_idx, rw in enumerate(item["roman_words_effective"]):
                chars = [ch for ch in rw if ch in vocab_map]
                if not chars:
                    continue
                token_chars_list.append(["<star>"])
                token_meta.append({"kind": "star", "line_index": item["line_index"]})
                token_chars_list.append(chars)
                token_meta.append({
                    "kind": "word",
                    "line_index": item["line_index"],
                    "word_index": w_idx,
                    "token": "".join(chars),
                })
        token_chars_list.append(["<star>"])
        token_meta.append({"kind": "star", "line_index": -1})
    else:
        token_chars_list.append(["<star>"])
        token_meta.append({"kind": "star", "line_index": -1})
        for item in prepared_lines:
            for w_idx, rw in enumerate(item["roman_words_effective"]):
                chars = [ch for ch in rw if ch in vocab_map]
                if not chars:
                    continue
                token_chars_list.append(chars)
                token_meta.append({
                    "kind": "word",
                    "line_index": item["line_index"],
                    "word_index": w_idx,
                    "token": "".join(chars),
                })
        token_chars_list.append(["<star>"])
        token_meta.append({"kind": "star", "line_index": -1})

    target_ids = [vocab_map[ch] for chars in token_chars_list for ch in chars if ch in vocab_map]
    has_alignable = any(m["kind"] == "word" for m in token_meta)
    if not has_alignable or not target_ids:
        return [
            {
                "index": idx + 1,
                "display_text": item["display_text"],
                "align_text": item["align_text"],
                "roman_text": " ".join(item["roman_words"]),
                "converted_zawgyi": item["converted_zawgyi"],
                "has_ignored_leading_paren": item["has_ignored_leading_paren"],
                "has_ignored_trailing_paren": item["has_ignored_trailing_paren"],
                "alignment_note_only": item["alignment_note_only"],
                "raw_start_ms": 0,
                "raw_end_ms": 0,
                "start_frame": 0,
                "end_frame_exclusive": 0,
                "score": -99.0,
                "matched_tokens": [],
                "word_spans": [],
            }
            for idx, item in enumerate(prepared_lines)
        ]

    alignment = forced_align_ctc(
        log_probs,
        target_ids,
        blank_id=eff_blank_id,
        star_id=eff_star_id,
    )
    blank_label = idx_to_token[eff_blank_id] if 0 <= eff_blank_id < len(idx_to_token) else "<blank>"
    segments = _merge_repeats(alignment.path, idx_to_token)
    spans = _get_tight_token_spans(token_chars_list, segments, blank_label)

    line_words: list[list[dict[str, Any]]] = [[] for _ in prepared_lines]
    scores_list = alignment.scores.tolist() if hasattr(alignment.scores, "tolist") else list(alignment.scores)

    for idx_tok, sp in enumerate(spans):
        meta = token_meta[idx_tok] if idx_tok < len(token_meta) else None
        if not meta or meta["kind"] != "word":
            continue
        f_start = sp["start_frame"]
        f_end_excl = sp["end_frame_inclusive"] + 1
        mean_score = sum(scores_list[f_start:f_end_excl]) / max(1, f_end_excl - f_start)
        line_words[meta["line_index"]].append({
            "token": meta["token"],
            "start_ms": int(round(f_start * stride_ms)),
            "end_ms": int(round(f_end_excl * stride_ms)),
            "start_frame": f_start,
            "end_frame_exclusive": f_end_excl,
            "score": round(mean_score, 4),
        })

    out_cues: list[dict[str, Any]] = []
    for idx, item in enumerate(prepared_lines):
        ws = line_words[idx]
        if ws:
            start_ms = ws[0]["start_ms"]
            end_ms = ws[-1]["end_ms"]
            start_f = ws[0]["start_frame"]
            end_f_excl = ws[-1]["end_frame_exclusive"]
        else:
            start_ms = 0
            end_ms = 0
            start_f = 0
            end_f_excl = 0

        if end_f_excl > start_f:
            mean_score = sum(scores_list[start_f:end_f_excl]) / (end_f_excl - start_f)
        else:
            mean_score = -99.0

        out_cues.append({
            "index": idx + 1,
            "display_text": item["display_text"],
            "align_text": item["align_text"],
            "roman_text": " ".join(item["roman_words"]),
            "converted_zawgyi": item["converted_zawgyi"],
            "has_ignored_leading_paren": item["has_ignored_leading_paren"],
            "has_ignored_trailing_paren": item["has_ignored_trailing_paren"],
            "alignment_note_only": item["alignment_note_only"],
            "raw_start_ms": start_ms,
            "raw_end_ms": end_ms,
            "start_frame": start_f,
            "end_frame_exclusive": end_f_excl,
            "score": round(mean_score, 4),
            "matched_tokens": ws,
            "word_spans": ws,
        })
    return out_cues


TAIL_PRONUNCIATION_SCAN_MS = 60
MIN_CUE_DURATION_MS = 80
MAX_PAREN_SPEECH_PAUSE_MS = 2200
MAX_PAREN_TOUCHING_PAUSE_MS = 1500
MIN_STANDALONE_PAREN_SPEECH_MS = 200
MIN_TOUCHING_PAREN_SPEECH_MS = 350
MAX_PAREN_EXTENSION_MS = 10_000


def _resolve_alignment_settings(preset: str, settings: dict[str, Any] | None) -> dict[str, int]:
    base = dict(ALIGNMENT_PRESETS.get(preset, ALIGNMENT_PRESETS["smooth"]))
    if settings:
        for k in ("onset_backtrack_ms", "tail_hold_ms", "min_gap_ms", "bridge_gap_ms"):
            if k in settings and settings[k] is not None:
                base[k] = max(0, int(round(float(settings[k]))))
    return base


def _normalize_raw_cue(cue: dict[str, Any], default_idx: int, *, lang: str = "my") -> dict[str, Any]:
    display_text = str(
        cue.get("display_text", cue.get("displayText", cue.get("text", "")))
    )
    align_text = str(cue.get("align_text", cue.get("alignText", "")))
    roman_text = str(cue.get("roman_text", cue.get("romanText", "")))
    if not align_text and not roman_text and display_text:
        dual = prepare_dual_track_line(display_text, lang=lang)
        align_text = dual["align_text"]
        roman_text = " ".join(dual["roman_words"])

    return {
        "index": int(cue.get("index", default_idx)),
        "display_text": display_text,
        "align_text": align_text,
        "roman_text": roman_text,
        "raw_start_ms": int(round(float(cue.get("raw_start_ms", cue.get("rawStartMs", 0))))),
        "raw_end_ms": int(round(float(cue.get("raw_end_ms", cue.get("rawEndMs", 0))))),
        "score": float(cue.get("score", -99.0)),
        "has_ignored_leading_paren": bool(
            cue.get("has_ignored_leading_paren", cue.get("hasIgnoredLeadingParen", False))
        ),
        "has_ignored_trailing_paren": bool(
            cue.get("has_ignored_trailing_paren", cue.get("hasIgnoredTrailingParen", False))
        ),
    }


def _normalize_blocked_intervals(
    blocked_intervals_ms: list[Any] | None,
    duration_ms: int,
) -> list[tuple[int, int]]:
    if not blocked_intervals_ms:
        return []
    raw_pairs: list[tuple[int, int]] = []
    for item in blocked_intervals_ms:
        if isinstance(item, dict):
            s = int(round(float(item.get("start_ms", item.get("startMs", 0)))))
            e = int(round(float(item.get("end_ms", item.get("endMs", 0)))))
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            s = int(round(float(item[0])))
            e = int(round(float(item[1])))
        else:
            continue
        s = max(0, min(duration_ms, s))
        e = max(0, min(duration_ms, e))
        if e > s:
            raw_pairs.append((s, e))

    if not raw_pairs:
        return []
    raw_pairs.sort()
    merged: list[tuple[int, int]] = [raw_pairs[0]]
    for s, e in raw_pairs[1:]:
        ps, pe = merged[-1]
        if s <= pe:
            merged[-1] = (ps, max(pe, e))
        else:
            merged.append((s, e))
    return merged


def _subtract_blocked_from_slot(
    slot_start: int,
    slot_end: int,
    blocked: list[tuple[int, int]],
) -> list[tuple[int, int]]:
    if slot_end <= slot_start:
        return []
    open_spans: list[tuple[int, int]] = [(slot_start, slot_end)]
    for bs, be in blocked:
        next_spans: list[tuple[int, int]] = []
        for s, e in open_spans:
            if be <= s or bs >= e:
                next_spans.append((s, e))
            else:
                if bs > s:
                    next_spans.append((s, bs))
                if be < e:
                    next_spans.append((be, e))
        open_spans = next_spans
    return open_spans


def _compute_noise_floor(rms_linear: list[float]) -> float:
    if not rms_linear:
        return 0.006
    sorted_vals = sorted(rms_linear)
    idx = min(len(sorted_vals) - 1, int(len(sorted_vals) * 0.15))
    p15 = sorted_vals[idx]
    return min(0.03, max(0.002, p15))


def _collect_speech_segments(
    rms_linear: list[float],
    frame_ms: float,
    energy_thresh: float,
    speech_probs: list[float] | None,
    speech_islands: list[dict[str, int]] | None,
) -> list[dict[str, int]]:
    if speech_islands is not None:
        return sorted(
            (
                {
                    "start_ms": int(round(float(isl.get("start_ms", isl.get("startMs", 0))))),
                    "end_ms": int(round(float(isl.get("end_ms", isl.get("endMs", 0))))),
                }
                for isl in speech_islands
            ),
            key=lambda x: x["start_ms"],
        )

    if speech_probs is not None:
        return extract_speech_islands(speech_probs, frame_ms=frame_ms)

    if not rms_linear:
        return []

    raw: list[dict[str, int]] = []
    active = False
    start_idx = 0
    for f, val in enumerate(rms_linear):
        is_speech = val >= energy_thresh
        if not active and is_speech:
            active = True
            start_idx = f
        elif active and not is_speech:
            active = False
            raw.append({
                "start_ms": int(round(start_idx * frame_ms)),
                "end_ms": int(round(f * frame_ms)),
            })
    if active:
        raw.append({
            "start_ms": int(round(start_idx * frame_ms)),
            "end_ms": int(round(len(rms_linear) * frame_ms)),
        })

    merged: list[dict[str, int]] = []
    for seg in raw:
        if merged and seg["start_ms"] - merged[-1]["end_ms"] <= 120:
            merged[-1]["end_ms"] = seg["end_ms"]
        else:
            merged.append(dict(seg))
    return [seg for seg in merged if seg["end_ms"] - seg["start_ms"] >= 80]


def _is_frame_active(
    frame_idx: int,
    rms_linear: list[float],
    speech_probs: list[float] | None,
    energy_thresh: float,
    vad_thresh: float,
) -> bool:
    rms_val = rms_linear[frame_idx] if 0 <= frame_idx < len(rms_linear) else 0.0
    vad_val = (
        float(speech_probs[frame_idx])
        if (speech_probs is not None and 0 <= frame_idx < len(speech_probs))
        else 0.0
    )
    return rms_val >= energy_thresh or vad_val >= vad_thresh


def _resolve_onset_start_ms(
    raw_start_ms: int,
    min_allowed_start_ms: int,
    onset_backtrack_ms: int,
    frame_ms: float,
    rms_linear: list[float],
    speech_probs: list[float] | None,
    energy_thresh: float,
) -> int:
    safe_raw_start = max(min_allowed_start_ms, raw_start_ms)
    if onset_backtrack_ms <= 0:
        return safe_raw_start

    window_min_ms = max(min_allowed_start_ms, safe_raw_start - onset_backtrack_ms)
    total_frames = max(len(rms_linear), len(speech_probs) if speech_probs is not None else 0)
    if total_frames == 0:
        return window_min_ms

    start_frame = min(total_frames - 1, max(0, int(math.floor(safe_raw_start / frame_ms))))
    min_frame = min(start_frame, max(0, int(math.floor(window_min_ms / frame_ms))))

    earliest_active = start_frame
    consecutive_silent = 0
    seen_active = False

    for f in range(start_frame, min_frame - 1, -1):
        if _is_frame_active(f, rms_linear, speech_probs, energy_thresh, 0.3):
            earliest_active = f
            consecutive_silent = 0
            seen_active = True
        elif seen_active:
            break
        else:
            consecutive_silent += 1
            if consecutive_silent > 1:
                break

    backtracked_ms = int(round(earliest_active * frame_ms))
    return max(window_min_ms, min(safe_raw_start, backtracked_ms))


def _resolve_acoustic_tail_end_ms(
    raw_end_ms: int,
    max_allowed_end_ms: int,
    frame_ms: float,
    rms_linear: list[float],
    speech_probs: list[float] | None,
    energy_thresh: float,
) -> int:
    safe_raw_end = min(max_allowed_end_ms, raw_end_ms)
    scan_limit_ms = min(max_allowed_end_ms, safe_raw_end + TAIL_PRONUNCIATION_SCAN_MS)
    total_frames = max(len(rms_linear), len(speech_probs) if speech_probs is not None else 0)
    if total_frames == 0:
        return safe_raw_end

    end_frame = min(total_frames - 1, max(0, int(math.floor(safe_raw_end / frame_ms))))
    max_frame = min(total_frames - 1, max(end_frame, int(math.ceil(scan_limit_ms / frame_ms))))

    latest_active = end_frame
    for f in range(end_frame, max_frame + 1):
        if _is_frame_active(f, rms_linear, speech_probs, energy_thresh, 0.3):
            latest_active = f + 1
        else:
            break

    extended_ms = int(round(latest_active * frame_ms))
    return min(scan_limit_ms, max(safe_raw_end, extended_ms))


def _resolve_spoken_paren_tail_end_ms(
    base_end_ms: int,
    max_allowed_end_ms: int,
    speech_segments: list[dict[str, int]],
) -> int:
    if max_allowed_end_ms <= base_end_ms or not speech_segments:
        return base_end_ms

    hard_limit_ms = min(max_allowed_end_ms, base_end_ms + MAX_PAREN_EXTENSION_MS)
    cur_end = base_end_ms

    for seg in speech_segments:
        if seg["end_ms"] <= cur_end:
            continue
        if seg["start_ms"] >= hard_limit_ms:
            break
        gap = max(0, seg["start_ms"] - cur_end)
        touches_next = seg["end_ms"] > max_allowed_end_ms
        max_pause = MAX_PAREN_TOUCHING_PAUSE_MS if touches_next else MAX_PAREN_SPEECH_PAUSE_MS
        if gap > max_pause:
            break

        clipped_start = max(cur_end, seg["start_ms"])
        clipped_end = min(hard_limit_ms, seg["end_ms"])
        clipped_dur = clipped_end - clipped_start
        min_dur = MIN_TOUCHING_PAREN_SPEECH_MS if touches_next else MIN_STANDALONE_PAREN_SPEECH_MS
        if clipped_dur < min_dur:
            if touches_next:
                break
            continue
        cur_end = clipped_end

    return cur_end


def _resolve_spoken_paren_lead_start_ms(
    base_start_ms: int,
    min_allowed_start_ms: int,
    speech_segments: list[dict[str, int]],
) -> int:
    if min_allowed_start_ms >= base_start_ms or not speech_segments:
        return base_start_ms

    hard_min_ms = max(min_allowed_start_ms, base_start_ms - MAX_PAREN_EXTENSION_MS)
    cur_start = base_start_ms

    for seg in reversed(speech_segments):
        if seg["start_ms"] >= cur_start:
            continue
        if seg["end_ms"] <= hard_min_ms:
            break
        gap = max(0, cur_start - seg["end_ms"])
        touches_prev = seg["start_ms"] < min_allowed_start_ms
        max_pause = MAX_PAREN_TOUCHING_PAUSE_MS if touches_prev else MAX_PAREN_SPEECH_PAUSE_MS
        if gap > max_pause:
            break

        clipped_start = max(hard_min_ms, seg["start_ms"])
        clipped_end = min(cur_start, seg["end_ms"])
        clipped_dur = clipped_end - clipped_start
        min_dur = MIN_TOUCHING_PAREN_SPEECH_MS if touches_prev else MIN_STANDALONE_PAREN_SPEECH_MS
        if clipped_dur < min_dur:
            if touches_prev:
                break
            continue
        cur_start = clipped_start

    return cur_start


def evaluate_cue_qa(
    cue: dict[str, Any],
    final_start_ms: int,
    final_end_ms: int,
    prev_end_ms: int | None,
    *,
    speech_probs: list[float] | None = None,
    speech_islands: list[dict[str, int]] | None = None,
    frame_ms: float = 20.0,
    lang: str = "my",
) -> dict[str, Any]:
    """Evaluate BurmaSub Studio's 4-metric acoustic QA gate on a single refined cue."""
    raw_start_ms = int(cue["raw_start_ms"])
    raw_end_ms = int(cue["raw_end_ms"])
    score = float(cue["score"])
    display_text = str(cue["display_text"])
    align_text = str(cue["align_text"])
    roman_text = str(cue["roman_text"])

    has_raw_align = raw_end_ms > raw_start_ms and score > -50.0
    has_align_text = len(align_text.strip()) > 0 and len(roman_text.strip()) > 0

    silence_ratio = 0.0
    if has_raw_align and speech_probs is not None and len(speech_probs) > 0:
        n_sp = len(speech_probs)
        start_f = max(0, min(n_sp - 1, int(math.floor(raw_start_ms / frame_ms))))
        end_f = max(start_f + 1, min(n_sp, int(math.ceil(raw_end_ms / frame_ms))))
        total_f = max(1, end_f - start_f)
        silent_f = sum(1 for f in range(start_f, end_f) if float(speech_probs[f]) < 0.25)
        silence_ratio = silent_f / total_f

    nearest_start_delta: int | None = None
    nearest_end_delta: int | None = None
    islands = speech_islands or []
    if has_raw_align and islands:
        best_start_dist = math.inf
        best_end_dist = math.inf
        for isl in islands:
            isl_s = int(isl.get("start_ms", isl.get("startMs", 0)))
            isl_e = int(isl.get("end_ms", isl.get("endMs", 0)))
            d_s = raw_start_ms - isl_s
            if abs(d_s) < best_start_dist:
                best_start_dist = abs(d_s)
                nearest_start_delta = d_s
            d_e = raw_end_ms - isl_e
            if abs(d_e) < best_end_dist:
                best_end_dist = abs(d_e)
                nearest_end_delta = d_e

    subtitle_duration_ms = max(0, final_end_ms - final_start_ms)
    acoustic_duration_ms = (
        max(50, raw_end_ms - raw_start_ms) if has_raw_align else max(50, subtitle_duration_ms)
    )
    syllable_count = count_burmese_syllables(align_text or display_text, lang=lang)
    syllables_per_sec = round((syllable_count * 1000.0) / acoustic_duration_ms, 2)
    char_count = len(display_text)

    confidence = (
        min(1.0, max(0.0, round(math.exp(score), 4))) if has_raw_align else 0.0
    )

    flags: list[str] = []
    if not has_align_text:
        flags.append("empty_align")
    if not has_raw_align:
        flags.append("unaligned")
    if prev_end_ms is not None and final_start_ms < prev_end_ms:
        flags.append("overlap")
    if subtitle_duration_ms < 250:
        flags.append("too_short")
    if subtitle_duration_ms > 8000:
        flags.append("too_long")
    if has_raw_align and syllable_count > 0:
        if syllables_per_sec > 13.0:
            flags.append("too_fast")
        elif syllables_per_sec < 1.5:
            flags.append("too_slow")

    far_from_vad = (
        nearest_start_delta is not None and abs(nearest_start_delta) > 650 and score < -2.2
    )
    if has_raw_align and (score < -3.5 or silence_ratio > 0.45 or far_from_vad):
        flags.append("low_confidence")

    if (
        "unaligned" in flags
        or "overlap" in flags
        or (has_raw_align and (score < -5.0 or silence_ratio > 0.65))
        or len(flags) >= 2
    ):
        severity = "error"
    elif len(flags) == 1:
        severity = "warn"
    else:
        severity = "ok"

    return {
        "confidence": confidence,
        "qa": {
            "syllables_per_sec": syllables_per_sec,
            "duration_ms": subtitle_duration_ms,
            "char_count": char_count,
            "syllable_count": syllable_count,
            "confidence": confidence,
            "flags": flags,
            "severity": severity,
        },
        "diagnostic": {
            "index": int(cue["index"]),
            "raw_start_ms": raw_start_ms,
            "raw_end_ms": raw_end_ms,
            "score": score,
            "silence_ratio": round(silence_ratio, 3),
            "start_vad_delta_ms": nearest_start_delta,
            "end_vad_delta_ms": nearest_end_delta,
        },
    }


def _summarize_qa(cues: list[dict[str, Any]], engine_used: str = "mms_fa_silero") -> dict[str, Any]:
    if not cues:
        return {
            "total_cues": 0,
            "ok_count": 0,
            "warn_count": 0,
            "error_count": 0,
            "unaligned_count": 0,
            "low_confidence_count": 0,
            "mean_confidence": 0.0,
            "mean_syllables_per_sec": 0.0,
            "needs_review": engine_used != "mms_fa_silero",
            "flagged_indices": [],
        }

    ok_cnt = sum(1 for c in cues if c["severity"] == "ok")
    warn_cnt = sum(1 for c in cues if c["severity"] == "warn")
    err_cnt = sum(1 for c in cues if c["severity"] == "error")
    unaligned_cnt = sum(1 for c in cues if "unaligned" in c["qa_flags"])
    low_conf_cnt = sum(1 for c in cues if "low_confidence" in c["qa_flags"])
    mean_conf = round(sum(float(c["confidence"]) for c in cues) / len(cues), 4)
    mean_sps = round(sum(float(c["syllables_per_sec"]) for c in cues) / len(cues), 2)
    flagged = [int(c["index"]) for c in cues if c["qa_flags"]]
    held_vowel_splits = [int(c["index"]) for c in cues if "held_vowel_split" in c["qa_flags"]]
    return {
        "total_cues": len(cues),
        "ok_count": ok_cnt,
        "warn_count": warn_cnt,
        "error_count": err_cnt,
        "unaligned_count": unaligned_cnt,
        "low_confidence_count": low_conf_cnt,
        "held_vowel_split_count": len(held_vowel_splits),
        "held_vowel_split_indices": held_vowel_splits,
        "mean_confidence": mean_conf,
        "mean_syllables_per_sec": mean_sps,
        "needs_review": bool(
            err_cnt > 0
            or low_conf_cnt > 0
            or len(held_vowel_splits) > 0
            or engine_used != "mms_fa_silero"
        ),
        "flagged_indices": flagged,
    }


HELD_VOWEL_SNAP_MAX_DIST_MS = 150


def _find_nearby_acoustic_dip_ms(
    target_ms: int,
    lo_ms: int,
    hi_ms: int,
    frame_ms: float,
    rms_list: list[float],
    sp_probs_list: list[float] | None,
    energy_thresh: float,
) -> int | None:
    """Look within [lo_ms, hi_ms] (<=150ms around cut) for an actual VAD/energy dip to snap onto."""
    if lo_ms >= hi_ms or frame_ms <= 0:
        return None
    n_frames = max(len(rms_list), len(sp_probs_list) if sp_probs_list is not None else 0)
    if n_frames <= 0:
        return None
    f0 = max(0, int(math.floor(lo_ms / frame_ms)))
    f1 = min(n_frames - 1, int(math.ceil(hi_ms / frame_ms)))
    best_ms: int | None = None
    best_score = math.inf
    for f in range(f0, f1 + 1):
        rms_val = rms_list[f] if f < len(rms_list) else 0.0
        sp_val = float(sp_probs_list[f]) if (sp_probs_list is not None and f < len(sp_probs_list)) else 1.0
        is_dip = sp_val < 0.35 or (rms_list and rms_val <= energy_thresh * 1.15)
        if not is_dip:
            continue
        t_ms = int(round((f + 0.5) * frame_ms))
        if t_ms < lo_ms or t_ms > hi_ms:
            continue
        dist = abs(t_ms - target_ms)
        # Prefer deepest dip closest to target_ms
        score = dist + (sp_val * 60.0)
        if score < best_score:
            best_score = score
            best_ms = t_ms
    return best_ms


def _check_continuous_speech_cut(
    end_ms: int,
    next_start_ms: int,
    speech_segments: list[dict[str, int]],
    sp_probs_list: list[float] | None,
    frame_ms: float,
) -> tuple[bool, int | None]:
    """Return `(is_interior_cut, nearest_vad_gap_dist_ms)` when a cut falls >150ms inside unbroken speech."""
    if next_start_ms < end_ms:
        return False, None
    mid_ms = int(round(0.5 * (end_ms + next_start_ms)))
    enclosing: dict[str, int] | None = None
    for seg in speech_segments:
        s_ms = int(seg.get("start_ms", 0))
        e_ms = int(seg.get("end_ms", 0))
        if s_ms <= end_ms and next_start_ms <= e_ms:
            enclosing = seg
            break
    if enclosing is None:
        return False, None

    dist_left = end_ms - int(enclosing["start_ms"])
    dist_right = int(enclosing["end_ms"]) - next_start_ms
    nearest_dist = min(dist_left, dist_right)
    if nearest_dist <= HELD_VOWEL_SNAP_MAX_DIST_MS:
        return False, nearest_dist

    if sp_probs_list is not None and len(sp_probs_list) > 0 and frame_ms > 0:
        w0 = max(0, int(math.floor((mid_ms - HELD_VOWEL_SNAP_MAX_DIST_MS) / frame_ms)))
        w1 = min(len(sp_probs_list) - 1, int(math.ceil((mid_ms + HELD_VOWEL_SNAP_MAX_DIST_MS) / frame_ms)))
        if w1 >= w0:
            min_sp = min(float(sp_probs_list[f]) for f in range(w0, w1 + 1))
            if min_sp < 0.30:
                return False, nearest_dist

    return True, nearest_dist


def _extract_keep_junction_times_ms(keeps_data: Any, fps: int = 30) -> list[int]:
    """Extract cumulative timeline-domain keep splice junction timestamps (ms, excluding 0 and end)."""
    if keeps_data is None:
        return []
    eff_fps = float(fps) if fps and fps > 0 else 30.0
    raw_keeps = keeps_data.get("keeps") if isinstance(keeps_data, dict) else keeps_data
    if isinstance(keeps_data, dict) and keeps_data.get("fps"):
        try:
            cand_fps = float(keeps_data["fps"])
            if cand_fps > 0:
                eff_fps = cand_fps
        except (TypeError, ValueError):
            pass
    if not isinstance(raw_keeps, list) or len(raw_keeps) <= 1:
        return []
    junctions: list[int] = []
    cum_ms = 0.0
    for idx, item in enumerate(raw_keeps[:-1]):
        dur_ms = 0.0
        if isinstance(item, dict):
            if "duration_ms" in item:
                dur_ms = float(item["duration_ms"])
            elif "end_ms" in item and "start_ms" in item:
                dur_ms = float(item["end_ms"]) - float(item["start_ms"])
            elif "end_s" in item and "start_s" in item:
                dur_ms = (float(item["end_s"]) - float(item["start_s"])) * 1000.0
            elif "end_f" in item and "start_f" in item:
                dur_ms = ((float(item["end_f"]) - float(item["start_f"])) / eff_fps) * 1000.0
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            dur_ms = (float(item[1]) - float(item[0])) * 1000.0
        if dur_ms > 0:
            cum_ms += dur_ms
            junctions.append(int(round(cum_ms)))
    return junctions


def audit_timeline_alignment(
    cues: list[dict[str, Any]],
    speech_islands: list[dict[str, int]] | None,
    *,
    fps: int = 30,
    keeps_data: Any = None,
) -> dict[str, Any]:
    """Full-timeline VAD vs cue boundary check (30fps <=33ms / <=66ms tolerance, clusters, keep junctions)."""
    eff_fps = int(fps) if fps and fps > 0 else 30
    tol_1f_ms = int(round(1000.0 / eff_fps))
    tol_2f_ms = int(round(2000.0 / eff_fps))
    islands = sorted(
        [
            (
                int(isl.get("start_ms", isl.get("startMs", 0))),
                int(isl.get("end_ms", isl.get("endMs", 0))),
            )
            for isl in (speech_islands or [])
            if int(isl.get("end_ms", isl.get("endMs", 0))) > int(isl.get("start_ms", isl.get("startMs", 0)))
        ],
        key=lambda p: p[0],
    )
    keep_junctions = _extract_keep_junction_times_ms(keeps_data, fps=eff_fps)

    aligned_le_1f = 0
    acceptable_le_2f = 0
    drift_gt_2f_items: list[dict[str, Any]] = []
    held_vowel_split_indices: list[int] = []
    keep_junction_checks: list[dict[str, Any]] = []
    keep_junction_drifts: list[dict[str, Any]] = []

    def _island_containing(ms: int) -> tuple[int, int] | None:
        for s, e in islands:
            if s <= ms <= e:
                return (s, e)
        return None

    for idx, cue in enumerate(cues or []):
        c_idx = int(cue.get("index", idx + 1))
        c_start = int(cue.get("start_ms", 0))
        c_end = int(cue.get("end_ms", c_start))
        flags = list(cue.get("qa_flags") or [])
        if "held_vowel_split" in flags:
            held_vowel_split_indices.append(c_idx)

        prev_end = int(cues[idx - 1].get("end_ms", 0)) if idx > 0 else None
        is_after_pause = idx == 0 or (prev_end is not None and c_start - prev_end >= 80)
        near_junction = next((j for j in keep_junctions if abs(c_start - j) <= 300), None)

        delta_ms = 0
        if islands:
            containing = _island_containing(c_start)
            nearest_onset_delta = min((c_start - s for s, _ in islands), key=lambda d: abs(d))
            if is_after_pause or near_junction is not None:
                delta_ms = nearest_onset_delta
            elif containing is not None:
                # Continuing cue inside same active island as previous cue
                delta_ms = 0
            else:
                # Cue starts in VAD silence outside every speech island
                delta_ms = nearest_onset_delta

        abs_d = abs(delta_ms)
        if abs_d <= tol_1f_ms:
            aligned_le_1f += 1
        elif abs_d <= tol_2f_ms:
            acceptable_le_2f += 1
        else:
            drift_gt_2f_items.append({
                "index": c_idx,
                "start_ms": c_start,
                "end_ms": c_end,
                "delta_ms": delta_ms,
                "direction": "late" if delta_ms > 0 else "early",
            })

        if near_junction is not None:
            kj_rec = {
                "index": c_idx,
                "junction_ms": near_junction,
                "start_ms": c_start,
                "delta_ms": delta_ms,
                "drifted": abs_d > tol_2f_ms,
            }
            keep_junction_checks.append(kj_rec)
            if abs_d > tol_2f_ms:
                keep_junction_drifts.append(kj_rec)

    drift_clusters: list[dict[str, Any]] = []
    if drift_gt_2f_items:
        cur_cluster: list[dict[str, Any]] = [drift_gt_2f_items[0]]
        for item in drift_gt_2f_items[1:]:
            if item["index"] == cur_cluster[-1]["index"] + 1 and item["direction"] == cur_cluster[-1]["direction"]:
                cur_cluster.append(item)
            else:
                if len(cur_cluster) >= 2:
                    drift_clusters.append({
                        "start_index": cur_cluster[0]["index"],
                        "end_index": cur_cluster[-1]["index"],
                        "count": len(cur_cluster),
                        "direction": cur_cluster[0]["direction"],
                        "mean_delta_ms": int(round(sum(x["delta_ms"] for x in cur_cluster) / len(cur_cluster))),
                    })
                cur_cluster = [item]
        if len(cur_cluster) >= 2:
            drift_clusters.append({
                "start_index": cur_cluster[0]["index"],
                "end_index": cur_cluster[-1]["index"],
                "count": len(cur_cluster),
                "direction": cur_cluster[0]["direction"],
                "mean_delta_ms": int(round(sum(x["delta_ms"] for x in cur_cluster) / len(cur_cluster))),
            })

    return {
        "fps": eff_fps,
        "frame_tol_1_ms": tol_1f_ms,
        "frame_tol_2_ms": tol_2f_ms,
        "total_cues": len(cues or []),
        "aligned_le_1f": aligned_le_1f,
        "acceptable_le_2f": acceptable_le_2f,
        "drift_gt_2f_count": len(drift_gt_2f_items),
        "drift_gt_2f_indices": [x["index"] for x in drift_gt_2f_items],
        "drift_gt_2f_items": drift_gt_2f_items[:25],
        "drift_clusters": drift_clusters,
        "held_vowel_split_indices": held_vowel_split_indices,
        "keep_junction_checked": len(keep_junction_checks),
        "keep_junction_drifts": keep_junction_drifts,
    }


def refine_cue_boundaries(
    raw_cues: list[dict[str, Any]],
    rms_frames: list[dict[str, Any]] | list[float] | None,
    duration_ms: int,
    speech_probs: Any = None,
    speech_islands: list[dict[str, int]] | None = None,
    preset: str = "smooth",
    blocked_intervals_ms: list[Any] | None = None,
    *,
    settings: dict[str, Any] | None = None,
    lang: str = "my",
) -> dict[str, Any]:
    """Refine raw aligned cues (`Pass 1/2/3`) with optional `blocked_intervals_ms` valley guardrail."""
    if not raw_cues:
        return {"cues": [], "diagnostics": [], "qa_summary": _summarize_qa([])}

    eff_duration_ms = max(0, int(round(duration_ms)))
    cfg = _resolve_alignment_settings(preset, settings)
    onset_backtrack_ms = cfg["onset_backtrack_ms"]
    tail_hold_ms = cfg["tail_hold_ms"]
    min_gap_ms = cfg["min_gap_ms"]
    bridge_gap_ms = cfg["bridge_gap_ms"]

    rms_list: list[float] = []
    frame_ms = float(FRAME_MS)
    if rms_frames:
        first = rms_frames[0]
        if isinstance(first, dict):
            rms_list = [float(f.get("rms_linear", 0.0)) for f in rms_frames]
            if len(rms_frames) >= 2 and "time_ms" in first and "time_ms" in rms_frames[1]:
                delta = float(rms_frames[1]["time_ms"] - first["time_ms"])
                if delta > 0:
                    frame_ms = delta
        else:
            rms_list = [float(v) for v in rms_frames]

    sp_probs_list: list[float] | None = None
    if speech_probs is not None:
        sp_probs_list = (
            speech_probs.tolist() if hasattr(speech_probs, "tolist") else [float(x) for x in speech_probs]
        )

    noise_floor = _compute_noise_floor(rms_list)
    energy_thresh = max(noise_floor * 1.6, 0.008)
    speech_segments = _collect_speech_segments(
        rms_list, frame_ms, energy_thresh, sp_probs_list, speech_islands
    )
    blocked = _normalize_blocked_intervals(blocked_intervals_ms, eff_duration_ms)

    working = [_normalize_raw_cue(c, i, lang=lang) for i, c in enumerate(raw_cues, 1)]
    n = len(working)

    # Pre-fill placeholders for unaligned cues monotonically while respecting blocked intervals
    for i in range(n):
        cur = working[i]
        is_unaligned = cur["raw_end_ms"] <= cur["raw_start_ms"] or cur["score"] <= -50.0
        if not is_unaligned:
            continue
        prev_end = working[i - 1]["raw_end_ms"] if i > 0 else 0
        next_start = eff_duration_ms
        for j in range(i + 1, n):
            cand = working[j]
            if cand["raw_end_ms"] > cand["raw_start_ms"] and cand["score"] > -50.0:
                next_start = cand["raw_start_ms"]
                break
        slot_start = min(eff_duration_ms, prev_end + min_gap_ms)
        slot_end = min(eff_duration_ms, max(slot_start + MIN_CUE_DURATION_MS, next_start - min_gap_ms))
        if blocked:
            open_slots = _subtract_blocked_from_slot(slot_start, max(slot_start, slot_end), blocked)
            if open_slots:
                best_s, best_e = max(open_slots, key=lambda p: p[1] - p[0])
                slot_start, slot_end = best_s, best_e
        cur["raw_start_ms"] = slot_start
        cur["raw_end_ms"] = max(slot_start, slot_end)

    def _valley_bounds_for_cue(raw_s: int, raw_e: int) -> tuple[int, int]:
        v_min = 0
        v_max = eff_duration_ms
        for bs, be in blocked:
            if raw_s >= bs and raw_e > be:
                v_min = max(v_min, be)
            elif raw_s < bs and raw_e <= be:
                v_max = min(v_max, bs)
            elif raw_s < bs and raw_e > be:
                if (bs - raw_s) >= (raw_e - be):
                    v_max = min(v_max, bs)
                else:
                    v_min = max(v_min, be)
            elif raw_s == raw_e:
                mid = 0.5 * (bs + be)
                if raw_s >= mid:
                    v_min = max(v_min, be)
                else:
                    v_max = min(v_max, bs)
        return v_min, max(v_min, v_max)

    valley_bounds = [_valley_bounds_for_cue(c["raw_start_ms"], c["raw_end_ms"]) for c in working]

    # Pass 1: Onset backtrack
    refined_starts = [0] * n
    for i, cur in enumerate(working):
        prev_raw_end = working[i - 1]["raw_end_ms"] if i > 0 else 0
        min_raw_allowed = (prev_raw_end + min_gap_ms) if i > 0 else 0
        v_min, _ = valley_bounds[i]
        min_allowed_start = max(min_raw_allowed, v_min)

        if cur["raw_start_ms"] < min_raw_allowed and i > 0:
            mid = int(round((prev_raw_end + cur["raw_start_ms"]) / 2.0))
            refined_starts[i] = max(v_min, min(eff_duration_ms, mid + math.ceil(min_gap_ms / 2.0)))
        else:
            start_ms = min(
                eff_duration_ms,
                _resolve_onset_start_ms(
                    cur["raw_start_ms"],
                    min_allowed_start,
                    onset_backtrack_ms,
                    frame_ms,
                    rms_list,
                    sp_probs_list,
                    energy_thresh,
                ),
            )
            if cur["has_ignored_leading_paren"] and cur["raw_end_ms"] > cur["raw_start_ms"] and cur["score"] > -50.0:
                lead_min = min(start_ms, prev_raw_end + TAIL_PRONUNCIATION_SCAN_MS + min_gap_ms) if i > 0 else 0
                lead_min = max(lead_min, v_min)
                start_ms = _resolve_spoken_paren_lead_start_ms(start_ms, lead_min, speech_segments)
            refined_starts[i] = max(v_min, start_ms)

    # Pass 2: Acoustic tail + spoken paren + tail hold + gap bridging (guarded by blocked valleys)
    refined_ends = [0] * n
    for i, cur in enumerate(working):
        start_ms = refined_starts[i]
        next_start_ms = refined_starts[i + 1] if i < n - 1 else eff_duration_ms
        _, v_max = valley_bounds[i]
        max_end_ms = min(eff_duration_ms, next_start_ms - min_gap_ms, v_max) if i < n - 1 else min(eff_duration_ms, v_max)
        max_end_ms = max(start_ms, max_end_ms)

        acoustic_end_ms = _resolve_acoustic_tail_end_ms(
            cur["raw_end_ms"],
            max_end_ms,
            frame_ms,
            rms_list,
            sp_probs_list,
            energy_thresh,
        )
        if cur["has_ignored_trailing_paren"] and cur["raw_end_ms"] > cur["raw_start_ms"] and cur["score"] > -50.0:
            acoustic_end_ms = _resolve_spoken_paren_tail_end_ms(
                acoustic_end_ms,
                max_end_ms,
                speech_segments,
            )

        target_end_ms = acoustic_end_ms + tail_hold_ms
        if i < n - 1:
            silence_gap = next_start_ms - acoustic_end_ms
            has_blocked_between = any(
                acoustic_end_ms <= bs and bs < next_start_ms for bs, _be in blocked
            )
            if silence_gap <= bridge_gap_ms and not has_blocked_between:
                target_end_ms = next_start_ms - min_gap_ms

        clamped_end = min(target_end_ms, max_end_ms, eff_duration_ms)
        refined_ends[i] = max(start_ms, clamped_end)

    # Pass 3: Strict non-overlap & bounds safety sweep
    for i in range(n):
        v_min, v_max = valley_bounds[i]
        start_ms = max(v_min, min(eff_duration_ms, int(round(refined_starts[i]))))
        end_ms = min(eff_duration_ms, v_max, int(round(refined_ends[i])))

        if i > 0:
            prev_end = refined_ends[i - 1]
            min_start = prev_end + min_gap_ms
            if start_ms < min_start:
                start_ms = min(eff_duration_ms, min_start)
        if end_ms < start_ms:
            end_ms = start_ms

        if i < n - 1:
            next_start = int(round(refined_starts[i + 1]))
            max_allowed_end = min(eff_duration_ms, v_max, next_start - min_gap_ms)
            if end_ms > max_allowed_end:
                end_ms = max(start_ms, max_allowed_end)
            if end_ms > next_start:
                end_ms = max(start_ms, next_start)

        refined_starts[i] = start_ms
        refined_ends[i] = end_ms

    # Pass 4: Held-vowel / interior speech boundary snap (<=150ms) & audit guard
    interior_split_dists: dict[int, int] = {}
    for i in range(n - 1):
        cur_w = working[i]
        nxt_w = working[i + 1]
        if cur_w["score"] <= -50.0 or nxt_w["score"] <= -50.0:
            continue
        if not cur_w["align_text"].strip() or not nxt_w["align_text"].strip():
            continue
        end_ms = refined_ends[i]
        next_start_ms = refined_starts[i + 1]
        if next_start_ms - end_ms > 200:
            continue
        mid_ms = int(round(0.5 * (end_ms + next_start_ms)))
        _, cur_v_max = valley_bounds[i]
        nxt_v_min, _ = valley_bounds[i + 1]
        lo_ms = max(
            refined_starts[i] + MIN_CUE_DURATION_MS,
            nxt_v_min,
            mid_ms - HELD_VOWEL_SNAP_MAX_DIST_MS,
        )
        hi_ms = min(
            refined_ends[i + 1] - MIN_CUE_DURATION_MS,
            cur_v_max,
            mid_ms + HELD_VOWEL_SNAP_MAX_DIST_MS,
        )
        dip_ms = _find_nearby_acoustic_dip_ms(
            mid_ms,
            lo_ms,
            hi_ms,
            frame_ms,
            rms_list,
            sp_probs_list,
            energy_thresh,
        )
        if dip_ms is not None and abs(dip_ms - mid_ms) > min_gap_ms:
            half_gap = min_gap_ms // 2
            new_end = max(refined_starts[i] + MIN_CUE_DURATION_MS, min(cur_v_max, dip_ms - half_gap))
            new_start = min(refined_ends[i + 1] - MIN_CUE_DURATION_MS, max(nxt_v_min, new_end + min_gap_ms))
            if new_end <= new_start:
                refined_ends[i] = new_end
                refined_starts[i + 1] = new_start
                end_ms = new_end
                next_start_ms = new_start

        is_interior, nearest_dist = _check_continuous_speech_cut(
            end_ms,
            next_start_ms,
            speech_segments,
            sp_probs_list,
            frame_ms,
        )
        if is_interior and nearest_dist is not None:
            interior_split_dists[i] = nearest_dist
            interior_split_dists[i + 1] = min(interior_split_dists.get(i + 1, nearest_dist), nearest_dist)

    out_cues: list[dict[str, Any]] = []
    diagnostics: list[dict[str, Any]] = []
    islands_for_qa = speech_islands if speech_islands is not None else speech_segments

    for i, cur in enumerate(working):
        start_ms = refined_starts[i]
        end_ms = refined_ends[i]
        prev_end_ms = out_cues[i - 1]["end_ms"] if i > 0 else None
        qa_res = evaluate_cue_qa(
            cur,
            start_ms,
            end_ms,
            prev_end_ms,
            speech_probs=sp_probs_list,
            speech_islands=islands_for_qa,
            frame_ms=frame_ms,
            lang=lang,
        )
        qa = qa_res["qa"]
        diag = qa_res["diagnostic"]
        if i in interior_split_dists:
            if "held_vowel_split" not in qa["flags"]:
                qa["flags"].append("held_vowel_split")
            diag["nearest_vad_gap_dist_ms"] = interior_split_dists[i]
            if qa["severity"] == "ok":
                qa["severity"] = "warn"
            elif len(qa["flags"]) >= 2:
                qa["severity"] = "error"
        out_cues.append({
            "index": cur["index"],
            "start_ms": start_ms,
            "end_ms": end_ms,
            "text": cur["display_text"],
            "display_text": cur["display_text"],
            "align_text": cur["align_text"],
            "raw_start_ms": cur["raw_start_ms"],
            "raw_end_ms": cur["raw_end_ms"],
            "score": cur["score"],
            "confidence": qa_res["confidence"],
            "qa": qa,
            "qa_flags": qa["flags"],
            "severity": qa["severity"],
            "silence_ratio": diag["silence_ratio"],
            "syllables_per_sec": qa["syllables_per_sec"],
            "syllable_count": qa["syllable_count"],
            "start_vad_delta_ms": diag["start_vad_delta_ms"],
            "end_vad_delta_ms": diag["end_vad_delta_ms"],
        })
        diagnostics.append(diag)

    return {
        "cues": out_cues,
        "diagnostics": diagnostics,
        "qa_summary": _summarize_qa(out_cues),
    }


def _build_rms_fallback_raw_cues(
    cue_lines: list[str],
    speech_islands: list[dict[str, int]],
    duration_ms: int,
    blocked_intervals_ms: list[Any] | None = None,
    custom_dict: Any = None,
    ignore_parens: bool = True,
    *,
    lang: str = "my",
) -> list[dict[str, Any]]:
    """Distribute cue lines across active speech islands weighted by syllable counts."""
    if not cue_lines:
        return []

    blocked = _normalize_blocked_intervals(blocked_intervals_ms, duration_ms)
    active_spans: list[tuple[int, int]] = []
    base_islands = (
        [(int(isl["start_ms"]), int(isl["end_ms"])) for isl in speech_islands if isl["end_ms"] > isl["start_ms"]]
        if speech_islands
        else [(0, max(1, duration_ms))]
    )
    for s, e in base_islands:
        active_spans.extend(_subtract_blocked_from_slot(s, e, blocked))
    if not active_spans:
        active_spans = _subtract_blocked_from_slot(0, max(1, duration_ms), blocked) or [(0, max(1, duration_ms))]

    prepared = [
        prepare_dual_track_line(line, custom_dict=custom_dict, ignore_parens=ignore_parens, lang=lang)
        for line in cue_lines
    ]
    weights = [
        max(1, count_burmese_syllables(p["align_text"] or p["display_text"], lang=lang))
        for p in prepared
    ]
    total_w = sum(weights)
    span_durs = [max(1, e - s) for s, e in active_spans]
    total_active_ms = sum(span_durs)

    cum_span_end: list[int] = []
    acc_ms = 0
    for d in span_durs:
        acc_ms += d
        cum_span_end.append(acc_ms)

    # Assign each cue to a single active span by syllable-weight midpoint so no cue
    # bridges across inter-island silence gaps or blocked valleys.
    span_buckets: list[list[int]] = [[] for _ in active_spans]
    w_acc = 0
    for idx_c, w in enumerate(weights):
        mid_ms = total_active_ms * ((w_acc + 0.5 * w) / total_w)
        w_acc += w
        chosen_span = len(active_spans) - 1
        for idx_s, c_end in enumerate(cum_span_end):
            if mid_ms <= c_end:
                chosen_span = idx_s
                break
        span_buckets[chosen_span].append(idx_c)

    raw_cues: list[dict[str, Any]] = [{} for _ in cue_lines]
    for idx_s, bucket in enumerate(span_buckets):
        if not bucket:
            continue
        sp_s, sp_e = active_spans[idx_s]
        sp_dur = max(1, sp_e - sp_s)
        bucket_total_w = sum(weights[i] for i in bucket)
        bw_acc = 0
        prev_end_ms = sp_s
        for pos_in_b, idx_c in enumerate(bucket):
            prep = prepared[idx_c]
            w = weights[idx_c]
            if pos_in_b == 0:
                raw_s = sp_s
            else:
                raw_s = prev_end_ms
            bw_acc += w
            if pos_in_b == len(bucket) - 1:
                raw_e = sp_e
            else:
                raw_e = sp_s + int(round(sp_dur * (bw_acc / bucket_total_w)))
            raw_e = min(duration_ms, max(raw_s + 1, raw_e))
            prev_end_ms = raw_e
            raw_cues[idx_c] = {
                "index": idx_c + 1,
                "display_text": prep["display_text"],
                "align_text": prep["align_text"],
                "roman_text": " ".join(prep["roman_words"]),
                "has_ignored_leading_paren": prep["has_ignored_leading_paren"],
                "has_ignored_trailing_paren": prep["has_ignored_trailing_paren"],
                "raw_start_ms": raw_s,
                "raw_end_ms": raw_e,
                "score": -0.5,
            }
    return raw_cues


def align_burmese_cues(
    audio_path: str | Path | None,
    cue_lines: list[str],
    *,
    pcm: Any = None,
    sample_rate: int = SAMPLE_RATE,
    engine: str = "auto",
    auto_download: bool = True,
    prefer_mirror: bool = False,
    preset: str = "smooth",
    models_dir: str | Path | None = None,
    custom_dict: Any = None,
    ignore_parens: bool = True,
    blocked_intervals_ms: list[Any] | None = None,
    start_sec: float | None = None,
    duration_sec: float | None = None,
    ffmpeg_path: str | Path | None = None,
    settings: dict[str, Any] | None = None,
    include_ctc_decode: bool = False,
    lang: str = "my",
) -> dict[str, Any]:
    """End-to-end Burmese subtitle forced alignment pipeline (Silero VAD + MMS-FA + BoundaryRefiner).

    Falls back cleanly to adaptive RMS islands + syllable-weighted alignment when `engine='rms'`
    or when `engine='auto'` and ONNX models/runtime are unavailable offline.
    """
    if engine not in ("auto", "mms", "rms"):
        raise ValueError(f"Unsupported alignment engine: {engine!r} (expected 'auto', 'mms', or 'rms')")

    if pcm is not None:
        samples = pcm
    elif audio_path is not None:
        samples = decode_audio_pcm_16k(
            audio_path,
            start_sec=start_sec,
            duration_sec=duration_sec,
            ffmpeg_path=ffmpeg_path,
        )
    else:
        raise ValueError("Either audio_path or pcm must be provided")

    rms_frames = compute_rms_frames(samples, sample_rate=sample_rate)
    if hasattr(samples, "shape"):
        n_samples = int(samples.shape[0])
    elif isinstance(samples, (bytes, bytearray, memoryview)):
        n_samples = len(samples) // 2
    else:
        n_samples = len(samples)
    duration_ms = int(round((n_samples * 1000.0) / max(1, int(sample_rate))))

    if not cue_lines:
        empty_res: dict[str, Any] = {
            "engine_used": "rms_fallback" if engine == "rms" else "mms_fa_silero",
            "fallback_reason": None,
            "duration_ms": duration_ms,
            "rms_frames": rms_frames,
            "speech_islands": [],
            "aligned_cues": [],
            "diagnostics": [],
            "qa_summary": _summarize_qa([]),
        }
        if include_ctc_decode:
            empty_res["ctc_decode"] = {"full_roman": "", "tokens": [], "best_frame_lp": []}
        return empty_res

    fallback_reason: str | None = None
    use_mms = engine in ("auto", "mms")

    if use_mms:
        readiness = check_aligner_readiness(models_dir, verify_sha256=False, ffmpeg_path=ffmpeg_path)
        if not readiness["models_ready"] and auto_download and readiness["runtime_ready"]:
            readiness = ensure_models(
                models_dir,
                auto_download=True,
                prefer_mirror=prefer_mirror,
                ffmpeg_path=ffmpeg_path,
            )

        if not readiness["ready"]:
            msg = "; ".join(readiness["errors"]) or "MMS/Silero models or runtime not ready"
            if engine == "mms":
                raise RuntimeError(f"MMS alignment requested but unavailable: {msg}")
            fallback_reason = msg
            use_mms = False

    if use_mms:
        paths = get_model_paths(models_dir)
        try:
            vad_res = run_silero_vad(samples, paths["silero_vad_path"])
            em_res = generate_emissions(samples, paths["mms_model_path"], paths["mms_vocab_path"])
            raw_cues = align_lines_mms(
                em_res["log_probs"],
                cue_lines,
                em_res["vocab"],
                stride_ms=em_res["stride_ms"],
                blank_id=em_res["blank_id"],
                star_id=em_res["star_id"],
                custom_dict=custom_dict,
                ignore_parens=ignore_parens,
                lang=lang,
            )
            refined = refine_cue_boundaries(
                raw_cues,
                rms_frames,
                duration_ms,
                speech_probs=vad_res["speech_probs"],
                speech_islands=vad_res["speech_islands"],
                preset=preset,
                blocked_intervals_ms=blocked_intervals_ms,
                settings=settings,
                lang=lang,
            )
            qa_summary = _summarize_qa(refined["cues"], engine_used="mms_fa_silero")
            mms_out: dict[str, Any] = {
                "engine_used": "mms_fa_silero",
                "fallback_reason": None,
                "duration_ms": duration_ms,
                "rms_frames": rms_frames,
                "speech_islands": vad_res["speech_islands"],
                "aligned_cues": refined["cues"],
                "diagnostics": refined["diagnostics"],
                "qa_summary": qa_summary,
            }
            if include_ctc_decode:
                ctc_decode = decode_ctc_greedy_spans(
                    em_res["log_probs"],
                    em_res["vocab"],
                    stride_ms=em_res["stride_ms"],
                    blank_id=em_res["blank_id"],
                    star_id=em_res["star_id"],
                )
                best_lp = ctc_decode["best_frame_lp"]
                n_lp = len(best_lp)
                stride = max(1e-6, float(em_res["stride_ms"]))
                for idx_c, c in enumerate(refined["cues"]):
                    orig_raw = raw_cues[idx_c] if idx_c < len(raw_cues) else c
                    orig_rs = int(orig_raw.get("raw_start_ms", 0))
                    orig_re = int(orig_raw.get("raw_end_ms", 0))
                    win_s = orig_rs if orig_re > orig_rs else int(c["raw_start_ms"])
                    win_e = orig_re if orig_re > orig_rs else int(c["raw_end_ms"])
                    c["heard_roman"] = decode_ctc_window(ctc_decode, win_s, win_e)
                    if win_e > win_s and n_lp > 0:
                        f0 = max(0, min(n_lp - 1, int(math.floor(win_s / stride))))
                        f1 = max(f0 + 1, min(n_lp, int(math.ceil(win_e / stride))))
                        best_mean = sum(best_lp[f0:f1]) / max(1, f1 - f0)
                        c["gop_delta"] = round(float(c["score"]) - best_mean, 4)
                    else:
                        c["gop_delta"] = round(float(c["score"]), 4)
                mms_out["ctc_decode"] = ctc_decode
            return mms_out
        except Exception as exc:
            if engine == "mms":
                raise
            fallback_reason = str(exc)

    rms_islands = extract_rms_speech_islands(rms_frames)
    raw_fallback = _build_rms_fallback_raw_cues(
        cue_lines,
        rms_islands,
        duration_ms,
        blocked_intervals_ms=blocked_intervals_ms,
        custom_dict=custom_dict,
        ignore_parens=ignore_parens,
        lang=lang,
    )
    refined_fb = refine_cue_boundaries(
        raw_fallback,
        rms_frames,
        duration_ms,
        speech_probs=None,
        speech_islands=rms_islands,
        preset=preset,
        blocked_intervals_ms=blocked_intervals_ms,
        settings=settings,
        lang=lang,
    )
    qa_summary_fb = _summarize_qa(refined_fb["cues"], engine_used="rms_fallback")
    fb_out: dict[str, Any] = {
        "engine_used": "rms_fallback",
        "fallback_reason": fallback_reason,
        "duration_ms": duration_ms,
        "rms_frames": rms_frames,
        "speech_islands": rms_islands,
        "aligned_cues": refined_fb["cues"],
        "diagnostics": refined_fb["diagnostics"],
        "qa_summary": qa_summary_fb,
    }
    if include_ctc_decode:
        fb_out["ctc_decode"] = None
    return fb_out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="BurmaSub Studio v0.1.3 pure-Python acoustic forced alignment & model manager"
    )
    ap.add_argument("--check-models", action="store_true", help="Verify cached MMS-FA & Silero VAD models and runtime")
    ap.add_argument("--setup-models", action="store_true", help="Download and SHA-256 verify missing models")
    ap.add_argument("--models-dir", default=None, help="Explicit models directory override")
    ap.add_argument("--prefer-mirror", action="store_true", help="Try hf-mirror.com before huggingface.co")
    ap.add_argument("--verify-sha256", action="store_true", help="Compute full SHA-256 on --check-models")
    ap.add_argument("--audio", default=None, help="Audio/video file path to align")
    ap.add_argument("--lines-file", default=None, help="UTF-8 file with one subtitle cue line per row")
    ap.add_argument("--out-json", default=None, help="Optional path to write JSON alignment output")
    ap.add_argument("--engine", choices=("auto", "mms", "rms"), default="auto", help="Alignment engine")
    ap.add_argument("--preset", choices=("smooth", "tight"), default="smooth", help="Boundary refinement preset")
    ap.add_argument("--no-download", action="store_true", help="Disable automatic model download")
    ap.add_argument("--lang", default="my", help="Language code: my (default) or tl")
    ap.add_argument("--json", action="store_true", help="Print JSON output")
    args = ap.parse_args(argv)

    if args.setup_models:
        res = ensure_models(
            args.models_dir,
            auto_download=True,
            prefer_mirror=args.prefer_mirror,
            verify_existing_sha256=True,
        )
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            print(
                f"ALIGNER_SETUP: ready={res['ready']} models_ready={res['models_ready']} "
                f"dir={res['models_dir']} downloaded={res.get('downloaded', [])}"
            )
            for err in res["errors"]:
                print(f"  - {err}", file=sys.stderr)
        return 0 if res["ready"] else 1

    if args.check_models:
        res = check_aligner_readiness(args.models_dir, verify_sha256=args.verify_sha256)
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            print(
                f"ALIGNER_STATUS: ready={res['ready']} models_ready={res['models_ready']} "
                f"runtime_ready={res['runtime_ready']} ffmpeg={res['ffmpeg_available']} dir={res['models_dir']}"
            )
            for err in res["errors"]:
                print(f"  - {err}")
        return 0 if res["ready"] else 1

    if args.audio and args.lines_file:
        lines = [
            ln
            for ln in re.split(r"\r\n|\n|\r", Path(args.lines_file).read_text(encoding="utf-8-sig"))
            if ln != ""
        ]
        res = align_burmese_cues(
            args.audio,
            lines,
            engine=args.engine,
            auto_download=not args.no_download,
            prefer_mirror=args.prefer_mirror,
            preset=args.preset,
            models_dir=args.models_dir,
            lang=args.lang,
        )
        payload = {k: v for k, v in res.items() if k != "rms_frames"}
        payload["rms_frame_count"] = len(res["rms_frames"])
        if args.out_json:
            Path(args.out_json).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
