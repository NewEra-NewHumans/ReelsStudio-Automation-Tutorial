#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 4 prayer-scroll line-level Burmese SRT builder (100% Python 3 stdlib).

- Reads raw Burmese script paragraph by paragraph without cross-paragraph merging
  or character mutation.
- Unwraps optional CSV outer quotes per paragraph via `sanitize_burmese_raw_input`
  and splits each paragraph independently with `split_burmese_script_to_lines`.
- Allocates monotonic non-overlapping cue intervals strictly within `[0, tts_dur_sec]`
  proportional to non-whitespace character count plus adaptive inter-paragraph pauses.
- Writes UTF-8 BOM (`\\ufeff`) + CRLF (`\\r\\n`) `.srt`.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import wave
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from burmese_linebreak import (  # noqa: E402
    MAX_BURMESE_CODEPOINTS,
    count_burmese_codepoints,
    default_max_codepoints_for_lang,
    normalize_linebreak_lang,
    sanitize_burmese_raw_input,
    split_burmese_script_to_lines,
    strip_trailing_hashtags,
    validate_burmese_cue,
)
from srt_lock import ms_to_tc  # noqa: E402

CLOSING_PUNCT_PREFIX = "၊။,.:;!?)]}"

SPEAKER_ROLE_TAG_RE = re.compile(
    r"^\s*(?:"
    r"\[\s*(?:小孩|老人|男|女|旁白|牧师|修女|爷爷|奶奶|父亲|母亲|爸爸|妈妈|孩子|长老|角色[12ABab]|speaker\s*[12ABab]|child|elder|boy|girl|old\s*man|old\s*woman)\s*\]"
    r"|【\s*(?:小孩|老人|男|女|旁白|牧师|修女|爷爷|奶奶|父亲|母亲|爸爸|妈妈|孩子|长老|角色[12ABab]|speaker\s*[12ABab]|child|elder|boy|girl)\s*】"
    r"|(?:小孩|老人|旁白|角色[12ABab]|speaker\s*[12ABab]|child|elder)\s*[:：]"
    r")\s*",
    re.IGNORECASE,
)


def parse_speaker_role_prefix(raw_line: str) -> tuple[str, str]:
    """Extract an optional leading speaker/role tag (`[小孩]`, `【老人】`, `小孩：`) without mutating remaining text."""
    s = str(raw_line or "")
    m = SPEAKER_ROLE_TAG_RE.match(s)
    if not m:
        return "", s
    tag_raw = m.group(0).strip()
    tag_clean = re.sub(r"^[\[【]\s*|\s*(?:[\]】]|[:：])$", "", tag_raw).strip()
    return tag_clean, s[m.end() :]


def _parse_speaker_styles_arg(raw_str: str | None) -> dict[str, str]:
    s = str(raw_str or "").strip()
    if not s or "{{" in s:
        return {}
    if s.startswith("{"):
        try:
            obj = json.loads(s)
            if isinstance(obj, dict):
                return {str(k).strip(): str(v).strip() for k, v in obj.items() if str(k).strip() and str(v).strip()}
        except Exception:
            pass
    out: dict[str, str] = {}
    for token in re.split(r"[;；,\n]+", s):
        part = token.strip()
        if not part:
            continue
        for sep in ("=", ":", "："):
            if sep in part:
                k, v = part.split(sep, 1)
                if k.strip() and v.strip():
                    out[k.strip()] = v.strip()
                break
    return out


def _extract_duration_from_probe_obj(probe_obj: dict[str, Any]) -> float | None:
    if not isinstance(probe_obj, dict):
        return None
    candidates: list[Any] = []
    fmt = probe_obj.get("format")
    if isinstance(fmt, dict):
        candidates.append(fmt.get("duration"))
    streams = probe_obj.get("streams")
    if isinstance(streams, list):
        for st in streams:
            if isinstance(st, dict) and st.get("codec_type") == "audio":
                candidates.append(st.get("duration"))
        for st in streams:
            if isinstance(st, dict) and st.get("codec_type") == "video":
                candidates.append(st.get("duration"))
        for st in streams:
            if isinstance(st, dict):
                candidates.append(st.get("duration"))
    for val in candidates:
        if val is not None and str(val).strip() != "":
            try:
                num = float(val)
                if math.isfinite(num) and num > 0:
                    return num
            except (TypeError, ValueError):
                continue
    return None


def read_tts_duration(probe_path: Path, ffprobe_bin: str = "ffprobe") -> float:
    """Read TTS duration in seconds from a `.probe.json` file or audio file fallback."""
    p = Path(probe_path)
    if not p.is_file():
        raise FileNotFoundError(f"TTS probe/audio file not found: {p}")

    if p.suffix.lower() == ".json":
        raw = p.read_text(encoding="utf-8-sig")
        obj = json.loads(raw)
        dur = _extract_duration_from_probe_obj(obj)
        if dur is None:
            raise ValueError(f"Probe JSON lacks valid positive duration: {p}")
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

    ffprobe = shutil.which(ffprobe_bin) or ffprobe_bin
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
    dur = _extract_duration_from_probe_obj(json.loads(proc.stdout or "{}"))
    if dur is None:
        raise ValueError(f"ffprobe returned no valid duration for {p}")
    return dur


def _allocate_counts_largest_remainder(weights: list[int], total_units: int) -> list[int]:
    """Allocate integer units >= 1 summing strictly to `total_units`, proportional to `weights`."""
    n = len(weights)
    if n == 0:
        return []
    if total_units < n:
        raise ValueError(f"Cannot allocate {total_units} units across {n} cues (need >= 1 each)")
    safe_w = [max(1, int(w)) for w in weights]
    total_w = sum(safe_w)
    ideal = [total_units * w / total_w for w in safe_w]
    alloc = [max(1, int(math.floor(x))) for x in ideal]

    cur_sum = sum(alloc)
    if cur_sum > total_units:
        excess = cur_sum - total_units
        order = sorted(range(n), key=lambda i: (alloc[i], -(ideal[i] - alloc[i]), i), reverse=True)
        for i in order:
            if excess <= 0:
                break
            can_take = alloc[i] - 1
            if can_take > 0:
                take = min(can_take, excess)
                alloc[i] -= take
                excess -= take
    elif cur_sum < total_units:
        deficit = total_units - cur_sum
        order = sorted(range(n), key=lambda i: (ideal[i] - alloc[i], safe_w[i], -i), reverse=True)
        idx = 0
        while deficit > 0:
            alloc[order[idx % n]] += 1
            deficit -= 1
            idx += 1
    return alloc


def _split_script_paragraphs(raw_script: str, max_chars: int, *, lang: str = "my") -> tuple[list[dict[str, Any]], str]:
    text = "" if raw_script is None else str(raw_script)
    if text.startswith("\ufeff"):
        text = text[1:]

    raw_items: list[tuple[str, str, str]] = []
    carry_speaker = ""
    for raw_para in re.split(r"\r\n|\n|\r", text):
        if raw_para == "":
            continue
        unwrapped = sanitize_burmese_raw_input(raw_para)
        if not unwrapped.strip():
            continue
        spk, body = parse_speaker_role_prefix(unwrapped)
        if spk and not body.strip():
            # Stand-alone speaker header line (`[小孩]`) carries over to subsequent paragraphs
            carry_speaker = spk
            continue
        eff_spk = spk or carry_speaker
        if spk:
            carry_speaker = spk
        if not body.strip():
            continue
        raw_items.append((raw_para, body, eff_spk))

    cleaned_joined = strip_trailing_hashtags("\n".join(p for _, p, _ in raw_items))
    cleaned_list = [p for p in cleaned_joined.split("\n") if p.strip()]

    paragraphs: list[dict[str, Any]] = []
    expected_pieces: list[str] = []

    for idx_p, para in enumerate(cleaned_list):
        raw_para = raw_items[idx_p][0] if idx_p < len(raw_items) and para == raw_items[idx_p][1] else para
        speaker_name = raw_items[idx_p][2] if idx_p < len(raw_items) else ""
        # Pass `raw_para` only when `para` itself remains outer-quoted after unwrapping,
        # preventing `split_burmese_script_to_lines` from stripping real quotes a second time.
        split_input = raw_para if (len(para) >= 2 and para.startswith('"') and para.endswith('"')) else para
        para_lines = split_burmese_script_to_lines(split_input, max_chars=max_chars, lang=lang)
        if "".join(para_lines) != para:
            raise ValueError("Intra-paragraph split altered characters")

        paragraphs.append(
            {
                "paragraph_index": len(paragraphs) + 1,
                "speaker": speaker_name,
                "raw": para,
                "lines": para_lines,
            }
        )
        expected_pieces.append(para)

    return paragraphs, "".join(expected_pieces)


def _resolve_cue_style_assignments(
    paragraphs: list[dict[str, Any]],
    cue_records: list[dict[str, Any]],
    *,
    style_code: str = "",
    secondary_style_code: str = "",
    speaker_styles: str | dict[str, str] | None = None,
) -> dict[str, Any]:
    primary = str(style_code or "").strip()
    if "{{" in primary:
        primary = ""
    secondary = str(secondary_style_code or "").strip()
    if "{{" in secondary:
        secondary = ""
    spk_map = (
        dict(speaker_styles)
        if isinstance(speaker_styles, dict)
        else _parse_speaker_styles_arg(str(speaker_styles or ""))
    )

    para_speaker_by_idx = {int(p["paragraph_index"]): str(p.get("speaker") or "").strip() for p in paragraphs}
    ordered_speakers: list[str] = []
    for p in paragraphs:
        sp = str(p.get("speaker") or "").strip()
        if sp and sp not in ordered_speakers:
            ordered_speakers.append(sp)

    auto_map: dict[str, str] = {}
    if ordered_speakers:
        for i, sp in enumerate(ordered_speakers):
            if sp in spk_map:
                auto_map[sp] = spk_map[sp]
            elif i == 0 and primary:
                auto_map[sp] = primary
            elif i >= 1 and secondary:
                auto_map[sp] = secondary
            elif primary:
                auto_map[sp] = primary

    cues_out: list[dict[str, Any]] = []
    styles_used: list[str] = []
    for c in cue_records:
        p_idx = int(c["paragraph_index"])
        spk = para_speaker_by_idx.get(p_idx, "")
        assigned = spk_map.get(spk) or auto_map.get(spk) or primary
        if not spk and secondary and not ordered_speakers and len(paragraphs) >= 2:
            # If no explicit speaker tags were written in text, keep primary unless explicitly mapped
            assigned = primary
        if assigned and assigned not in styles_used:
            styles_used.append(assigned)
        c["speaker"] = spk
        c["style_code"] = assigned
        cues_out.append(
            {
                "index": int(c["index"]),
                "paragraph_index": p_idx,
                "speaker": spk,
                "style_code": assigned,
            }
        )

    return {
        "style_code": primary,
        "secondary_style_code": secondary,
        "speaker_styles": {**auto_map, **spk_map},
        "styles_used": styles_used,
        "dual_style_active": len(styles_used) >= 2,
        "cues": cues_out,
    }


def build_prayer_line_srt(
    script_text: str,
    tts_dur_sec: float,
    out_srt: Path | None = None,
    *,
    max_chars: int | None = None,
    fps: int = 30,
    paragraph_pause_sec: float = 0.30,
    lang: str = "my",
    style_code: str = "",
    secondary_style_code: str = "",
    speaker_styles: str | dict[str, str] | None = None,
    cue_styles_out: Path | None = None,
) -> dict[str, Any]:
    """Split prayer script strictly per paragraph into line-level SRT mapped to `tts_dur_sec`."""
    eff_lang = normalize_linebreak_lang(lang)
    eff_max_chars = default_max_codepoints_for_lang(eff_lang) if max_chars is None else int(max_chars)
    dur_sec = float(tts_dur_sec)
    if not math.isfinite(dur_sec) or dur_sec <= 0.0:
        raise ValueError(f"tts_dur_sec must be > 0, got {tts_dur_sec!r}")
    eff_fps = int(fps)
    if eff_fps <= 0:
        raise ValueError(f"fps must be > 0, got {fps!r}")
    eff_pause_sec = max(0.0, float(paragraph_pause_sec))

    paragraphs, expected_concat = _split_script_paragraphs(script_text, max_chars=eff_max_chars, lang=eff_lang)
    if not paragraphs:
        raise ValueError("Script contains no non-empty paragraphs")

    flat_lines: list[tuple[int, str]] = []
    cues_per_paragraph: list[int] = []
    for p in paragraphs:
        cues_per_paragraph.append(len(p["lines"]))
        for ln in p["lines"]:
            flat_lines.append((p["paragraph_index"], ln))

    num_cues = len(flat_lines)
    if num_cues == 0:
        raise ValueError("Produced zero subtitle cues")

    actual_concat = "".join(ln for _, ln in flat_lines)
    if actual_concat != expected_concat:
        raise ValueError("Verbatim concatenation mismatch against original script")

    exempt_cues: list[int] = []
    for idx, (_, ln) in enumerate(flat_lines, 1):
        if "\n" in ln or "\r" in ln:
            raise ValueError(f"Cue #{idx} is not single-line: {ln!r}")
        lstrip_txt = ln.lstrip()
        if lstrip_txt and lstrip_txt[0] in CLOSING_PUNCT_PREFIX:
            raise ValueError(f"Cue #{idx} starts with closing punctuation: {ln!r}")
        vres = validate_burmese_cue(ln, max_chars=eff_max_chars, lang=eff_lang)
        if not vres["ok"]:
            raise ValueError(f"Cue #{idx} failed linebreak validation ({'; '.join(vres['errors'])}): {ln!r}")
        if vres["exempt"]:
            exempt_cues.append(idx)

    weights = [max(1, len(re.sub(r"\s+", "", ln))) for _, ln in flat_lines]
    num_gaps = max(0, len(paragraphs) - 1)
    max_frame = int(math.floor(dur_sec * eff_fps + 1e-6))
    max_ms = int(round(dur_sec * 1000.0))

    cue_records: list[dict[str, Any]] = []
    if max_frame >= num_cues:
        raw_pause_f = int(round(eff_pause_sec * eff_fps)) if num_gaps > 0 else 0
        desired_pause_total = num_gaps * raw_pause_f
        max_pause_budget = max(0, min(max_frame - num_cues, int(round(max_frame * 0.45))))
        pause_total = min(desired_pause_total, max_pause_budget)
        gap_frames = [0] * num_gaps
        if num_gaps > 0 and pause_total > 0:
            base_g, rem_g = divmod(pause_total, num_gaps)
            for gi in range(num_gaps):
                gap_frames[gi] = base_g + (1 if gi < rem_g else 0)

        speech_frames = max_frame - sum(gap_frames)
        cue_durs = _allocate_counts_largest_remainder(weights, speech_frames)

        cursor_f = 0
        cue_idx = 0
        prev_ef = 0
        for p_idx, p in enumerate(paragraphs):
            for ln in p["lines"]:
                sf = cursor_f
                ef = sf + cue_durs[cue_idx]
                if sf < prev_ef or ef <= sf or ef > max_frame:
                    raise RuntimeError(f"Frame invariant violated on cue #{cue_idx + 1}: [{sf}, {ef}) prev={prev_ef} max={max_frame}")
                s_ms = min(max_ms, int(round(sf * 1000.0 / eff_fps)))
                e_ms = min(max_ms, int(round(ef * 1000.0 / eff_fps)))
                if e_ms <= s_ms:
                    e_ms = min(max_ms, s_ms + 1)
                cue_records.append(
                    {
                        "index": cue_idx + 1,
                        "paragraph_index": p["paragraph_index"],
                        "start_f": sf,
                        "end_f": ef,
                        "start_ms": s_ms,
                        "end_ms": e_ms,
                        "start_sec": round(s_ms / 1000.0, 3),
                        "end_sec": round(e_ms / 1000.0, 3),
                        "start_tc": ms_to_tc(s_ms),
                        "end_tc": ms_to_tc(e_ms),
                        "text": ln,
                        "char_len": count_burmese_codepoints(ln),
                    }
                )
                prev_ef = ef
                cursor_f = ef
                cue_idx += 1
            if p_idx < num_gaps:
                cursor_f += gap_frames[p_idx]
    else:
        # Sub-frame fallback when duration * fps < num_cues: allocate integer milliseconds within [0, max_ms]
        if max_ms < num_cues:
            raise ValueError(f"tts_dur_sec ({dur_sec:.3f}s = {max_ms}ms) is too short for {num_cues} cues")
        raw_pause_ms = int(round(eff_pause_sec * 1000.0)) if num_gaps > 0 else 0
        desired_pause_ms = num_gaps * raw_pause_ms
        max_pause_ms_budget = max(0, min(max_ms - num_cues, int(round(max_ms * 0.45))))
        pause_ms_total = min(desired_pause_ms, max_pause_ms_budget)
        gap_ms = [0] * num_gaps
        if num_gaps > 0 and pause_ms_total > 0:
            base_g, rem_g = divmod(pause_ms_total, num_gaps)
            for gi in range(num_gaps):
                gap_ms[gi] = base_g + (1 if gi < rem_g else 0)

        speech_ms = max_ms - sum(gap_ms)
        cue_ms_durs = _allocate_counts_largest_remainder(weights, speech_ms)

        cursor_ms = 0
        cue_idx = 0
        for p_idx, p in enumerate(paragraphs):
            for ln in p["lines"]:
                s_ms = cursor_ms
                e_ms = s_ms + cue_ms_durs[cue_idx]
                sf = int(math.floor((s_ms / 1000.0) * eff_fps + 0.5))
                ef = max(sf + 1, int(math.floor((e_ms / 1000.0) * eff_fps + 0.5)))
                cue_records.append(
                    {
                        "index": cue_idx + 1,
                        "paragraph_index": p["paragraph_index"],
                        "start_f": sf,
                        "end_f": ef,
                        "start_ms": s_ms,
                        "end_ms": e_ms,
                        "start_sec": round(s_ms / 1000.0, 3),
                        "end_sec": round(e_ms / 1000.0, 3),
                        "start_tc": ms_to_tc(s_ms),
                        "end_tc": ms_to_tc(e_ms),
                        "text": ln,
                        "char_len": count_burmese_codepoints(ln),
                    }
                )
                cursor_ms = e_ms
                cue_idx += 1
            if p_idx < num_gaps:
                cursor_ms += gap_ms[p_idx]

    srt_blocks = [
        f"{c['index']}\r\n{c['start_tc']} --> {c['end_tc']}\r\n{c['text']}\r\n\r\n"
        for c in cue_records
    ]
    srt_text = "\ufeff" + "".join(srt_blocks)

    style_summary = _resolve_cue_style_assignments(
        paragraphs,
        cue_records,
        style_code=style_code,
        secondary_style_code=secondary_style_code,
        speaker_styles=speaker_styles,
    )
    cue_styles_path_str: str | None = None
    if cue_styles_out is not None and (
        style_summary["style_code"]
        or style_summary["secondary_style_code"]
        or style_summary["speaker_styles"]
    ):
        cs_p = Path(cue_styles_out)
        cs_p.parent.mkdir(parents=True, exist_ok=True)
        cs_p.write_text(json.dumps(style_summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        cue_styles_path_str = str(cs_p)

    out_path_str: str | None = None
    if out_srt is not None:
        out_p = Path(out_srt)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_bytes(srt_text.encode("utf-8"))
        out_path_str = str(out_p)

    return {
        "ok": True,
        "paragraphs": len(paragraphs),
        "cues": len(cue_records),
        "cues_per_paragraph": cues_per_paragraph,
        "tts_dur_sec": round(dur_sec, 4),
        "actual_end_sec": round(cue_records[-1]["end_ms"] / 1000.0, 3),
        "max_chars": eff_max_chars,
        "max_cue_char_len": max(c["char_len"] for c in cue_records),
        "fps": eff_fps,
        "paragraph_pause_sec": eff_pause_sec,
        "exempt_cues": exempt_cues,
        "out_srt": out_path_str,
        "cue_styles_json": cue_styles_path_str,
        "cue_styles": style_summary,
        "srt_text": srt_text,
        "cue_list": cue_records,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Build intra-paragraph line-level Burmese SRT for prayer-scroll pipeline (pure stdlib)"
    )
    ap.add_argument("--script", required=True, help="Path to original UTF-8 Burmese script (.txt)")
    ap.add_argument("--tts-probe", default="", help="Path to TTS ffprobe JSON (or audio file)")
    ap.add_argument("--tts-dur", type=float, default=None, help="Explicit TTS duration in seconds")
    ap.add_argument("--out", required=True, help="Output line-level SRT path (e.g. _official/prayer_lines.srt)")
    ap.add_argument("--cue-styles-out", default="", help="Optional output JSON for per-cue speaker/style mapping")
    ap.add_argument("--style-code", default="", help="Primary subtitle style code")
    ap.add_argument("--secondary-style-code", default="", help="Optional secondary subtitle style code (dual speaker)")
    ap.add_argument("--speaker-styles", default="", help="Optional speaker=style mapping (e.g. 小孩=S-238;老人=S-633)")
    ap.add_argument("--lang", default=os.environ.get("REELS_LANG", "my"), help="Language code: my (default) or tl")
    ap.add_argument(
        "--max-chars",
        type=int,
        default=None,
        help="Max code points per line (default: 23 for my, 32 for tl)",
    )
    ap.add_argument("--fps", type=int, default=30, help="Timeline FPS (default: 30)")
    ap.add_argument(
        "--paragraph-pause",
        type=float,
        default=0.30,
        help="Inter-paragraph pause in seconds when time budget allows (default: 0.30)",
    )
    args = ap.parse_args(argv)

    script_p = Path(args.script)
    if not script_p.is_file():
        print(f"FAIL: script file not found: {script_p}", file=sys.stderr)
        return 2

    if args.tts_dur is not None:
        tts_dur = float(args.tts_dur)
    elif args.tts_probe:
        probe_p = Path(args.tts_probe)
        if not probe_p.is_file():
            for alt_name in ("tts_voice.wav", "tts_voice.mp3", "tts_voice.m4a"):
                cand = probe_p.parent / alt_name
                if cand.is_file():
                    probe_p = cand
                    break
        tts_dur = read_tts_duration(probe_p)
    else:
        ap.error("One of --tts-probe or --tts-dur is required")
        return 2

    script_text = script_p.read_bytes().decode("utf-8")
    cs_out = Path(args.cue_styles_out) if (args.cue_styles_out and "{{" not in args.cue_styles_out) else None
    res = build_prayer_line_srt(
        script_text,
        tts_dur,
        Path(args.out),
        max_chars=args.max_chars,
        fps=args.fps,
        paragraph_pause_sec=args.paragraph_pause,
        lang=args.lang,
        style_code=args.style_code,
        secondary_style_code=args.secondary_style_code,
        speaker_styles=args.speaker_styles,
        cue_styles_out=cs_out,
    )
    print(
        f"PRAYER_LINE_SRT_PASS paragraphs={res['paragraphs']} cues={res['cues']} "
        f"dur={res['tts_dur_sec']:.3f}s max_len={res['max_cue_char_len']}/{res['max_chars']} -> {res['out_srt']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
