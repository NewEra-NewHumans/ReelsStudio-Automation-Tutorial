#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Official C1 scripture card renderer (`render_engine/vn_sub_cli.py render`).

Default engine (`--engine official`):
- Reads each card's official overlay code `o_code` from `b4_scripture.json`
  (e.g. `C-O333-DYN18-VH1440`, `O-250`, `O-045`, `C-O288`).
- Builds an exact-frame `1080x1920@fps` silent background MP4 from the card's
  background image (2x cover-crop + gentle FFmpeg `zoompan`, `-preset veryfast -crf 18`)
  or looped video background.
- Builds a card-scoped UTF-8 BOM+CRLF SRT (preserving locked Burmese linebreaks from
  `SRT_LOCKED.srt` when `--locked-srt` is supplied, and deduplicating `reference`).
- Invokes bundled `render_engine/vn_sub_cli.py render --code <o_code>` (uses cloud API
  when online and automatically falls back to bundled `render_engine/r2/json/O-*.json`
  + `render_engine/fonts/` when `--offline` or cloud unreachable — ALWAYS official style!).
- NEVER silently falls back to PIL dark-blue boxes on error.

Legacy `pil_fallback` engine is retained ONLY for explicit `--engine pil_fallback`
offline unit/MAE benchmarks and writes `official: false` in `c1_render_report.json`
(which production gates reject).
"""
from __future__ import annotations

import argparse
from contextlib import nullcontext
import json
import os
if (os.environ.get("REELS_OFFLINE") or "") in ("1","true","yes"):
    os.environ.pop("VN_SUB_BASE_URL", None); os.environ.pop("STUDIO_WORKER_URL", None)  # v0.2.0 离线守卫：字幕云服务停用，用随包样式/字体
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from typing import TYPE_CHECKING

SCRIPT_DIR = Path(__file__).resolve().parent
WF_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

if TYPE_CHECKING:
    from PIL import Image as PILImage

W, H = 1080, 1920
S = 2
GOLD = (255, 214, 120)
WHITE = (245, 247, 255)

_VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}
_O_CODE_RE = re.compile(
    r"(C-[SOE]-?\d{1,6}(?:-[A-Z0-9]+)*|C-[A-Z0-9]{6,10}|O-\d{1,6})",
    re.IGNORECASE,
)
_C1_EMOJI_FALLBACK_RE = re.compile(
    r"[\U0001F000-\U0001FAFF\u2600-\u27BF\u23E9-\u23FA\u2B50\u2B55\uFE00-\uFE0F\u200D\u20E3\uFFFD]+"
)


def sanitize_display_text(text: str) -> str:
    """Strip unrenderable emojis/pictographs from C1 scripture text while keeping Myanmar untouched."""
    raw = str(text or "")
    if not raw:
        return ""
    try:
        from burmese_linebreak import strip_decorative_emojis

        return strip_decorative_emojis(raw)
    except Exception:
        cleaned = _C1_EMOJI_FALLBACK_RE.sub("", raw)
        return re.sub(r" {2,}", " ", cleaned).strip() if cleaned != raw else raw


def _find_bin(name: str) -> str:
    found = shutil.which(name)
    return found if found else name


def normalize_o_code(raw: str | None, default: str = "O-250") -> str:
    """Normalize an overlay style code such as `C-O333-DYN18-VH1440` or `O-250`."""
    s = str(raw or "").strip()
    if not s:
        return default
    m = _O_CODE_RE.search(s)
    if m:
        return m.group(1).upper()
    return s.upper()


def resolve_card_o_code(card: dict, b4: dict | None = None, override: str = "") -> str:
    """Resolve effective official overlay code for a single B4 scripture card."""
    for cand in (
        override,
        card.get("o_code") if isinstance(card, dict) else "",
        card.get("style_code") if isinstance(card, dict) else "",
        (b4 or {}).get("o_code") if isinstance(b4, dict) else "",
    ):
        s = str(cand or "").strip()
        if s:
            return normalize_o_code(s)
    return "O-250"


def _ms_to_srt_tc(ms: int) -> str:
    v = max(0, int(round(ms)))
    hh, rem = divmod(v, 3600_000)
    mm, rem = divmod(rem, 60_000)
    ss, milli = divmod(rem, 1000)
    return f"{hh:02d}:{mm:02d}:{ss:02d},{milli:03d}"


def _norm_ref_text(text: str) -> str:
    return re.sub(r"[\s()（）\[\]【】\"'“”‘’]", "", str(text or "")).strip().lower()


def _load_locked_cues(locked_srt_path: str | Path | None) -> list[dict]:
    if not locked_srt_path:
        return []
    p = Path(locked_srt_path)
    if not p.is_file():
        return []
    try:
        from srt_lock import parse_srt

        return parse_srt(p.read_text(encoding="utf-8-sig"))
    except Exception:
        return []


def _normalize_c1_lang(raw_lang: str | None = "") -> str:
    s = str(raw_lang or "").strip().lower()
    if s in ("tl", "fil", "tl-ph", "fil-ph", "tagalog", "filipino"):
        return "tl"
    return s or "my"


def _split_verse_lines(verse_text: str, max_chars: int = 23, *, lang: str = "my") -> list[str]:
    raw = str(verse_text or "").strip()
    if not raw:
        return []
    if "\n" in raw:
        lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
        if lines:
            return lines
    try:
        from burmese_linebreak import split_burmese_script_to_lines

        broken = [
            ln.strip()
            for ln in split_burmese_script_to_lines(raw, max_chars=max_chars, lang=lang)
            if ln.strip()
        ]
        if broken:
            return broken
    except Exception:
        pass

    tokens = raw.split(" ")
    lines: list[str] = []
    cur = ""
    for tok in tokens:
        trial = f"{cur} {tok}".strip() if cur else tok
        if len(trial) <= max_chars or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = tok
    if cur:
        lines.append(cur)
    return lines or [raw]


def build_card_srt_text(
    card: dict,
    *,
    locked_cues: list[dict] | None = None,
    duration_sec: float | None = None,
    lang: str = "my",
) -> str:
    """Build a UTF-8 BOM + CRLF SRT string for `vn_sub_cli.py render --code <o_code>`."""
    card_start_s = float(card.get("start_sec") or 0.0)
    card_end_s = float(card.get("end_sec") or 0.0)
    raw_dur = float(duration_sec) if duration_sec is not None else max(0.5, card_end_s - card_start_s)
    dur_ms = max(500, int(round(raw_dur * 1000)))
    base_start_ms = int(round(card_start_s * 1000))

    cue_items: list[dict] = []
    cs_raw = card.get("cue_start")
    ce_raw = card.get("cue_end")
    if locked_cues and cs_raw is not None and ce_raw is not None:
        try:
            cs_i, ce_i = int(cs_raw), int(ce_raw)
        except (TypeError, ValueError):
            cs_i, ce_i = 0, -1
        sliced = [c for c in locked_cues if cs_i <= int(c.get("index", 0)) <= ce_i]
        if sliced:
            prev_end = 0
            for idx_pos, c in enumerate(sliced):
                txt = sanitize_display_text(str(c.get("text") or "")).strip()
                if not txt:
                    continue
                s_ms = max(prev_end, min(dur_ms - 1, int(c.get("start_ms", 0)) - base_start_ms))
                e_ms = int(c.get("end_ms", 0)) - base_start_ms
                if idx_pos == len(sliced) - 1:
                    e_ms = min(dur_ms, max(s_ms + 50, e_ms))
                else:
                    e_ms = min(dur_ms - 1, max(s_ms + 50, e_ms))
                if e_ms <= s_ms:
                    e_ms = min(dur_ms, s_ms + 50)
                cue_items.append({"start_ms": s_ms, "end_ms": e_ms, "text": txt})
                prev_end = e_ms

    if not cue_items:
        eff_lang = _normalize_c1_lang(lang)
        eff_max_chars = 32 if eff_lang == "tl" else 23
        clean_verse = sanitize_display_text(str(card.get("verse_text") or ""))
        lines = _split_verse_lines(clean_verse, max_chars=eff_max_chars, lang=eff_lang)
        if not lines:
            fallback_ref = sanitize_display_text(str(card.get("reference") or card.get("card_id") or "Scripture")).strip()
            lines = [fallback_ref or "Scripture"]
        n = len(lines)
        for i, ln in enumerate(lines):
            s_ms = int(round((dur_ms * i) / n))
            e_ms = int(round((dur_ms * (i + 1)) / n))
            if e_ms <= s_ms:
                e_ms = min(dur_ms, s_ms + 50)
            cue_items.append({"start_ms": s_ms, "end_ms": e_ms, "text": ln})

    ref = sanitize_display_text(str(card.get("reference") or "")).strip()
    if ref:
        joined_norm = _norm_ref_text("".join(item["text"] for item in cue_items))
        ref_norm = _norm_ref_text(ref)
        if ref_norm and ref_norm not in joined_norm:
            last = cue_items[-1]
            if last["end_ms"] >= dur_ms - 60:
                span = max(80, last["end_ms"] - last["start_ms"])
                tail = min(500, max(60, span // 3))
                if last["end_ms"] - tail > last["start_ms"] + 40:
                    last["end_ms"] = last["end_ms"] - tail
                s_ms = min(dur_ms - 40, last["end_ms"])
            else:
                s_ms = last["end_ms"]
            cue_items.append({"start_ms": max(0, s_ms), "end_ms": dur_ms, "text": ref})

    blocks: list[str] = []
    for idx, item in enumerate(cue_items, start=1):
        blocks.append(
            f"{idx}\r\n"
            f"{_ms_to_srt_tc(item['start_ms'])} --> {_ms_to_srt_tc(item['end_ms'])}\r\n"
            f"{item['text']}"
        )
    return "\ufeff" + "\r\n\r\n".join(blocks) + "\r\n\r\n"


def _probe_video_info(mp4_path: str | Path) -> dict | None:
    """Probe video resolution, frame count, and audio stream count via ffprobe."""
    ffprobe = _find_bin("ffprobe")
    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v", "error",
                "-show_entries", "stream=codec_type,width,height,nb_frames,r_frame_rate,duration",
                "-of", "json",
                str(mp4_path),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
        )
        info = json.loads(proc.stdout or "{}")
        streams = info.get("streams") or []
        v_streams = [s for s in streams if s.get("codec_type") == "video"]
        a_streams = [s for s in streams if s.get("codec_type") == "audio"]
        if not v_streams:
            return None
        st = v_streams[0]
        nb_frames: int | None = None
        if st.get("nb_frames") and str(st["nb_frames"]).isdigit():
            nb_frames = int(st["nb_frames"])
        else:
            dur = float(st.get("duration") or 0)
            rate = str(st.get("r_frame_rate") or "30/1")
            if "/" in rate:
                num, den = rate.split("/", 1)
                fps = float(num) / max(1.0, float(den))
            else:
                fps = float(rate)
            if dur > 0 and fps > 0:
                nb_frames = round(dur * fps)
        return {
            "nb_frames": nb_frames,
            "width": int(st.get("width") or 0),
            "height": int(st.get("height") or 0),
            "audio_count": len(a_streams),
        }
    except Exception:
        return None


def _probe_video_frame_count(mp4_path: str | Path) -> int | None:
    """Probe encoded video frame count via ffprobe (`nb_frames` or `round(duration * fps)`)."""
    info = _probe_video_info(mp4_path)
    return info["nb_frames"] if info else None


def build_zoompan_filter(
    frames: int,
    *,
    width: int = W,
    height: int = H,
    fps: int = 30,
    zoom_end: float = 1.047,
) -> str:
    """Build FFmpeg zoompan filter string matching W10 C1 center zoom curve."""
    frames_i = int(frames)
    width_i = int(width)
    height_i = int(height)
    fps_i = int(fps)
    if frames_i <= 1:
        return f"zoompan=z='1':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={width_i}x{height_i}:fps={fps_i}"
    delta = max(0.0, float(zoom_end) - 1.0)
    return (
        f"zoompan=z='1+{delta:.6g}*min(1,on/{frames_i - 1})'"
        f":x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
        f":d={frames_i}:s={width_i}x{height_i}:fps={fps_i}"
    )


def build_bg_base_ffmpeg_cmd(
    bg_path: str | Path,
    out_mp4: str | Path,
    frames: int,
    *,
    width: int = W,
    height: int = H,
    fps: int = 30,
    preset: str = "veryfast",
    crf: int = 18,
    zoom_end: float = 1.047,
    ffmpeg_bin: str | None = None,
) -> list[str]:
    """Build FFmpeg command generating an exact-frame silent background MP4 at width x height."""
    bg_p = Path(bg_path)
    ff = ffmpeg_bin or _find_bin("ffmpeg")
    frames_i = max(1, int(frames))
    fps_i = max(1, int(fps))
    eff_w = max(2, int(width))
    eff_h = max(2, int(height))
    preset_s = str(preset)
    crf_i = int(crf)

    if bg_p.suffix.lower() in _VIDEO_EXTS:
        vf = f"scale={eff_w}:{eff_h}:force_original_aspect_ratio=increase,crop={eff_w}:{eff_h},fps={fps_i}"
        return [
            ff, "-y", "-stream_loop", "-1", "-i", str(bg_p),
            "-vf", vf,
            "-frames:v", str(frames_i),
            "-an", "-c:v", "libx264", "-preset", preset_s, "-crf", str(crf_i),
            "-pix_fmt", "yuv420p", "-r", str(fps_i), str(out_mp4),
        ]

    zoompan_vf = build_zoompan_filter(frames_i, width=eff_w, height=eff_h, fps=fps_i, zoom_end=float(zoom_end))
    vf = f"scale={eff_w * S}:{eff_h * S}:force_original_aspect_ratio=increase,crop={eff_w * S}:{eff_h * S},{zoompan_vf}"
    return [
        ff, "-y", "-i", str(bg_p),
        "-vf", vf,
        "-frames:v", str(frames_i),
        "-an", "-c:v", "libx264", "-preset", preset_s, "-crf", str(crf_i),
        "-pix_fmt", "yuv420p", "-r", str(fps_i), str(out_mp4),
    ]


def build_vn_overlay_cmd(
    cli_py: str | Path,
    o_code: str,
    bg_video: str | Path,
    srt_path: str | Path,
    out_mp4: str | Path,
    *,
    base_url: str = "",
    offline: bool = False,
    lang: str = "",
) -> list[str]:
    """Build official `render_engine/vn_sub_cli.py render` command for an overlay card."""
    eff_lang = _normalize_c1_lang(lang or os.environ.get("REELS_LANG") or "my")
    cmd = [
        sys.executable,
        "-X",
        "utf8",
        str(cli_py),
        "render",
        "--code",
        normalize_o_code(o_code),
        "--video",
        str(bg_video),
        "--srt",
        str(srt_path),
        "--out",
        str(out_mp4),
        "--lang",
        eff_lang,
    ]
    if offline:
        cmd.append("--offline")
    else:
        eff_base_url = str(
            base_url
            or os.environ.get("STUDIO_WORKER_URL")
            or os.environ.get("VN_SUB_BASE_URL")
            or ("https://tl-subtitle-cloud.wheeler2026.workers.dev" if eff_lang == "tl" and (os.environ.get("REELS_OFFLINE") or "") not in ("1","true","yes") else "")
        ).strip()
        if eff_base_url:
            cmd.extend(["--base-url", eff_base_url])
    return cmd


def build_c1_still(
    verse_text: str,
    reference: str,
    bg_path: str | Path,
    *,
    main_font: str | Path,
    bold_font: str | Path,
    fb_font: str | Path,
    fb_bold_font: str | Path,
    emoji_font: str | Path | None = None,
    width: int = W,
    height: int = H,
) -> PILImage.Image:
    """Legacy PIL fallback: render a 2x supersampled RGB still image (benchmark/test only)."""
    from PIL import Image, ImageDraw
    from mm_text_render import draw_mixed, measure

    eff_w = max(2, int(width))
    eff_h = max(2, int(height))
    scale_x = eff_w / float(W)
    scale_y = eff_h / float(H)
    ws, hs = eff_w * S, eff_h * S
    vsize = max(12, int(round(57 * S * scale_x)))
    rsize = max(12, int(round(52 * S * scale_x)))
    clean_verse = sanitize_display_text(verse_text)
    clean_ref = sanitize_display_text(reference)

    src = Image.open(bg_path).convert("RGB")
    sw, sh = src.size
    target = ws / hs
    if sw / sh > target:
        nw = int(sh * target)
        src = src.crop(((sw - nw) // 2, 0, (sw - nw) // 2 + nw, sh))
    else:
        nh = int(sw / target)
        src = src.crop((0, (sh - nh) // 2, sw, (sh - nh) // 2 + nh))
    bg = Image.blend(
        src.resize((ws, hs), Image.LANCZOS),
        Image.new("RGB", (ws, hs), (4, 6, 16)),
        0.22,
    ).convert("RGBA")

    overlay = Image.new("RGBA", (ws, hs), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    od.rounded_rectangle(
        [
            int(round(90 * S * scale_x)),
            int(round(520 * S * scale_y)),
            int(round(990 * S * scale_x)),
            int(round(1400 * S * scale_y)),
        ],
        radius=max(8, int(round(48 * S * scale_x))),
        fill=(235, 240, 255, 44),
        outline=(255, 214, 120, 190),
        width=max(1, int(round(3 * S * scale_x))),
    )
    bg = Image.alpha_composite(bg, overlay)
    d = ImageDraw.Draw(bg)

    cx, cy = ws // 2, int(round(640 * S * scale_y))
    d.rounded_rectangle(
        [cx - int(round(11 * S * scale_x)), cy - int(round(52 * S * scale_y)), cx + int(round(11 * S * scale_x)), cy + int(round(52 * S * scale_y))],
        radius=max(2, int(round(8 * S * scale_x))),
        fill=GOLD + (255,),
    )
    d.rounded_rectangle(
        [cx - int(round(34 * S * scale_x)), cy - int(round(22 * S * scale_y)), cx + int(round(34 * S * scale_x)), cy - int(round(2 * S * scale_y))],
        radius=max(2, int(round(8 * S * scale_x))),
        fill=GOLD + (255,),
    )

    lines, cur = [], ""
    max_text_w = int(round(780 * S * scale_x))
    for tok in str(clean_verse).split(" "):
        trial = (cur + " " + tok).strip()
        if measure(d, trial, main_font, fb_font, vsize) <= max_text_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = tok
    if cur:
        lines.append(cur)

    ty = cy + int(round(95 * S * scale_y))
    lh = int(vsize * 1.55)
    for ln in lines:
        draw_mixed(
            bg, (ws // 2, ty), ln, main_font, fb_font, vsize,
            WHITE + (255,), align="center", anchor="la", emoji_font=emoji_font,
        )
        ty += lh
    draw_mixed(
        bg, (ws // 2, ty + int(round(26 * S * scale_y))), clean_ref, bold_font, fb_bold_font, rsize,
        GOLD + (255,), align="center", anchor="la", emoji_font=emoji_font,
    )
    return bg.convert("RGB")


def _resolve_c1_prefix(prefix: str, b4: dict | None) -> str:
    b4_d = b4 if isinstance(b4, dict) else {}
    return str(prefix or b4_d.get("prefix") or b4_d.get("video_id") or "").strip().rstrip("_")


def _card_file_stem(cid: str, eff_prefix: str) -> str:
    return cid if (not eff_prefix or cid.startswith(f"{eff_prefix}_")) else f"{eff_prefix}_{cid}"


def _render_cards_official(
    b4: dict,
    bg_p: Path,
    out_dir_p: Path,
    *,
    prefix: str = "",
    o_code: str,
    locked_srt: str | Path | None,
    base_url: str,
    offline: bool,
    wf_root: str | Path | None,
    width: int = W,
    height: int = H,
    fps_i: int,
    preset_s: str,
    crf_i: int,
    zoom_f: float,
    lang: str = "my",
) -> list[dict]:
    root = Path(wf_root).resolve() if wf_root else WF_ROOT
    cli_py = root / "render_engine" / "vn_sub_cli.py"
    if not cli_py.is_file():
        raise RuntimeError(
            f"Missing official overlay renderer CLI: {cli_py} (do NOT fall back to PIL blue-box renderer)"
        )

    eff_prefix = _resolve_c1_prefix(prefix, b4)
    eff_w = max(2, int(width))
    eff_h = max(2, int(height))
    ffmpeg_bin = _find_bin("ffmpeg")
    locked_cues = _load_locked_cues(locked_srt)
    results: list[dict] = []

    eff_lang = _normalize_c1_lang(lang or b4.get("lang") or os.environ.get("REELS_LANG") or "my")
    for card in b4.get("cards", []):
        cid = str(card["card_id"])
        eff_code = resolve_card_o_code(card, b4, override=o_code)
        if eff_lang == "tl" and eff_code.upper().startswith("E-"):
            raise ValueError(f"E-* element codes are disabled for tl subtitle library (got {eff_code})")
        frames = max(1, round((float(card["end_sec"]) - float(card["start_sec"])) * fps_i))
        file_stem = _card_file_stem(cid, eff_prefix)
        out_mp4 = out_dir_p / f"{file_stem}.mp4"

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            bg_base = td_p / "bg_base.mp4"
            card_srt = td_p / f"{cid}.srt"
            raw_out = td_p / f"{cid}_raw.mp4"

            bg_cmd = build_bg_base_ffmpeg_cmd(
                bg_p,
                bg_base,
                frames,
                width=eff_w,
                height=eff_h,
                fps=fps_i,
                preset=preset_s,
                crf=crf_i,
                zoom_end=zoom_f,
                ffmpeg_bin=ffmpeg_bin,
            )
            bg_proc = subprocess.run(bg_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
            if bg_proc.returncode != 0 or not bg_base.is_file():
                raise RuntimeError(
                    f"FFmpeg failed preparing C1 background video for {cid} (exit {bg_proc.returncode}):\n"
                    f"{(bg_proc.stderr or '')[-1500:]}"
                )

            srt_text = build_card_srt_text(
                card,
                locked_cues=locked_cues,
                duration_sec=frames / float(fps_i),
                lang=eff_lang,
            )
            card_srt.write_bytes(srt_text.encode("utf-8"))

            vn_cmd = build_vn_overlay_cmd(
                cli_py,
                eff_code,
                bg_base,
                card_srt,
                raw_out,
                base_url=base_url,
                offline=offline,
                lang=eff_lang,
            )
            vn_proc = subprocess.run(vn_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
            if vn_proc.returncode != 0 or not raw_out.is_file() or raw_out.stat().st_size == 0:
                raise RuntimeError(
                    f"Official vn_sub_cli.py failed rendering C1 card {cid} with code={eff_code} "
                    f"(exit {vn_proc.returncode}; refusing PIL fallback):\n"
                    f"STDERR:\n{(vn_proc.stderr or '')[-1500:]}\nSTDOUT:\n{(vn_proc.stdout or '')[-800:]}"
                )

            raw_info = _probe_video_info(raw_out)
            if raw_info and raw_info.get("audio_count", 0) > 0:
                strip_proc = subprocess.run(
                    [ffmpeg_bin, "-y", "-i", str(raw_out), "-an", "-c:v", "copy", str(out_mp4)],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                )
                if strip_proc.returncode != 0 or not out_mp4.is_file():
                    raise RuntimeError(
                        f"FFmpeg failed stripping audio from C1 card {cid}: {(strip_proc.stderr or '')[-1000:]}"
                    )
            else:
                shutil.copy2(raw_out, out_mp4)

        if not out_mp4.is_file() or out_mp4.stat().st_size == 0:
            raise RuntimeError(f"Official renderer produced missing or empty output MP4: {out_mp4}")

        info = _probe_video_info(out_mp4)
        actual_frames = info["nb_frames"] if info else None
        if info:
            if (info["width"], info["height"]) != (eff_w, eff_h):
                raise RuntimeError(
                    f"C1 card {cid} resolution mismatch: got {info['width']}x{info['height']}, expected {eff_w}x{eff_h}"
                )
            if info["audio_count"] != 0:
                raise RuntimeError(
                    f"C1 card {cid} must have 0 audio streams, got {info['audio_count']}"
                )
        if actual_frames is not None and abs(actual_frames - frames) > 1:
            raise RuntimeError(
                f"C1 card {cid} frame count mismatch: got {actual_frames}, expected {frames} ({out_mp4})"
            )

        results.append({
            "card_id": cid,
            "file_name": out_mp4.name,
            "prefix": eff_prefix,
            "o_code": eff_code,
            "engine": "vn_sub_cli",
            "official": True,
            "width": eff_w,
            "height": eff_h,
            "frames": frames,
            "actual_frames": actual_frames if actual_frames is not None else frames,
            "fps": fps_i,
            "preset": preset_s,
            "crf": crf_i,
            "zoom_end": zoom_f,
            "out": str(out_mp4),
        })

    report = {
        "prefix": eff_prefix,
        "lang": eff_lang,
        "engine": "vn_sub_cli",
        "official": True,
        "offline": bool(offline),
        "base_url": "offline" if offline else (base_url or "local-first"),
        "width": eff_w,
        "height": eff_h,
        "o_codes": [r["o_code"] for r in results],
        "cards": results,
    }
    (out_dir_p / "c1_render_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return results


def _render_cards_pil_fallback(
    b4: dict,
    bg_p: Path,
    out_dir_p: Path,
    *,
    prefix: str = "",
    o_code: str,
    main_font: str,
    bold_font: str,
    fallback_font: str,
    width: int = W,
    height: int = H,
    fps_i: int,
    preset_s: str,
    crf_i: int,
    zoom_f: float,
) -> list[dict]:
    from mm_text_render import resolve_font

    eff_prefix = _resolve_c1_prefix(prefix, b4)
    eff_w = max(2, int(width))
    eff_h = max(2, int(height))
    eff_main_font = resolve_font("myanmar_serif", override=main_font or None)
    eff_bold_font = resolve_font("myanmar_serif_bold", override=bold_font or None)
    eff_fb_font = resolve_font("fallback_serif", override=fallback_font or None)
    eff_fb_bold_font = resolve_font("fallback_serif_bold", override=fallback_font or None)
    eff_emoji_font = resolve_font("emoji", required=False)

    ffmpeg_bin = _find_bin("ffmpeg")
    results: list[dict] = []
    for card in b4.get("cards", []):
        cid = str(card["card_id"])
        still = build_c1_still(
            card["verse_text"],
            card["reference"],
            bg_p,
            main_font=eff_main_font,
            bold_font=eff_bold_font,
            fb_font=eff_fb_font,
            fb_bold_font=eff_fb_bold_font,
            emoji_font=eff_emoji_font,
            width=eff_w,
            height=eff_h,
        )
        frames = max(1, round((float(card["end_sec"]) - float(card["start_sec"])) * fps_i))
        zoompan_vf = build_zoompan_filter(frames, width=eff_w, height=eff_h, fps=fps_i, zoom_end=zoom_f)
        file_stem = _card_file_stem(cid, eff_prefix)
        out_mp4 = out_dir_p / f"{file_stem}.mp4"

        with tempfile.TemporaryDirectory() as td:
            still_path = Path(td) / "still_2x.png"
            still.save(still_path)
            cmd = [
                ffmpeg_bin, "-y", "-i", str(still_path),
                "-vf", zoompan_vf,
                "-frames:v", str(frames),
                "-an", "-c:v", "libx264", "-preset", preset_s, "-crf", str(crf_i),
                "-pix_fmt", "yuv420p", "-r", str(fps_i), str(out_mp4),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
            if proc.returncode != 0:
                raise RuntimeError(
                    f"FFmpeg failed rendering C1 card {card['card_id']} (exit {proc.returncode}):\n"
                    f"{(proc.stderr or '')[-1500:]}"
                )

        if not out_mp4.is_file() or out_mp4.stat().st_size == 0:
            raise RuntimeError(f"FFmpeg produced missing or empty output MP4: {out_mp4}")

        actual_frames = _probe_video_frame_count(out_mp4)
        if actual_frames is not None and abs(actual_frames - frames) > 1:
            raise RuntimeError(
                f"C1 card {card['card_id']} frame count mismatch: got {actual_frames}, expected {frames} ({out_mp4})"
            )

        results.append({
            "card_id": cid,
            "file_name": out_mp4.name,
            "prefix": eff_prefix,
            "o_code": resolve_card_o_code(card, b4, override=o_code),
            "engine": "pil_fallback",
            "official": False,
            "width": eff_w,
            "height": eff_h,
            "frames": frames,
            "actual_frames": actual_frames if actual_frames is not None else frames,
            "fps": fps_i,
            "preset": preset_s,
            "crf": crf_i,
            "zoom_end": zoom_f,
            "out": str(out_mp4),
        })

    report = {
        "prefix": eff_prefix,
        "engine": "pil_fallback",
        "official": False,
        "width": eff_w,
        "height": eff_h,
        "o_codes": [r["o_code"] for r in results],
        "cards": results,
    }
    (out_dir_p / "c1_render_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return results


def render_c1_cards(
    b4_path: str | Path,
    bg_path: str | Path,
    out_dir: str | Path,
    *,
    prefix: str = "",
    engine: str = "official",
    o_code: str = "",
    locked_srt: str | Path | None = None,
    base_url: str = "",
    offline: bool = False,
    wf_root: str | Path | None = None,
    main_font: str = "",
    bold_font: str = "",
    fallback_font: str = "",
    width: int = W,
    height: int = H,
    fps: int = 30,
    preset: str = "veryfast",
    crf: int = 18,
    zoom_end: float = 1.047,
    stage_timer_dir: str | Path | None = None,
    lang: str = "",
) -> list[dict]:
    """Render all scripture cards from b4_scripture.json (defaults to official vn_sub_cli overlay renderer)."""
    from stage_timer import stage

    eff_engine = str(engine or "official").strip().lower()
    if eff_engine not in ("official", "pil_fallback"):
        raise ValueError(f"Unsupported C1 engine {engine!r}; expected 'official' or 'pil_fallback'")

    eff_w = max(2, int(width))
    eff_h = max(2, int(height))
    fps_i = max(1, int(fps))
    crf_i = int(crf)
    preset_s = str(preset)
    zoom_f = float(zoom_end)

    ctx = stage("C1_RENDER_CARDS", stage_timer_dir) if stage_timer_dir else nullcontext()
    with ctx:
        b4 = json.loads(Path(b4_path).read_text(encoding="utf-8-sig"))
        eff_prefix = _resolve_c1_prefix(prefix, b4)
        bg_p = Path(bg_path)
        out_dir_p = Path(out_dir)
        out_dir_p.mkdir(parents=True, exist_ok=True)

        eff_lang = _normalize_c1_lang(lang or b4.get("lang") or os.environ.get("REELS_LANG") or "my")
        if eff_engine == "official":
            return _render_cards_official(
                b4,
                bg_p,
                out_dir_p,
                prefix=eff_prefix,
                o_code=o_code,
                locked_srt=locked_srt,
                base_url=base_url,
                offline=offline,
                wf_root=wf_root,
                width=eff_w,
                height=eff_h,
                fps_i=fps_i,
                preset_s=preset_s,
                crf_i=crf_i,
                zoom_f=zoom_f,
                lang=eff_lang,
            )

        return _render_cards_pil_fallback(
            b4,
            bg_p,
            out_dir_p,
            prefix=eff_prefix,
            o_code=o_code,
            main_font=main_font,
            bold_font=bold_font,
            fallback_font=fallback_font,
            width=eff_w,
            height=eff_h,
            fps_i=fps_i,
            preset_s=preset_s,
            crf_i=crf_i,
            zoom_f=zoom_f,
        )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Official C1 scripture card renderer (uses render_engine/vn_sub_cli.py by default)"
    )
    ap.add_argument("--b4", required=True)
    ap.add_argument("--bg", required=True, help="Background image or video path (e.g. #23)")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--prefix", default="", help="Optional task/video prefix for output card MP4s (e.g. 视频28 -> 视频28_SC-01.mp4)")
    ap.add_argument(
        "--engine",
        choices=("official", "pil_fallback"),
        default="official",
        help="Renderer engine (default: official via render_engine/vn_sub_cli.py; pil_fallback is test-only)",
    )
    ap.add_argument("--o-code", default="", help="Optional overlay style code override (e.g. C-O333-DYN18-VH1440)")
    ap.add_argument("--locked-srt", default="", help="Optional SRT_LOCKED.srt path to preserve locked Burmese linebreaks")
    ap.add_argument("--base-url", default="", help="Optional studio cloud base URL for vn_sub_cli.py")
    ap.add_argument("--lang", default=os.environ.get("REELS_LANG", ""), help="Language code (my / tl)")
    ap.add_argument("--offline", action="store_true", help="Force bundled offline render_engine/r2/json O-*.json styles")
    ap.add_argument("--main-font", default="", help="Optional Myanmar serif font override (pil_fallback only)")
    ap.add_argument("--bold-font", default="", help="Optional Myanmar serif bold font override (pil_fallback only)")
    ap.add_argument("--fallback-font", default="", help="Optional punctuation fallback font override (pil_fallback only)")
    ap.add_argument("--width", type=int, default=W, help="Output width (default: 1080)")
    ap.add_argument("--height", type=int, default=H, help="Output height (default: 1920)")
    ap.add_argument("--fps", type=int, default=30, help="Output FPS (default: 30)")
    ap.add_argument("--preset", default="veryfast", help="libx264 preset (default: veryfast)")
    ap.add_argument("--crf", type=int, default=18, help="libx264 CRF quality (default: 18)")
    ap.add_argument("--zoom-end", type=float, default=1.047, help="End zoom factor for zoompan (default: 1.047)")
    ap.add_argument("--stage-timer-dir", default="", help="Optional project dir to log C1_RENDER_CARDS timing via stage_timer")
    args = ap.parse_args(argv)

    try:
        results = render_c1_cards(
            args.b4,
            args.bg,
            args.out_dir,
            prefix=args.prefix,
            engine=args.engine,
            o_code=args.o_code,
            locked_srt=args.locked_srt or None,
            base_url=args.base_url,
            offline=args.offline,
            main_font=args.main_font,
            bold_font=args.bold_font,
            fallback_font=args.fallback_font,
            width=args.width,
            height=args.height,
            fps=args.fps,
            preset=args.preset,
            crf=args.crf,
            zoom_end=args.zoom_end,
            stage_timer_dir=args.stage_timer_dir or None,
            lang=args.lang,
        )
    except (RuntimeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1

    for item in results:
        if item.get("official"):
            print(f"C1_OFFICIAL_PASS code={item['o_code']} frames={item['frames']} -> {item['out']}")
        else:
            print(f"C1_FALLBACK_PASS frames={item['frames']} -> {item['out']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
