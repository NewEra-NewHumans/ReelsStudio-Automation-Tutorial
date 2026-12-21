#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Final one-pass video/audio/subtitle composition + QC collage + FCP7 XML exporter (W8).

Architecture:
- Pass 1 (single FFmpeg `-filter_complex_script` pass, `-preset veryfast -crf 18`):
  - Preserves native master resolution (e.g. 720x1280 stays 720x1280, zero upscaling).
  - Two-sided frame-bounded zoom (`between(n,s_f,e_f)`, gap frames == `base_scale`) with
    Fusion->image face-pivot Y inversion (`y_img = 1.0 - y_fusion`, default 0.85 -> 0.15),
    headroom protection clamp (`max_top_crop_ratio=0.035`), 2x bicubic dynamic supersampling,
    static identity fast-path, and `verify_size_curve` gates.
  - Template-driven flash `eq` contrast/brightness modulation (`eval=frame`).
  - Top title overlay is permanently disabled (`--title-png` / `--title-sec` ignored).
  - Bottom-right Burmese AI watermark overlay (`assets_catalog/ai_watermark_my.png`).
  - Multi-bus audio mix: `[0:a]` voice (`1.0`), optional looped BGM with `-10dB` base & `+3dB` lift
    during `section_type == "祷告"` or `scripture_cards` (`eval=frame`), plus `adelay`+`volume` SFX,
    mixed via `amix=inputs=N:duration=first:dropout_transition=0:normalize=0[aout]`.
- Pass 2: Burns locked subtitles via W5 `render_subs.render_subtitles(..., mode="burn")`
  (auto-verifies `render_cues.json` == `SRT_LOCKED.sha256`) and enriches `render_cues.json`.
- Step 3 (QC): Verifies `abs(final_frames - master_frames) <= 1`, extracts flash center + cue
  midpoint frames in ONE FFmpeg `select` pass, and composites a 5-column PIL QC collage PNG
  (PIL is imported lazily ONLY inside collage drawing).
- Step 4 (XML): Exports accompanying 7-track DaVinci Resolve FCP7 XML via `build_multitrack_xml`.
"""
from __future__ import annotations

import argparse
import json
import math
import os
if (os.environ.get("REELS_OFFLINE") or "") in ("1","true","yes"):
    os.environ.pop("VN_SUB_BASE_URL", None); os.environ.pop("STUDIO_WORKER_URL", None)  # v0.2.0 离线守卫：字幕云服务停用，用随包样式/字体
import re
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import nullcontext
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
WF_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from build_multitrack_xml import DEFAULT_SFX_CATALOG, build_multitrack, load_sfx_catalog  # noqa: E402
from compile_setting_from_b3 import (  # noqa: E402
    DEFAULT_TEMPLATE_DIR,
    build_size_expression,
    compute_base_scale,
    resolve_pivot,
    verify_size_curve,
)
from render_subs import render_subtitles  # noqa: E402
from rhythm_template import DEFAULT_TEMPLATES_DIR, load_template, resolve_rhythm_config  # noqa: E402
from stage_timer import stage  # noqa: E402
from verify_lock import verify_against_lock  # noqa: E402

DEFAULT_AI_WATERMARK_PNG = WF_ROOT / "assets_catalog" / "ai_watermark_my.png"
AI_WATERMARK_TEXT = "ပုံအားလုံးကို AI ဖြင့် ဖန်တီးထားပါသည်"
DEFAULT_HEADROOM_CLAMP_RATIO = 0.035

DEFAULT_SFX_DB: dict[str, float] = {
    "hit_big": -4.0,
    "ding_list": -5.0,
    "bowl": -6.0,
    "amen_correct": -6.0,
    "page_flip": -7.0,
    "whoosh_soft": -7.0,
    "swish_fast": -8.0,
}


def _find_bin(name: str) -> str:
    found = shutil.which(name)
    return found if found else name


def _detect_ffmpeg_caps(ffmpeg_bin: str) -> tuple[str, list[str]]:
    """Detect filter-complex-file flag (`-/filter_complex` vs `-filter_complex_script`) and passthrough sync flag."""
    fc_flag = "-/filter_complex"
    fps_mode_args = ["-fps_mode", "passthrough"]
    try:
        proc = subprocess.run(
            [ffmpeg_bin, "-hide_banner", "-h", "long"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        help_txt = (proc.stdout or "") + "\n" + (proc.stderr or "")
        if proc.returncode == 0 and help_txt.strip():
            has_fc_script = "-filter_complex_script" in help_txt
            has_slash_opt = "-/opt" in help_txt or "-/filter_complex" in help_txt
            if has_fc_script and not has_slash_opt:
                fc_flag = "-filter_complex_script"
            else:
                fc_flag = "-/filter_complex"

            if "-fps_mode" in help_txt:
                fps_mode_args = ["-fps_mode", "passthrough"]
            elif "-vsync" in help_txt:
                fps_mode_args = ["-vsync", "0"]
    except Exception:
        pass
    return fc_flag, fps_mode_args


def _parse_fps(rate_str: str) -> float:
    s = str(rate_str or "").strip()
    if "/" in s:
        num, den = s.split("/", 1)
        d = float(den)
        if d > 0:
            return float(num) / d
    try:
        v = float(s)
        if v > 0:
            return v
    except ValueError:
        pass
    return 0.0


def probe_video(video_path: Path) -> dict:
    """Probe width, height, FPS, total frames, duration, and audio stream presence via ffprobe."""
    ffprobe = _find_bin("ffprobe")
    cmd = [
        ffprobe,
        "-v", "error",
        "-show_entries",
        "stream=index,codec_type,codec_name,width,height,r_frame_rate,avg_frame_rate,nb_frames,duration",
        "-show_entries", "format=duration",
        "-of", "json",
        str(video_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed on {video_path} (exit {proc.returncode}):\n{proc.stderr}")

    info = json.loads(proc.stdout or "{}")
    streams = info.get("streams") or []
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if v_stream is None:
        raise ValueError(f"No video stream in {video_path}")

    width = int(v_stream.get("width") or 0)
    height = int(v_stream.get("height") or 0)
    avg_fps = _parse_fps(v_stream.get("avg_frame_rate"))
    r_fps = _parse_fps(v_stream.get("r_frame_rate"))
    fps = 0.0
    if 0.0 < avg_fps <= 120.0:
        fps = avg_fps
    elif 0.0 < r_fps <= 120.0:
        fps = r_fps
    dur = float(v_stream.get("duration") or (info.get("format") or {}).get("duration") or 0.0)

    raw_nb = str(v_stream.get("nb_frames") or "").strip()
    if raw_nb.isdigit() and int(raw_nb) > 0:
        frames = int(raw_nb)
    else:
        pkt_proc = subprocess.run(
            [
                ffprobe, "-v", "error", "-select_streams", "v:0",
                "-count_packets", "-show_entries", "stream=nb_read_packets",
                "-of", "json", str(video_path),
            ],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        frames = 0
        if pkt_proc.returncode == 0:
            p_st = (json.loads(pkt_proc.stdout or "{}").get("streams") or [{}])[0]
            if str(p_st.get("nb_read_packets") or "").isdigit():
                frames = int(p_st["nb_read_packets"])
        if frames <= 0 and dur > 0:
            est_fps = fps if fps > 0.0 else 30.0
            frames = max(1, int(round(dur * est_fps)))

    if fps <= 0.0 and frames > 0 and dur > 0.0:
        est = frames / dur
        if 0.0 < est <= 120.0:
            fps = est
    if fps <= 0.0:
        fps = 30.0

    if dur <= 0 and frames > 0 and fps > 0:
        dur = frames / fps

    return {
        "width": width,
        "height": height,
        "fps": round(fps, 4),
        "frames": int(frames),
        "duration_sec": round(dur, 4),
        "has_audio": a_stream is not None,
    }


def _events_overlap(a: dict, b: dict) -> bool:
    return max(a["s_f"], b["s_f"]) <= min(a["e_f"], b["e_f"])


def build_zoom_filter_expr(
    events: list[dict],
    base_scale: float = 1.0,
    total_frames: int = 1800,
    target_w: int = 1080,
    target_h: int = 1920,
) -> str:
    """Build two-sided FFmpeg frame-index zoom expression matching compile_setting_from_b3 semantics."""
    if target_w <= 0 or target_h <= 0:
        raise ValueError(f"Invalid target dimensions: {target_w}x{target_h}")
    eff_base = float(base_scale)
    _, norm_events = build_size_expression(events or [], eff_base)
    verify_size_curve(norm_events, eff_base, max(1, int(total_frames)))

    b = f"{eff_base:.4f}"
    if not norm_events:
        return b

    # Skip pure 1.0 identity intervals only if they do not overlap any other event,
    # keeping frame-by-frame evaluation identical while keeping filter expressions compact.
    active_events: list[dict] = []
    for i, ev in enumerate(norm_events):
        is_const = abs(ev["z1"] - ev["z0"]) < 1e-6 or ev["motion"] in ("静止定帧", "跳切变景")
        is_identity = is_const and abs(ev["z1"] - 1.0) < 1e-6
        if is_identity:
            overlaps_other = any(j != i and _events_overlap(ev, other) for j, other in enumerate(norm_events))
            if not overlaps_other:
                continue
        active_events.append(ev)

    if not active_events:
        return b

    expr = b
    for ev in reversed(active_events):
        s_f = ev["s_f"]
        e_f = ev["e_f"]
        span = ev["span"]
        z0 = ev["z0"]
        z1 = ev["z1"]
        if abs(z1 - z0) < 1e-6 or ev["motion"] in ("静止定帧", "跳切变景"):
            val_expr = f"{b}*{z1:.3f}"
        else:
            delta = z1 - z0
            val_expr = f"{b}*({z0:.3f}+({delta:.4f})*clip((n-{s_f})/{span},0,1))"
        expr = f"if(between(n,{s_f},{e_f}),{val_expr},{expr})"
    return expr


def build_flash_eq_exprs(events: list[dict], tpl: dict | None = None) -> tuple[str, str]:
    """Build (contrast_expr, brightness_expr) for FFmpeg `eq=...:eval=frame` from flash presets."""
    flashes = [ev for ev in (events or []) if ev.get("flash_type") and ev.get("flash_center_f") is not None]
    if not flashes:
        return "1.0", "0.0"

    presets = (tpl or {}).get("flash_presets") or {}
    ordered = sorted(flashes, key=lambda e: int(e["flash_center_f"]))

    c_expr = "1.0"
    b_expr = "0.0"
    for ev in reversed(ordered):
        fc = int(ev["flash_center_f"])
        ftype = str(ev.get("flash_type", ""))
        p = presets.get(ftype)
        if p:
            half = int(p["half_frames"])
            denom = max(1e-6, float(p["denom"]))
            gain_amp = float(p["gain_amp"])
            lift_amp = float(p["lift_amp"])
        else:
            is_gold = "7帧" in ftype
            half = 3 if is_gold else 2
            denom = 3.5 if is_gold else 2.5
            gain_amp = 0.55 if is_gold else 0.45
            lift_amp = 0.16 if is_gold else 0.12
        s_f = fc - half
        e_f = fc + half
        env = f"(1-abs(n-{fc})/{denom})"
        c_expr = f"if(between(n,{s_f},{e_f}),1.0+{gain_amp}*{env},{c_expr})"
        b_expr = f"if(between(n,{s_f},{e_f}),{lift_amp}*{env},{b_expr})"
    return c_expr, b_expr


def build_flash_enable_expr(events: list[dict], tpl: dict | None = None) -> str:
    """Build timeline `enable='between(n,...)+...'` expression covering only active flash frames."""
    flashes = [ev for ev in (events or []) if ev.get("flash_type") and ev.get("flash_center_f") is not None]
    if not flashes:
        return ""

    presets = (tpl or {}).get("flash_presets") or {}
    spans: list[tuple[int, int]] = []
    for ev in sorted(flashes, key=lambda e: int(e["flash_center_f"])):
        fc = int(ev["flash_center_f"])
        ftype = str(ev.get("flash_type", ""))
        p = presets.get(ftype)
        if p:
            half = int(p["half_frames"])
        else:
            half = 3 if "7帧" in ftype else 2
        s_f = max(0, fc - half)
        e_f = max(s_f, fc + half)
        if not spans or s_f > spans[-1][1] + 1:
            spans.append((s_f, e_f))
        else:
            spans[-1] = (spans[-1][0], max(spans[-1][1], e_f))

    return "+".join(f"between(n,{s_f},{e_f})" for s_f, e_f in spans)


def build_bgm_volume_expr(
    master_data: dict,
    base_db: float | None = None,
    lift_db: float = 3.0,
    tpl: dict | None = None,
) -> tuple[str, list[tuple[float, float]]]:
    """Build FFmpeg `volume='...':eval=frame` expression & merged lift intervals."""
    if base_db is None:
        bgm_cfg = (master_data or {}).get("bgm") or {}
        raw_db = bgm_cfg.get("relative_db")
        if raw_db is None:
            raw_db = resolve_rhythm_config(tpl)["bgm"]["relative_db"] if tpl is not None else -10
        db = float(raw_db)
    else:
        db = float(base_db)

    tpl_lift = (((tpl or {}).get("rhythm") or {}).get("bgm") or {}).get("lift_in_prayer_or_card_db")
    eff_lift_db = float(tpl_lift) if (lift_db == 3.0 and tpl_lift is not None) else float(lift_db)

    base_gain = 10.0 ** (db / 20.0)
    lift_gain = 10.0 ** ((db + eff_lift_db) / 20.0)

    raw_intervals: list[tuple[float, float]] = []
    for cue in (master_data or {}).get("cues") or []:
        if cue.get("section_type") == "祷告":
            s = float(cue.get("start_sec", 0.0))
            e = float(cue.get("end_sec", 0.0))
            if e > s:
                raw_intervals.append((s, e))
    for card in (master_data or {}).get("scripture_cards") or []:
        s = float(card.get("start_sec", 0.0))
        e = float(card.get("end_sec", 0.0))
        if e > s:
            raw_intervals.append((s, e))

    if not raw_intervals:
        return f"{base_gain:.6f}", []

    raw_intervals.sort(key=lambda x: (x[0], x[1]))
    merged: list[tuple[float, float]] = []
    for s, e in raw_intervals:
        if not merged or s > merged[-1][1] + 0.002:
            merged.append((round(s, 3), round(e, 3)))
        else:
            merged[-1] = (merged[-1][0], round(max(merged[-1][1], e), 3))

    cond = "+".join(f"between(t,{s:.3f},{e:.3f})" for s, e in merged)
    expr = f"if({cond},{lift_gain:.6f},{base_gain:.6f})"
    return expr, merged


def build_audio_filtergraph(
    master_data: dict,
    fps: float = 30.0,
    bgm_input_idx: int | None = None,
    sfx_entries: list[tuple[int, dict]] | None = None,
    tpl: dict | None = None,
    *,
    base_db: float | None = None,
    lift_db: float | None = None,
    duration_sec: float | None = None,
    voice_input_idx: int = 0,
    voice_trim: tuple[float, float] | None = None,
    bgm_trim: tuple[float, float] | None = None,
) -> tuple[str, str]:
    """Build multi-bus audio filtergraph mixing `[0:a]` voice, looped BGM, and `adelay` SFX."""
    eff_fps = float(fps) if float(fps) > 0 else 30.0
    dur = float(duration_sec) if duration_sec is not None and float(duration_sec) > 0 else 0.0
    if dur <= 0:
        dur = float((master_data or {}).get("total_duration_sec") or 0.0)
    if dur <= 0:
        tf = int((master_data or {}).get("total_frames") or 0)
        if tf > 0:
            dur = tf / eff_fps
    if dur <= 0 and (master_data or {}).get("cues"):
        dur = max(float(c.get("end_sec", 0.0)) for c in master_data["cues"])
    if dur <= 0:
        dur = 60.0

    tpl_sfx_db = (tpl or {}).get("sfx_db_defaults") or {}
    if voice_trim is not None:
        vs, ve = float(voice_trim[0]), float(voice_trim[1])
        voice_chain = (
            f"[{voice_input_idx}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
            f"atrim=start={vs:.6f}:end={ve:.6f},asetpts=PTS-STARTPTS[voice]"
        )
    else:
        voice_chain = f"[{voice_input_idx}:a]aformat=sample_rates=48000:channel_layouts=stereo,asetpts=PTS-STARTPTS[voice]"
    chains: list[str] = [voice_chain]
    mix_inputs: list[str] = ["[voice]"]

    if bgm_input_idx is not None:
        eff_lift_db = (
            float(lift_db)
            if lift_db is not None
            else float(resolve_rhythm_config(tpl)["bgm"]["lift_in_prayer_or_card_db"])
        )
        bgm_vol_expr, _ = build_bgm_volume_expr(
            master_data, base_db=base_db, lift_db=eff_lift_db, tpl=tpl
        )
        if bgm_trim is not None and float(bgm_trim[0]) > 0.0:
            bs, be = float(bgm_trim[0]), float(bgm_trim[1])
            bgm_trim_expr = f"atrim=start={bs:.6f}:end={be:.6f}"
        else:
            bgm_trim_expr = f"atrim=0:{dur:.3f}"
        chains.append(
            f"[{bgm_input_idx}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
            f"aloop=-1:size=2e9,{bgm_trim_expr},asetpts=PTS-STARTPTS,"
            f"volume='{bgm_vol_expr}':eval=frame[bgm]"
        )
        mix_inputs.append("[bgm]")

    for k, (in_idx, ev) in enumerate(sfx_entries or []):
        role = str(ev.get("sfx_role") or "")
        sfx_frame = int(ev.get("sfx_frame") or 0)
        delay_ms = max(0, int(round(sfx_frame * 1000.0 / eff_fps)))
        raw_db = ev.get("sfx_db")
        if raw_db is None:
            raw_db = tpl_sfx_db.get(role)
        if raw_db is None:
            raw_db = DEFAULT_SFX_DB.get(role, -6.0)
        db_val = float(raw_db)
        label = f"[sfx{k}]"
        chains.append(
            f"[{in_idx}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
            f"adelay={delay_ms}|{delay_ms},volume={db_val:g}dB{label}"
        )
        mix_inputs.append(label)

    out_pad = "[aout]"
    chains.append(
        f"{''.join(mix_inputs)}amix=inputs={len(mix_inputs)}:duration=first:"
        f"dropout_transition=0:normalize=0{out_pad}"
    )
    return ";".join(chains), out_pad


def build_pass1_filtergraph(
    *,
    zoom_expr: str,
    contrast_expr: str,
    brightness_expr: str,
    px: float,
    py_img: float,
    audio_fg: str,
    target_w: int = 1080,
    target_h: int = 1920,
    title_input_idx: int | None = None,
    title_sec: float = 0.0,
    zoom_ss: int = 2,
    fps: float = 24.0,
    trim_frames: tuple[int, int] | None = None,
    max_top_crop_ratio: float = DEFAULT_HEADROOM_CLAMP_RATIO,
    watermark_input_idx: int | None = None,
    src_w: int = 0,
    src_h: int = 0,
    base_scale: float = 1.0,
    flash_enable_expr: str = "",
) -> str:
    """Assemble full Pass 1 `-filter_complex_script` graph combining video FX, optional V4 title PNG, optional AI watermark, and audio mix."""
    # Note: FFmpeg `vf_crop` initializes `iw`/`ih` once at `config_input`, so computing zoomed
    # dimensions via `zoom_expr` inside `x`/`y` preserves exact pivot centering on dynamic zoom frames.
    # Anti-jitter: scale/crop quantize to even whole pixels (trunc() + integer crop offsets), which
    # causes slow zoom ramps to step ~2px every few frames. Supersample dynamic zoom by `zoom_ss`
    # (default 2x) and downscale with bicubic; static identity zoom skips the zoom scale/crop pair.
    eff_fps = float(fps) if float(fps) > 0 else 24.0
    has_dynamic_zoom = bool(re.search(r"\bn\b", str(zoom_expr)))
    is_static_identity = False
    if not has_dynamic_zoom:
        try:
            is_static_identity = abs(float(str(zoom_expr).strip()) - 1.0) < 1e-6
        except ValueError:
            is_static_identity = False

    eff_ss = max(1, int(zoom_ss)) if has_dynamic_zoom else 1
    ss_w, ss_h = target_w * eff_ss, target_h * eff_ss
    zoomed_w = f"trunc({ss_w}*({zoom_expr})/2)*2"
    zoomed_h = f"trunc({ss_h}*({zoom_expr})/2)*2"
    crop_x = f"({zoomed_w}-{ss_w})*{px:.6f}"
    eff_max_top_ratio = float(max_top_crop_ratio) if max_top_crop_ratio is not None else 0.0
    if eff_max_top_ratio > 0:
        crop_y = f"min(({zoomed_h}-{ss_h})*{py_img:.6f},{ss_h}*{eff_max_top_ratio:.6f})"
    else:
        crop_y = f"({zoomed_h}-{ss_h})*{py_img:.6f}"

    if trim_frames is not None:
        sf, ef = int(trim_frames[0]), int(trim_frames[1])
        v_src = f"[0:v]trim=start_frame={sf}:end_frame={ef},setpts=N/{eff_fps:.6f}/TB"
    else:
        v_src = f"[0:v]setpts=N/{eff_fps:.6f}/TB"

    skip_prescale = (
        int(src_w) > 0
        and int(src_h) > 0
        and int(src_w) == int(target_w)
        and int(src_h) == int(target_h)
        and abs(float(base_scale) - 1.0) < 1e-6
    )
    if skip_prescale:
        v_steps = [v_src]
    else:
        v_steps = [
            f"{v_src},scale={target_w}:{target_h}:force_original_aspect_ratio=increase",
            f"crop={target_w}:{target_h}",
        ]
    if not is_static_identity:
        v_steps.extend([
            f"scale=w='{zoomed_w}':h='{zoomed_h}':eval=frame",
            f"crop=w={ss_w}:h={ss_h}:x='{crop_x}':y='{crop_y}'",
        ])
        if eff_ss > 1:
            v_steps.append(f"scale={target_w}:{target_h}:flags=bicubic")
    if contrast_expr != "1.0" or brightness_expr != "0.0":
        eff_flash_enable = str(flash_enable_expr or "").strip()
        if not eff_flash_enable:
            found_spans = list(dict.fromkeys(re.findall(r"between\(n,-?\d+,-?\d+\)", f"{contrast_expr} {brightness_expr}")))
            eff_flash_enable = "+".join(found_spans)
        if eff_flash_enable:
            v_steps.append(
                f"eq=contrast='{contrast_expr}':brightness='{brightness_expr}':eval=frame:enable='{eff_flash_enable}'"
            )
        else:
            v_steps.append(f"eq=contrast='{contrast_expr}':brightness='{brightness_expr}':eval=frame")

    if title_input_idx is not None or watermark_input_idx is not None:
        v_segs = [f"{','.join(v_steps)}[vfx]"]
        cur_pad = "[vfx]"
        if title_input_idx is not None:
            show_sec = float(title_sec) if (title_sec is not None and float(title_sec) > 0) else 4.0
            v_segs.append(
                f"[{title_input_idx}:v]scale=w='max(2,trunc(min(iw*{target_w}/1080,{target_w})/2)*2)':h=-2[vtitle]"
            )
            has_wm = watermark_input_idx is not None
            next_pad = "[vtitled]" if has_wm else "[vout]"
            tail_fx = "" if has_wm else ",setsar=1,format=yuv420p"
            v_segs.append(
                f"{cur_pad}[vtitle]overlay=x='(W-w)/2':y='if(gte(h,H*0.6),(H-h)/2,round(H*0.04))':"
                f"enable='between(t,0,{show_sec:.4f})':format=auto{tail_fx}{next_pad}"
            )
            cur_pad = next_pad
        if watermark_input_idx is not None:
            mx = max(8, round(18 * target_w / 1080))
            my = max(8, round(14 * target_h / 1920))
            v_segs.append(f"[{watermark_input_idx}:v]scale=w='max(2,trunc(iw*{target_w}/1080/2)*2)':h=-1[wm]")
            v_segs.append(f"{cur_pad}[wm]overlay=W-w-{mx}:H-h-{my}:format=auto,setsar=1,format=yuv420p[vout]")
        v_fg = ";".join(v_segs)
    else:
        v_steps.extend(["setsar=1", "format=yuv420p"])
        v_fg = f"{','.join(v_steps)}[vout]"

    return f"{v_fg};{audio_fg}"


def _resolve_title_png_path(
    title_arg: str | Path | None,
    master_data: dict,
    master_json_path: Path,
    project_dir: str | Path | None = None,
    media_dir: str = "",
) -> Path | None:
    raw_explicit = str(title_arg or "").strip()
    master_title = (master_data or {}).get("title") or {}
    raw_master = str(master_title.get("png") or master_title.get("file") or "").strip()
    raw = raw_explicit or raw_master
    if not raw:
        return None

    cand = Path(raw)
    if cand.is_file():
        return cand.resolve()

    search_roots: list[Path] = []
    if project_dir:
        search_roots.append(Path(project_dir).resolve())
    m_proj = master_json_path.parent.parent
    if m_proj not in search_roots:
        search_roots.append(m_proj)
    if media_dir:
        med_p = Path(media_dir)
        if med_p not in search_roots:
            search_roots.append(med_p)

    name_only = cand.name
    rel_cands: list[Path] = [master_json_path.parent / raw]
    for root in search_roots:
        rel_cands.extend([
            root / raw,
            root / name_only,
            root / "00_原片" / raw,
            root / "00_原片" / name_only,
            root / "05_C素材" / name_only,
            root / "05_C素材" / "标题" / name_only,
        ])
    for rc in rel_cands:
        if rc.is_file():
            return rc.resolve()

    if raw_explicit:
        raise FileNotFoundError(f"Title PNG not found: {raw_explicit}")
    return None


def _resolve_bgm_path(bgm_arg: str | Path | None, master_data: dict, master_json_path: Path) -> Path | None:
    if bgm_arg:
        p = Path(bgm_arg).resolve()
        if not p.is_file():
            raise FileNotFoundError(f"BGM file not found: {p}")
        return p

    track_raw = str(((master_data or {}).get("bgm") or {}).get("track_path") or "").strip()
    if not track_raw:
        return None
    cand = Path(track_raw)
    if cand.is_file():
        return cand.resolve()
    rel_cand = (master_json_path.parent / track_raw)
    if rel_cand.is_file():
        return rel_cand.resolve()
    proj_bgm_cand = master_json_path.parent.parent / "05_C素材" / "配乐" / Path(track_raw).name
    if proj_bgm_cand.is_file():
        return proj_bgm_cand.resolve()
    lib_cand = WF_ROOT.parent / "音乐库" / track_raw
    if lib_cand.is_file():
        return lib_cand.resolve()
    return None


def _resolve_sfx_items(
    master_data: dict,
    sfx_dir: str | Path | None,
    catalog_roles: dict,
    master_json_path: Path,
) -> tuple[list[tuple[Path, dict]], dict[str, str]]:
    sd = Path(sfx_dir).resolve() if sfx_dir else None
    auto_sfx_dirs = (
        []
        if sd is not None
        else [
            d.resolve()
            for d in (master_json_path.parent.parent / "05_C素材" / "音效", WF_ROOT.parent / "音效库")
            if d.is_dir()
        ]
    )
    search_dirs = [sd] if sd is not None else auto_sfx_dirs
    resolved: list[tuple[Path, dict]] = []
    xml_sfx_map: dict[str, str] = {}

    events = [
        ev for ev in (master_data or {}).get("fx_events") or []
        if ev.get("sfx_role") and ev.get("sfx_frame") is not None
    ]
    events.sort(key=lambda e: int(e["sfx_frame"]))

    for ev in events:
        role = str(ev["sfx_role"])
        raw_file = str(ev.get("sfx_file") or "").strip()
        spec = catalog_roles.get(role) or {}
        found: Path | None = None

        candidates: list[Path] = []
        if raw_file:
            rf = Path(raw_file)
            if rf.is_absolute():
                candidates.append(rf)
            else:
                for d in search_dirs:
                    candidates.append(d / rf)
                    candidates.append(d / rf.name)
                candidates.append(master_json_path.parent / rf)

        for d in search_dirs:
            if spec.get("rel_path"):
                candidates.append(d / str(spec["rel_path"]))
            if spec.get("filename"):
                candidates.append(d / str(spec["filename"]))
            candidates.append(d / f"{role}.wav")
            candidates.append(d / f"{role}.mp3")
        if sd is None and spec.get("full_path"):
            candidates.append(Path(str(spec["full_path"])))

        for c in candidates:
            if c.is_file():
                found = c.resolve()
                break

        if found is None:
            if sd:
                raise FileNotFoundError(
                    f"SFX file for role={role!r} ({raw_file!r}) not found under --sfx-dir {sd}"
                )
            print(f"WARNING: Skipping SFX role={role!r} ({raw_file!r}): file not found on disk", file=sys.stderr)
            continue

        resolved.append((found, ev))
        xml_sfx_map.setdefault(role, str(found))

    return resolved, xml_sfx_map


def collect_qc_targets(master_data: dict, final_frames: int, fps: int = 30) -> list[tuple[int, str]]:
    """Collect deduplicated sorted frame indices + tags for all flash centers and cue midpoints."""
    max_f = max(0, int(final_frames) - 1)
    tags_by_frame: dict[int, list[str]] = {}

    for ev in (master_data or {}).get("fx_events") or []:
        if ev.get("flash_type") and ev.get("flash_center_f") is not None:
            f_idx = max(0, min(max_f, int(ev["flash_center_f"])))
            tags_by_frame.setdefault(f_idx, []).append("FLASH")

    for i, c in enumerate((master_data or {}).get("cues") or [], 1):
        s_f = int(c["start_f"]) if "start_f" in c else int(round(float(c.get("start_sec", 0.0)) * fps))
        e_f = int(c["end_f"]) if "end_f" in c else int(round(float(c.get("end_sec", 0.0)) * fps))
        mid_f = max(0, min(max_f, int(round((s_f + e_f) / 2.0))))
        cue_id = int(c.get("index") or i)
        tags_by_frame.setdefault(mid_f, []).append(f"C{cue_id:02d}")

    if not tags_by_frame:
        for f_idx in sorted({0, max_f // 2, max_f}):
            tags_by_frame[f_idx] = ["SAMPLE"]

    return [(f_idx, "+".join(tags_by_frame[f_idx])) for f_idx in sorted(tags_by_frame)]


def build_qc_select_expr(frame_indices: list[int]) -> str:
    """Build a balanced binary-tree `select` expression so FFmpeg AST depth stays O(log N)."""
    if not frame_indices:
        return "0"
    if len(frame_indices) == 1:
        return f"eq(n,{int(frame_indices[0])})"
    mid = len(frame_indices) // 2
    left = build_qc_select_expr(frame_indices[:mid])
    right = build_qc_select_expr(frame_indices[mid:])
    return f"({left}+{right})"


def build_qc_extract_vf(
    frame_indices: list[int],
    *,
    tile_w: int = 270,
    tile_h: int = 480,
) -> str:
    """Build single-pass FFmpeg `-vf` filtergraph combining balanced `select` and QC tile scaling."""
    select_expr = build_qc_select_expr(frame_indices)
    return f"select='{select_expr}',scale={int(tile_w)}:{int(tile_h)}:flags=lanczos"


def _run_qc_ffmpeg(
    ffmpeg_bin: str,
    video_path: Path,
    filter_args: list[str],
    fps_mode_args: list[str],
    out_pattern: str,
) -> subprocess.CompletedProcess[str]:
    """Execute QC frame extraction FFmpeg command with passthrough flag fallback."""
    def _run_with(sync_args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-v", "error",
                "-i", str(video_path),
                *filter_args,
                *sync_args,
                out_pattern,
            ],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )

    proc = _run_with(fps_mode_args)
    if proc.returncode != 0 and "Unrecognized option" in (proc.stderr or ""):
        alt_sync = ["-vsync", "0"] if fps_mode_args[0] == "-fps_mode" else ["-fps_mode", "passthrough"]
        proc = _run_with(alt_sync)
    return proc


def _extract_qc_frames(
    ffmpeg_bin: str,
    video_path: Path,
    targets: list[tuple[int, str]],
    frames_dir: Path,
    fps_mode_args: list[str],
    *,
    tile_w: int = 270,
    tile_h: int = 480,
    chunk_size: int = 25,
) -> list[Path]:
    """Extract QC frames in one balanced-tree pass, falling back to chunked extraction if FFmpeg rejects."""
    frames_dir.mkdir(parents=True, exist_ok=True)
    if not targets:
        return []

    indices = [int(f_idx) for f_idx, _ in targets]
    vf_str = build_qc_extract_vf(indices, tile_w=tile_w, tile_h=tile_h)
    if len(vf_str) > 3000:
        vf_script_p = frames_dir / "qc_vf_script.txt"
        vf_script_p.write_text(vf_str, encoding="utf-8")
        filter_args = ["-filter_script:v", str(vf_script_p)]
    else:
        filter_args = ["-vf", vf_str]

    single_proc = _run_qc_ffmpeg(
        ffmpeg_bin,
        video_path,
        filter_args,
        fps_mode_args,
        str(frames_dir / "qc_%04d.png"),
    )
    extracted = sorted(frames_dir.glob("qc_*.png"))
    if single_proc.returncode == 0 and len(extracted) == len(targets):
        return extracted

    for leftover in extracted:
        leftover.unlink(missing_ok=True)

    eff_chunk = max(1, int(chunk_size))
    for chunk_i in range(0, len(indices), eff_chunk):
        chunk_idx = indices[chunk_i:chunk_i + eff_chunk]
        chunk_vf = build_qc_extract_vf(chunk_idx, tile_w=tile_w, tile_h=tile_h)
        out_pat = str(frames_dir / f"qc_c{chunk_i // eff_chunk:02d}_%04d.png")
        c_proc = _run_qc_ffmpeg(ffmpeg_bin, video_path, ["-vf", chunk_vf], fps_mode_args, out_pat)
        if c_proc.returncode != 0:
            raise RuntimeError(f"QC frame extraction failed (exit {c_proc.returncode}):\n{c_proc.stderr}")

    extracted = sorted(frames_dir.glob("qc_c*_*.png"))
    if len(extracted) != len(targets):
        raise RuntimeError(
            f"QC extracted {len(extracted)} frames != expected {len(targets)} target frames"
        )
    return extracted


def build_qc_collage(
    frame_items: list[tuple[int, str, Path]],
    collage_out: Path,
    *,
    cols: int = 5,
    title: str = "",
) -> Path:
    """Composite extracted QC frames into a labeled 5-column PIL grid PNG (lazy PIL import)."""
    from PIL import Image, ImageDraw, ImageFont

    if not frame_items:
        raise ValueError("Cannot build QC collage with zero extracted frames")

    tile_w, tile_h = 270, 480
    label_h = 34
    pad = 12
    header_h = 52
    cols = max(1, int(cols))
    rows = math.ceil(len(frame_items) / cols)

    canvas_w = cols * tile_w + (cols + 1) * pad
    canvas_h = header_h + rows * (tile_h + label_h) + (rows + 1) * pad
    canvas = Image.new("RGB", (canvas_w, canvas_h), (18, 22, 30))
    draw = ImageDraw.Draw(canvas)

    try:
        header_font = ImageFont.load_default(size=20)
        label_font = ImageFont.load_default(size=15)
    except TypeError:
        header_font = ImageFont.load_default()
        label_font = ImageFont.load_default()

    resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS", Image.LANCZOS)
    safe_title = " ".join("".join(ch for ch in title if 0x20 <= ord(ch) <= 0x7E).replace("()", "").split()).strip(" ()|")
    header_txt = f"QC COLLAGE | {safe_title} | tiles={len(frame_items)} ({cols} cols)" if safe_title else f"QC COLLAGE | tiles={len(frame_items)} ({cols} cols)"
    draw.rectangle([0, 0, canvas_w, header_h], fill=(28, 34, 46))
    draw.text((pad, 14), header_txt, fill=(242, 245, 250), font=header_font)

    for idx, (f_idx, tag, img_path) in enumerate(frame_items):
        r = idx // cols
        c = idx % cols
        x0 = pad + c * (tile_w + pad)
        y0 = header_h + pad + r * (tile_h + label_h + pad)

        with Image.open(img_path) as im:
            rgb = im.convert("RGB")
            thumb = rgb if rgb.size == (tile_w, tile_h) else rgb.resize((tile_w, tile_h), resample)
        canvas.paste(thumb, (x0, y0))

        is_flash = "FLASH" in tag
        border_col = (255, 204, 64) if is_flash else (66, 78, 100)
        draw.rectangle([x0, y0, x0 + tile_w - 1, y0 + tile_h - 1], outline=border_col, width=3 if is_flash else 1)

        ly0 = y0 + tile_h
        draw.rectangle([x0, ly0, x0 + tile_w - 1, ly0 + label_h - 1], fill=(32, 38, 52))
        txt_col = (255, 214, 102) if is_flash else (225, 232, 244)
        draw.text((x0 + 8, ly0 + 8), f"F{f_idx:04d} | {tag}"[:32], fill=txt_col, font=label_font)

    out_p = Path(collage_out).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_p, format="PNG")
    return out_p


def parse_segment_arg(segment: str | None, *, max_dur_sec: float | None = None) -> tuple[float, float] | None:
    """Parse optional `--segment START:END` seconds slice (e.g. '0:20') into (start_sec, end_sec)."""
    raw = str(segment or "").strip()
    if not raw:
        return None
    parts = raw.split(":")
    if len(parts) != 2:
        raise ValueError(f"Invalid --segment {segment!r}; expected START:END in seconds (e.g. 0:20)")
    try:
        start_sec = float(parts[0].strip())
        end_sec = float(parts[1].strip())
    except ValueError as exc:
        raise ValueError(f"Invalid --segment {segment!r}; START and END must be numeric seconds") from exc
    if start_sec < 0.0 or end_sec <= start_sec:
        raise ValueError(f"Invalid --segment {segment!r}; require 0 <= START < END")
    if max_dur_sec is not None and max_dur_sec > 0.0:
        if start_sec >= max_dur_sec:
            raise ValueError(
                f"Segment start {start_sec:.3f}s >= master duration {max_dur_sec:.3f}s"
            )
        end_sec = min(end_sec, max_dur_sec)
        if end_sec <= start_sec:
            raise ValueError(f"Segment [{start_sec:.3f}, {end_sec:.3f}] is empty")
    return start_sec, end_sec


def _slice_master_for_segment(
    master_data: dict,
    seg_start: float,
    seg_end: float,
    start_f: int,
    end_f: int,
    fps: float,
) -> dict:
    """Shift cues, FX events, and scripture cards into preview-segment-relative timeline [0, seg_dur]."""
    seg_frames = max(1, int(end_f - start_f))
    seg_dur = seg_frames / max(1e-6, float(fps))

    sliced_cues: list[dict] = []
    for c in (master_data or {}).get("cues") or []:
        cs = float(c.get("start_sec", 0.0))
        ce = float(c.get("end_sec", 0.0))
        if ce <= seg_start or cs >= seg_end:
            continue
        ns = max(0.0, cs - seg_start)
        ne = min(seg_dur, ce - seg_start)
        if ne <= ns:
            continue
        c_sf = int(c["start_f"]) if "start_f" in c else int(round(cs * fps))
        c_ef = int(c["end_f"]) if "end_f" in c else int(round(ce * fps))
        sliced_cues.append({
            **c,
            "start_sec": round(ns, 4),
            "end_sec": round(ne, 4),
            "start_f": max(0, c_sf - start_f),
            "end_f": min(seg_frames, max(1, c_ef - start_f)),
        })

    sliced_cards: list[dict] = []
    for card in (master_data or {}).get("scripture_cards") or []:
        cs = float(card.get("start_sec", 0.0))
        ce = float(card.get("end_sec", 0.0))
        if ce <= seg_start or cs >= seg_end:
            continue
        ns = max(0.0, cs - seg_start)
        ne = min(seg_dur, ce - seg_start)
        if ne > ns:
            sliced_cards.append({**card, "start_sec": round(ns, 4), "end_sec": round(ne, 4)})

    sliced_events: list[dict] = []
    for ev in (master_data or {}).get("fx_events") or []:
        ev_s = int(ev.get("start_f", 0))
        ev_e = int(ev.get("end_f", 0))
        if ev_e <= start_f or ev_s >= end_f:
            continue
        new_ev = dict(ev)
        new_ev["start_f"] = max(0, ev_s - start_f)
        new_ev["end_f"] = min(seg_frames, max(new_ev["start_f"] + 1, ev_e - start_f))
        if ev.get("flash_center_f") is not None:
            rel_fc = int(ev["flash_center_f"]) - start_f
            if 0 <= rel_fc < seg_frames:
                new_ev["flash_center_f"] = rel_fc
            else:
                new_ev["flash_type"] = None
                new_ev["flash_center_f"] = None
        if ev.get("sfx_frame") is not None:
            rel_sfx = int(ev["sfx_frame"]) - start_f
            if 0 <= rel_sfx < seg_frames:
                new_ev["sfx_frame"] = rel_sfx
            else:
                new_ev["sfx_role"] = None
                new_ev["sfx_file"] = None
                new_ev["sfx_frame"] = None
        sliced_events.append(new_ev)

    return {
        **master_data,
        "total_frames": seg_frames,
        "total_duration_sec": round(seg_dur, 4),
        "cues": sliced_cues,
        "scripture_cards": sliced_cards,
        "fx_events": sliced_events,
    }


def _build_segment_locked_dir(
    locked_dir_p: Path,
    seg_lock_dir: Path,
    seg_start: float,
    seg_end: float,
    fps_int: int,
) -> Path | None:
    """Create a temporary shifted locked SRT dir for non-zero --segment start; returns None if empty."""
    from srt_lock import lock_srt, ms_to_tc

    sha_data = json.loads((locked_dir_p / "SRT_LOCKED.sha256").read_text(encoding="utf-8"))
    start_ms_off = int(round(seg_start * 1000.0))
    dur_ms = max(1, int(round((seg_end - seg_start) * 1000.0)))
    blocks: list[str] = []
    idx = 0
    for c in sha_data.get("cues") or []:
        cs_ms = int(round(float(c["start_sec"]) * 1000.0))
        ce_ms = int(round(float(c["end_sec"]) * 1000.0))
        if ce_ms <= start_ms_off or cs_ms >= start_ms_off + dur_ms:
            continue
        ns = max(0, cs_ms - start_ms_off)
        ne = min(dur_ms, ce_ms - start_ms_off)
        if ne <= ns:
            continue
        idx += 1
        blocks.append(f"{idx}\r\n{ms_to_tc(ns)} --> {ms_to_tc(ne)}\r\n{c['text']}")
    if not blocks:
        return None
    seg_lock_dir.mkdir(parents=True, exist_ok=True)
    raw_srt = seg_lock_dir / "_seg_raw.srt"
    raw_srt.write_bytes(("\ufeff" + "\r\n\r\n".join(blocks) + "\r\n").encode("utf-8"))
    lock_srt(raw_srt, seg_lock_dir, fps=fps_int, max_chars=0)
    return seg_lock_dir


def compose_final(
    *,
    master_video: str | Path,
    master_path: str | Path,
    locked_dir: str | Path,
    keeps_path: str | Path,
    out_mp4: str | Path,
    code: str = "",
    bgm_path: str | Path | None = None,
    sfx_dir: str | Path | None = None,
    title_png: str | Path | None = None,
    title_sec: float = 0.0,
    template_id: str = "",
    template_dir: str | Path | None = None,
    source_size: str = "",
    base_scale: float | None = None,
    pivot_space: str | None = None,
    allow_low_pivot: bool = False,
    xml_out: str | Path | None = None,
    media_dir: str = "",
    collage_out: str | Path | None = None,
    project_dir: str | Path | None = None,
    offline: bool = False,
    base_url: str | None = None,
    keep_intermediate: bool = False,
    zoom_ss: int = 2,
    segment: str = "",
    ai_watermark: bool | None = None,
    ai_watermark_png: str | Path | None = None,
    max_top_crop_ratio: float = DEFAULT_HEADROOM_CLAMP_RATIO,
    lang: str = "",
) -> dict:
    t0 = time.perf_counter()

    master_video_p = Path(master_video).resolve()
    master_json_p = Path(master_path).resolve()
    locked_dir_p = Path(locked_dir).resolve()
    keeps_p = Path(keeps_path).resolve()
    out_p = Path(out_mp4).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)

    for req_path, label in (
        (master_video_p, "master video"),
        (master_json_p, "master JSON"),
        (keeps_p, "keeps.json"),
    ):
        if not req_path.is_file():
            raise FileNotFoundError(f"Missing {label}: {req_path}")

    ok_lock, lock_errs = verify_against_lock(locked_dir_p, locked_dir_p / "SRT_LOCKED.srt")
    if not ok_lock:
        raise RuntimeError("Lock pre-check failed: " + "; ".join(lock_errs))

    master_data = json.loads(master_json_p.read_text(encoding="utf-8"))
    keeps_data = json.loads(keeps_p.read_text(encoding="utf-8"))

    raw_lang = str(lang or master_data.get("lang") or os.environ.get("REELS_LANG") or "my").strip().lower()
    eff_lang = "tl" if raw_lang in ("tl", "fil", "tl-ph", "fil-ph", "tagalog", "filipino") else (raw_lang or "my")
    eff_ai_watermark = False
    eff_base_url = str(
        base_url
        or os.environ.get("STUDIO_WORKER_URL")
        or os.environ.get("VN_SUB_BASE_URL")
        or ("https://tl-subtitle-cloud.wheeler2026.workers.dev" if eff_lang == "tl" and (os.environ.get("REELS_OFFLINE") or "") not in ("1","true","yes") else "")
    ).strip() or None

    eff_code = (code or master_data.get("main_s_code") or "").strip()
    if not eff_code:
        raise ValueError("Subtitle style code (--code or master['main_s_code']) is required")
    if eff_lang == "tl" and eff_code.upper().startswith("E-"):
        raise ValueError(f"E-* element codes are disabled for tl subtitle library (got {eff_code})")

    probed = probe_video(master_video_p)
    master_frames = int(probed["frames"])
    if master_frames <= 0:
        raise RuntimeError(f"Master video has 0 frames: {master_video_p}")
    nominal_fps = float(
        keeps_data.get("fps")
        or master_data.get("fps")
        or (probed["fps"] if 0 < probed["fps"] <= 120 else 0)
        or 24
    )
    probed_dur_sec = float(probed["duration_sec"] or 0.0)
    if probed_dur_sec > 0.0:
        eff_rate = master_frames / probed_dur_sec
        content_fps = eff_rate if 1.0 <= eff_rate <= 120.0 else nominal_fps
    else:
        content_fps = nominal_fps
    fps_int = max(1, int(round(keeps_data.get("fps") or master_data.get("fps") or content_fps)))
    master_dur_sec = probed_dur_sec if probed_dur_sec > 0.0 else (master_frames / content_fps)

    # Preserve native master resolution (never upscale 720x1280 to 1080x1920!)
    src_w = int(probed.get("width") or 0)
    src_h = int(probed.get("height") or 0)
    target_w = src_w if src_w > 0 else int(master_data.get("width") or 1080)
    target_h = src_h if src_h > 0 else int(master_data.get("height") or 1920)

    eff_tpl_dir = Path(template_dir).resolve() if template_dir else DEFAULT_TEMPLATES_DIR
    explicit_tpl_id = str(template_id or "").strip()
    eff_tpl_id = explicit_tpl_id or str(master_data.get("template_id") or "").strip() or "R-001"
    tpl = load_template(eff_tpl_id, eff_tpl_dir, required=bool(explicit_tpl_id))
    rcfg = resolve_rhythm_config(tpl)

    eff_lift_db = float(rcfg["bgm"]["lift_in_prayer_or_card_db"])
    tpl_bgm_db = (((tpl or {}).get("rhythm") or {}).get("bgm") or {}).get("relative_db")
    eff_bgm_db = (
        float(rcfg["bgm"]["relative_db"])
        if (explicit_tpl_id and tpl is not None and tpl_bgm_db is not None)
        else None
    )

    seg_bounds = parse_segment_arg(segment, max_dur_sec=master_dur_sec)
    is_preview = seg_bounds is not None
    if seg_bounds is not None:
        seg_start, seg_end = seg_bounds
        start_frame_offset = max(0, int(round(seg_start * content_fps)))
        end_frame_offset = min(
            master_frames,
            max(start_frame_offset + 1, int(round(seg_end * content_fps))),
        )
        expected_frames = max(1, end_frame_offset - start_frame_offset)
        expected_dur_sec = expected_frames / content_fps
        eff_master_data = _slice_master_for_segment(
            master_data, seg_start, seg_end, start_frame_offset, end_frame_offset, content_fps
        )
        trim_frames = (start_frame_offset, end_frame_offset)
        voice_trim = (seg_start, seg_start + expected_dur_sec) if probed["has_audio"] else None
        bgm_trim = (seg_start, seg_start + expected_dur_sec) if seg_start > 0.0 else None
    else:
        seg_start, seg_end = 0.0, master_dur_sec
        start_frame_offset = 0
        end_frame_offset = master_frames
        expected_frames = master_frames
        expected_dur_sec = master_dur_sec
        eff_master_data = master_data
        trim_frames = None
        voice_trim = None
        bgm_trim = None

    if source_size:
        eff_source_size = source_size
    elif src_w > 0 and src_h > 0:
        eff_source_size = f"{src_w}x{src_h}"
    else:
        eff_source_size = str(master_data.get("source_size") or "")
    eff_base_scale = compute_base_scale(
        eff_source_size,
        base_scale if base_scale is not None else master_data.get("base_scale"),
        target_w=target_w,
        target_h=target_h,
    )
    pivot = master_data.get("face_pivot") or {"x": 0.5, "y": 0.85}
    eff_pivot_space = pivot_space or str(master_data.get("pivot_space") or "fusion")
    raw_px = float(pivot.get("x", 0.5))
    raw_py = float(pivot.get("y", 0.85))
    if eff_pivot_space == "fusion" and 0.45 <= raw_py < 0.78 and not allow_low_pivot:
        raw_py = 0.85
    px, py_fusion = resolve_pivot(
        raw_px,
        raw_py,
        eff_pivot_space,
        allow_low_pivot=allow_low_pivot,
    )
    py_img = round(1.0 - py_fusion, 6)

    events = eff_master_data.get("fx_events") or []
    zoom_expr = build_zoom_filter_expr(
        events,
        base_scale=eff_base_scale,
        total_frames=expected_frames,
        target_w=target_w,
        target_h=target_h,
    )
    c_expr, b_expr = build_flash_eq_exprs(events, tpl=tpl)
    flash_enable_expr = build_flash_enable_expr(events, tpl=tpl)

    wm_png_p: Path | None = None
    if eff_ai_watermark:
        if ai_watermark_png:
            cand_wm = Path(ai_watermark_png).resolve()
            if not cand_wm.is_file():
                raise FileNotFoundError(f"AI watermark PNG not found: {cand_wm}")
            wm_png_p = cand_wm
        elif DEFAULT_AI_WATERMARK_PNG.is_file():
            wm_png_p = DEFAULT_AI_WATERMARK_PNG.resolve()
        else:
            print(
                f"WARNING: Default AI watermark PNG not found ({DEFAULT_AI_WATERMARK_PNG}); skipping watermark overlay",
                file=sys.stderr,
            )

    title_png_p = _resolve_title_png_path(
        title_png,
        master_data,
        master_json_p,
        project_dir=project_dir,
        media_dir=media_dir,
    )
    if title_png_p is not None:
        master_title_sec = float(((master_data or {}).get("title") or {}).get("show_end_sec") or 0.0)
        if title_sec is not None and float(title_sec) > 0:
            eff_title_sec = float(title_sec)
        elif master_title_sec > 0:
            eff_title_sec = master_title_sec
        else:
            eff_title_sec = 4.0
    else:
        eff_title_sec = 0.0

    eff_bgm_p = _resolve_bgm_path(bgm_path, master_data, master_json_p)
    catalog_roles = load_sfx_catalog(DEFAULT_SFX_CATALOG)
    sfx_items, xml_sfx_map = _resolve_sfx_items(eff_master_data, sfx_dir, catalog_roles, master_json_p)

    if xml_out:
        xml_out_p = Path(xml_out).resolve()
    elif is_preview:
        xml_out_p = out_p.parent / f"{out_p.stem}_preview_多轨时间线.xml"
    else:
        xml_out_p = out_p.parent / f"{out_p.stem}_多轨时间线.xml"
    collage_out_p = Path(collage_out).resolve() if collage_out else (out_p.parent / "质检拼图.png")

    ffmpeg_bin = _find_bin("ffmpeg")
    fc_flag, fps_mode_args = _detect_ffmpeg_caps(ffmpeg_bin)

    def _stage_ctx(name: str):
        return stage(name, project_dir) if project_dir else nullcontext()

    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        inter_mp4 = (
            (out_p.parent / f"{out_p.stem}_fx_intermediate.mp4")
            if keep_intermediate
            else (td / "pass1_fx_audio.mp4")
        )
        fc_script_p = (
            (out_p.parent / f"{out_p.stem}_filter_complex.txt")
            if keep_intermediate
            else (td / "pass1_filter_complex.txt")
        )

        # Pass 1: Video FX + optional AI watermark PNG + multi-bus audio mix in one FFmpeg invocation
        with _stage_ctx("COMPOSE_VIDEO_AUDIO"):
            color_tag_args: list[str] = [
                "-color_primaries", "bt709",
                "-color_trc", "iec61966-2-1",
                "-colorspace", "smpte170m",
                "-color_range", "tv",
            ]
            if is_preview:
                ff_inputs: list[str] = [*color_tag_args, "-t", f"{seg_end + 0.5:.6f}", "-i", str(master_video_p)]
            else:
                ff_inputs = [*color_tag_args, "-i", str(master_video_p)]
            next_idx = 1

            if probed["has_audio"]:
                voice_idx = 0
            else:
                ff_inputs.extend(["-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={expected_dur_sec:.6f}"])
                voice_idx = next_idx
                next_idx += 1

            title_idx: int | None = None
            pass1_title_sec = 0.0
            if title_png_p is not None and eff_title_sec > 0:
                rem_title_sec = max(0.0, eff_title_sec - (seg_start if is_preview else 0.0))
                if rem_title_sec > 0.0:
                    ff_inputs.extend(["-i", str(title_png_p)])
                    title_idx = next_idx
                    next_idx += 1
                    pass1_title_sec = rem_title_sec

            wm_idx: int | None = None
            if wm_png_p is not None:
                ff_inputs.extend(["-i", str(wm_png_p)])
                wm_idx = next_idx
                next_idx += 1

            bgm_idx: int | None = None
            if eff_bgm_p is not None:
                ff_inputs.extend(["-i", str(eff_bgm_p)])
                bgm_idx = next_idx
                next_idx += 1

            sfx_indexed: list[tuple[int, dict]] = []
            for spath, ev in sfx_items:
                ff_inputs.extend(["-i", str(spath)])
                sfx_indexed.append((next_idx, ev))
                next_idx += 1

            audio_fg, audio_out_pad = build_audio_filtergraph(
                eff_master_data,
                fps=content_fps,
                bgm_input_idx=bgm_idx,
                sfx_entries=sfx_indexed,
                tpl=tpl,
                base_db=eff_bgm_db,
                lift_db=eff_lift_db,
                duration_sec=expected_dur_sec,
                voice_input_idx=voice_idx,
                voice_trim=voice_trim,
                bgm_trim=bgm_trim,
            )
            full_fg = build_pass1_filtergraph(
                zoom_expr=zoom_expr,
                contrast_expr=c_expr,
                brightness_expr=b_expr,
                px=px,
                py_img=py_img,
                audio_fg=audio_fg,
                target_w=target_w,
                target_h=target_h,
                title_input_idx=title_idx,
                title_sec=pass1_title_sec,
                zoom_ss=zoom_ss,
                fps=content_fps,
                trim_frames=trim_frames,
                max_top_crop_ratio=max_top_crop_ratio,
                watermark_input_idx=wm_idx,
                src_w=src_w,
                src_h=src_h,
                base_scale=eff_base_scale,
                flash_enable_expr=flash_enable_expr,
            )
            fc_script_p.write_text(full_fg, encoding="utf-8")

            def _build_p1_cmd(script_flag: str) -> list[str]:
                return [
                    ffmpeg_bin,
                    "-y",
                    "-v", "error",
                    *ff_inputs,
                    script_flag, str(fc_script_p),
                    "-map", "[vout]",
                    "-map", audio_out_pad,
                    "-frames:v", str(expected_frames),
                    "-c:v", "libx264",
                    "-preset", "veryfast",
                    "-crf", "18",
                    "-pix_fmt", "yuv420p",
                    "-c:a", "aac",
                    "-b:a", "192k",
                    "-ar", "48000",
                    "-ac", "2",
                    *fps_mode_args,
                    str(inter_mp4),
                ]

            used_fc_flag = fc_flag
            p1_proc = subprocess.run(
                _build_p1_cmd(used_fc_flag),
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            if p1_proc.returncode != 0 and "Unrecognized option" in (p1_proc.stderr or ""):
                if "fps_mode" in (p1_proc.stderr or "") and fps_mode_args[0] == "-fps_mode":
                    fps_mode_args[:] = ["-vsync", "0"]
                else:
                    used_fc_flag = "-filter_complex_script" if used_fc_flag == "-/filter_complex" else "-/filter_complex"
                p1_proc = subprocess.run(
                    _build_p1_cmd(used_fc_flag),
                    capture_output=True, text=True, encoding="utf-8", errors="replace",
                )
            if p1_proc.returncode != 0 or not inter_mp4.is_file() or inter_mp4.stat().st_size == 0:
                raise RuntimeError(f"Pass 1 FFmpeg failed (exit {p1_proc.returncode}):\n{p1_proc.stderr}")

            # Early Fail-Fast Frame Gate before Pass 2 subtitle burning
            p1_info = probe_video(inter_mp4)
            p1_frames = int(p1_info["frames"])
            if abs(p1_frames - expected_frames) > 1:
                raise RuntimeError(
                    f"Pass 1 frame count mismatch (early fail-fast before Pass 2): "
                    f"got {p1_frames}, expected {expected_frames}"
                )

        # Pass 2: Burn locked subtitles via official render_subs (verifies render_cues.json)
        with _stage_ctx("COMPOSE_BURN_SUBS"):
            eff_locked_dir = locked_dir_p
            if is_preview and seg_start > 0.0:
                shifted_dir = _build_segment_locked_dir(
                    locked_dir_p, td / "seg_locked", seg_start, seg_end, fps_int
                )
                if shifted_dir is None:
                    shutil.copy2(inter_mp4, out_p)
                    sub_res = {"cues": 0, "render_cues_json": ""}
                else:
                    eff_locked_dir = shifted_dir
                    sub_res = render_subtitles(
                        mode="burn",
                        code=eff_code,
                        video_path=inter_mp4,
                        locked_dir=eff_locked_dir,
                        out_mp4=out_p,
                        offline=offline,
                        base_url=eff_base_url,
                        lang=eff_lang,
                        cues_json=master_path,
                    )
            else:
                sub_res = render_subtitles(
                    mode="burn",
                    code=eff_code,
                    video_path=inter_mp4,
                    locked_dir=eff_locked_dir,
                    out_mp4=out_p,
                    offline=offline,
                    base_url=eff_base_url,
                    lang=eff_lang,
                    cues_json=master_path,
                )

            rc_json_str = str(sub_res.get("render_cues_json") or "").strip()
            if rc_json_str:
                rc_json_p = Path(rc_json_str)
                if rc_json_p.is_file():
                    rc_data = json.loads(rc_json_p.read_text(encoding="utf-8"))
                    rc_data.update({
                        "lang": eff_lang,
                        "has_title": bool(title_png_p is not None),
                        "title_png_name": title_png_p.name if title_png_p is not None else "",
                        "title_sec": round(eff_title_sec, 4) if title_png_p is not None else 0.0,
                        "has_ai_watermark": bool(wm_idx is not None),
                        "ai_watermark_text": AI_WATERMARK_TEXT if wm_idx is not None else "",
                        "output_width": target_w,
                        "output_height": target_h,
                        "py_img": py_img,
                        "headroom_clamp_ratio": round(float(max_top_crop_ratio), 6),
                    })
                    rc_json_p.write_text(
                        json.dumps(rc_data, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8",
                    )

        # Step 3: Frame count gate + single-pass QC frame extraction + 5-column PIL collage
        with _stage_ctx("COMPOSE_QC_COLLAGE"):
            final_info = probe_video(out_p)
            final_frames = int(final_info["frames"])
            if abs(final_frames - expected_frames) > 1:
                raise RuntimeError(
                    f"Final frame count mismatch: got {final_frames}, expected {expected_frames}"
                )

            targets = collect_qc_targets(eff_master_data, final_frames, fps=fps_int)
            frames_dir = td / "qc_frames"
            extracted = _extract_qc_frames(
                ffmpeg_bin,
                out_p,
                targets,
                frames_dir,
                fps_mode_args,
                tile_w=270,
                tile_h=480,
                chunk_size=25,
            )
            frame_items = [(f_idx, tag, png_p) for (f_idx, tag), png_p in zip(targets, extracted)]
            collage_title = (
                f"[PREVIEW {seg_start:g}-{seg_end:g}s] {out_p.stem} ({eff_code})"
                if is_preview
                else f"{out_p.stem} ({eff_code})"
            )
            build_qc_collage(frame_items, collage_out_p, cols=5, title=collage_title)

        # Step 4: Companion 7-track FCP7 XML export
        with _stage_ctx("COMPOSE_XML"):
            xml_master = master_data
            if not (master_data.get("bgm") or {}).get("track_path") and eff_bgm_p is None:
                xml_master = {
                    **master_data,
                    "bgm": {
                        "track_path": "",
                        "relative_db": (master_data.get("bgm") or {}).get("relative_db", rcfg["bgm"]["relative_db"]),
                    },
                }

            title_xml_ref = (
                (title_png_p.name if media_dir else str(title_png_p))
                if title_png_p is not None
                else ""
            )
            if title_xml_ref:
                xml_master = {
                    **xml_master,
                    "title": {
                        **(xml_master.get("title") or {}),
                        "png": title_xml_ref,
                        "show_end_sec": eff_title_sec,
                    },
                }

            assets_data = {
                "prefix": out_p.stem,
                "sequence_name": f"{out_p.stem}_preview" if is_preview else out_p.stem,
                "media_name": master_video_p.name if media_dir else str(master_video_p),
                "subs_green_name": f"{out_p.stem}_subs_green.mp4",
                "title_png_name": title_xml_ref,
                "title_duration_sec": eff_title_sec if title_xml_ref else 0.0,
                "ai_watermark_name": (
                    (wm_png_p.name if media_dir else str(wm_png_p))
                    if wm_png_p is not None
                    else ""
                ),
                "width": target_w,
                "height": target_h,
                "bgm_name": (
                    (eff_bgm_p.name if media_dir else str(eff_bgm_p))
                    if eff_bgm_p is not None
                    else ""
                ),
                "scripture_cards": {
                    str(c["card_id"]): (
                        str(c["card_id"])
                        if str(c["card_id"]).startswith(f"{out_p.stem}_")
                        else f"{out_p.stem}_{c['card_id']}"
                    ) + ".mp4"
                    for c in (xml_master.get("scripture_cards") or [])
                    if c.get("card_id")
                },
                "sfx_files": xml_sfx_map,
            }
            xml_tree, xml_total_f = build_multitrack(
                keeps_data,
                xml_master,
                assets_data,
                media_dir=media_dir,
                template_id=explicit_tpl_id,
                templates_dir=eff_tpl_dir,
            )
            xml_out_p.parent.mkdir(parents=True, exist_ok=True)
            xml_tree.write(xml_out_p, encoding="utf-8", xml_declaration=True)

    flash_count = sum(1 for ev in events if ev.get("flash_type") and ev.get("flash_center_f") is not None)
    cue_count = int(sub_res["cues"])
    elapsed_sec = time.perf_counter() - t0

    return {
        "ok": True,
        "is_preview": is_preview,
        "segment": f"{seg_start:g}:{seg_end:g}" if is_preview else "",
        "segment_range": [round(seg_start, 4), round(seg_end, 4)] if is_preview else None,
        "code": eff_code,
        "master_frames": master_frames,
        "expected_frames": expected_frames,
        "final_frames": final_frames,
        "xml_total_frames": xml_total_f,
        "fps": fps_int,
        "content_fps": content_fps,
        "output_width": target_w,
        "output_height": target_h,
        "cues": cue_count,
        "flashes": flash_count,
        "sfx_count": len(sfx_items),
        "has_bgm": eff_bgm_p is not None,
        "has_title": bool(title_png_p is not None),
        "title_png_name": title_png_p.name if title_png_p is not None else "",
        "title_sec": round(eff_title_sec, 4) if title_png_p is not None else 0.0,
        "has_ai_watermark": bool(wm_idx is not None),
        "ai_watermark_text": AI_WATERMARK_TEXT if wm_idx is not None else "",
        "headroom_clamp_ratio": round(float(max_top_crop_ratio), 6),
        "base_scale": eff_base_scale,
        "zoom_ss": max(1, int(zoom_ss)),
        "pivot_fusion": [px, py_fusion],
        "pivot_image": [px, py_img],
        "collage_frames": len(targets),
        "elapsed_sec": round(elapsed_sec, 2),
        "out": str(out_p),
        "render_cues_json": sub_res["render_cues_json"],
        "collage": str(collage_out_p),
        "xml": str(xml_out_p),
        "intermediate_mp4": str(inter_mp4) if keep_intermediate else "",
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Final composer (W8): single-pass video FX + AI watermark + audio mix, locked subtitle burn, QC collage, and FCP7 XML"
    )
    ap.add_argument("--master-video", required=True, help="Assembled master MP4 (e.g. 01_A粗剪/母版.mp4)")
    ap.add_argument("--master", required=True, help="Arbitrated srt_master.json (04_B语义/srt_master.json)")
    ap.add_argument("--locked-dir", required=True, help="Directory with SRT_LOCKED.srt & SRT_LOCKED.sha256")
    ap.add_argument("--keeps", required=True, help="Path to 01_A粗剪/keeps.json")
    ap.add_argument("--out", required=True, help="Output final burned MP4 path (e.g. 06_最终成片/成片.mp4)")
    ap.add_argument("--code", default="", help="Optional S-code override (default: master['main_s_code'])")
    ap.add_argument("--bgm", default="", help="Optional BGM audio file path")
    ap.add_argument("--sfx-dir", default="", help="Optional SFX directory resolving relative ev['sfx_file']")
    ap.add_argument(
        "--title-png", default="",
        help="Optional top title PNG (placed before watermark / companion V4; omit to disable)",
    )
    ap.add_argument(
        "--title-sec", type=float, default=0.0,
        help="Optional top title display seconds (default 4.0 when --title-png is provided)",
    )
    ap.add_argument("--template", "--template-id", dest="template_id", default="", help="Rhythm template ID (e.g. R-001) or JSON path")
    ap.add_argument("--templates-dir", "--template-dir", dest="template_dir", default=str(DEFAULT_TEMPLATE_DIR), help="Rhythm FX templates directory")
    ap.add_argument("--source-size", default="", help="Optional source resolution WxH for fill base_scale")
    ap.add_argument("--base-scale", type=float, default=None, help="Optional explicit fill base_scale")
    ap.add_argument(
        "--pivot-space", choices=("", "fusion", "image"), default="",
        help="Coordinate space of face_pivot (default: master['pivot_space'] or fusion)",
    )
    ap.add_argument("--allow-low-pivot", action="store_true", help="Override Y_fusion < 0.45 guardrail")
    ap.add_argument("--xml-out", default="", help="Optional FCP7 XML path (default: <out.parent>/<out.stem>_多轨时间线.xml)")
    ap.add_argument("--media-dir", default="", help="Optional fixed media dir for FCP7 XML pathurl")
    ap.add_argument("--collage-out", default="", help="Optional QC collage PNG path (default: <out.parent>/质检拼图.png)")
    ap.add_argument("--project-dir", default="", help="Optional project dir to log COMPOSE_* timings via stage_timer")
    ap.add_argument("--offline", action="store_true", help="Use bundled offline render_engine styles & fonts")
    ap.add_argument("--base-url", default="", help="Optional studio base URL override for subtitle rendering")
    ap.add_argument("--lang", default=os.environ.get("REELS_LANG", ""), help="Language code (my / tl)")
    ap.add_argument("--keep-intermediate", action="store_true", help="Keep Pass 1 intermediate MP4 and filter script")
    ap.add_argument(
        "--zoom-ss",
        type=int,
        default=2,
        help="Supersample factor for dynamic zoom stage to remove step jitter (default: 2; 1 disables)",
    )
    ap.add_argument(
        "--ai-watermark",
        dest="ai_watermark",
        action="store_true",
        default=None,
        help="Force enabling bottom-right AI watermark overlay",
    )
    ap.add_argument(
        "--no-ai-watermark",
        dest="ai_watermark",
        action="store_false",
        help="Disable bottom-right Burmese AI watermark overlay",
    )
    ap.add_argument(
        "--ai-watermark-png",
        default="",
        help="Optional custom PNG path for bottom-right Burmese AI watermark",
    )
    ap.add_argument(
        "--segment",
        default="",
        help="Optional preview slice START:END in seconds (e.g. 0:20); marks output as preview only",
    )
    args = ap.parse_args(argv)

    res = compose_final(
        master_video=args.master_video,
        master_path=args.master,
        locked_dir=args.locked_dir,
        keeps_path=args.keeps,
        out_mp4=args.out,
        code=args.code,
        bgm_path=args.bgm or None,
        sfx_dir=args.sfx_dir or None,
        title_png=args.title_png or None,
        title_sec=args.title_sec,
        template_id=args.template_id,
        template_dir=args.template_dir,
        source_size=args.source_size,
        base_scale=args.base_scale,
        pivot_space=args.pivot_space or None,
        allow_low_pivot=args.allow_low_pivot,
        xml_out=args.xml_out or None,
        media_dir=args.media_dir,
        collage_out=args.collage_out or None,
        project_dir=args.project_dir or None,
        offline=args.offline,
        base_url=args.base_url or None,
        keep_intermediate=args.keep_intermediate,
        zoom_ss=args.zoom_ss,
        segment=args.segment,
        ai_watermark=args.ai_watermark,
        ai_watermark_png=args.ai_watermark_png or None,
        lang=args.lang,
    )
    if res["is_preview"]:
        print(f"PREVIEW_WARNING: --segment {res['segment']} is a PREVIEW slice only — NOT a full deliverable!")
        print(
            f"COMPOSE_FINAL_PREVIEW_PASS: segment={res['segment']} frames={res['final_frames']} cues={res['cues']} flashes={res['flashes']} "
            f"elapsed={res['elapsed_sec']:.2f}s collage={res['collage']} xml={res['xml']} -> {res['out']}"
        )
    else:
        print(
            f"COMPOSE_FINAL_PASS: frames={res['final_frames']} cues={res['cues']} flashes={res['flashes']} "
            f"elapsed={res['elapsed_sec']:.2f}s collage={res['collage']} xml={res['xml']} -> {res['out']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
