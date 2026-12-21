#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Oral-broadcast (口播线) A2 Burmese subtitle splitter, acoustic aligner & direct lock (W7).

Features:
- Unwraps Google Sheet multiline RFC-4180 cell quotes (`normalize_spreadsheet_cell_quotes`)
  before paragraph splitting while preserving verbatim Burmese codepoint order 100%.
- Auto-discovers master audio (`clips["master_audio"]` -> `母版_音频.mp3/.m4a` -> `母版.mp4`)
  and runs BurmaSub Studio's Silero VAD + MMS-FA CTC forced alignment + `BoundaryRefiner`
  (global across master audio when `--segments` omitted; locked per-clip when `--segments` set).
- Tier-2 fallback (`multi_island_fallback_needs_review`) splits clips across `speech_islands`
  (dropping >=0.35s internal silences), weights cues by Burmese syllables, prefers sentence/clause
  stops at clip boundaries, and refines bounds via RMS hysteresis when audio is readable.
- Splits cues with canonical `burmese_linebreak.split_burmese_script_to_lines` (<=23cp + long-word
  exemption), writes draft SRT, locks via `srt_lock.lock_srt`, and emits acoustic QA to `a2_meta.json`.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from contextlib import nullcontext
from pathlib import Path
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from burmese_linebreak import (  # noqa: E402
    GEN_ATOM_RE,
    LO_ATOM_RE,
    MAX_BURMESE_CODEPOINTS,
    ORPHAN_MARK_START_RE,
    PREFIX_ATOM_RE,
    bind_burmese_atoms,
    count_decorative_emojis,
    default_max_codepoints_for_lang,
    normalize_linebreak_lang,
    sanitize_burmese_raw_input,
    split_burmese_paragraph_to_atoms,
    split_burmese_script_to_lines,
    strip_decorative_emojis,
    strip_trailing_hashtags,
    validate_burmese_cue,
)
from burmese_text_align import (  # noqa: E402
    count_burmese_syllables,
    normalize_spreadsheet_cell_quotes,
)
from srt_lock import lock_srt, ms_to_tc  # noqa: E402
from stage_timer import stage  # noqa: E402
from verify_lock import verify_against_lock  # noqa: E402

CLOSING_PUNCT_PREFIX = "၊။,.:;!?)]}"
DELIM_LINE_RE = re.compile(r"^\s*(?:={3,}|-{3,})\s*$")
TRAILING_HYPHEN_RE = re.compile(r"[-–—]\s*\Z")
FULL_STOP_END_RE = re.compile(r"\u104B[”\"')\]]*\s*\Z")
CLAUSE_STOP_END_RE = re.compile(r"\u104A[”\"')\]]*\s*\Z")
MYANMAR_CHAR_RE = re.compile(r"[\u1000-\u109F\uAA60-\uAA7F]")
INTERNAL_SILENCE_SPLIT_SEC = 0.35


def _join_cleaned_paragraphs(cleaned: list[str]) -> str:
    """Join cleaned paragraphs without fusing adjacent words across line breaks."""
    out: list[str] = []
    for seg in cleaned:
        if not seg:
            continue
        if out:
            prev = out[-1]
            if (
                not prev[-1].isspace()
                and prev[-1] not in ("၊", "။")
                and not seg[0].isspace()
                and seg[0] not in CLOSING_PUNCT_PREFIX
            ):
                out.append(" ")
        out.append(seg)
    return "".join(out)


def _clean_text_preserve_spaces(raw_text: str, *, strip_hashtags: bool = True) -> str:
    """Unwrap Google Sheet cell quotes, strip decorative emojis and optional trailing hashtags without fusing words."""
    raw = normalize_spreadsheet_cell_quotes("" if raw_text is None else str(raw_text))
    paras = re.split(r"\r\n|\n|\r", raw)
    cleaned = [
        strip_decorative_emojis(sanitize_burmese_raw_input(p))
        for p in paras
        if p != ""
    ]
    cleaned = [c for c in cleaned if c != ""]
    if strip_hashtags and cleaned:
        joined_tags = strip_trailing_hashtags("\n".join(cleaned))
        cleaned = [c for c in joined_tags.split("\n") if c != ""]
    return _join_cleaned_paragraphs(cleaned)


def _strip_crlf_only(raw_text: str, *, strip_hashtags: bool = True) -> str:
    raw = normalize_spreadsheet_cell_quotes("" if raw_text is None else str(raw_text))
    paras = [strip_decorative_emojis(p) for p in re.split(r"\r\n|\n|\r", raw) if p != ""]
    paras = [p for p in paras if p != ""]
    if strip_hashtags and paras:
        joined_tags = strip_trailing_hashtags("\n".join(paras))
        paras = [p for p in joined_tags.split("\n") if p != ""]
    return _join_cleaned_paragraphs(paras)


def _match_segments_to_flat(segs: list[str], flat_script: str) -> list[str] | None:
    """Match cleaned per-clip segments to flat_script, absorbing single boundary spaces from emoji/line seams."""
    if "".join(segs) == flat_script:
        return segs
    adjusted: list[str] = []
    pos = 0
    n_flat = len(flat_script)
    for idx, seg in enumerate(segs):
        if not seg:
            adjusted.append("")
            continue
        if not flat_script.startswith(seg, pos):
            if idx > 0 and pos < n_flat and flat_script[pos] == " " and flat_script.startswith(seg, pos + 1):
                prev_i = len(adjusted) - 1
                while prev_i >= 0 and adjusted[prev_i] == "":
                    prev_i -= 1
                if prev_i >= 0:
                    adjusted[prev_i] += " "
                else:
                    seg = " " + seg
                pos += 1
            else:
                return None
        adjusted.append(seg)
        pos += len(seg)
    if pos == n_flat and "".join(adjusted) == flat_script:
        return adjusted
    return None


def _first_diff_summary(expected: str, actual: str) -> str:
    min_len = min(len(expected), len(actual))
    diff_idx = min_len
    for idx in range(min_len):
        if expected[idx] != actual[idx]:
            diff_idx = idx
            break
    lo = max(0, diff_idx - 16)
    hi = diff_idx + 24
    return (
        f"len(segments_concat)={len(actual)} vs len(flat_script)={len(expected)}; "
        f"first diff at code point {diff_idx}: "
        f"got {actual[lo:hi]!r} vs expected {expected[lo:hi]!r}"
    )


def parse_segments_file(segments_path: Path) -> list[str]:
    """Load per-clip text segments from .json (list of str or {text}) or .txt."""
    p = Path(segments_path)
    if not p.is_file():
        raise FileNotFoundError(f"Segments file not found: {p}")

    raw = p.read_text(encoding="utf-8-sig")
    if p.suffix.lower() == ".json":
        data = json.loads(raw)
        if isinstance(data, dict) and isinstance(data.get("segments"), list):
            items = data["segments"]
        elif isinstance(data, list):
            items = data
        else:
            raise ValueError(f"Segments JSON must be a list of strings or dicts with 'text': {p}")

        out: list[str] = []
        for idx, item in enumerate(items):
            if isinstance(item, str):
                out.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                out.append(item["text"])
            else:
                raise ValueError(f"Invalid segment entry #{idx} in {p}: expected str or dict with 'text'")
        return out

    lines = re.split(r"\r\n|\n|\r", raw.lstrip("\ufeff"))
    start = 0
    end = len(lines)
    while start < end and lines[start].strip() == "":
        start += 1
    while end > start and lines[end - 1].strip() == "":
        end -= 1
    trimmed = lines[start:end]
    if not trimmed:
        return []

    if any(DELIM_LINE_RE.match(ln) for ln in trimmed):
        blocks: list[list[str]] = [[]]
        for ln in trimmed:
            if DELIM_LINE_RE.match(ln):
                blocks.append([])
            elif ln.strip() != "":
                blocks[-1].append(ln)
        if blocks and not blocks[0] and DELIM_LINE_RE.match(trimmed[0]):
            blocks = blocks[1:]
        if blocks and not blocks[-1] and DELIM_LINE_RE.match(trimmed[-1]):
            blocks = blocks[:-1]
        return ["\n".join(blk) for blk in blocks]

    has_internal_blanks = any(ln.strip() == "" for ln in trimmed)
    if has_internal_blanks:
        str_blocks: list[str] = []
        cur: list[str] = []
        for ln in trimmed:
            if ln.strip() == "":
                if cur:
                    str_blocks.append("\n".join(cur))
                    cur = []
            else:
                cur.append(ln)
        if cur:
            str_blocks.append("\n".join(cur))
        return str_blocks

    return [ln for ln in trimmed if ln.strip() != ""]


def _clip_speech_weight(clip: dict) -> float:
    islands = clip.get("speech_islands")
    if isinstance(islands, list) and islands:
        isl_sum = 0.0
        for isl in islands:
            if not isinstance(isl, dict):
                continue
            d = float(isl.get("duration_sec") or 0.0)
            if d <= 0.0:
                s = float(isl.get("start_sec") or 0.0)
                e = float(isl.get("end_sec") or 0.0)
                d = max(0.0, e - s)
            isl_sum += d
        if isl_sum > 0.0:
            return isl_sum
    act = float(clip.get("active_dur_sec") or 0.0)
    if act > 0.0:
        return act
    sp_s = float(clip.get("speech_start_sec") or 0.0)
    sp_e = float(clip.get("speech_end_sec") or 0.0)
    if sp_e > sp_s:
        return sp_e - sp_s
    dur = float(clip.get("duration_sec") or 0.0)
    if dur > 0.0:
        return dur
    frames = int(clip.get("frames") or 0)
    fps = float(clip.get("fps") or 30.0)
    if frames > 0 and fps > 0.0:
        return frames / fps
    return 1.0


def _is_basic_chunk_boundary(atoms: list[str], idx: int) -> bool:
    if idx <= 0 or idx >= len(atoms):
        return False
    nxt = atoms[idx]
    if not nxt:
        return False
    if ORPHAN_MARK_START_RE.match(nxt):
        return False
    lstrip_nxt = nxt.lstrip()
    if lstrip_nxt and lstrip_nxt[0] in CLOSING_PUNCT_PREFIX:
        return False
    return True


def _is_legal_chunk_boundary(atoms: list[str], idx: int) -> bool:
    if not _is_basic_chunk_boundary(atoms, idx):
        return False
    prev = atoms[idx - 1]
    if prev and (
        TRAILING_HYPHEN_RE.search(prev)
        or PREFIX_ATOM_RE.search(prev)
        or GEN_ATOM_RE.search(prev)
    ):
        return False
    return True


def allocate_proportional_chunks(
    flat_script: str,
    clips: list[dict],
    max_chars: int = MAX_BURMESE_CODEPOINTS,
    *,
    lang: str = "my",
) -> list[str]:
    """Distribute flat_script proportionally across clips, snapping strictly to bound atom boundaries."""
    k = len(clips)
    if k <= 0:
        raise ValueError("clips list is empty")
    if k == 1:
        return [flat_script]

    raw_atoms = split_burmese_paragraph_to_atoms(flat_script, lang=lang)
    atoms = bind_burmese_atoms(raw_atoms, max_chars=max_chars, lang=lang)
    if "".join(atoms) != flat_script:
        raise ValueError("Internal error: bind_burmese_atoms did not preserve flat_script")

    m = len(atoms)
    if m == 0:
        return [""] * k

    cum_ends: list[int] = []
    acc = 0
    for at in atoms:
        acc += len(at)
        cum_ends.append(acc)

    weights = [_clip_speech_weight(c) for c in clips]
    total_w = sum(weights)
    if total_w <= 0.0:
        weights = [1.0] * k
        total_w = float(k)

    legal_indices = [j for j in range(1, m) if _is_legal_chunk_boundary(atoms, j)]
    if not legal_indices:
        legal_indices = [j for j in range(1, m) if _is_basic_chunk_boundary(atoms, j)]
    if not legal_indices:
        legal_indices = list(range(1, m))

    total_chars = len(flat_script)
    splits = [0]
    w_acc = 0.0

    for i in range(1, k):
        w_acc += weights[i - 1]
        target = total_chars * (w_acc / total_w)
        prev_b = splits[-1]
        prev_chars = cum_ends[prev_b - 1] if prev_b > 0 else 0
        remaining_clips = k - i

        strict_cands = [j for j in legal_indices if prev_b < j <= m - remaining_clips]
        if strict_cands:
            cands = strict_cands
        else:
            relaxed_cands = [j for j in legal_indices if j >= prev_b]
            cands = relaxed_cands if relaxed_cands else [prev_b]

        def _split_score(j: int) -> tuple[float, int]:
            cur_end = cum_ends[j - 1] if j > 0 else 0
            dist = abs(cur_end - target)
            pen = 0.0
            prev_at = atoms[j - 1] if 0 < j <= m else ""
            if 0 < j < m and LO_ATOM_RE.search(atoms[j]):
                pen += 4.0
            if prev_at:
                if TRAILING_HYPHEN_RE.search(prev_at):
                    pen += 25.0
                if PREFIX_ATOM_RE.search(prev_at) or GEN_ATOM_RE.search(prev_at):
                    pen += 15.0
                if FULL_STOP_END_RE.search(prev_at):
                    pen -= 10.0
                elif CLAUSE_STOP_END_RE.search(prev_at):
                    pen -= 5.0
            chunk_len = cur_end - prev_chars
            chunk_stripped = len(flat_script[prev_chars:cur_end].strip())
            if (0 < chunk_len < 6) or (chunk_len > 0 and chunk_stripped < 6):
                pen += 14.0
            if i == k - 1:
                tail_len = total_chars - cur_end
                tail_stripped = len(flat_script[cur_end:].strip())
                if (0 < tail_len < 6) or (tail_len > 0 and tail_stripped < 6):
                    pen += 14.0
            return (dist + pen, j)

        best_j = min(cands, key=_split_score)
        splits.append(best_j)

    splits.append(m)
    chunks = ["".join(atoms[splits[i] : splits[i + 1]]) for i in range(k)]
    if "".join(chunks) != flat_script:
        raise ValueError("Internal error: proportional chunk allocation lost or altered characters")
    return chunks


def _cue_timing_weight(text: str) -> int:
    s = (text or "").strip()
    if not s:
        return 1
    if MYANMAR_CHAR_RE.search(s):
        return max(1, count_burmese_syllables(s))
    return max(1, len(text))


def _merge_close_frame_islands(
    raw_islands: list[tuple[int, int]],
    fps: float,
    min_gap_sec: float = INTERNAL_SILENCE_SPLIT_SEC,
) -> list[tuple[int, int]]:
    if not raw_islands:
        return []
    ordered = sorted((s, e) for s, e in raw_islands if e > s)
    if not ordered:
        return []
    merged: list[list[int]] = [[ordered[0][0], ordered[0][1]]]
    eff_fps = max(1.0, float(fps))
    for s_f, e_f in ordered[1:]:
        gap_sec = (s_f - merged[-1][1]) / eff_fps
        if gap_sec < min_gap_sec - 1e-6:
            merged[-1][1] = max(merged[-1][1], e_f)
        else:
            merged.append([s_f, e_f])
    return [(s, e) for s, e in merged]


def _resolve_clip_frames(clips: list[dict], total_frames: int, fps: float) -> list[dict]:
    resolved: list[dict] = []
    cursor_f = 0
    for idx, c in enumerate(clips, 1):
        frames = int(c.get("frames") or 0)
        start_f = int(c["start_frame"]) if "start_frame" in c else cursor_f
        end_f = int(c["end_frame"]) if "end_frame" in c else (start_f + frames)
        cursor_f = end_f

        clip_s = max(0, min(start_f, total_frames))
        clip_e = max(clip_s, min(end_f, total_frames))

        if "timeline_speech_start_f" in c and "timeline_speech_end_f" in c:
            sp_s_f = int(c["timeline_speech_start_f"])
            sp_e_f = int(c["timeline_speech_end_f"])
        elif "speech_start_f" in c and "speech_end_f" in c:
            sp_s_f = start_f + int(c["speech_start_f"])
            sp_e_f = start_f + int(c["speech_end_f"])
        elif "speech_start_sec" in c and "speech_end_sec" in c:
            sp_s_f = start_f + int(round(float(c["speech_start_sec"]) * fps))
            sp_e_f = start_f + int(round(float(c["speech_end_sec"]) * fps))
        else:
            sp_s_f, sp_e_f = clip_s, clip_e

        sp_s_f = max(clip_s, min(sp_s_f, clip_e))
        sp_e_f = max(sp_s_f, min(sp_e_f, clip_e))

        raw_islands: list[tuple[int, int]] = []
        if isinstance(c.get("speech_islands"), list):
            for isl in c["speech_islands"]:
                if not isinstance(isl, dict):
                    continue
                if "timeline_start_f" in isl and "timeline_end_f" in isl:
                    is_f = int(isl["timeline_start_f"])
                    ie_f = int(isl["timeline_end_f"])
                elif "start_f" in isl and "end_f" in isl:
                    is_f = start_f + int(isl["start_f"])
                    ie_f = start_f + int(isl["end_f"])
                else:
                    is_f = start_f + int(round(float(isl.get("start_sec") or 0.0) * fps))
                    ie_f = start_f + int(round(float(isl.get("end_sec") or 0.0) * fps))
                is_f = max(clip_s, min(is_f, clip_e))
                ie_f = max(is_f, min(ie_f, clip_e))
                if ie_f > is_f:
                    raw_islands.append((is_f, ie_f))
        speech_islands = _merge_close_frame_islands(raw_islands, fps=fps)

        used_fallback = False
        if speech_islands:
            win_s_f = speech_islands[0][0]
            win_e_f = speech_islands[-1][1]
        elif sp_e_f <= sp_s_f:
            win_s_f, win_e_f = clip_s, clip_e
            used_fallback = True
            if win_e_f > win_s_f:
                speech_islands = [(win_s_f, win_e_f)]
        else:
            win_s_f, win_e_f = sp_s_f, sp_e_f
            speech_islands = [(win_s_f, win_e_f)]

        resolved.append({
            "clip_index": int(c.get("index") or idx),
            "clip_start_f": clip_s,
            "clip_end_f": clip_e,
            "speech_start_sec": float(c.get("speech_start_sec") or 0.0),
            "speech_end_sec": float(c.get("speech_end_sec") or 0.0),
            "window_start_f": win_s_f,
            "window_end_f": win_e_f,
            "speech_islands": speech_islands,
            "used_fallback": used_fallback,
        })
    return resolved


def _allocate_cue_frames(
    lines: list[str],
    win_s_f: int,
    win_e_f: int,
    clip_start_f: int,
    clip_end_f: int,
    total_frames: int,
    prev_end_f: int,
) -> list[tuple[int, int, str]]:
    n = len(lines)
    if n == 0:
        return []

    eff_s = max(prev_end_f, win_s_f)
    eff_e = max(eff_s, win_e_f)
    if eff_e - eff_s < n:
        eff_e = min(clip_end_f, eff_s + n)
        if eff_e - eff_s < n:
            eff_s = max(prev_end_f, clip_start_f, eff_e - n)
        if eff_e - eff_s < n:
            eff_e = min(total_frames, eff_s + n)

    weights = [_cue_timing_weight(ln) for ln in lines]
    total_w = sum(weights)

    if eff_e - eff_s >= n:
        raw_bounds = [eff_s]
        acc = 0
        span = eff_e - eff_s
        for w in weights[:-1]:
            acc += w
            raw_bounds.append(eff_s + round(span * acc / total_w))
        raw_bounds.append(eff_e)

        out: list[tuple[int, int, str]] = []
        cur_prev = prev_end_f
        for k, ln in enumerate(lines):
            rem_after = n - 1 - k
            f0 = min(max(cur_prev, raw_bounds[k]), eff_e - (n - k))
            max_f1 = eff_e - rem_after
            f1 = min(max(f0 + 1, raw_bounds[k + 1]), max_f1)
            out.append((f0, f1, ln))
            cur_prev = f1
        return out

    # Pathological fallback when total_frames cannot fit 1 frame per cue
    out = []
    cur_prev = prev_end_f
    for ln in lines:
        f0 = cur_prev
        f1 = f0 + 1
        out.append((f0, f1, ln))
        cur_prev = f1
    return out


def _allocate_cues_across_islands(
    lines: list[str],
    islands: list[tuple[int, int]],
    win_s_f: int,
    win_e_f: int,
    clip_start_f: int,
    clip_end_f: int,
    total_frames: int,
    prev_end_f: int,
) -> list[tuple[int, int, str]]:
    """Allocate clip cue lines across non-silent speech islands (dropping >=0.35s internal silences)."""
    n_lines = len(lines)
    if n_lines == 0:
        return []

    valid_islands: list[tuple[int, int]] = []
    cur_floor = prev_end_f
    for s_f, e_f in islands:
        s_adj = max(cur_floor, s_f)
        if e_f > s_adj:
            valid_islands.append((s_adj, e_f))
            cur_floor = e_f

    if len(valid_islands) <= 1:
        if valid_islands:
            is_s, is_e = valid_islands[0]
        else:
            is_s, is_e = win_s_f, win_e_f
        return _allocate_cue_frames(
            lines, is_s, is_e, clip_start_f, clip_end_f, total_frames, prev_end_f
        )

    if n_lines < len(valid_islands):
        top_idx = sorted(
            sorted(
                range(len(valid_islands)),
                key=lambda k: (-(valid_islands[k][1] - valid_islands[k][0]), k),
            )[:n_lines]
        )
        out: list[tuple[int, int, str]] = []
        cur_prev = prev_end_f
        for ln, isl_i in zip(lines, top_idx):
            is_s, is_e = valid_islands[isl_i]
            part = _allocate_cue_frames(
                [ln], is_s, is_e, clip_start_f, clip_end_f, total_frames, cur_prev
            )
            out.extend(part)
            if part:
                cur_prev = part[-1][1]
        return out

    weights = [_cue_timing_weight(ln) for ln in lines]
    cum_w = [0]
    for wt in weights:
        cum_w.append(cum_w[-1] + wt)
    total_w = cum_w[-1]

    isl_durs = [max(1, e - s) for s, e in valid_islands]
    total_dur = sum(isl_durs)

    k_isl = len(valid_islands)
    splits = [0]
    acc_dur = 0
    for idx_i in range(k_isl - 1):
        acc_dur += isl_durs[idx_i]
        target = total_w * (acc_dur / total_dur)
        prev_b = splits[-1]
        rem_islands = k_isl - 1 - idx_i
        cands = range(prev_b + 1, n_lines - rem_islands + 1)

        def _isl_split_cost(j: int) -> tuple[float, int]:
            cost = abs(cum_w[j] - target)
            prev_line = lines[j - 1]
            if FULL_STOP_END_RE.search(prev_line):
                cost -= min(2.5, 0.12 * total_w)
            elif CLAUSE_STOP_END_RE.search(prev_line):
                cost -= min(1.2, 0.06 * total_w)
            return (cost, j)

        splits.append(min(cands, key=_isl_split_cost))
    splits.append(n_lines)

    out_all: list[tuple[int, int, str]] = []
    cur_prev = prev_end_f
    for idx_i, (is_s, is_e) in enumerate(valid_islands):
        sub_lines = lines[splits[idx_i] : splits[idx_i + 1]]
        if not sub_lines:
            continue
        part = _allocate_cue_frames(
            sub_lines, is_s, is_e, clip_start_f, clip_end_f, total_frames, cur_prev
        )
        out_all.extend(part)
        if part:
            cur_prev = part[-1][1]
    return out_all


def _frame_to_ms(frame: int, fps: int) -> int:
    return int(round(frame * 1000.0 / fps))


def _ms_to_qframe(ms: int, fps: int) -> int:
    return int(math.floor((ms / 1000.0) * fps + 0.5))


def _resolve_candidate_file(raw_val: Any, base_dir: Path) -> Path | None:
    s = str(raw_val or "").strip()
    if not s:
        return None
    p = Path(s)
    cands = [p] if p.is_absolute() else [base_dir / p, p]
    for cand in cands:
        try:
            if cand.is_file() and cand.stat().st_size > 0:
                return cand.resolve()
        except OSError:
            continue
    return None


def _discover_audio_path(
    clips_p: Path,
    clips_data: dict,
    out_p: Path,
    project_dir: str | Path | None,
    explicit_audio: str | Path | None,
) -> Path | None:
    if explicit_audio is not None and str(explicit_audio).strip() != "":
        ap = Path(explicit_audio)
        if not ap.is_file():
            raise FileNotFoundError(f"Audio file not found: {ap}")
        return ap.resolve()

    if clips_data.get("master_has_audio") is False and not str(clips_data.get("master_audio") or "").strip():
        return None

    c_dir = clips_p.resolve().parent
    out_parent = out_p.resolve().parent
    proj_cut = (Path(project_dir).resolve() / "01_A粗剪") if project_dir else None

    cand = _resolve_candidate_file(clips_data.get("master_audio"), c_dir)
    if cand is not None:
        return cand

    audio_dirs = [c_dir, out_parent / "01_A粗剪"]
    if proj_cut is not None and proj_cut not in audio_dirs:
        audio_dirs.append(proj_cut)

    for adir in audio_dirs:
        for name in ("母版_音频.mp3", "母版_音频.m4a"):
            p = adir / name
            try:
                if p.is_file() and p.stat().st_size > 0:
                    return p.resolve()
            except OSError:
                continue

    cand_master = _resolve_candidate_file(clips_data.get("master_file"), c_dir)
    if cand_master is not None:
        return cand_master

    for adir in audio_dirs:
        p = adir / "母版.mp4"
        try:
            if p.is_file() and p.stat().st_size > 0:
                return p.resolve()
        except OSError:
            continue

    return None


def _quantize_ms_cues_to_frames(
    cues_ms: list[tuple[int, int, str]],
    fps_int: int,
    min_frame: int,
    max_frame: int,
) -> list[tuple[int, int, str]]:
    """Quantize [start_ms, end_ms] cues into strictly monotonic, non-overlapping integer frames."""
    k = len(cues_ms)
    if k == 0:
        return []
    lo = max(0, int(min_frame))
    hi = max(lo, int(max_frame))

    if hi - lo < k:
        out_tight: list[tuple[int, int, str]] = []
        cur = lo
        for _, _, txt in cues_ms:
            out_tight.append((cur, cur + 1, txt))
            cur += 1
        return out_tight

    spans: list[list[Any]] = []
    prev_f1 = lo
    for idx, (s_ms, e_ms, txt) in enumerate(cues_ms):
        rem_cues = k - idx
        rem_after = rem_cues - 1
        f0 = max(prev_f1, _ms_to_qframe(int(s_ms), fps_int))
        f0 = min(f0, hi - rem_cues)
        f1 = max(f0 + 1, _ms_to_qframe(int(e_ms), fps_int))
        f1 = min(f1, hi - rem_after)
        if f1 <= f0:
            f1 = f0 + 1
        spans.append([f0, f1, txt, int(s_ms), int(e_ms)])
        prev_f1 = f1

    # Preserve non-zero gap (>=1 frame) whenever acoustic next.start_ms - cur.end_ms > 0
    for idx in range(k - 1):
        cur = spans[idx]
        nxt = spans[idx + 1]
        if nxt[3] > cur[4] and nxt[0] <= cur[1]:
            if cur[1] - cur[0] >= 2:
                cur[1] -= 1
            elif nxt[1] - nxt[0] >= 2:
                nxt[0] += 1

    return [(int(s[0]), int(s[1]), str(s[2])) for s in spans]


def _assign_clip_index_by_overlap(f0: int, f1: int, clip_windows: list[dict]) -> int:
    best_idx = int(clip_windows[0]["clip_index"])
    best_ov = -1
    for win in clip_windows:
        ov = min(f1, int(win["clip_end_f"])) - max(f0, int(win["clip_start_f"]))
        if ov > best_ov:
            best_ov = ov
            best_idx = int(win["clip_index"])
    if best_ov > 0:
        return best_idx

    mid = 0.5 * (f0 + f1)
    best_dist = math.inf
    for win in clip_windows:
        w_mid = 0.5 * (int(win["clip_start_f"]) + int(win["clip_end_f"]))
        d = abs(mid - w_mid)
        if d < best_dist:
            best_dist = d
            best_idx = int(win["clip_index"])
    return best_idx


def _compact_qa_entries(cues_with_qa: list[dict[str, Any]]) -> list[dict[str, Any]]:
    compact: list[dict[str, Any]] = []
    for idx, q in enumerate(cues_with_qa, 1):
        qa_obj = q.get("qa") if isinstance(q.get("qa"), dict) else q
        flags: list[str] = []
        for src_flags in (qa_obj.get("flags"), q.get("qa_flags"), q.get("flags")):
            for flg in (src_flags or []):
                if flg and str(flg) not in flags:
                    flags.append(str(flg))
        severity = str(q.get("severity") or qa_obj.get("severity") or "ok")
        if str(qa_obj.get("severity") or "") == "error":
            severity = "error"
        conf = qa_obj.get("confidence", q.get("confidence"))
        sps = qa_obj.get("syllables_per_sec", q.get("syllables_per_sec"))
        sil = q.get("silence_ratio", qa_obj.get("silence_ratio"))
        entry: dict[str, Any] = {
            "index": int(q.get("index") or idx),
            "severity": severity,
            "flags": flags,
        }
        if conf is not None:
            entry["confidence"] = round(float(conf), 4)
        if sps is not None:
            entry["syllables_per_sec"] = round(float(sps), 2)
        if sil is not None:
            entry["silence_ratio"] = round(float(sil), 3)
        if q.get("qa_note"):
            entry["qa_note"] = str(q["qa_note"])
        if q.get("heard_text"):
            entry["heard_text"] = str(q["heard_text"])
        if q.get("expected_text"):
            entry["expected_text"] = str(q["expected_text"])
        compact.append(entry)
    return compact


def _merge_kb_cue_annotations(cues_qa_list: list[dict[str, Any]], cue_annotations: Any) -> None:
    if not cue_annotations:
        return
    for idx_c, item in enumerate(cues_qa_list, 1):
        ann = None
        if isinstance(cue_annotations, dict):
            ann = cue_annotations.get(idx_c) or cue_annotations.get(str(idx_c))
        elif isinstance(cue_annotations, list) and idx_c - 1 < len(cue_annotations):
            ann = cue_annotations[idx_c - 1]
        if not isinstance(ann, dict):
            continue
        flags: list[str] = []
        for src in (item.get("qa_flags"), item.get("flags"), (item.get("qa") or {}).get("flags"), ann.get("qa_flags"), ann.get("flags")):
            for flg in (src or []):
                if flg and str(flg) not in flags:
                    flags.append(str(flg))
        item["qa_flags"] = flags
        item["flags"] = list(flags)
        if isinstance(item.get("qa"), dict):
            item["qa"]["flags"] = list(flags)
        if ann.get("qa_note"):
            item["qa_note"] = str(ann["qa_note"])
        if ann.get("heard_text"):
            item["heard_text"] = str(ann["heard_text"])
        if ann.get("expected_text"):
            item["expected_text"] = str(ann["expected_text"])
        ann_sev = str(ann.get("severity") or "").strip().lower()
        if ann_sev == "error":
            item["severity"] = "error"
            if isinstance(item.get("qa"), dict):
                item["qa"]["severity"] = "error"
        elif flags and str(item.get("severity") or "ok") == "ok":
            item["severity"] = "warn"
            if isinstance(item.get("qa"), dict):
                item["qa"]["severity"] = "warn"


def _build_no_audio_qa(
    all_cues: list[tuple[int, int, str, int]],
    fps_int: int,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    cues_qa: list[dict[str, Any]] = []
    tot_sps = 0.0
    warn_cnt = 0
    flagged: list[int] = []
    for idx, (f0, f1, txt, _clip_idx) in enumerate(all_cues, 1):
        dur_ms = max(1, _frame_to_ms(f1, fps_int) - _frame_to_ms(f0, fps_int))
        syl = count_burmese_syllables(txt)
        sps = round((syl * 1000.0) / max(50, dur_ms), 2)
        tot_sps += sps
        flags: list[str] = []
        if dur_ms < 250:
            flags.append("too_short")
        elif dur_ms > 8000:
            flags.append("too_long")
        severity = "warn" if len(flags) == 1 else ("error" if len(flags) >= 2 else "ok")
        if severity == "warn":
            warn_cnt += 1
        if flags:
            flagged.append(idx)
        cues_qa.append({
            "index": idx,
            "severity": severity,
            "flags": flags,
            "syllables_per_sec": sps,
            "syllable_count": syl,
            "duration_ms": dur_ms,
        })
    n = len(cues_qa)
    summary = {
        "total_cues": n,
        "ok_count": sum(1 for c in cues_qa if c["severity"] == "ok"),
        "warn_count": warn_cnt,
        "error_count": sum(1 for c in cues_qa if c["severity"] == "error"),
        "unaligned_count": 0,
        "low_confidence_count": 0,
        "mean_confidence": 0.0,
        "mean_syllables_per_sec": round(tot_sps / n, 2) if n else 0.0,
        "needs_review": True,
        "flagged_indices": flagged,
    }
    return cues_qa, summary


def _reindex_refined_cues(cues_list: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for idx, c in enumerate(cues_list, 1):
        item = dict(c)
        item["index"] = idx
        out.append(item)
    return out


def _run_mms_per_clip(
    ba: Any,
    discovered_audio: Path,
    clip_windows: list[dict],
    chunks: list[str],
    fps_int: int,
    max_chars: int,
    preset: str,
    models_dir: str | Path | None,
    align_engine: str,
    *,
    lang: str = "my",
) -> tuple[
    list[tuple[int, int, str, int]],
    list[dict],
    list[dict[str, Any]],
    dict[str, Any],
    dict[str, Any] | None,
    list[dict[str, int]],
] | None:
    """Run Silero VAD + MMS-FA per clip in --segments mode so every segment stays inside its clip."""
    is_real_aligner = (
        getattr(ba.align_burmese_cues, "__qualname__", "") == "align_burmese_cues"
        and type(ba.align_burmese_cues).__name__ == "function"
    )
    all_cues: list[tuple[int, int, str, int]] = []
    spans_sec: list[dict] = []
    refined_all: list[dict[str, Any]] = []
    ctc_decode_out: dict[str, Any] | None = None
    speech_islands_out: list[dict[str, int]] = []
    prev_end_f = 0

    if len(clip_windows) > 1 and is_real_aligner:
        full_pcm = ba.decode_audio_pcm_16k(discovered_audio)
        paths = ba.get_model_paths(models_dir)
        vad_res = ba.run_silero_vad(full_pcm, paths["silero_vad_path"])
        em_res = ba.generate_emissions(full_pcm, paths["mms_model_path"], paths["mms_vocab_path"])
        rms_all = ba.compute_rms_frames(full_pcm)
        stride_ms = float(em_res.get("stride_ms") or 20.0)
        n_em = int(em_res["num_frames"])
        speech_islands_out = list(vad_res.get("speech_islands") or [])
        ctc_decode_out = ba.decode_ctc_greedy_spans(
            em_res["log_probs"],
            em_res["vocab"],
            stride_ms=stride_ms,
            blank_id=em_res["blank_id"],
            star_id=em_res["star_id"],
        )
        best_lp_all = ctc_decode_out.get("best_frame_lp") or []
        n_lp_all = len(best_lp_all)

        for win, chunk in zip(clip_windows, chunks):
            lines = (
                split_burmese_script_to_lines(chunk, max_chars=max_chars, unwrap_quotes=False, lang=lang)
                if chunk != ""
                else []
            )
            if lines and win["clip_end_f"] <= win["clip_start_f"]:
                raise ValueError(
                    f"Clip #{win['clip_index']} has non-empty text ({len(chunk)} chars) but zero frames"
                )
            if not lines:
                spans_sec.append({
                    "clip_index": win["clip_index"],
                    "clip_start_f": win["clip_start_f"],
                    "clip_end_f": win["clip_end_f"],
                    "speech_start_sec": round(win["speech_start_sec"], 3),
                    "speech_end_sec": round(win["speech_end_sec"], 3),
                    "window_start_f": win["window_start_f"],
                    "window_end_f": win["window_end_f"],
                    "window_start_sec": round(win["window_start_f"] / fps_int, 3),
                    "window_end_sec": round(win["window_end_f"] / fps_int, 3),
                    "used_fallback": win["used_fallback"],
                    "cue_count": 0,
                })
                continue

            clip_s_f = int(win["clip_start_f"])
            clip_e_f = int(win["clip_end_f"])
            clip_s_ms = _frame_to_ms(clip_s_f, fps_int)
            clip_e_ms = _frame_to_ms(clip_e_f, fps_int)
            clip_dur_ms = max(20, clip_e_ms - clip_s_ms)

            s20 = max(0, min(n_em - 1, int(math.floor(clip_s_ms / stride_ms))))
            e20 = max(s20 + 1, min(n_em, int(math.ceil(clip_e_ms / stride_ms))))
            lp_slice = em_res["log_probs"][s20:e20]
            rms_slice = [
                {**rf, "time_ms": idx_r * 20}
                for idx_r, rf in enumerate(rms_all[s20:e20])
            ]
            sp_probs = vad_res["speech_probs"][s20:e20] if vad_res.get("speech_probs") else None
            isl_slice = []
            for isl in vad_res.get("speech_islands", []):
                is_m = max(0, int(isl["start_ms"]) - clip_s_ms)
                ie_m = min(clip_dur_ms, int(isl["end_ms"]) - clip_s_ms)
                if ie_m > is_m:
                    isl_slice.append({"start_ms": is_m, "end_ms": ie_m})

            try:
                raw_cues = ba.align_lines_mms(
                    lp_slice,
                    lines,
                    em_res["vocab"],
                    stride_ms=stride_ms,
                    blank_id=em_res["blank_id"],
                    star_id=em_res["star_id"],
                    lang=lang,
                )
            except Exception:
                if align_engine == "mms":
                    raise
                return None

            refined = ba.refine_cue_boundaries(
                raw_cues,
                rms_slice,
                clip_dur_ms,
                speech_probs=sp_probs,
                speech_islands=isl_slice,
                preset=preset,
                lang=lang,
            )
            ms_tuples = [
                (clip_s_ms + int(c["start_ms"]), clip_s_ms + int(c["end_ms"]), c["display_text"])
                for c in refined["cues"]
            ]
            q_cues = _quantize_ms_cues_to_frames(
                ms_tuples, fps_int, max(prev_end_f, clip_s_f), clip_e_f
            )
            for f0, f1, txt in q_cues:
                all_cues.append((f0, f1, txt, win["clip_index"]))
                prev_end_f = f1
            for idx_rc, rc in enumerate(refined["cues"]):
                shifted = dict(rc)
                orig_raw = raw_cues[idx_rc] if idx_rc < len(raw_cues) else rc
                orig_rs = int(orig_raw.get("raw_start_ms", 0))
                orig_re = int(orig_raw.get("raw_end_ms", 0))
                shifted["start_ms"] = clip_s_ms + int(rc["start_ms"])
                shifted["end_ms"] = clip_s_ms + int(rc["end_ms"])
                shifted["raw_start_ms"] = clip_s_ms + (orig_rs if orig_re > orig_rs else int(rc["raw_start_ms"]))
                shifted["raw_end_ms"] = clip_s_ms + (orig_re if orig_re > orig_rs else int(rc["raw_end_ms"]))
                w_s = shifted["raw_start_ms"]
                w_e = shifted["raw_end_ms"]
                shifted["heard_roman"] = ba.decode_ctc_window(ctc_decode_out, w_s, w_e)
                if w_e > w_s and n_lp_all > 0:
                    f0_lp = max(0, min(n_lp_all - 1, int(math.floor(w_s / max(1e-6, stride_ms)))))
                    f1_lp = max(f0_lp + 1, min(n_lp_all, int(math.ceil(w_e / max(1e-6, stride_ms)))))
                    best_mean = sum(best_lp_all[f0_lp:f1_lp]) / max(1, f1_lp - f0_lp)
                    shifted["gop_delta"] = round(float(shifted.get("score", 0.0)) - best_mean, 4)
                else:
                    shifted["gop_delta"] = round(float(shifted.get("score", 0.0)), 4)
                refined_all.extend([shifted])

            min_f = min(f0 for f0, _, _ in q_cues)
            max_f = max(f1 for _, f1, _ in q_cues)
            w_sf = min(int(win["window_start_f"]), min_f)
            w_ef = max(int(win["window_end_f"]), max_f)
            spans_sec.append({
                "clip_index": win["clip_index"],
                "clip_start_f": clip_s_f,
                "clip_end_f": clip_e_f,
                "speech_start_sec": round(win["speech_start_sec"], 3),
                "speech_end_sec": round(win["speech_end_sec"], 3),
                "window_start_f": w_sf,
                "window_end_f": w_ef,
                "window_start_sec": round(w_sf / fps_int, 3),
                "window_end_sec": round(w_ef / fps_int, 3),
                "used_fallback": False,
                "cue_count": len(q_cues),
            })
    else:
        for win, chunk in zip(clip_windows, chunks):
            lines = (
                split_burmese_script_to_lines(chunk, max_chars=max_chars, unwrap_quotes=False, lang=lang)
                if chunk != ""
                else []
            )
            if lines and win["clip_end_f"] <= win["clip_start_f"]:
                raise ValueError(
                    f"Clip #{win['clip_index']} has non-empty text ({len(chunk)} chars) but zero frames"
                )
            if not lines:
                spans_sec.append({
                    "clip_index": win["clip_index"],
                    "clip_start_f": win["clip_start_f"],
                    "clip_end_f": win["clip_end_f"],
                    "speech_start_sec": round(win["speech_start_sec"], 3),
                    "speech_end_sec": round(win["speech_end_sec"], 3),
                    "window_start_f": win["window_start_f"],
                    "window_end_f": win["window_end_f"],
                    "window_start_sec": round(win["window_start_f"] / fps_int, 3),
                    "window_end_sec": round(win["window_end_f"] / fps_int, 3),
                    "used_fallback": win["used_fallback"],
                    "cue_count": 0,
                })
                continue

            clip_s_f = int(win["clip_start_f"])
            clip_e_f = int(win["clip_end_f"])
            clip_s_sec = clip_s_f / float(fps_int)
            clip_dur_sec = (clip_e_f - clip_s_f) / float(fps_int)
            clip_s_ms = _frame_to_ms(clip_s_f, fps_int)

            try:
                res = ba.align_burmese_cues(
                    discovered_audio,
                    lines,
                    engine="mms",
                    auto_download=False,
                    preset=preset,
                    models_dir=models_dir,
                    start_sec=clip_s_sec,
                    duration_sec=clip_dur_sec,
                    include_ctc_decode=True,
                    lang=lang,
                )
            except TypeError:
                res = ba.align_burmese_cues(
                    discovered_audio,
                    lines,
                    engine="mms",
                    auto_download=False,
                    preset=preset,
                    models_dir=models_dir,
                    start_sec=clip_s_sec,
                    duration_sec=clip_dur_sec,
                )
            if res.get("engine_used") != "mms_fa_silero":
                if align_engine == "mms":
                    raise RuntimeError(f"MMS alignment fell back on clip #{win['clip_index']}")
                return None

            ms_tuples = [
                (clip_s_ms + int(c["start_ms"]), clip_s_ms + int(c["end_ms"]), c.get("display_text", c.get("text", "")))
                for c in res["aligned_cues"]
            ]
            q_cues = _quantize_ms_cues_to_frames(
                ms_tuples, fps_int, max(prev_end_f, clip_s_f), clip_e_f
            )
            for f0, f1, txt in q_cues:
                all_cues.append((f0, f1, txt, win["clip_index"]))
                prev_end_f = f1
            for rc in res["aligned_cues"]:
                shifted = dict(rc)
                shifted["start_ms"] = clip_s_ms + int(rc.get("start_ms", 0))
                shifted["end_ms"] = clip_s_ms + int(rc.get("end_ms", 0))
                shifted["raw_start_ms"] = clip_s_ms + int(rc.get("raw_start_ms", rc.get("start_ms", 0)))
                shifted["raw_end_ms"] = clip_s_ms + int(rc.get("raw_end_ms", rc.get("end_ms", 0)))
                refined_all.append(shifted)
            for isl in res.get("speech_islands") or []:
                speech_islands_out.append({
                    "start_ms": clip_s_ms + int(isl.get("start_ms", isl.get("startMs", 0))),
                    "end_ms": clip_s_ms + int(isl.get("end_ms", isl.get("endMs", 0))),
                })
            sub_ctc = res.get("ctc_decode")
            if isinstance(sub_ctc, dict):
                if ctc_decode_out is None:
                    ctc_decode_out = {"full_roman": "", "tokens": [], "best_frame_lp": []}
                ctc_decode_out["full_roman"] += str(sub_ctc.get("full_roman") or "")
                for tok in sub_ctc.get("tokens") or []:
                    if isinstance(tok, dict):
                        ctc_decode_out["tokens"].append({
                            **tok,
                            "start_ms": clip_s_ms + int(tok.get("start_ms", 0)),
                            "end_ms": clip_s_ms + int(tok.get("end_ms", 0)),
                        })

            min_f = min(f0 for f0, _, _ in q_cues)
            max_f = max(f1 for _, f1, _ in q_cues)
            w_sf = min(int(win["window_start_f"]), min_f)
            w_ef = max(int(win["window_end_f"]), max_f)
            spans_sec.append({
                "clip_index": win["clip_index"],
                "clip_start_f": clip_s_f,
                "clip_end_f": clip_e_f,
                "speech_start_sec": round(win["speech_start_sec"], 3),
                "speech_end_sec": round(win["speech_end_sec"], 3),
                "window_start_f": w_sf,
                "window_end_f": w_ef,
                "window_start_sec": round(w_sf / fps_int, 3),
                "window_end_sec": round(w_ef / fps_int, 3),
                "used_fallback": False,
                "cue_count": len(q_cues),
            })

    reindexed = _reindex_refined_cues(refined_all)
    qa_summary = ba._summarize_qa(reindexed, engine_used="mms_fa_silero")
    return all_cues, spans_sec, reindexed, qa_summary, ctc_decode_out, speech_islands_out


def build_kb_a2(
    script_path: str | Path,
    clips_path: str | Path,
    out_dir: str | Path,
    segments_path: str | Path | None = None,
    draft_srt_path: str | Path | None = None,
    max_chars: int | None = None,
    project_dir: str | Path | None = None,
    audio_path: str | Path | None = None,
    align_engine: str = "auto",
    offline: bool = False,
    preset: str = "smooth",
    models_dir: str | Path | None = None,
    transcript_path: str | Path | None = None,
    gemini_key_file: str | Path | None = None,
    strict_match: bool = False,
    skip_asr_check: bool = False,
    block_on_mismatch: bool = False,
    out_check_report: str | Path | None = None,
    lang: str = "my",
) -> dict:
    """Build and lock oral-broadcast A2 subtitles from Flow clips.json + original script."""
    if align_engine not in ("auto", "mms", "fallback"):
        raise ValueError(f"Unsupported --align-engine {align_engine!r}; expected auto|mms|fallback")
    if preset not in ("smooth", "tight"):
        raise ValueError(f"Unsupported --preset {preset!r}; expected smooth|tight")

    eff_lang = normalize_linebreak_lang(lang)
    eff_max_chars = default_max_codepoints_for_lang(eff_lang) if max_chars is None else int(max_chars)

    script_p = Path(script_path)
    clips_p = Path(clips_path)
    out_p = Path(out_dir)

    if not script_p.is_file():
        raise FileNotFoundError(f"Script file not found: {script_p}")
    if not clips_p.is_file():
        raise FileNotFoundError(f"clips.json not found: {clips_p}")

    ctx = stage("A2_KB_SUBS", project_dir) if project_dir else nullcontext()
    with ctx:
        raw_script = script_p.read_text(encoding="utf-8-sig")
        stripped_emoji_count = count_decorative_emojis(raw_script)
        flat_script = _clean_text_preserve_spaces(raw_script)
        if not flat_script:
            raise ValueError(f"Input script is empty: {script_p}")

        clips_data = json.loads(clips_p.read_text(encoding="utf-8-sig"))
        clips = clips_data.get("clips")
        if not isinstance(clips, list) or not clips:
            raise ValueError(f"clips.json contains no clips: {clips_p}")

        fps_raw = float(clips_data.get("fps") or clips[0].get("fps") or 30)
        fps_int = max(1, int(round(fps_raw)))
        if "total_frames" in clips_data and int(clips_data["total_frames"]) > 0:
            total_frames = int(clips_data["total_frames"])
        else:
            total_frames = max(
                int(clips[-1].get("end_frame") or 0),
                sum(int(c.get("frames") or 0) for c in clips),
            )
        if total_frames <= 0:
            raise ValueError(f"Invalid total_frames={total_frames} in {clips_p}")

        has_segments = segments_path is not None and str(segments_path).strip() != ""
        chunks: list[str]
        if has_segments:
            raw_segs = parse_segments_file(Path(segments_path))
            if len(raw_segs) != len(clips):
                raise ValueError(
                    f"Segment count mismatch: got {len(raw_segs)} segments for {len(clips)} clips"
                )
            last_seg_idx = max((i for i, s in enumerate(raw_segs) if str(s or "").strip()), default=-1)
            raw_clean = [_strip_crlf_only(s, strip_hashtags=(i == last_seg_idx)) for i, s in enumerate(raw_segs)]
            san_clean = [_clean_text_preserve_spaces(s, strip_hashtags=(i == last_seg_idx)) for i, s in enumerate(raw_segs)]
            matched_raw = _match_segments_to_flat(raw_clean, flat_script)
            matched_san = _match_segments_to_flat(san_clean, flat_script) if matched_raw is None else None
            if matched_raw is not None:
                chunks = matched_raw
            elif matched_san is not None:
                chunks = matched_san
            else:
                raise ValueError(
                    "Segments text mismatch against --script: "
                    + _first_diff_summary(flat_script, "".join(san_clean))
                )
        else:
            chunks = []

        clip_windows = _resolve_clip_frames(clips, total_frames, float(fps_int))
        discovered_audio = _discover_audio_path(clips_p, clips_data, out_p, project_dir, audio_path)
        if align_engine == "mms" and discovered_audio is None:
            raise FileNotFoundError(
                "align_engine='mms' requested, but no audio file found "
                "(--audio / master_audio / 母版_音频.mp3 / 母版.mp4)"
            )

        all_cues: list[tuple[int, int, str, int]] = []
        spans_sec: list[dict] = []
        cues_qa_raw: list[dict[str, Any]] = []
        qa_summary: dict[str, Any] = {}
        align_engine_used = ""
        model_mode = ""
        allocation_mode = ""
        mean_confidence: float | None = None
        fallback_reason: str | None = None
        primary_done = False
        ctc_decode_for_check: dict[str, Any] | None = None
        speech_islands_for_check: list[dict[str, int]] = []

        # Primary Mode: BurmaSub Silero VAD + MMS-FA CTC Forced Alignment + BoundaryRefiner
        if align_engine != "fallback" and discovered_audio is not None:
            import burmese_align as ba  # lazy import: keep top-level stdlib-only

            readiness = ba.ensure_models(models_dir=models_dir, auto_download=not offline)
            if not readiness.get("ready"):
                err_msg = "; ".join(readiness.get("errors") or ["MMS/Silero models or runtime not ready"])
                if align_engine == "mms":
                    raise RuntimeError(f"MMS forced alignment unavailable: {err_msg}")
                fallback_reason = err_msg
            else:
                if has_segments:
                    seg_res = _run_mms_per_clip(
                        ba,
                        discovered_audio,
                        clip_windows,
                        chunks,
                        fps_int,
                        eff_max_chars,
                        preset,
                        models_dir,
                        align_engine,
                        lang=eff_lang,
                    )
                    if seg_res is not None:
                        (
                            all_cues,
                            spans_sec,
                            cues_qa_raw,
                            qa_summary,
                            ctc_decode_for_check,
                            speech_islands_for_check,
                        ) = seg_res
                        allocation_mode = "segments_manifest"
                        align_engine_used = "mms_fa_forced_align"
                        model_mode = "silero_vad+mms_fa"
                        mean_confidence = float(qa_summary.get("mean_confidence", 0.0))
                        primary_done = True
                    else:
                        fallback_reason = "Per-clip CTC alignment fell back to multi-island mode"
                else:
                    cue_lines = split_burmese_script_to_lines(
                        flat_script, max_chars=eff_max_chars, unwrap_quotes=False, lang=eff_lang
                    )
                    if not cue_lines:
                        raise ValueError("kb_a2 produced zero subtitle cues from script")
                    try:
                        try:
                            res = ba.align_burmese_cues(
                                discovered_audio,
                                cue_lines,
                                engine="mms",
                                auto_download=False,
                                preset=preset,
                                models_dir=models_dir,
                                include_ctc_decode=True,
                                lang=eff_lang,
                            )
                        except TypeError:
                            res = ba.align_burmese_cues(
                                discovered_audio,
                                cue_lines,
                                engine="mms",
                                auto_download=False,
                                preset=preset,
                                models_dir=models_dir,
                            )
                    except Exception as exc:
                        if align_engine == "mms":
                            raise
                        fallback_reason = str(exc)
                        res = None

                    if res is not None and res.get("engine_used") == "mms_fa_silero":
                        ctc_decode_for_check = res.get("ctc_decode")
                        speech_islands_for_check = list(res.get("speech_islands") or [])
                        ms_tuples = [
                            (
                                int(c["start_ms"]),
                                int(c["end_ms"]),
                                str(c.get("display_text", c.get("text", ""))),
                            )
                            for c in res["aligned_cues"]
                        ]
                        q_cues = _quantize_ms_cues_to_frames(ms_tuples, fps_int, 0, total_frames)
                        for f0, f1, txt in q_cues:
                            clip_idx = _assign_clip_index_by_overlap(f0, f1, clip_windows)
                            all_cues.append((f0, f1, txt, clip_idx))

                        chunks = [
                            "".join(txt for _, _, txt, ci in all_cues if ci == w["clip_index"])
                            for w in clip_windows
                        ]
                        for w in clip_windows:
                            c_idx = w["clip_index"]
                            clip_q = [(f0, f1) for f0, f1, _, ci in all_cues if ci == c_idx]
                            w_sf = min([int(w["window_start_f"]), *(x[0] for x in clip_q)]) if clip_q else int(w["window_start_f"])
                            w_ef = max([int(w["window_end_f"]), *(x[1] for x in clip_q)]) if clip_q else int(w["window_end_f"])
                            spans_sec.append({
                                "clip_index": c_idx,
                                "clip_start_f": w["clip_start_f"],
                                "clip_end_f": w["clip_end_f"],
                                "speech_start_sec": round(w["speech_start_sec"], 3),
                                "speech_end_sec": round(w["speech_end_sec"], 3),
                                "window_start_f": w_sf,
                                "window_end_f": w_ef,
                                "window_start_sec": round(w_sf / fps_int, 3),
                                "window_end_sec": round(w_ef / fps_int, 3),
                                "used_fallback": False,
                                "cue_count": len(clip_q),
                            })

                        cues_qa_raw = _reindex_refined_cues(res["aligned_cues"])
                        qa_summary = dict(res["qa_summary"])
                        allocation_mode = "mms_fa_forced_align"
                        align_engine_used = "mms_fa_forced_align"
                        model_mode = "silero_vad+mms_fa"
                        mean_confidence = float(qa_summary.get("mean_confidence", 0.0))
                        primary_done = True
                    elif res is not None:
                        fallback_reason = str(res.get("fallback_reason") or "MMS engine unavailable")
                        if align_engine == "mms":
                            raise RuntimeError(f"MMS alignment did not complete: {fallback_reason}")

        # Tier-2 Fallback: Multi-island pause-aware allocation + syllable timing + optional RMS BoundaryRefiner
        if not primary_done:
            align_engine_used = "multi_island_fallback_needs_review"
            allocation_mode = "segments_manifest" if has_segments else "proportional_needs_review"
            if not has_segments:
                print(
                    "WARNING: No --segments provided; script allocated proportionally by clip speech islands "
                    "— please review clip boundaries",
                    file=sys.stderr,
                    flush=True,
                )

            rms_frames: list[dict[str, Any]] | None = None
            rms_islands_ms: list[dict[str, int]] = []
            audio_duration_ms = _frame_to_ms(total_frames, fps_int)
            ba_mod: Any = None
            if discovered_audio is not None:
                try:
                    import burmese_align as ba_mod  # lazy import: keep top-level stdlib-only

                    pcm_fb = ba_mod.decode_audio_pcm_16k(discovered_audio)
                    rms_frames = ba_mod.compute_rms_frames(pcm_fb)
                    if rms_frames:
                        rms_islands_ms = ba_mod.extract_rms_speech_islands(rms_frames)
                        if hasattr(pcm_fb, "shape"):
                            n_smp = int(pcm_fb.shape[0])
                        elif isinstance(pcm_fb, (bytes, bytearray, memoryview)):
                            n_smp = len(pcm_fb) // 2
                        else:
                            n_smp = len(pcm_fb)
                        if n_smp > 0:
                            audio_duration_ms = max(audio_duration_ms, int(round(n_smp * 1000.0 / 16000.0)))
                except Exception as exc:
                    if not fallback_reason:
                        fallback_reason = str(exc)
                    rms_frames = None
                    rms_islands_ms = []

            # Backfill missing speech_islands on older clips.json from readable audio RMS islands
            clips_for_alloc = [dict(c) for c in clips]
            if rms_islands_ms:
                for c_dict, win in zip(clips_for_alloc, clip_windows):
                    if isinstance(c_dict.get("speech_islands"), list) and c_dict["speech_islands"]:
                        continue
                    cs_ms = _frame_to_ms(win["clip_start_f"], fps_int)
                    ce_ms = _frame_to_ms(win["clip_end_f"], fps_int)
                    sub_isl: list[tuple[int, int]] = []
                    for isl in rms_islands_ms:
                        ov_s = max(cs_ms, int(isl["start_ms"]))
                        ov_e = min(ce_ms, int(isl["end_ms"]))
                        if ov_e > ov_s:
                            sf = max(win["clip_start_f"], _ms_to_qframe(ov_s, fps_int))
                            ef = min(win["clip_end_f"], max(sf + 1, _ms_to_qframe(ov_e, fps_int)))
                            sub_isl.append((sf, ef))
                    merged_sub = _merge_close_frame_islands(sub_isl, fps=float(fps_int))
                    if merged_sub:
                        win["speech_islands"] = merged_sub
                        win["window_start_f"] = merged_sub[0][0]
                        win["window_end_f"] = merged_sub[-1][1]
                        win["used_fallback"] = False
                        c_dict["speech_islands"] = [
                            {
                                "start_sec": round((sf - win["clip_start_f"]) / fps_int, 3),
                                "end_sec": round((ef - win["clip_start_f"]) / fps_int, 3),
                                "duration_sec": round((ef - sf) / fps_int, 3),
                            }
                            for sf, ef in merged_sub
                        ]

            if not has_segments:
                chunks = allocate_proportional_chunks(flat_script, clips_for_alloc, max_chars=eff_max_chars, lang=eff_lang)

            prev_end_f = 0
            raw_fb_cues: list[tuple[int, int, str, int]] = []
            clip_cue_counts: dict[int, int] = {}
            for win, chunk in zip(clip_windows, chunks):
                lines = (
                    split_burmese_script_to_lines(chunk, max_chars=eff_max_chars, unwrap_quotes=False, lang=eff_lang)
                    if chunk != ""
                    else []
                )
                if lines and win["clip_end_f"] <= win["clip_start_f"]:
                    raise ValueError(
                        f"Clip #{win['clip_index']} has non-empty text ({len(chunk)} chars) but zero frames"
                    )
                clip_cues = _allocate_cues_across_islands(
                    lines,
                    win["speech_islands"],
                    win["window_start_f"],
                    win["window_end_f"],
                    win["clip_start_f"],
                    win["clip_end_f"],
                    total_frames,
                    prev_end_f,
                )
                for f0, f1, txt in clip_cues:
                    raw_fb_cues.append((f0, f1, txt, win["clip_index"]))
                    prev_end_f = f1
                clip_cue_counts[win["clip_index"]] = len(clip_cues)

            if rms_frames and ba_mod is not None and raw_fb_cues:
                model_mode = "rms_hysteresis_fallback"
                if has_segments:
                    prev_rf_end = 0
                    refined_fb_list: list[dict[str, Any]] = []
                    by_clip: dict[int, list[tuple[int, int, str, int]]] = {}
                    for item in raw_fb_cues:
                        by_clip.setdefault(item[3], []).append(item)
                    for win in clip_windows:
                        c_idx = win["clip_index"]
                        items = by_clip.get(c_idx, [])
                        if not items:
                            continue
                        cs_f = int(win["clip_start_f"])
                        ce_f = int(win["clip_end_f"])
                        cs_ms = _frame_to_ms(cs_f, fps_int)
                        ce_ms = _frame_to_ms(ce_f, fps_int)
                        c_dur_ms = max(20, ce_ms - cs_ms)
                        s20 = max(0, min(len(rms_frames) - 1, cs_ms // 20))
                        e20 = max(s20 + 1, min(len(rms_frames), math.ceil(ce_ms / 20)))
                        rms_sl = [{**rf, "time_ms": k * 20} for k, rf in enumerate(rms_frames[s20:e20])]
                        isl_sl = []
                        for isl in rms_islands_ms:
                            is_m = max(0, int(isl["start_ms"]) - cs_ms)
                            ie_m = min(c_dur_ms, int(isl["end_ms"]) - cs_ms)
                            if ie_m > is_m:
                                isl_sl.append({"start_ms": is_m, "end_ms": ie_m})
                        raw_in = [
                            {
                                "index": k + 1,
                                "display_text": txt,
                                "raw_start_ms": max(0, _frame_to_ms(f0, fps_int) - cs_ms),
                                "raw_end_ms": max(1, _frame_to_ms(f1, fps_int) - cs_ms),
                                "score": -0.5,
                            }
                            for k, (f0, f1, txt, _) in enumerate(items)
                        ]
                        ref_res = ba_mod.refine_cue_boundaries(
                            raw_in, rms_sl, c_dur_ms, speech_probs=None, speech_islands=isl_sl, preset=preset
                        )
                        ms_tuples = [
                            (cs_ms + int(rc["start_ms"]), cs_ms + int(rc["end_ms"]), rc["display_text"])
                            for rc in ref_res["cues"]
                        ]
                        q_cues = _quantize_ms_cues_to_frames(
                            ms_tuples, fps_int, max(prev_rf_end, cs_f), ce_f
                        )
                        for f0, f1, txt in q_cues:
                            all_cues.append((f0, f1, txt, c_idx))
                            prev_rf_end = f1
                        refined_fb_list.extend(ref_res["cues"])
                    cues_qa_raw = _reindex_refined_cues(refined_fb_list)
                    qa_summary = ba_mod._summarize_qa(cues_qa_raw, engine_used="rms_fallback")
                else:
                    raw_in = [
                        {
                            "index": k + 1,
                            "display_text": txt,
                            "raw_start_ms": _frame_to_ms(f0, fps_int),
                            "raw_end_ms": _frame_to_ms(f1, fps_int),
                            "score": -0.5,
                        }
                        for k, (f0, f1, txt, _) in enumerate(raw_fb_cues)
                    ]
                    ref_res = ba_mod.refine_cue_boundaries(
                        raw_in,
                        rms_frames,
                        audio_duration_ms,
                        speech_probs=None,
                        speech_islands=rms_islands_ms,
                        preset=preset,
                    )
                    ms_tuples = [
                        (int(rc["start_ms"]), int(rc["end_ms"]), rc["display_text"])
                        for rc in ref_res["cues"]
                    ]
                    q_cues = _quantize_ms_cues_to_frames(ms_tuples, fps_int, 0, total_frames)
                    for (f0, f1, txt), (_, _, _, orig_c_idx) in zip(q_cues, raw_fb_cues):
                        all_cues.append((f0, f1, txt, orig_c_idx))
                    cues_qa_raw = _reindex_refined_cues(ref_res["cues"])
                    qa_summary = dict(ref_res["qa_summary"])
                    qa_summary["needs_review"] = True
            else:
                model_mode = "clips_json_islands_fallback"
                all_cues = raw_fb_cues
                cues_qa_raw, qa_summary = _build_no_audio_qa(all_cues, fps_int)

            for w in clip_windows:
                c_idx = w["clip_index"]
                clip_q = [(f0, f1) for f0, f1, _, ci in all_cues if ci == c_idx]
                w_sf = min([int(w["window_start_f"]), *(x[0] for x in clip_q)]) if clip_q else int(w["window_start_f"])
                w_ef = max([int(w["window_end_f"]), *(x[1] for x in clip_q)]) if clip_q else int(w["window_end_f"])
                spans_sec.append({
                    "clip_index": c_idx,
                    "clip_start_f": w["clip_start_f"],
                    "clip_end_f": w["clip_end_f"],
                    "speech_start_sec": round(w["speech_start_sec"], 3),
                    "speech_end_sec": round(w["speech_end_sec"], 3),
                    "window_start_f": w_sf,
                    "window_end_f": w_ef,
                    "window_start_sec": round(w_sf / fps_int, 3),
                    "window_end_sec": round(w_ef / fps_int, 3),
                    "used_fallback": w["used_fallback"],
                    "cue_count": len(clip_q),
                })

        if not all_cues:
            raise ValueError("kb_a2 produced zero subtitle cues")

        concat_text = "".join(txt for _, _, txt, _ in all_cues)
        if concat_text != flat_script:
            raise ValueError(
                "Verbatim concat assertion failed: " + _first_diff_summary(flat_script, concat_text)
            )

        exempt_indices: list[int] = []
        prev_check_f = 0
        for idx, (f0, f1, txt, _clip_idx) in enumerate(all_cues, 1):
            if f0 < prev_check_f or f1 <= f0:
                raise ValueError(
                    f"Cue #{idx} non-monotonic or invalid frame span [{f0}, {f1}) after {prev_check_f}"
                )
            prev_check_f = f1
            if "\n" in txt or "\r" in txt:
                raise ValueError(f"Cue #{idx} is not single-line: {txt!r}")
            lstrip_txt = txt.lstrip()
            if lstrip_txt and lstrip_txt[0] in CLOSING_PUNCT_PREFIX:
                raise ValueError(f"Cue #{idx} starts with closing punctuation: {txt!r}")
            res = validate_burmese_cue(txt, max_chars=eff_max_chars, lang=eff_lang)
            if not res["ok"]:
                raise ValueError(f"Cue #{idx} failed validation ({'; '.join(res['errors'])}): {txt!r}")
            if res["exempt"]:
                exempt_indices.append(idx)

        out_p.mkdir(parents=True, exist_ok=True)
        draft_p = (
            Path(draft_srt_path)
            if (draft_srt_path is not None and str(draft_srt_path).strip() != "")
            else (out_p / "字幕_待核对.srt")
        )
        draft_p.parent.mkdir(parents=True, exist_ok=True)

        srt_blocks = [
            f"{idx}\r\n{ms_to_tc(_frame_to_ms(f0, fps_int))} --> {ms_to_tc(_frame_to_ms(f1, fps_int))}\r\n{txt}\r\n\r\n"
            for idx, (f0, f1, txt, _clip_idx) in enumerate(all_cues, 1)
        ]
        draft_p.write_bytes(("\ufeff" + "".join(srt_blocks)).encode("utf-8"))

        audio_dur_sec = float(clips_data.get("total_duration_sec") or round(total_frames / fps_int, 3))
        manifest = lock_srt(
            draft_p,
            out_p,
            fps=fps_int,
            max_chars=eff_max_chars,
            single_line=True,
            audio_dur_sec=audio_dur_sec,
            lang=eff_lang,
        )

        locked_srt_p = out_p / "SRT_LOCKED.srt"
        locked_sha_p = out_p / "SRT_LOCKED.sha256"
        ok_lock, lock_errs = verify_against_lock(out_p, locked_srt_p, max_chars=eff_max_chars, lang=eff_lang)
        if not ok_lock:
            raise RuntimeError("verify_against_lock failed: " + "; ".join(lock_errs))

        locked_concat = "".join(c["text"] for c in manifest["cues"])
        if locked_concat != flat_script:
            raise RuntimeError(
                "Locked SRT text drifted from flat_script: " + _first_diff_summary(flat_script, locked_concat)
            )

        script_audio_check_meta: dict[str, Any] | None = None
        eff_check_report_p = (
            Path(out_check_report)
            if (out_check_report is not None and str(out_check_report).strip() != "")
            else (out_p / "文案音频核对报告.md")
        )
        has_hard_mismatch = False
        has_soft_warnings = False
        if not skip_asr_check:
            import burmese_asr_check as bac  # lazy import: keep top-level stdlib-only

            has_ext_tr = bool(transcript_path is not None and str(transcript_path).strip() != "")
            has_gem_kf = bool(gemini_key_file is not None and str(gemini_key_file).strip() != "")
            align_payload_for_check = {
                "duration_ms": _frame_to_ms(total_frames, fps_int),
                "aligned_cues": [
                    {
                        **cq,
                        "start_ms": int(cq.get("start_ms", _frame_to_ms(all_cues[i_c][0], fps_int))),
                        "end_ms": int(cq.get("end_ms", _frame_to_ms(all_cues[i_c][1], fps_int))),
                        "raw_start_ms": int(
                            cq.get("raw_start_ms", cq.get("start_ms", _frame_to_ms(all_cues[i_c][0], fps_int)))
                        ),
                        "raw_end_ms": int(
                            cq.get("raw_end_ms", cq.get("end_ms", _frame_to_ms(all_cues[i_c][1], fps_int)))
                        ),
                        "text": all_cues[i_c][2],
                        "display_text": all_cues[i_c][2],
                    }
                    for i_c, cq in enumerate(cues_qa_raw)
                    if i_c < len(all_cues)
                ],
                "qa_summary": qa_summary,
                "speech_islands": speech_islands_for_check,
                "ctc_decode": ctc_decode_for_check,
            }
            check_rep = bac.verify_script_against_audio(
                raw_script,
                audio_path=discovered_audio,
                cue_lines=[txt for _f0, _f1, txt, _ci in all_cues],
                align_result=align_payload_for_check if (primary_done or ctc_decode_for_check is not None) else None,
                transcript_path=Path(transcript_path) if has_ext_tr else None,
                gemini_key_file=Path(gemini_key_file) if has_gem_kf else None,
                strict_zero_tolerance=bool(strict_match),
                eff_fps=fps_int,
                lang=eff_lang,
                max_chars=eff_max_chars,
            )
            eff_check_report_p.parent.mkdir(parents=True, exist_ok=True)
            eff_check_report_p.write_text(str(check_rep.get("markdown") or ""), encoding="utf-8")

            _merge_kb_cue_annotations(cues_qa_raw, check_rep.get("cue_annotations"))
            has_hard_mismatch = not bool(check_rep.get("ok", True))
            has_soft_warnings = len(check_rep.get("soft_warnings") or []) > 0
            script_audio_check_meta = {
                k: ({str(ck): cv for ck, cv in v.items()} if (k == "cue_annotations" and isinstance(v, dict)) else v)
                for k, v in check_rep.items()
                if k != "markdown"
            }
            if has_hard_mismatch:
                if block_on_mismatch:
                    for fp_rm in (draft_p, locked_srt_p, locked_sha_p):
                        if fp_rm.exists():
                            fp_rm.unlink()
                    raise bac.ScriptAudioMismatchError(check_rep)
                print(
                    f"KB_A2_SCRIPT_AUDIO_MISMATCH_WARN: {check_rep.get('summary_message', '')} "
                    f"(已保留草稿字幕并标红送入审核页: {draft_p})",
                    file=sys.stderr,
                    flush=True,
                )

        compact_cues_qa = _compact_qa_entries(cues_qa_raw)
        qa_error_count = sum(1 for c in compact_cues_qa if c.get("severity") == "error")
        qa_warn_count = sum(1 for c in compact_cues_qa if c.get("severity") == "warn")
        qa_ok_count = sum(1 for c in compact_cues_qa if c.get("severity") == "ok")
        low_confidence_cues = int(qa_summary.get("low_confidence_count", 0))
        flagged_after = [int(c["index"]) for c in compact_cues_qa if c.get("flags") or c.get("severity") in ("warn", "error")]
        qa_summary["ok_count"] = qa_ok_count
        qa_summary["warn_count"] = qa_warn_count
        qa_summary["error_count"] = qa_error_count
        qa_summary["flagged_indices"] = flagged_after
        needs_review = bool(
            (not has_segments)
            or qa_error_count > 0
            or low_confidence_cues > 0
            or has_hard_mismatch
            or has_soft_warnings
        )
        qa_summary["needs_review"] = needs_review

        exempt_set = set(exempt_indices)
        meta_cues = []
        for idx, c in enumerate(manifest["cues"]):
            cq_item = compact_cues_qa[idx] if idx < len(compact_cues_qa) else {}
            cue_entry = {
                **c,
                "clip_index": all_cues[idx][3],
                "exempt": c["index"] in exempt_set,
                "qa_flags": list(cq_item.get("flags") or []),
                "severity": str(cq_item.get("severity") or "ok"),
            }
            if cq_item.get("qa_note"):
                cue_entry["qa_note"] = cq_item["qa_note"]
            if cq_item.get("heard_text"):
                cue_entry["heard_text"] = cq_item["heard_text"]
            if cq_item.get("expected_text"):
                cue_entry["expected_text"] = cq_item["expected_text"]
            meta_cues.append(cue_entry)

        meta = {
            "schema_version": "2.6.0",
            "allocation_mode": allocation_mode,
            "align_engine": align_engine_used,
            "model_mode": model_mode,
            "preset": preset,
            "audio_path": str(discovered_audio) if discovered_audio else "",
            "fallback_reason": fallback_reason,
            "needs_review": needs_review,
            "mean_confidence": mean_confidence,
            "low_confidence_cues": low_confidence_cues,
            "qa_error_count": qa_error_count,
            "qa_summary": qa_summary,
            "cues_qa": compact_cues_qa,
            "script_audio_check": script_audio_check_meta,
            "stripped_emoji_count": stripped_emoji_count,
            "fps": fps_int,
            "total_frames": total_frames,
            "max_chars": max_chars,
            "cue_count": manifest["cue_count"],
            "max_cue_char_len": manifest["max_cue_char_len"],
            "long_word_exemptions": len(exempt_indices),
            "exempt_indices": exempt_indices,
            "chunk_lengths": [len(ch) for ch in chunks],
            "spans_sec": spans_sec,
            "draft_srt": str(draft_p),
            "locked_srt": str(locked_srt_p),
            "locked_sha256": str(locked_sha_p),
            "srt_file_sha256": manifest["file_sha256"],
            "srt_sha256": manifest["file_sha256"],
            "cues": meta_cues,
        }
        if not skip_asr_check:
            meta["out_check_report"] = str(eff_check_report_p)
        meta_path = out_p / "a2_meta.json"
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        meta["meta_json"] = str(meta_path)
        return meta


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description=(
            "Build & directly lock oral-broadcast (口播线) Burmese A2 subtitles from Flow clips.json "
            "and verbatim script (<=23 code points + long-word exemption)"
        )
    )
    ap.add_argument("--script", required=True, help="Path to UTF-8 Burmese original script .txt")
    ap.add_argument("--clips", required=True, help="Path to clips.json generated by kb_assemble.py")
    ap.add_argument("--out-dir", required=True, help="Locked subtitle output directory (e.g. 03_人工核对)")
    ap.add_argument(
        "--segments",
        default="",
        help="Optional per-clip segments (.json list of str/{text} or .txt delimited by blank lines, ===/---, or 1 line/clip)",
    )
    ap.add_argument(
        "--draft-srt",
        default="",
        help="Optional output path for draft SRT (default: <out-dir>/字幕_待核对.srt)",
    )
    ap.add_argument(
        "--lang",
        default=os.environ.get("REELS_LANG", "my"),
        help="Language code: my (default) or tl",
    )
    ap.add_argument(
        "--max-chars",
        type=int,
        default=None,
        help="Max code points per single-line cue (default: 23 for my, 32 for tl; 0 disables)",
    )
    ap.add_argument(
        "--project-dir",
        default="",
        help="Optional project root directory to append A2_KB_SUBS timing to 交接状态.md",
    )
    ap.add_argument(
        "--audio",
        default="",
        help="Optional audio/video file path (auto-discovers master_audio / 母版_音频.mp3 / 母版.mp4 if omitted)",
    )
    ap.add_argument(
        "--align-engine",
        choices=("auto", "mms", "fallback"),
        default="auto",
        help="Acoustic alignment engine: auto (Silero+MMS-FA with multi-island fallback), mms, or fallback",
    )
    ap.add_argument(
        "--offline",
        action="store_true",
        help="Do not auto-download missing MMS-FA / Silero VAD models",
    )
    ap.add_argument(
        "--preset",
        choices=("smooth", "tight"),
        default="smooth",
        help="Boundary refinement preset (default: smooth)",
    )
    ap.add_argument(
        "--transcript",
        default="",
        help="Optional pre-extracted audio transcript (.json/.srt/.txt) for script-vs-audio check",
    )
    ap.add_argument(
        "--gemini-key-file",
        default="",
        help="Optional Gemini API key file for multimodal audio check",
    )
    ap.add_argument(
        "--strict-match",
        action="store_true",
        help="Zero-tolerance mode: flag even minor colloquial particle diffs",
    )
    ap.add_argument(
        "--skip-asr-check",
        action="store_true",
        help="Skip script-vs-audio dual check",
    )
    ap.add_argument(
        "--block-on-mismatch",
        action="store_true",
        help="Delete draft/locked SRT and exit 1 on hard mismatch instead of preserving for review",
    )
    ap.add_argument(
        "--out-check-report",
        default="",
        help="Output 文案音频核对报告.md path (default: <out-dir>/文案音频核对报告.md)",
    )
    args = ap.parse_args(argv)

    try:
        meta = build_kb_a2(
            args.script,
            args.clips,
            args.out_dir,
            segments_path=args.segments or None,
            draft_srt_path=args.draft_srt or None,
            max_chars=args.max_chars,
            project_dir=args.project_dir or None,
            audio_path=args.audio or None,
            align_engine=args.align_engine,
            offline=args.offline,
            preset=args.preset,
            transcript_path=args.transcript or None,
            gemini_key_file=args.gemini_key_file or None,
            strict_match=args.strict_match,
            skip_asr_check=args.skip_asr_check,
            block_on_mismatch=args.block_on_mismatch,
            out_check_report=args.out_check_report or None,
            lang=args.lang,
        )
    except Exception as exc:
        if exc.__class__.__name__ == "ScriptAudioMismatchError":
            print(str(exc), file=sys.stderr, flush=True)
            return 1
        raise
    print(
        f"KB_A2_PASS: cues={meta['cue_count']} exempt={meta['long_word_exemptions']} "
        f"max_len={meta['max_cue_char_len']}/{meta['max_chars']} mode={meta['allocation_mode']} "
        f"align={meta['align_engine']} -> {meta['locked_srt']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
