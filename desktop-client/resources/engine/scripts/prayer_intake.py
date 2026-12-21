#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 0 prayer-scroll intake & existing audio/SRT auto-importer (100% Python 3 stdlib).

- Creates `00_素材/`, `_official/`, `05_成品/` under `--project-dir`.
- Ensures `00_素材/文案.txt` exists and is non-empty UTF-8.
- If an existing voice audio file is provided (`--audio` or found in `00_素材/` / `00_原片/`),
  stages `00_素材/tts_voice.<ext>` (plus `tts_voice.wav` when WAV or ffmpeg available) and
  writes `00_素材/tts_voice.probe.json` so `PRAYER_TTS` can be safely skipped.
- If an existing SRT file is provided (`--initial-srt` or found in `00_素材/` / `00_原片/`),
  strips any DaVinci +1h offset and writes UTF-8 BOM + CRLF `_official/prayer_lines.srt`
  so `PRAYER_LINE_SRT` can be safely skipped.
- Writes `00_素材/intake_manifest.json`.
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

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from srt_lock import ms_to_tc, parse_srt  # noqa: E402

VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv", ".m4v", ".avi"}
AUDIO_EXTS = {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg"}


def _clean_template_arg(val: str | None) -> str:
    s = str(val or "").strip()
    if "{{" in s and "}}" in s:
        return ""
    return s


def _parse_bool_flag(val: str | bool | None, default: bool = True) -> bool:
    if isinstance(val, bool):
        return val
    s = str(val or "").strip().lower()
    if not s:
        return default
    if s in ("1", "true", "yes", "on", "是"):
        return True
    if s in ("0", "false", "no", "off", "none", "否"):
        return False
    return default


def _infer_bg_mode(explicit_mode: str, bg_asset: str) -> str:
    mode = _clean_template_arg(explicit_mode).lower()
    if mode in ("image_to_video", "motion_video"):
        return mode
    asset = _clean_template_arg(bg_asset)
    if asset:
        clean_url = asset.split("?", 1)[0].split("#", 1)[0].lower()
        for ext in VIDEO_EXTS:
            if clean_url.endswith(ext):
                return "motion_video"
        return "image_to_video"
    return "auto"


def _probe_audio_file(audio_path: Path, ffprobe_bin: str = "ffprobe") -> dict[str, Any]:
    if audio_path.suffix.lower() == ".wav":
        try:
            with wave.open(str(audio_path), "rb") as wf:
                rate = wf.getframerate()
                frames = wf.getnframes()
                channels = wf.getnchannels()
                if rate > 0 and frames > 0:
                    dur = round(frames / float(rate), 6)
                    return {
                        "streams": [
                            {
                                "index": 0,
                                "codec_type": "audio",
                                "codec_name": "pcm_s16le",
                                "sample_rate": str(rate),
                                "channels": channels,
                                "duration": f"{dur:.6f}",
                            }
                        ],
                        "format": {
                            "filename": str(audio_path),
                            "duration": f"{dur:.6f}",
                            "size": str(audio_path.stat().st_size),
                        },
                    }
        except (wave.Error, EOFError, OSError):
            pass

    ffprobe = shutil.which(ffprobe_bin) or ffprobe_bin
    proc = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "stream=index,codec_type,codec_name,sample_rate,channels,duration",
            "-show_entries",
            "format=filename,duration,size",
            "-of",
            "json",
            str(audio_path),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed on {audio_path} (exit {proc.returncode}): {proc.stderr}")
    obj = json.loads(proc.stdout or "{}")
    dur_str = (obj.get("format") or {}).get("duration")
    if dur_str is None:
        for st in obj.get("streams") or []:
            if isinstance(st, dict) and st.get("duration") is not None:
                dur_str = st.get("duration")
                break
    dur_val = float(dur_str) if dur_str is not None else 0.0
    if not math.isfinite(dur_val) or dur_val <= 0.0:
        raise ValueError(f"Audio probe lacked positive duration: {audio_path}")
    return obj


def _discover_existing_audio(proj: Path, audio_arg: str) -> Path | None:
    cleaned = _clean_template_arg(audio_arg)
    candidates: list[Path] = []
    if cleaned and not cleaned.lower().startswith(("http://", "https://")):
        p = Path(cleaned)
        candidates.append(p if p.is_absolute() else (proj / p))
    for rel in (
        "00_素材/tts_voice.wav",
        "00_素材/tts_voice.mp3",
        "00_素材/tts_voice.m4a",
        "00_原片/source_audio.mp3",
        "00_原片/source_audio.wav",
    ):
        candidates.append(proj / rel)
    for folder in (proj / "00_素材", proj / "00_原片"):
        if folder.is_dir():
            for child in sorted(folder.iterdir()):
                if child.is_file() and child.suffix.lower() in AUDIO_EXTS and child.stat().st_size > 0:
                    candidates.append(child)
    for cand in candidates:
        if cand.is_file() and cand.stat().st_size > 0:
            return cand
    return None


def _discover_existing_srt(proj: Path, srt_arg: str) -> Path | None:
    cleaned = _clean_template_arg(srt_arg)
    candidates: list[Path] = []
    if cleaned and not cleaned.lower().startswith(("http://", "https://")):
        p = Path(cleaned)
        candidates.append(p if p.is_absolute() else (proj / p))
    for rel in (
        "_official/prayer_lines.srt",
        "00_素材/初始.srt",
        "00_原片/初始.srt",
    ):
        candidates.append(proj / rel)
    for cand in candidates:
        if cand.is_file() and cand.stat().st_size > 0:
            return cand
    return None


def run_prayer_intake(
    project_dir: str | Path,
    *,
    script_path: str | Path | None = None,
    audio_path: str | None = None,
    initial_srt_path: str | None = None,
    style_code: str = "",
    secondary_style_code: str = "",
    speaker_styles: str = "",
    element_code: str = "",
    bg_asset: str = "",
    bg_mode: str = "",
    bg_loop_lock: str | bool = True,
    anim_mode: str = "scroll_tw",
    resolution: str = "720x1280",
    ffmpeg_bin: str = "ffmpeg",
    ffprobe_bin: str = "ffprobe",
) -> dict[str, Any]:
    proj = Path(project_dir)
    mat_dir = proj / "00_素材"
    off_dir = proj / "_official"
    out_dir = proj / "05_成品"
    for d in (mat_dir, off_dir, out_dir):
        d.mkdir(parents=True, exist_ok=True)

    target_script = mat_dir / "文案.txt"
    script_candidates: list[Path] = []
    clean_sp = _clean_template_arg(str(script_path) if script_path is not None else "")
    if clean_sp:
        sp = Path(clean_sp)
        script_candidates.append(sp if sp.is_absolute() else (proj / sp))
    script_candidates.extend([target_script, proj / "00_原片" / "文案.txt"])

    src_script: Path | None = None
    for cand in script_candidates:
        if cand.is_file() and cand.stat().st_size > 0:
            src_script = cand
            break
    if src_script is None:
        raise FileNotFoundError(f"Prayer script 文案.txt not found (checked {[str(c) for c in script_candidates]})")

    script_text = src_script.read_bytes().decode("utf-8-sig")
    if not script_text.strip():
        raise ValueError(f"Prayer script 文案.txt is empty: {src_script}")
    if src_script.resolve() != target_script.resolve():
        target_script.write_bytes((script_text if script_text.endswith("\n") else (script_text + "\n")).encode("utf-8"))

    # Optional existing audio import & probe
    found_audio = _discover_existing_audio(proj, audio_path or "")
    staged_audio_path = ""
    probe_json_path = ""
    audio_dur_sec: float | None = None
    if found_audio is not None:
        target_wav = mat_dir / "tts_voice.wav"
        target_same_ext = mat_dir / f"tts_voice{found_audio.suffix.lower()}"
        if found_audio.resolve() != target_same_ext.resolve():
            shutil.copy2(found_audio, target_same_ext)
        staged_file = target_same_ext
        if found_audio.suffix.lower() != ".wav" and not target_wav.is_file():
            ff_exe = shutil.which(ffmpeg_bin)
            if ff_exe:
                cproc = subprocess.run(
                    [ff_exe, "-y", "-v", "error", "-i", str(found_audio), "-ar", "48000", "-ac", "2", str(target_wav)],
                    capture_output=True,
                )
                if cproc.returncode == 0 and target_wav.is_file() and target_wav.stat().st_size > 0:
                    staged_file = target_wav
        elif found_audio.suffix.lower() == ".wav":
            staged_file = target_wav

        probe_obj = _probe_audio_file(staged_file, ffprobe_bin=ffprobe_bin)
        dur_s = float((probe_obj.get("format") or {}).get("duration") or 0.0)
        audio_dur_sec = round(dur_s, 4)
        p_json = mat_dir / "tts_voice.probe.json"
        p_json.write_text(json.dumps(probe_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        # Also write sidecar `<tts_voice.wav>.probe.json` if needed by CLI output discovery
        staged_audio_path = str(staged_file)
        probe_json_path = str(p_json)

    # Optional existing SRT import
    found_srt = _discover_existing_srt(proj, initial_srt_path or "")
    staged_srt_path = ""
    imported_cue_count = 0
    if found_srt is not None:
        raw_srt = found_srt.read_bytes().decode("utf-8-sig")
        parsed_cues = parse_srt(raw_srt)
        if not parsed_cues:
            raise ValueError(f"Existing SRT file contains zero valid cues: {found_srt}")
        offset_ms = 3600000 if parsed_cues[0]["start_ms"] >= 3600000 else 0
        blocks = []
        for idx, c in enumerate(parsed_cues, 1):
            s_ms = max(0, c["start_ms"] - offset_ms)
            e_ms = max(s_ms + 1, c["end_ms"] - offset_ms)
            blocks.append(f"{idx}\r\n{ms_to_tc(s_ms)} --> {ms_to_tc(e_ms)}\r\n{c['text'].strip()}\r\n\r\n")
        out_srt = off_dir / "prayer_lines.srt"
        out_srt.write_bytes(("\ufeff" + "".join(blocks)).encode("utf-8"))
        staged_srt_path = str(out_srt)
        imported_cue_count = len(parsed_cues)

    clean_style = _clean_template_arg(style_code)
    clean_sec_style = _clean_template_arg(secondary_style_code)
    clean_elem = _clean_template_arg(element_code)
    if clean_elem.lower() in ("none", "null", "无"):
        clean_elem = ""
    eff_res = _clean_template_arg(resolution) or "720x1280"
    eff_anim = _clean_template_arg(anim_mode) or "scroll_tw"
    eff_bg_mode = _infer_bg_mode(bg_mode, bg_asset)
    eff_loop_lock = _parse_bool_flag(bg_loop_lock, default=True)

    manifest = {
        "ok": True,
        "project_dir": str(proj),
        "script_path": str(target_script),
        "style_code": clean_style,
        "secondary_style_code": clean_sec_style,
        "speaker_styles": _clean_template_arg(speaker_styles),
        "element_code": clean_elem,
        "has_element": bool(clean_elem),
        "bg_asset": _clean_template_arg(bg_asset),
        "bg_mode": eff_bg_mode,
        "bg_loop_lock": eff_loop_lock,
        "anim_mode": eff_anim,
        "resolution": eff_res,
        "has_existing_audio": found_audio is not None,
        "staged_audio_path": staged_audio_path or None,
        "tts_probe_json": probe_json_path or None,
        "audio_duration_sec": audio_dur_sec,
        "has_existing_srt": found_srt is not None,
        "staged_srt_path": staged_srt_path or None,
        "imported_srt_cues": imported_cue_count,
    }
    manifest_p = mat_dir / "intake_manifest.json"
    manifest_p.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    manifest["manifest_path"] = str(manifest_p)
    return manifest


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Stage 0 prayer-scroll intake & existing audio/SRT auto-importer")
    ap.add_argument("--project-dir", required=True)
    ap.add_argument("--script", default="")
    ap.add_argument("--audio", default="")
    ap.add_argument("--initial-srt", default="")
    ap.add_argument("--style-code", default="")
    ap.add_argument("--secondary-style-code", default="")
    ap.add_argument("--speaker-styles", default="")
    ap.add_argument("--element-code", default="")
    ap.add_argument("--bg-asset", default="")
    ap.add_argument("--bg-mode", default="")
    ap.add_argument("--bg-loop-lock", default="true")
    ap.add_argument("--anim-mode", default="scroll_tw")
    ap.add_argument("--resolution", default="720x1280")
    ap.add_argument("--ffmpeg", default="ffmpeg")
    ap.add_argument("--ffprobe", default="ffprobe")
    args = ap.parse_args(argv)

    res = run_prayer_intake(
        args.project_dir,
        script_path=args.script or None,
        audio_path=args.audio or None,
        initial_srt_path=args.initial_srt or None,
        style_code=args.style_code,
        secondary_style_code=args.secondary_style_code,
        speaker_styles=args.speaker_styles,
        element_code=args.element_code,
        bg_asset=args.bg_asset,
        bg_mode=args.bg_mode,
        bg_loop_lock=args.bg_loop_lock,
        anim_mode=args.anim_mode,
        resolution=args.resolution,
        ffmpeg_bin=args.ffmpeg,
        ffprobe_bin=args.ffprobe,
    )
    print(
        f"PRAYER_INTAKE_PASS style={res['style_code'] or '-'} "
        f"audio={'existing' if res['has_existing_audio'] else 'tts'} "
        f"srt={'existing' if res['has_existing_srt'] else 'generate'} "
        f"bg_mode={res['bg_mode']} -> {res['manifest_path']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
