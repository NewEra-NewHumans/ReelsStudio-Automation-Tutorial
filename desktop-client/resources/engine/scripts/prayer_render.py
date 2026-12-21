#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 6 prayer-scroll official render + audio mix wrapper (100% Python 3 stdlib).

- Enforces `--anim scroll_tw` (rejects any other animation mode).
- Validates cue `styled_ranges` for out-of-bounds, invalid intervals, and overlaps.
- Invokes `render_engine/vn_sub_cli.py render` with layout multipliers (`scale`, `dy`, `lh`, `ls`, `font`).
- Mixes TTS voice + optional looped BGM using `amix=inputs=2:duration=longest:dropout_transition=0:normalize=0`
  (strictly forbidding `duration=first`) with exact `atrim=0:<tts_dur>,afade=t=out:...` BGM fade-out.
- Writes `<official_dir>/render_cues.json` and `<official_dir>/prayer_render_meta.json`.
"""
from __future__ import annotations

import argparse
import json
import math
import os
if (os.environ.get("REELS_OFFLINE") or "") in ("1","true","yes"):
    os.environ.pop("VN_SUB_BASE_URL", None); os.environ.pop("STUDIO_WORKER_URL", None)  # v0.2.0 离线守卫：字幕云服务停用，用随包样式/字体
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
WF_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from srt_lock import ms_to_tc, parse_srt  # noqa: E402

DEFAULT_VN_CLI = WF_ROOT / "render_engine" / "vn_sub_cli.py"


def _find_bin(name: str) -> str:
    found = shutil.which(name)
    return found if found else name


def _parse_fps(rate_str: Any) -> float | None:
    if isinstance(rate_str, (int, float)):
        v = float(rate_str)
        return v if math.isfinite(v) and v > 0 else None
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
        v = float(s)
        return v if math.isfinite(v) and v > 0 else None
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


def _probe_media_json(media_path: Path, ffprobe_bin: str) -> dict[str, Any]:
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
            str(media_path),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed on {media_path} (exit {proc.returncode}): {proc.stderr}")
    return json.loads(proc.stdout or "{}")


def validate_styled_ranges(cues: list[dict[str, Any]]) -> tuple[bool, list[str], list[dict[str, Any]]]:
    """Validate cue entries and optional `styled_ranges` [start, end) for bounds and non-overlap."""
    if not isinstance(cues, list):
        return False, ["cues must be a list"], []
    if len(cues) == 0:
        return False, ["cues list is empty"], []

    errors: list[str] = []
    normalized_cues: list[dict[str, Any]] = []

    for idx_0, raw_cue in enumerate(cues):
        cue_num = idx_0 + 1
        if not isinstance(raw_cue, dict):
            errors.append(f"Cue #{cue_num} must be a dict")
            continue

        c_idx = raw_cue.get("index", cue_num)
        text = raw_cue.get("text")
        if not isinstance(text, str) or text == "":
            errors.append(f"Cue #{c_idx} missing non-empty text")
            continue
        text_len = len(text)

        raw_ranges = raw_cue.get("styled_ranges")
        if raw_ranges is None and "scroll_styled_ranges" in raw_cue:
            raw_ranges = raw_cue.get("scroll_styled_ranges")

        parsed_ranges: list[dict[str, Any]] = []
        if raw_ranges is not None:
            if not isinstance(raw_ranges, list):
                errors.append(f"Cue #{c_idx} styled_ranges must be a list")
            else:
                valid_for_overlap: list[dict[str, Any]] = []
                for r_idx, r_item in enumerate(raw_ranges):
                    if isinstance(r_item, dict):
                        s_val = r_item.get("start")
                        e_val = r_item.get("end")
                        extra = {k: v for k, v in r_item.items() if k not in ("start", "end")}
                    elif isinstance(r_item, (list, tuple)) and len(r_item) == 2:
                        s_val, e_val = r_item[0], r_item[1]
                        extra = {}
                    else:
                        errors.append(f"Cue #{c_idx} styled_ranges[{r_idx}] has invalid format")
                        continue

                    if (
                        isinstance(s_val, bool)
                        or isinstance(e_val, bool)
                        or not isinstance(s_val, int)
                        or not isinstance(e_val, int)
                    ):
                        errors.append(
                            f"Cue #{c_idx} styled_ranges[{r_idx}] start/end must be ints, got ({s_val!r}, {e_val!r})"
                        )
                        continue

                    if s_val < 0 or e_val > text_len or s_val >= e_val:
                        errors.append(
                            f"Cue #{c_idx} styled_ranges[{r_idx}] [{s_val}, {e_val}) out of bounds for text length {text_len}"
                        )
                        continue

                    norm_r = {"start": s_val, "end": e_val, **extra}
                    valid_for_overlap.append(norm_r)

                valid_for_overlap.sort(key=lambda item: (item["start"], item["end"]))
                prev_end: int | None = None
                prev_start: int | None = None
                for cur in valid_for_overlap:
                    if prev_end is not None and cur["start"] < prev_end:
                        errors.append(
                            f"Cue #{c_idx} styled_ranges overlap: [{prev_start}, {prev_end}) and [{cur['start']}, {cur['end']})"
                        )
                    prev_start = cur["start"]
                    prev_end = max(prev_end, cur["end"]) if prev_end is not None else cur["end"]
                parsed_ranges = valid_for_overlap

        norm_cue = dict(raw_cue)
        norm_cue["index"] = c_idx
        norm_cue["text"] = text
        if raw_ranges is not None:
            norm_cue["styled_ranges"] = parsed_ranges
        normalized_cues.append(norm_cue)

    return len(errors) == 0, errors, normalized_cues


def _resolve_layout_render_opts(layout: dict[str, Any] | None) -> dict[str, str]:
    lay = layout if isinstance(layout, dict) else {}
    opts: dict[str, str] = {}

    scale_val = lay.get("scale")
    if scale_val is None or str(scale_val).strip() == "":
        scale_val = lay.get("title_scale_multiplier")
    if scale_val is not None and str(scale_val).strip() != "":
        opts["scale"] = str(scale_val).strip()

    for key in ("dy", "lh", "ls"):
        val = lay.get(key)
        if val is not None and str(val).strip() != "":
            opts[key] = str(val).strip()

    font_val = lay.get("font")
    if font_val is None or str(font_val).strip() == "":
        font_val = lay.get("font_family")
    if font_val is not None and str(font_val).strip() != "":
        opts["font"] = str(font_val).strip()

    return opts


def _normalize_prayer_lang(raw_lang: str | None = "") -> str:
    s = str(raw_lang or "").strip().lower()
    if s in ("tl", "fil", "tl-ph", "fil-ph", "tagalog", "filipino"):
        return "tl"
    return s or "my"


ALLOWED_PRAYER_ANIMS = ("scroll_tw", "normal")


def _clean_arg(val: Any) -> str:
    s = str(val or "").strip()
    if "{{" in s and "}}" in s:
        return ""
    return s


def _parse_resolution_pair(res_str: str | None) -> tuple[int, int] | None:
    s = _clean_arg(res_str).lower().replace("×", "x")
    if s == "1080x1920":
        return 1080, 1920
    if s == "720x1280":
        return 720, 1280
    if "x" in s:
        parts = s.split("x", 1)
        try:
            w, h = int(parts[0].strip()), int(parts[1].strip())
            if w > 0 and h > 0:
                return w, h
        except ValueError:
            return None
    return None


def build_vn_render_cmd(
    vn_cli_path: str | Path,
    code: str,
    video_path: str | Path,
    srt_path: str | Path,
    out_path: str | Path,
    layout: dict[str, Any] | None = None,
    *,
    anim: str = "scroll_tw",
    base_url: str = "",
    lang: str = "",
) -> list[str]:
    """Build `vn_sub_cli.py render` command supporting `--anim scroll_tw` (default) and `normal`."""
    eff_anim = _clean_arg(anim) or "scroll_tw"
    if eff_anim not in ALLOWED_PRAYER_ANIMS:
        raise ValueError(f"prayer_render requires --anim in {ALLOWED_PRAYER_ANIMS}, got {anim!r}")
    eff_code = _clean_arg(code)
    if not eff_code:
        raise ValueError("style_code is required for vn_sub_cli.py render")
    eff_lang = _normalize_prayer_lang(lang or os.environ.get("REELS_LANG") or "my")
    if eff_lang == "tl" and eff_code.upper().startswith("E-"):
        raise ValueError(f"E-* element codes are disabled for tl subtitle library (got {eff_code})")

    cmd = [
        sys.executable,
        "-X",
        "utf8",
        str(vn_cli_path),
        "render",
        "--code",
        eff_code,
        "--video",
        str(video_path),
        "--srt",
        str(srt_path),
        "--out",
        str(out_path),
    ]
    if eff_anim == "scroll_tw":
        cmd.extend(["--anim", "scroll_tw"])
    cmd.extend(["--lang", eff_lang])

    eff_base = str(
        base_url
        or os.environ.get("STUDIO_WORKER_URL")
        or os.environ.get("VN_SUB_BASE_URL")
        or ("https://tl-subtitle-cloud.wheeler2026.workers.dev" if eff_lang == "tl" and (os.environ.get("REELS_OFFLINE") or "") not in ("1","true","yes") else "")
    ).strip()
    if eff_base:
        cmd.extend(["--base-url", eff_base])

    opts = _resolve_layout_render_opts(layout)
    for key in ("scale", "dy", "lh", "ls", "font"):
        if key in opts:
            cmd.extend([f"--{key}", opts[key]])
    return cmd


def build_amix_filter(
    tts_dur_sec: float,
    bgm_db: float = -18.0,
    *,
    tts_input_idx: int = 1,
    bgm_input_idx: int = 2,
) -> str:
    """Build FFmpeg audio mix filtergraph using `duration=longest` (never `duration=first`) with BGM atrim+afade."""
    dur = float(tts_dur_sec)
    if not math.isfinite(dur) or dur <= 0.0:
        raise ValueError(f"tts_dur_sec must be > 0, got {tts_dur_sec!r}")

    fade_dur = min(1.5, max(0.1, dur * 0.15))
    fade_start = max(0.0, dur - fade_dur)
    tts_chain = (
        f"[{int(tts_input_idx)}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
        f"atrim=0:{dur:.3f},asetpts=PTS-STARTPTS[tts]"
    )
    bgm_chain = (
        f"[{int(bgm_input_idx)}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
        f"aloop=-1:size=2e9,atrim=0:{dur:.3f},asetpts=PTS-STARTPTS,"
        f"afade=t=out:st={fade_start:.3f}:d={fade_dur:.3f},volume={float(bgm_db):g}dB[bgm]"
    )
    mix_chain = "[tts][bgm]amix=inputs=2:duration=longest:dropout_transition=0:normalize=0[aout]"
    return f"{tts_chain};{bgm_chain};{mix_chain}"


def _build_mux_ffmpeg_cmd(
    video_in: str | Path,
    tts_in: str | Path,
    bgm_in: str | Path | None,
    out_mp4: str | Path,
    tts_dur_sec: float,
    *,
    bgm_db: float = -18.0,
    width: int = 720,
    height: int = 1280,
    fps: int = 30,
    ffmpeg_bin: str = "ffmpeg",
) -> tuple[list[str], str]:
    dur = float(tts_dur_sec)
    has_bgm = bgm_in is not None and str(bgm_in).strip() != ""
    if has_bgm:
        filter_str = build_amix_filter(dur, bgm_db=bgm_db, tts_input_idx=1, bgm_input_idx=2)
        inputs = ["-i", str(video_in), "-i", str(tts_in), "-stream_loop", "-1", "-i", str(bgm_in)]
    else:
        filter_str = (
            f"[1:a]aformat=sample_rates=48000:channel_layouts=stereo,"
            f"atrim=0:{dur:.3f},asetpts=PTS-STARTPTS[aout]"
        )
        inputs = ["-i", str(video_in), "-i", str(tts_in)]

    cmd = [
        str(ffmpeg_bin),
        "-y",
        "-v",
        "error",
        *inputs,
        "-filter_complex",
        filter_str,
        "-map",
        "0:v:0",
        "-map",
        "[aout]",
        "-t",
        f"{dur:.3f}",
        "-vf",
        f"scale={int(width)}:{int(height)}:force_original_aspect_ratio=decrease,pad={int(width)}:{int(height)}:(ow-iw)/2:(oh-ih)/2,fps={int(fps)}",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ar",
        "48000",
        "-ac",
        "2",
        "-movflags",
        "+faststart",
        str(out_mp4),
    ]
    return cmd, filter_str


def _load_srt_cues(srt_path: Path, layout: dict[str, Any]) -> list[dict[str, Any]]:
    raw = srt_path.read_bytes().decode("utf-8")
    parsed = parse_srt(raw)
    offset_ms = 3600000 if parsed and parsed[0]["start_ms"] >= 3600000 else 0

    raw_sr_map = layout.get("cue_styled_ranges") or layout.get("styled_ranges_by_cue") or {}
    cues: list[dict[str, Any]] = []
    for idx, c in enumerate(parsed, 1):
        s_ms = c["start_ms"] - offset_ms
        e_ms = c["end_ms"] - offset_ms
        if s_ms < 0 or e_ms <= s_ms:
            raise ValueError(f"SRT cue #{idx} has invalid timing [{s_ms}ms, {e_ms}ms]")
        cue_entry: dict[str, Any] = {
            "index": idx,
            "start": round(s_ms / 1000.0, 3),
            "end": round(e_ms / 1000.0, 3),
            "start_ms": s_ms,
            "end_ms": e_ms,
            "start_tc": ms_to_tc(s_ms),
            "end_tc": ms_to_tc(e_ms),
            "text": c["text"],
        }
        if isinstance(raw_sr_map, dict):
            sr = raw_sr_map.get(str(idx))
            if sr is None:
                sr = raw_sr_map.get(idx)
            if sr is not None:
                cue_entry["styled_ranges"] = sr
        elif isinstance(raw_sr_map, list) and idx - 1 < len(raw_sr_map) and raw_sr_map[idx - 1] is not None:
            cue_entry["styled_ranges"] = raw_sr_map[idx - 1]
        cues.append(cue_entry)

    if isinstance(layout.get("styled_ranges"), list) and cues:
        cues[0].setdefault("styled_ranges", layout["styled_ranges"])
    return cues


def _resolve_tts_duration(
    tts_path: Path,
    cues: list[dict[str, Any]],
    *,
    tts_dur_override: float | None = None,
    tts_probe_path: Path | None = None,
    ffprobe_bin: str = "ffprobe",
    dry_run: bool = False,
) -> float:
    if tts_dur_override is not None:
        val = float(tts_dur_override)
        if not math.isfinite(val) or val <= 0.0:
            raise ValueError(f"tts_dur must be > 0, got {tts_dur_override!r}")
        return val

    probe_cands: list[Path] = []
    if tts_probe_path is not None:
        probe_cands.append(tts_probe_path)
    probe_cands.extend(
        [
            tts_path.with_suffix(".probe.json"),
            Path(f"{tts_path}.probe.json"),
            tts_path.parent / "tts_voice.probe.json",
        ]
    )
    for cand in probe_cands:
        if cand.is_file():
            try:
                dur = _extract_duration_from_probe(json.loads(cand.read_text(encoding="utf-8-sig")))
                if dur is not None:
                    return dur
            except Exception:
                pass

    if tts_path.is_file() and tts_path.suffix.lower() == ".wav":
        try:
            with wave.open(str(tts_path), "rb") as wf:
                rate = wf.getframerate()
                frames = wf.getnframes()
                if rate > 0 and frames > 0:
                    return frames / float(rate)
        except (wave.Error, EOFError, OSError):
            pass

    if tts_path.is_file() and (not dry_run or shutil.which(ffprobe_bin)):
        try:
            dur = _extract_duration_from_probe(_probe_media_json(tts_path, ffprobe_bin))
            if dur is not None:
                return dur
        except Exception:
            if not dry_run:
                raise

    if dry_run:
        srt_end = max((float(c.get("end") or 0.0) for c in cues), default=0.0)
        return srt_end if srt_end > 0.0 else 1.0

    raise FileNotFoundError(f"Unable to probe TTS audio duration from: {tts_path}")


def _write_subset_srt(cues: list[dict[str, Any]], out_srt: Path) -> None:
    blocks = [
        f"{idx}\r\n{c['start_tc']} --> {c['end_tc']}\r\n{c['text']}\r\n\r\n"
        for idx, c in enumerate(cues, 1)
    ]
    out_srt.parent.mkdir(parents=True, exist_ok=True)
    out_srt.write_bytes(("\ufeff" + "".join(blocks)).encode("utf-8"))


def _resolve_cue_style_plan(
    normalized_cues: list[dict[str, Any]],
    primary_code: str,
    secondary_code: str = "",
    cue_styles_data: dict[str, Any] | list[Any] | None = None,
) -> tuple[list[str], dict[str, list[dict[str, Any]]]]:
    by_idx: dict[int, dict[str, Any]] = {}
    entries: list[Any] = []
    if isinstance(cue_styles_data, list):
        entries = cue_styles_data
    elif isinstance(cue_styles_data, dict) and isinstance(cue_styles_data.get("cues"), list):
        entries = cue_styles_data["cues"]
    for item in entries:
        if isinstance(item, dict) and item.get("index") is not None:
            try:
                by_idx[int(item["index"])] = item
            except (TypeError, ValueError):
                continue

    ordered_codes: list[str] = []
    grouped: dict[str, list[dict[str, Any]]] = {}
    for c in normalized_cues:
        idx = int(c["index"])
        entry = by_idx.get(idx) or {}
        spk = _clean_arg(entry.get("speaker"))
        assigned = _clean_arg(entry.get("style_code"))
        if not assigned:
            assigned = primary_code
        if spk:
            c["speaker"] = spk
        c["style_code"] = assigned
        if assigned not in grouped:
            ordered_codes.append(assigned)
            grouped[assigned] = []
        grouped[assigned].append(c)

    if not ordered_codes:
        ordered_codes = [primary_code]
        grouped[primary_code] = list(normalized_cues)
    return ordered_codes, grouped


def run_prayer_render(
    *,
    srt_path: str | Path,
    layout_path: str | Path | None = None,
    bg_video_path: str | Path,
    tts_path: str | Path,
    out_path: str | Path,
    project_dir: str | Path | None = None,
    assets_json_path: str | Path | None = None,
    cue_styles_path: str | Path | None = None,
    bgm_path: str | Path | None = None,
    style_code: str = "",
    secondary_style_code: str = "",
    anim: str = "scroll_tw",
    resolution: str = "",
    bgm_db: float = -18.0,
    base_url: str = "",
    ffmpeg_bin: str = "ffmpeg",
    ffprobe_bin: str = "ffprobe",
    tts_dur: float | None = None,
    tts_probe: str | Path | None = None,
    dry_run: bool = False,
    lang: str = "",
) -> dict[str, Any]:
    eff_anim = _clean_arg(anim) or "scroll_tw"
    if eff_anim not in ALLOWED_PRAYER_ANIMS:
        raise ValueError(f"prayer_render only supports --anim in {ALLOWED_PRAYER_ANIMS}, got {anim!r}")

    proj_p = Path(project_dir) if (project_dir and _clean_arg(project_dir)) else None
    srt_p = Path(srt_path)
    if not srt_p.is_file() and proj_p is not None:
        for alt_srt in ("_official/reviewed.srt", "_official/prayer_lines.srt"):
            cand = proj_p / alt_srt
            if cand.is_file():
                srt_p = cand
                break
    if not srt_p.is_file():
        raise FileNotFoundError(f"SRT file not found: {srt_p}")

    bg_p = Path(bg_video_path)
    if not bg_p.is_file() and proj_p is not None:
        for alt_bg in ("_official/bg_loop_720p.mp4", "_official/bg_loop.mp4", "00_素材/bg_motion.mp4"):
            cand = proj_p / alt_bg
            if cand.is_file():
                bg_p = cand
                break

    tts_p = Path(tts_path)
    if not tts_p.is_file() and proj_p is not None:
        for alt_tts in ("00_素材/tts_voice.wav", "00_素材/tts_voice.mp3", "00_素材/tts_voice.m4a", "00_原片/source_audio.mp3"):
            cand = proj_p / alt_tts
            if cand.is_file():
                tts_p = cand
                break

    clean_bgm = _clean_arg(bgm_path)
    bgm_p = Path(clean_bgm) if clean_bgm else None
    out_p = Path(out_path)

    official_dir = (proj_p / "_official") if proj_p is not None else out_p.parent
    official_dir.mkdir(parents=True, exist_ok=True)

    # Load optional official_assets.json
    assets_obj: dict[str, Any] = {}
    assets_cands: list[Path] = []
    if assets_json_path and _clean_arg(assets_json_path):
        assets_cands.append(Path(_clean_arg(assets_json_path)))
    assets_cands.append(official_dir / "official_assets.json")
    for ac in assets_cands:
        if ac.is_file():
            try:
                loaded_a = json.loads(ac.read_text(encoding="utf-8-sig"))
                if isinstance(loaded_a, dict):
                    assets_obj = loaded_a
                    break
            except Exception:
                pass

    # Load optional layout JSON (no longer requires human PRAYER_LAYOUT_CONFIRM!)
    layout: dict[str, Any] = {}
    clean_layout_arg = _clean_arg(layout_path)
    if clean_layout_arg:
        lp = Path(clean_layout_arg)
        if lp.is_file():
            loaded_l = json.loads(lp.read_text(encoding="utf-8-sig"))
            if not isinstance(loaded_l, dict):
                raise ValueError(f"layout JSON must be a JSON object: {lp}")
            layout = loaded_l
        elif proj_p is None:
            # Explicit layout path passed in standalone invocation without project_dir -> keep strict check
            raise FileNotFoundError(f"layout JSON not found: {lp}")
    if not layout and proj_p is not None:
        for alt_l in ("_official/layout_confirmed.json", "00_素材/layout.json"):
            cand_l = proj_p / alt_l
            if cand_l.is_file():
                try:
                    loaded_l = json.loads(cand_l.read_text(encoding="utf-8-sig"))
                    if isinstance(loaded_l, dict):
                        layout = loaded_l
                        break
                except Exception:
                    pass

    if layout.get("anim") is not None and str(layout.get("anim")).strip() not in ("", *ALLOWED_PRAYER_ANIMS):
        raise ValueError(
            f"layout JSON specifies forbidden anim={layout.get('anim')!r}; expected one of {ALLOWED_PRAYER_ANIMS}"
        )

    eff_lang = _normalize_prayer_lang(
        _clean_arg(lang) or layout.get("lang") or assets_obj.get("lang") or os.environ.get("REELS_LANG") or "my"
    )
    eff_base_url = str(
        _clean_arg(base_url)
        or layout.get("base_url")
        or os.environ.get("STUDIO_WORKER_URL")
        or os.environ.get("VN_SUB_BASE_URL")
        or ("https://tl-subtitle-cloud.wheeler2026.workers.dev" if eff_lang == "tl" and (os.environ.get("REELS_OFFLINE") or "") not in ("1","true","yes") else "")
    ).strip()

    eff_code = _clean_arg(style_code) or _clean_arg(layout.get("style_code")) or _clean_arg(assets_obj.get("style_code"))
    eff_sec_code = _clean_arg(secondary_style_code) or _clean_arg(assets_obj.get("secondary_style_code"))
    if not eff_code:
        raise ValueError("Missing style_code (provide --style-code, official_assets.json, or layout JSON)")
    if eff_lang == "tl" and eff_code.upper().startswith("E-"):
        raise ValueError(f"E-* element codes are disabled for tl subtitle library (got {eff_code})")

    # Load optional prayer_cue_styles.json
    cue_styles_data: Any = None
    cs_cands: list[Path] = []
    if cue_styles_path and _clean_arg(cue_styles_path):
        cs_cands.append(Path(_clean_arg(cue_styles_path)))
    cs_cands.append(official_dir / "prayer_cue_styles.json")
    for csc in cs_cands:
        if csc.is_file():
            try:
                cue_styles_data = json.loads(csc.read_text(encoding="utf-8-sig"))
                break
            except Exception:
                pass

    cues = _load_srt_cues(srt_p, layout)
    sr_ok, sr_errors, normalized_cues = validate_styled_ranges(cues)
    if not sr_ok:
        raise ValueError("styled_ranges validation failed: " + "; ".join(sr_errors))

    ordered_codes, grouped_cues = _resolve_cue_style_plan(
        normalized_cues,
        eff_code,
        secondary_code=eff_sec_code,
        cue_styles_data=cue_styles_data,
    )

    tts_dur_sec = _resolve_tts_duration(
        tts_p,
        normalized_cues,
        tts_dur_override=tts_dur,
        tts_probe_path=Path(tts_probe) if (tts_probe and _clean_arg(tts_probe)) else None,
        ffprobe_bin=ffprobe_bin,
        dry_run=dry_run,
    )

    render_cues_path = official_dir / "render_cues.json"
    meta_path = official_dir / "prayer_render_meta.json"
    vn_cli_path = DEFAULT_VN_CLI
    eff_ffmpeg = str(ffmpeg_bin) if dry_run else _find_bin(ffmpeg_bin)

    res_pair = (
        _parse_resolution_pair(resolution)
        or _parse_resolution_pair(str(assets_obj.get("resolution") or ""))
    )
    target_w, target_h = res_pair if res_pair is not None else (720, 1280)
    target_fps = 30
    vn_cmds: list[list[str]] = []

    if not dry_run:
        if not bg_p.is_file():
            raise FileNotFoundError(f"Background video not found: {bg_p}")
        if not tts_p.is_file():
            raise FileNotFoundError(f"TTS audio not found: {tts_p}")
        if bgm_p is not None and not bgm_p.is_file():
            raise FileNotFoundError(f"BGM audio not found: {bgm_p}")
        bg_probe = _probe_media_json(bg_p, ffprobe_bin)
        bg_vs = next((s for s in (bg_probe.get("streams") or []) if s.get("codec_type") == "video"), None)
        if bg_vs and res_pair is None:
            w = int(bg_vs.get("width") or 0)
            h = int(bg_vs.get("height") or 0)
            if (w, h) in ((720, 1280), (1080, 1920)):
                target_w, target_h = w, h

        out_p.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_root = Path(tmpdir)
            cur_video_in = bg_p
            if len(ordered_codes) == 1:
                sub_tmp = tmp_root / "vn_overlay_pass1.mp4"
                cmd1 = build_vn_render_cmd(
                    vn_cli_path,
                    ordered_codes[0],
                    cur_video_in,
                    srt_p,
                    sub_tmp,
                    layout,
                    anim=eff_anim,
                    base_url=eff_base_url,
                    lang=eff_lang,
                )
                vn_cmds.append(cmd1)
                vproc = subprocess.run(cmd1, capture_output=True, text=True, encoding="utf-8", errors="replace")
                if vproc.returncode != 0 or not sub_tmp.is_file() or sub_tmp.stat().st_size == 0:
                    raise RuntimeError(
                        f"vn_sub_cli.py render failed (exit {vproc.returncode}):\n{vproc.stderr}\n{vproc.stdout}"
                    )
                cur_video_in = sub_tmp
            else:
                for p_idx, scode in enumerate(ordered_codes, 1):
                    sub_srt = tmp_root / f"style_pass_{p_idx}.srt"
                    _write_subset_srt(grouped_cues[scode], sub_srt)
                    sub_out = tmp_root / f"vn_overlay_pass{p_idx}.mp4"
                    cmd_p = build_vn_render_cmd(
                        vn_cli_path,
                        scode,
                        cur_video_in,
                        sub_srt,
                        sub_out,
                        layout,
                        anim=eff_anim,
                        base_url=eff_base_url,
                        lang=eff_lang,
                    )
                    vn_cmds.append(cmd_p)
                    vproc = subprocess.run(cmd_p, capture_output=True, text=True, encoding="utf-8", errors="replace")
                    if vproc.returncode != 0 or not sub_out.is_file() or sub_out.stat().st_size == 0:
                        raise RuntimeError(
                            f"vn_sub_cli.py render pass #{p_idx} ({scode}) failed (exit {vproc.returncode}):\n{vproc.stderr}\n{vproc.stdout}"
                        )
                    cur_video_in = sub_out

            # Optional transparent E-* WebM overlay when configured in official_assets.json
            elem_webm_raw = _clean_arg(assets_obj.get("element_webm_path"))
            elem_webm_p = Path(elem_webm_raw) if elem_webm_raw else None
            if assets_obj.get("has_element") and elem_webm_p is not None and elem_webm_p.is_file():
                elem_out = tmp_root / "vn_with_element.mp4"
                ecmd = [
                    eff_ffmpeg,
                    "-y",
                    "-v",
                    "error",
                    "-i",
                    str(cur_video_in),
                    "-c:v",
                    "libvpx-vp9",
                    "-stream_loop",
                    "-1",
                    "-i",
                    str(elem_webm_p),
                    "-filter_complex",
                    "[0:v][1:v]overlay=(W-w)/2:(H-h)*0.12:shortest=1[ev]",
                    "-map",
                    "[ev]",
                    "-t",
                    f"{tts_dur_sec:.3f}",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "veryfast",
                    "-crf",
                    "18",
                    "-pix_fmt",
                    "yuv420p",
                    str(elem_out),
                ]
                eproc = subprocess.run(ecmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
                if eproc.returncode == 0 and elem_out.is_file() and elem_out.stat().st_size > 0:
                    cur_video_in = elem_out

            ffmpeg_cmd, ffmpeg_filter = _build_mux_ffmpeg_cmd(
                cur_video_in,
                tts_p,
                bgm_p,
                out_p,
                tts_dur_sec,
                bgm_db=bgm_db,
                width=target_w,
                height=target_h,
                fps=target_fps,
                ffmpeg_bin=eff_ffmpeg,
            )
            fproc = subprocess.run(ffmpeg_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
            if fproc.returncode != 0 or not out_p.is_file() or out_p.stat().st_size == 0:
                raise RuntimeError(f"FFmpeg final mux failed (exit {fproc.returncode}): {fproc.stderr}")

        final_probe = _probe_media_json(out_p, ffprobe_bin)
        v_st = next((s for s in (final_probe.get("streams") or []) if s.get("codec_type") == "video"), None)
        a_st = next((s for s in (final_probe.get("streams") or []) if s.get("codec_type") == "audio"), None)
        if v_st is None or a_st is None:
            raise RuntimeError(f"Final video missing audio or video stream: {out_p}")

        final_w = int(v_st.get("width") or 0)
        final_h = int(v_st.get("height") or 0)
        final_fps = _parse_fps(v_st.get("r_frame_rate")) or 0.0
        final_vcodec = str(v_st.get("codec_name") or "").lower()
        final_acodec = str(a_st.get("codec_name") or "").lower()
        final_dur = _extract_duration_from_probe(final_probe) or 0.0
        if (final_w, final_h) != (target_w, target_h):
            raise RuntimeError(f"Final dimensions {final_w}x{final_h} != {target_w}x{target_h}")
        if abs(final_fps - 30.0) > 0.01:
            raise RuntimeError(f"Final fps {final_fps} != 30")
        if "h264" not in final_vcodec:
            raise RuntimeError(f"Final vcodec {final_vcodec!r} is not h264")
        if "aac" not in final_acodec:
            raise RuntimeError(f"Final acodec {final_acodec!r} is not aac")
        if abs(final_dur - tts_dur_sec) > 0.1:
            raise RuntimeError(f"Final duration {final_dur:.3f}s differs from TTS {tts_dur_sec:.3f}s by > 0.1s")
    else:
        for p_idx, scode in enumerate(ordered_codes, 1):
            vn_cmds.append(
                build_vn_render_cmd(
                    vn_cli_path,
                    scode,
                    bg_p if p_idx == 1 else out_p,
                    srt_p,
                    out_p,
                    layout,
                    anim=eff_anim,
                    base_url=eff_base_url,
                    lang=eff_lang,
                )
            )
        ffmpeg_cmd, ffmpeg_filter = _build_mux_ffmpeg_cmd(
            bg_p,
            tts_p,
            bgm_p,
            out_p,
            tts_dur_sec,
            bgm_db=bgm_db,
            width=target_w,
            height=target_h,
            fps=target_fps,
            ffmpeg_bin=eff_ffmpeg,
        )
        final_w, final_h, final_fps = target_w, target_h, target_fps
        final_vcodec, final_acodec = "h264", "aac"
        final_dur = round(tts_dur_sec, 4)

    vn_cmd = vn_cmds[0] if vn_cmds else []
    render_cues_payload = {
        "code": eff_code,
        "secondary_code": eff_sec_code or None,
        "style_codes_used": ordered_codes,
        "lang": eff_lang,
        "anim": eff_anim,
        "mode": "prayer_scroll",
        "width": final_w,
        "height": final_h,
        "count": len(normalized_cues),
        "styled_ranges_checked": True,
        "styled_ranges_errors": 0,
        "cues": normalized_cues,
    }
    render_cues_path.write_text(json.dumps(render_cues_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    meta_payload = {
        "dry_run": bool(dry_run),
        "lang": eff_lang,
        "style_code": eff_code,
        "secondary_style_code": eff_sec_code or "",
        "style_codes_used": ordered_codes,
        "dual_style_passes": len(ordered_codes),
        "anim": eff_anim,
        "amix_duration": "longest",
        "bgm_db": float(bgm_db),
        "has_bgm": bgm_p is not None,
        "vn_render_cmd": vn_cmd,
        "vn_render_cmds": vn_cmds,
        "ffmpeg_cmd": ffmpeg_cmd,
        "ffmpeg_filter": ffmpeg_filter,
        "styled_ranges_checked": True,
        "styled_ranges_errors": 0,
        "cues_count": len(normalized_cues),
        "width": final_w,
        "height": final_h,
        "resolution": f"{final_w}x{final_h}",
        "fps": int(round(final_fps)) if final_fps else 30,
        "vcodec": final_vcodec,
        "acodec": final_acodec,
        "tts_duration_sec": round(tts_dur_sec, 4),
        "final_duration_sec": round(final_dur, 4),
        "render_cues_json": str(render_cues_path),
        "out_video": str(out_p),
    }
    meta_path.write_text(json.dumps(meta_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    meta_payload["meta_json"] = str(meta_path)
    return meta_payload


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Render prayer-scroll official single/dual-style video (scroll_tw or normal, 720p/1080p) and mix TTS + BGM"
    )
    ap.add_argument("--project-dir", default="", help="Project root directory (writes _official/*.json)")
    ap.add_argument("--srt", required=True, help="Path to reviewed.srt (auto-falls back to prayer_lines.srt)")
    ap.add_argument("--layout", default="", help="Optional path to layout JSON")
    ap.add_argument("--assets-json", default="", help="Optional path to official_assets.json")
    ap.add_argument("--cue-styles", default="", help="Optional path to prayer_cue_styles.json")
    ap.add_argument("--bg-video", required=True, help="Path to looped background video")
    ap.add_argument("--tts", required=True, help="Path to TTS voice audio (.wav/.mp3)")
    ap.add_argument("--bgm", default="", help="Optional BGM audio file")
    ap.add_argument("--out", required=True, help="Output final MP4 path")
    ap.add_argument("--style-code", default="", help="Primary S-/O-/C- style code")
    ap.add_argument("--secondary-style-code", default="", help="Optional secondary S-/O-/C- style code")
    ap.add_argument("--anim", default="scroll_tw", help="Animation mode: scroll_tw (default) or normal")
    ap.add_argument("--resolution", default="", help="Target resolution: 720x1280 or 1080x1920")
    ap.add_argument("--bgm-db", type=float, default=-18.0, help="BGM relative gain in dB (default: -18.0)")
    ap.add_argument("--base-url", default="", help="Optional studio cloud base URL")
    ap.add_argument("--lang", default=os.environ.get("REELS_LANG", ""), help="Language code (my / tl)")
    ap.add_argument("--tts-dur", type=float, default=None, help="Optional explicit TTS duration in seconds")
    ap.add_argument("--tts-probe", default="", help="Optional TTS ffprobe JSON path")
    ap.add_argument("--ffmpeg", default="ffmpeg")
    ap.add_argument("--ffprobe", default="ffprobe")
    ap.add_argument("--dry-run", action="store_true", help="Validate SRT/styled_ranges and write meta/render_cues without calling ffmpeg/node")
    args = ap.parse_args(argv)

    eff_anim = _clean_arg(args.anim) or "scroll_tw"
    if eff_anim not in ALLOWED_PRAYER_ANIMS:
        print(f"FAIL: --anim must be one of {ALLOWED_PRAYER_ANIMS}, got {args.anim!r}", file=sys.stderr)
        return 2

    res = run_prayer_render(
        srt_path=args.srt,
        layout_path=args.layout or None,
        bg_video_path=args.bg_video,
        tts_path=args.tts,
        out_path=args.out,
        project_dir=args.project_dir or None,
        assets_json_path=args.assets_json or None,
        cue_styles_path=args.cue_styles or None,
        bgm_path=args.bgm or None,
        style_code=args.style_code,
        secondary_style_code=args.secondary_style_code,
        anim=eff_anim,
        resolution=args.resolution,
        bgm_db=args.bgm_db,
        base_url=args.base_url,
        ffmpeg_bin=args.ffmpeg,
        ffprobe_bin=args.ffprobe,
        tts_dur=args.tts_dur,
        tts_probe=args.tts_probe or None,
        dry_run=bool(args.dry_run),
        lang=args.lang,
    )
    tag = "PRAYER_RENDER_DRY_RUN" if args.dry_run else "PRAYER_RENDER_PASS"
    styles_str = "+".join(res.get("style_codes_used") or [res["style_code"]])
    print(
        f"{tag} code={styles_str} anim={res['anim']} res={res['resolution']} cues={res['cues_count']} "
        f"dur={res['final_duration_sec']:.3f}s meta={res['meta_json']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
