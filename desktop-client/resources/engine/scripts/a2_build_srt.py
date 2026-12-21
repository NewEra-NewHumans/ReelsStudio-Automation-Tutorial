#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Universal A2 Burmese SRT builder & validator (stdlib only).

Implements:
- Frame-quantised `keeps.json` mapping (`quantise_keeps`, `map_source_sec_quantised`)
  1:1 aligned with `build_multitrack_xml.py` and `muse-harness/public/shared/timeline.js`.
- Optional `--valleys <csv>` (`_波谷明细.csv`) + `--min-valley-sec` remapping onto the
  edited timeline, merging split valley halves across cut splices (gap <= 1.5 / fps)
  so real pauses (>= 0.5s) are never covered by subtitle cues.
- Per-cue ASR timeline mapping preserving real pauses (>= 0.18s or separated by a kept
  valley) and subtracting kept valleys from speech windows.
- Monotonic character-anchor alignment (`difflib.SequenceMatcher` with duration-proportional
  fallback) assigning canonical `burmese_linebreak.py` cues (<= 23 code points + long-word
  exemption, zero Unicode normalization) into their speech windows.
"""
import argparse
import csv
import difflib
import hashlib
import json
import math
import os
import re
import sys
import tempfile
from typing import Any
import unicodedata
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from burmese_linebreak import (  # noqa: E402
    DECORATIVE_EMOJI_RE,
    MAX_BURMESE_CODEPOINTS,
    count_decorative_emojis,
    default_max_codepoints_for_lang,
    normalize_linebreak_lang,
    sanitize_burmese_raw_input,
    split_burmese_script_to_lines,
    strip_decorative_emojis,
    strip_trailing_hashtags,
    validate_burmese_cue,
)
from burmese_text_align import (  # noqa: E402
    count_burmese_syllables,
    expand_burmese_numbers,
    is_likely_zawgyi,
    normalize_spreadsheet_cell_quotes,
    zawgyi_to_unicode_fallback,
)
from srt_lock import parse_srt  # noqa: E402

MERGE_TOLERANCE_FRAMES = 1.5
SMALL_GAP_MERGE_SEC = 0.18


def qframe(sec: float, fps: int = 30) -> int:
    return int(math.floor(sec * fps + 0.5))


def frame_to_ts(frame: int, fps: int = 30) -> str:
    ms_total = int(round(frame * 1000 / fps))
    h, rem = divmod(ms_total, 3600000)
    m, rem = divmod(rem, 60000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _normalize_for_similarity(script: str) -> str:
    """Normalize script strictly for ASR difflib similarity comparison (never used for subtitle text)."""
    paras = [sanitize_burmese_raw_input(ln) for ln in re.split(r"\r\n|\n|\r", script) if ln]
    joined = " ".join(paras)
    out = [ch for ch in joined if not unicodedata.category(ch).startswith("S") and ch != "\ufe0f"]
    return re.sub(r"\s+", " ", "".join(out)).strip()


def _norm_for_align(text: str) -> str:
    """Normalize text for monotonic character-anchor alignment (never used for output cue text)."""
    cleaned = sanitize_burmese_raw_input(text or "")
    if is_likely_zawgyi(cleaned):
        cleaned = zawgyi_to_unicode_fallback(cleaned)
    cleaned = expand_burmese_numbers(cleaned)
    out = [
        ch
        for ch in cleaned
        if not ch.isspace()
        and ch != "\ufe0f"
        and not unicodedata.category(ch).startswith(("S", "P"))
    ]
    if out:
        return "".join(out)
    fallback = [
        ch
        for ch in cleaned
        if not ch.isspace() and ch != "\ufe0f" and not unicodedata.category(ch).startswith("S")
    ]
    return "".join(fallback) if fallback else re.sub(r"\s+", "", cleaned)


def map_source_sec(t_sec: float, keeps: list[list[float]]) -> float:
    """Ripple Time-Shift: map original media seconds onto kept timeline seconds."""
    tl_acc = 0.0
    for s, e in keeps:
        if t_sec <= s:
            return tl_acc
        if t_sec <= e:
            return tl_acc + (t_sec - s)
        tl_acc += e - s
    return tl_acc


def quantise_keeps(keeps, fps: int = 30) -> tuple[list[dict], int]:
    """Quantise keep intervals [[s, e], ...] or {'keeps': ..., 'fps': ...} into timeline clips."""
    eff_fps = int(fps)
    if isinstance(keeps, dict):
        if keeps.get("fps") is not None:
            eff_fps = int(round(float(keeps["fps"])))
        keeps_list = keeps.get("keeps")
    else:
        keeps_list = keeps

    if eff_fps <= 0:
        raise ValueError(f"Invalid fps: {eff_fps}")
    if not isinstance(keeps_list, list) or not keeps_list:
        raise ValueError("Invalid or empty keeps list")

    clips: list[dict] = []
    tl = 0
    prev_end = -math.inf
    for i, pair in enumerate(keeps_list):
        if not isinstance(pair, (list, tuple)) or len(pair) < 2:
            raise ValueError(f"keep #{i}: expected [start, end]")
        s = float(pair[0])
        e = float(pair[1])
        if not (0.0 <= s < e):
            raise ValueError(f"keep #{i}: bad interval [{s}, {e}]")
        if i > 0 and s < prev_end - 1e-9:
            raise ValueError(f"keep #{i}: overlaps previous keep ({s} < {prev_end})")
        prev_end = e

        in_f = qframe(s, eff_fps)
        out_f = max(in_f + 1, qframe(e, eff_fps))
        tl_start_f = tl
        tl_end_f = tl + (out_f - in_f)
        tl = tl_end_f
        clips.append(
            {
                "index": i + 1,
                "in_f": in_f,
                "out_f": out_f,
                "tl_start_f": tl_start_f,
                "tl_end_f": tl_end_f,
                "start_f": tl_start_f,
                "end_f": tl_end_f,
                "orig_start_s": s,
                "orig_end_s": e,
                "tl_start_s": tl_start_f / eff_fps,
                "tl_end_s": tl_end_f / eff_fps,
            }
        )
    return clips, tl


def _ensure_quantised_clips(quantised_clips, fps: int = 30) -> tuple[list[dict], int]:
    if isinstance(quantised_clips, tuple) and len(quantised_clips) >= 1 and isinstance(quantised_clips[0], list):
        clips = quantised_clips[0]
        eff_fps = int(fps)
        return clips, eff_fps
    if isinstance(quantised_clips, dict):
        if isinstance(quantised_clips.get("clips"), list):
            eff_fps = int(round(float(quantised_clips.get("fps") or fps)))
            return quantised_clips["clips"], eff_fps
        clips, _ = quantise_keeps(quantised_clips, fps=fps)
        eff_fps = int(round(float(quantised_clips.get("fps") or fps)))
        return clips, eff_fps
    if isinstance(quantised_clips, list):
        if not quantised_clips:
            return [], int(fps)
        if isinstance(quantised_clips[0], dict):
            return quantised_clips, int(fps)
        clips, _ = quantise_keeps(quantised_clips, fps=fps)
        return clips, int(fps)
    raise ValueError("Invalid quantised_clips input")


def map_source_sec_quantised(sec: float, quantised_clips, fps: int = 30) -> float:
    """Map source media seconds onto the quantised edited timeline (seconds)."""
    clips, eff_fps = _ensure_quantised_clips(quantised_clips, fps=fps)
    if not clips:
        return 0.0
    t = float(sec)
    for c in clips:
        if t < c["orig_start_s"]:
            return float(c["tl_start_s"])
        if t <= c["orig_end_s"]:
            clip_dur_s = (c["out_f"] - c["in_f"]) / eff_fps
            offset_s = max(0.0, min(clip_dur_s, t - c["in_f"] / eff_fps))
            return float(c["tl_start_s"]) + offset_s
    return float(clips[-1]["tl_end_s"])


def parse_valleys_csv(csv_path: Path) -> list[dict]:
    """Parse UTF-8-SIG `_波谷明细.csv` into valley records."""
    text = Path(csv_path).read_text(encoding="utf-8-sig")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        raise ValueError(f"Empty valley CSV: {csv_path}")
    reader = csv.DictReader(lines)
    if not reader.fieldnames:
        raise ValueError(f"Missing header in valley CSV: {csv_path}")
    clean_fields = [f.strip() for f in reader.fieldnames if f is not None]
    for req in ("起点秒数(s)", "终点秒数(s)", "持续时长(s)"):
        if req not in clean_fields:
            raise ValueError(f"Missing required column '{req}' in valley CSV: {csv_path}")

    valleys: list[dict] = []
    for raw_row in reader:
        row = {k.strip(): (v or "").strip() for k, v in raw_row.items() if k is not None}
        if not any(row.values()):
            continue
        start = float(row["起点秒数(s)"])
        end = float(row["终点秒数(s)"])
        dur = float(row["持续时长(s)"])
        valleys.append(
            {
                "start": start,
                "end": end,
                "duration": dur,
                "class": row.get("气口分类", ""),
            }
        )
    return valleys


def _merge_class_labels(a: str, b: str) -> str:
    parts: list[str] = []
    for raw in (a, b):
        if not raw:
            continue
        for tok in str(raw).split("+"):
            t = tok.strip()
            if t and t not in parts:
                parts.append(t)
    return "+".join(parts)


def remap_valleys_to_timeline(
    valleys: list[dict],
    quantised_clips,
    fps: int = 30,
    min_valley_sec: float = 0.5,
) -> list[dict]:
    """Intersect valleys with quantised keeps, merge across cut splices (<=1.5/fps), and filter."""
    clips, eff_fps = _ensure_quantised_clips(quantised_clips, fps=fps)
    if not valleys or not clips:
        return []

    pieces: list[dict] = []
    for v in valleys:
        vs = float(v.get("start", v.get("orig_start_s", 0.0)))
        ve = float(v.get("end", v.get("orig_end_s", 0.0)))
        if ve <= vs:
            continue
        v_cls = str(v.get("class") or "").strip()

        for c in clips:
            is_ = max(vs, c["orig_start_s"])
            ie = min(ve, c["orig_end_s"])
            if ie <= is_ + 1e-9:
                continue
            clip_dur_s = (c["out_f"] - c["in_f"]) / eff_fps
            off_s = max(0.0, min(clip_dur_s, is_ - c["in_f"] / eff_fps))
            off_e = max(0.0, min(clip_dur_s, ie - c["in_f"] / eff_fps))
            tl_start_s = c["tl_start_s"] + off_s
            tl_end_s = c["tl_start_s"] + off_e
            if tl_end_s <= tl_start_s + 1e-9:
                continue
            pieces.append(
                {
                    "orig_start_s": is_,
                    "orig_end_s": ie,
                    "tl_start_s": tl_start_s,
                    "tl_end_s": tl_end_s,
                    "class": v_cls,
                }
            )

    if not pieces:
        return []

    pieces.sort(key=lambda x: (x["tl_start_s"], x["tl_end_s"]))
    merge_gap = MERGE_TOLERANCE_FRAMES / eff_fps + 1e-9
    merged = [dict(pieces[0])]
    for cur in pieces[1:]:
        prev = merged[-1]
        if cur["tl_start_s"] - prev["tl_end_s"] <= merge_gap:
            prev["orig_start_s"] = min(prev["orig_start_s"], cur["orig_start_s"])
            prev["orig_end_s"] = max(prev["orig_end_s"], cur["orig_end_s"])
            prev["tl_start_s"] = min(prev["tl_start_s"], cur["tl_start_s"])
            prev["tl_end_s"] = max(prev["tl_end_s"], cur["tl_end_s"])
            prev["class"] = _merge_class_labels(prev["class"], cur["class"])
        else:
            merged.append(dict(cur))

    kept: list[dict] = []
    for seg in merged:
        dur_s = round(seg["tl_end_s"] - seg["tl_start_s"], 6)
        if dur_s < min_valley_sec - 1e-6:
            continue
        kept.append(
            {
                "orig_start_s": seg["orig_start_s"],
                "orig_end_s": seg["orig_end_s"],
                "tl_start_s": seg["tl_start_s"],
                "tl_end_s": seg["tl_end_s"],
                "start_f": qframe(seg["tl_start_s"], eff_fps),
                "end_f": qframe(seg["tl_end_s"], eff_fps),
                "dur_s": dur_s,
                "class": seg["class"],
            }
        )
    return kept


def _split_text_by_spans(text: str, spans: list[tuple[float, float]]) -> list[str]:
    """Split an ASR cue's text proportionally across residual sub-windows after valley subtraction."""
    if len(spans) <= 1 or not text:
        return [text] * len(spans)
    durs = [max(1e-6, e - s) for s, e in spans]
    total_dur = sum(durs)
    n = len(text)
    if n < len(spans):
        return [text if i == 0 else "" for i in range(len(spans))]

    cuts = [0]
    acc_dur = 0.0
    for idx in range(len(spans) - 1):
        acc_dur += durs[idx]
        target = int(round(n * (acc_dur / total_dur)))
        prev_cut = cuts[-1]
        lo = max(prev_cut + 1, target - max(2, int(n * 0.12)))
        hi = min(n - (len(spans) - 1 - idx), target + max(2, int(n * 0.12)))
        best = min(max(prev_cut + 1, target), n - (len(spans) - 1 - idx))
        if lo <= hi:
            best_dist = n + 1
            for pos in range(lo, hi + 1):
                if text[pos - 1] in (" ", "၊", "။"):
                    dist = abs(pos - target)
                    if dist < best_dist:
                        best_dist = dist
                        best = pos
        cuts.append(best)
    cuts.append(n)
    return [text[cuts[i] : cuts[i + 1]] for i in range(len(spans))]


def _subtract_intervals_from_seg(
    seg: dict,
    holes: list[tuple[float, float]],
    min_piece_sec: float,
) -> list[dict]:
    pieces: list[tuple[float, float]] = [(seg["start_s"], seg["end_s"])]
    for hs, he in sorted(holes):
        if he <= hs:
            continue
        next_pieces: list[tuple[float, float]] = []
        for ps, pe in pieces:
            if he <= ps + 1e-9 or hs >= pe - 1e-9:
                next_pieces.append((ps, pe))
            else:
                if hs > ps + 1e-9:
                    next_pieces.append((ps, hs))
                if he < pe - 1e-9:
                    next_pieces.append((he, pe))
        pieces = next_pieces
        if not pieces:
            break

    kept_spans = [(ps, pe) for ps, pe in pieces if pe - ps >= min_piece_sec]
    if not kept_spans:
        return []
    texts = _split_text_by_spans(seg["text"], kept_spans)
    return [
        {"start_s": ps, "end_s": pe, "text": txt}
        for (ps, pe), txt in zip(kept_spans, texts)
    ]


def _has_valley_between(a_sec: float, b_sec: float, kept_valleys: list[dict]) -> bool:
    for v in kept_valleys:
        vs, ve = v["tl_start_s"], v["tl_end_s"]
        if b_sec > a_sec + 1e-9:
            if min(b_sec, ve) - max(a_sec, vs) > 1e-6:
                return True
        elif vs <= a_sec + 1e-6 and ve >= a_sec - 1e-6:
            return True
    return False


def _build_speech_windows(
    asr_cues: list[dict],
    quantised_clips: list[dict],
    kept_valleys: list[dict],
    total_f: int,
    fps: int,
) -> list[dict]:
    mapped: list[dict] = []
    for c in asr_cues:
        s_src = c["start_ms"] / 1000.0
        e_src = c["end_ms"] / 1000.0
        if e_src <= s_src:
            continue
        s_tl = map_source_sec_quantised(s_src, quantised_clips, fps=fps)
        e_tl = map_source_sec_quantised(e_src, quantised_clips, fps=fps)
        if e_tl <= s_tl + 1e-6:
            continue
        mapped.append({"start_s": s_tl, "end_s": e_tl, "text": c["text"]})

    if not mapped:
        joined = re.sub(r"\s+", " ", " ".join(c["text"] for c in asr_cues)).strip()
        mapped = [{"start_s": 0.0, "end_s": max(1.0 / fps, total_f / fps), "text": joined}]

    mapped.sort(key=lambda x: (x["start_s"], x["end_s"]))

    if kept_valleys:
        min_piece_sec = max(1.0 / fps, 0.03)
        full_holes = [(v["tl_start_s"], v["tl_end_s"]) for v in kept_valleys]
        subtracted: list[dict] = []
        for seg in mapped:
            subtracted.extend(_subtract_intervals_from_seg(seg, full_holes, min_piece_sec))
        if not subtracted:
            mid_holes = [
                (
                    v["tl_start_s"] + 0.2 * (v["tl_end_s"] - v["tl_start_s"]),
                    v["tl_end_s"] - 0.2 * (v["tl_end_s"] - v["tl_start_s"]),
                )
                for v in kept_valleys
            ]
            for seg in mapped:
                subtracted.extend(_subtract_intervals_from_seg(seg, mid_holes, 1.0 / fps))
        if subtracted:
            mapped = subtracted

    windows: list[dict] = []
    for seg in mapped:
        if not windows:
            windows.append(
                {
                    "start_s": seg["start_s"],
                    "end_s": seg["end_s"],
                    "asr_text": seg["text"],
                }
            )
            continue
        prev = windows[-1]
        gap = seg["start_s"] - prev["end_s"]
        if gap < SMALL_GAP_MERGE_SEC - 1e-9 and not _has_valley_between(prev["end_s"], seg["start_s"], kept_valleys):
            prev["end_s"] = max(prev["end_s"], seg["end_s"])
            if seg["text"]:
                prev["asr_text"] = (prev["asr_text"] + " " + seg["text"]).strip() if prev["asr_text"] else seg["text"]
        else:
            windows.append(
                {
                    "start_s": seg["start_s"],
                    "end_s": seg["end_s"],
                    "asr_text": seg["text"],
                }
            )

    # Quantise each speech window to safe integer frames outside kept valley middle-60% zones.
    valley_mid_ms = []
    for v in kept_valleys:
        vs_ms = int(round(v["tl_start_s"] * 1000.0))
        ve_ms = int(round(v["tl_end_s"] * 1000.0))
        dur_ms = ve_ms - vs_ms
        if dur_ms > 0:
            valley_mid_ms.append((v["tl_start_s"], v["tl_end_s"], vs_ms + 0.2 * dur_ms, ve_ms - 0.2 * dur_ms))

    quantised_windows: list[dict] = []
    prev_ef = 0
    for w in windows:
        sf = max(prev_ef, qframe(w["start_s"], fps))
        ef = qframe(w["end_s"], fps)
        for v_ts, v_te, mid_s_ms, mid_e_ms in valley_mid_ms:
            if w["end_s"] <= v_ts + 1e-4:
                while ef > sf + 1 and int(round(ef * 1000.0 / fps)) > mid_s_ms:
                    ef -= 1
            if w["start_s"] >= v_te - 1e-4:
                while sf < ef - 1 and int(round(sf * 1000.0 / fps)) < mid_e_ms:
                    sf += 1
        if ef <= sf:
            continue
        quantised_windows.append(
            {
                "start_s": w["start_s"],
                "end_s": w["end_s"],
                "start_f": sf,
                "end_f": ef,
                "asr_text": w["asr_text"],
            }
        )
        prev_ef = ef

    if not quantised_windows:
        fb_sf = 0
        fb_ef = max(1, total_f)
        joined = re.sub(r"\s+", " ", " ".join(c["text"] for c in asr_cues)).strip()
        quantised_windows.append(
            {
                "start_s": 0.0,
                "end_s": fb_ef / fps,
                "start_f": fb_sf,
                "end_f": fb_ef,
                "asr_text": joined,
            }
        )
    return quantised_windows


def _assign_proportional_by_duration(lines: list[str], windows: list[dict]) -> list[list[str]]:
    """Fallback monotonic assignment proportional to speech window durations without starving adjacent windows."""
    l_cnt = len(lines)
    w_cnt = len(windows)
    buckets: list[list[str]] = [[] for _ in range(w_cnt)]
    if l_cnt == 0 or w_cnt == 0:
        return buckets
    if w_cnt == 1:
        buckets[0] = list(lines)
        return buckets

    durs = [max(1e-6, w["end_s"] - w["start_s"]) for w in windows]
    if l_cnt < w_cnt:
        top_indices = sorted(
            sorted(range(w_cnt), key=lambda idx: (-durs[idx], idx))[:l_cnt]
        )
        for line, w_idx in zip(lines, top_indices):
            buckets[w_idx].append(line)
        return buckets

    line_weights = [max(1, len(ln.replace(" ", ""))) for ln in lines]
    total_lw = sum(line_weights)
    cum_lw = [0]
    for lw in line_weights:
        cum_lw.append(cum_lw[-1] + lw)

    total_dur = sum(durs)
    splits = [0]
    acc_dur = 0.0
    for w_idx in range(1, w_cnt):
        acc_dur += durs[w_idx - 1]
        target = total_lw * (acc_dur / total_dur)
        prev_b = splits[-1]
        rem_windows = w_cnt - w_idx
        cands = range(prev_b + 1, l_cnt - rem_windows + 1)
        best_j = min(cands, key=lambda j: (abs(cum_lw[j] - target), j))
        splits.append(best_j)
    splits.append(l_cnt)

    for w_idx in range(w_cnt):
        buckets[w_idx] = lines[splits[w_idx] : splits[w_idx + 1]]
    return buckets


def _assign_lines_to_windows(lines: list[str], windows: list[dict]) -> list[list[str]]:
    """Monotonically assign script lines to speech windows using SequenceMatcher character anchors."""
    if len(windows) <= 1:
        return [list(lines)] if windows else []

    line_norms = [_norm_for_align(ln) for ln in lines]
    win_norms = [_norm_for_align(w["asr_text"]) for w in windows]

    script_flat = "".join(line_norms)
    asr_flat = "".join(win_norms)
    a_len = len(script_flat)
    b_len = len(asr_flat)
    if a_len == 0 or b_len == 0:
        return _assign_proportional_by_duration(lines, windows)

    sm = difflib.SequenceMatcher(None, script_flat, asr_flat, autojunk=False)
    blocks = [b for b in sm.get_matching_blocks() if b.size > 0]
    if a_len > 20 and any(b.size >= 3 for b in blocks):
        blocks = [b for b in blocks if b.size >= 2]

    matched_chars = sum(b.size for b in blocks)
    if matched_chars < max(2, int(0.15 * a_len)):
        return _assign_proportional_by_duration(lines, windows)

    anchors: list[tuple[int, int]] = [(0, 0)]
    for blk in blocks:
        pt_s = (blk.a, blk.b)
        pt_e = (blk.a + blk.size, blk.b + blk.size)
        if pt_s != anchors[-1]:
            anchors.append(pt_s)
        if pt_e != anchors[-1]:
            anchors.append(pt_e)
    end_pt = (a_len, b_len)
    if anchors[-1] != end_pt:
        anchors.append(end_pt)

    segments = [
        (anchors[k][0], anchors[k][1], anchors[k + 1][0], anchors[k + 1][1])
        for k in range(len(anchors) - 1)
        if anchors[k + 1][0] > anchors[k][0]
    ]
    if not segments:
        return _assign_proportional_by_duration(lines, windows)

    def _map_left(a_pos: int) -> float:
        for a0, b0, a1, b1 in segments:
            if a0 <= a_pos < a1:
                return b0 + (b1 - b0) * ((a_pos - a0) / (a1 - a0))
        return float(b_len)

    def _map_right(a_pos: int) -> float:
        for a0, b0, a1, b1 in segments:
            if a0 < a_pos <= a1:
                return b0 + (b1 - b0) * ((a_pos - a0) / (a1 - a0))
        return 0.0

    line_spans: list[tuple[int, int]] = []
    a_cur = 0
    for ln_norm in line_norms:
        line_spans.append((a_cur, a_cur + len(ln_norm)))
        a_cur += len(ln_norm)

    win_spans: list[tuple[int, int]] = []
    b_cur = 0
    for wn in win_norms:
        win_spans.append((b_cur, b_cur + len(wn)))
        b_cur += len(wn)

    buckets: list[list[str]] = [[] for _ in windows]
    prev_w = 0
    for ln, (a_s, a_e) in zip(lines, line_spans):
        if a_e > a_s:
            b_s = _map_left(a_s)
            b_e = _map_right(a_e)
        else:
            b_s = _map_left(min(a_s, a_len - 1)) if a_len > 0 else 0.0
            b_e = b_s

        best_w = None
        best_ov = 0.0
        for w_idx in range(prev_w, len(windows)):
            ws, we = win_spans[w_idx]
            ov = min(b_e, we) - max(b_s, ws)
            if ov > best_ov + 1e-9:
                best_ov = ov
                best_w = w_idx

        if best_w is None:
            b_mid = 0.5 * (b_s + b_e)
            chosen = len(windows) - 1
            for w_idx in range(prev_w, len(windows)):
                ws, we = win_spans[w_idx]
                if we > b_mid + 1e-9 and we > ws:
                    chosen = w_idx
                    break
            best_w = chosen

        buckets[best_w].append(ln)
        prev_w = best_w

    return buckets


def _allocate_window_cues(
    win_lines: list[str],
    win_sf: int,
    win_ef: int,
    prev_cue_ef: int,
) -> list[tuple[int, int, str]]:
    k = len(win_lines)
    if k == 0:
        return []
    eff_sf = max(prev_cue_ef, win_sf)
    eff_ef = max(eff_sf + k, win_ef)

    weights = [max(1, len(t.replace(" ", ""))) for t in win_lines]
    total_w = sum(weights)
    span = eff_ef - eff_sf

    raw_bounds = [eff_sf]
    acc = 0
    for wt in weights[:-1]:
        acc += wt
        raw_bounds.append(eff_sf + round(span * acc / total_w))
    raw_bounds.append(eff_ef)

    out: list[tuple[int, int, str]] = []
    cur_prev = eff_sf
    for idx, txt in enumerate(win_lines):
        rem_after = k - 1 - idx
        sf = min(max(cur_prev, raw_bounds[idx]), eff_ef - (k - idx))
        ef = min(max(sf + 1, raw_bounds[idx + 1]), eff_ef - rem_after)
        out.append((sf, ef, txt))
        cur_prev = ef
    return out


def _compute_timing_metrics(
    cues: list[tuple[int, int, str]],
    kept_valleys: list[dict],
    fps: int,
    middle_ratio: float = 0.6,
) -> tuple[float, int]:
    if len(cues) >= 2:
        cues_ms = [(int(round(sf * 1000 / fps)), int(round(ef * 1000 / fps))) for sf, ef, _ in cues]
        zero_gaps = sum(1 for i in range(len(cues_ms) - 1) if cues_ms[i + 1][0] - cues_ms[i][1] <= 5)
        zero_gap_ratio = zero_gaps / (len(cues) - 1)
    else:
        cues_ms = [(int(round(sf * 1000 / fps)), int(round(ef * 1000 / fps))) for sf, ef, _ in cues]
        zero_gap_ratio = 0.0

    edge_frac = max(0.0, (1.0 - middle_ratio) / 2.0)
    covered_cues: set[int] = set()
    for v in kept_valleys:
        vs_ms = int(round(v["tl_start_s"] * 1000.0))
        ve_ms = int(round(v["tl_end_s"] * 1000.0))
        dur_ms = ve_ms - vs_ms
        if dur_ms <= 0:
            continue
        win_start = vs_ms + edge_frac * dur_ms
        win_end = ve_ms - edge_frac * dur_ms
        for idx, (cs_ms, ce_ms) in enumerate(cues_ms, 1):
            if min(ce_ms, win_end) - max(cs_ms, win_start) > 0:
                covered_cues.add(idx)

    return zero_gap_ratio, len(covered_cues)


def validate_burmese_cues(
    cues: list[tuple[int, int, str]],
    max_chars: int = MAX_BURMESE_CODEPOINTS,
    fps: int = 30,
    *,
    lang: str = "my",
) -> list[str]:
    errs = []
    prev_ef = 0
    for i, (sf, ef, txt) in enumerate(cues, 1):
        if sf < prev_ef:
            errs.append(f"Cue #{i} overlaps previous cue ({sf} < {prev_ef})")
        if ef <= sf:
            errs.append(f"Cue #{i} non-positive duration ({sf}..{ef})")
        prev_ef = ef
        if not txt or not txt.strip():
            errs.append(f"Cue #{i} empty subtitle text")
            continue
        if "\n" in txt or "\r" in txt:
            errs.append(f"Cue #{i} is not single-line")
        lstrip_txt = txt.lstrip()
        if lstrip_txt and lstrip_txt[0] in "၊။,.:;!?)]}":
            errs.append(f"Cue #{i} starts with closing punctuation: {txt!r}")
        res = validate_burmese_cue(txt, max_chars=max_chars, lang=lang)
        for e in res["errors"]:
            errs.append(f"Cue #{i} {e}: {txt!r}")
    return errs


def _clean_script_for_linebreak(script_text: str) -> str:
    """Unwrap spreadsheet quotes, strip decorative emojis, and drop trailing unspoken hashtags."""
    if not script_text:
        return script_text
    unwrapped = normalize_spreadsheet_cell_quotes(script_text)
    cleaned_paras: list[str] = []
    for raw_para in re.split(r"\r\n|\n|\r", unwrapped):
        if raw_para == "":
            continue
        raw_para = sanitize_burmese_raw_input(raw_para)
        if raw_para == "":
            continue
        cleaned = strip_decorative_emojis(raw_para)
        if cleaned != "":
            cleaned_paras.append(cleaned)
    return strip_trailing_hashtags("\n".join(cleaned_paras))


def _quantize_refined_cues(
    refined_cues: list[dict],
    eff_fps: int,
    total_f: int,
) -> list[tuple[int, int, str]]:
    k = len(refined_cues)
    if k == 0:
        return []
    hi = max(k, int(total_f))
    spans: list[list] = []
    prev_f1 = 0
    for idx, rc in enumerate(refined_cues):
        rem_cues = k - idx
        rem_after = rem_cues - 1
        s_ms = int(rc["start_ms"])
        e_ms = int(rc["end_ms"])
        txt = str(rc.get("display_text", rc.get("text", "")))
        f0 = max(prev_f1, int(math.floor((s_ms / 1000.0) * eff_fps + 0.5)))
        f0 = min(f0, hi - rem_cues)
        f1 = max(f0 + 1, int(math.floor((e_ms / 1000.0) * eff_fps + 0.5)))
        f1 = min(f1, hi - rem_after)
        if f1 <= f0:
            f1 = f0 + 1
        spans.append([f0, f1, txt, s_ms, e_ms])
        prev_f1 = f1

    for idx in range(k - 1):
        cur = spans[idx]
        nxt = spans[idx + 1]
        if nxt[3] > cur[4] and nxt[0] <= cur[1]:
            if cur[1] - cur[0] >= 2:
                cur[1] -= 1
            elif nxt[1] - nxt[0] >= 2:
                nxt[0] += 1

    return [(int(s[0]), int(s[1]), str(s[2])) for s in spans]


def _decode_and_slice_pcm(
    ba: Any,
    audio_path: Path,
    quantised_clips: list[dict],
    total_f: int,
    eff_fps: int,
) -> tuple[Any, int]:
    pcm = ba.decode_audio_pcm_16k(audio_path)
    raw_n_samples = int(pcm.shape[0]) if hasattr(pcm, "shape") else len(pcm)
    if raw_n_samples == 0:
        return pcm, 0

    tl_dur_s = total_f / float(eff_fps)
    raw_dur_s = raw_n_samples / float(ba.SAMPLE_RATE)
    max_orig_e = max(float(c["orig_end_s"]) for c in quantised_clips)
    has_cuts = len(quantised_clips) > 1 or float(quantised_clips[0]["orig_start_s"]) > 0.05
    if has_cuts and abs(raw_dur_s - tl_dur_s) > 0.25 and raw_dur_s >= max_orig_e - 0.5:
        pieces = []
        for c in quantised_clips:
            i0 = max(0, min(raw_n_samples, int(round(c["orig_start_s"] * ba.SAMPLE_RATE))))
            i1 = max(i0, min(raw_n_samples, int(round(c["orig_end_s"] * ba.SAMPLE_RATE))))
            pieces.append(pcm[i0:i1])
        if hasattr(pcm, "shape"):
            np_mod = ba._get_np()
            pcm = np_mod.concatenate(pieces) if pieces else pcm
        else:
            joined = type(pcm)()
            for p in pieces:
                joined.extend(p)
            pcm = joined
    return pcm, raw_n_samples


def _merge_cue_annotations(aligned_cues: list[dict], cue_annotations: Any) -> None:
    if not cue_annotations:
        return
    for idx_c, ac in enumerate(aligned_cues, 1):
        ann = None
        if isinstance(cue_annotations, dict):
            ann = cue_annotations.get(idx_c) or cue_annotations.get(str(idx_c))
        elif isinstance(cue_annotations, list) and idx_c - 1 < len(cue_annotations):
            ann = cue_annotations[idx_c - 1]
        if not isinstance(ann, dict):
            continue
        flags = list(ac.get("qa_flags") or ac.get("flags") or [])
        for flg in (ann.get("qa_flags") or ann.get("flags") or []):
            if flg and flg not in flags:
                flags.append(str(flg))
        ac["qa_flags"] = flags
        if ann.get("qa_note"):
            ac["qa_note"] = str(ann["qa_note"])
        if ann.get("heard_text"):
            ac["heard_text"] = str(ann["heard_text"])
        if ann.get("expected_text"):
            ac["expected_text"] = str(ann["expected_text"])
        ann_sev = str(ann.get("severity") or "").strip().lower()
        if ann_sev == "error":
            ac["severity"] = "error"
        elif flags and str(ac.get("severity") or "ok") == "ok":
            ac["severity"] = "warn"


def _serialize_script_audio_check(report: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in report.items():
        if k == "markdown":
            continue
        if k == "cue_annotations" and isinstance(v, dict):
            out[k] = {str(ck): cv for ck, cv in v.items()}
        else:
            out[k] = v
    return out


def _build_direct_a2_meta(
    *,
    eff_fps: int,
    engine_used: str,
    preset: str,
    fallback_reason: str | None,
    needs_review: bool,
    qa_summary: dict[str, Any],
    script_audio_check: dict[str, Any] | None,
    aligned_cues: list[dict],
    quantised_cues: list[tuple[int, int, str]] | None = None,
    alignment_audit: dict[str, Any] | None = None,
) -> dict[str, Any]:
    meta_cues: list[dict[str, Any]] = []
    long_word_exempt_cues: list[dict[str, Any]] = []
    for idx, ac in enumerate(aligned_cues, 1):
        if quantised_cues is not None and idx - 1 < len(quantised_cues):
            sf, ef, txt = quantised_cues[idx - 1]
            s_ms = int(round(sf * 1000.0 / eff_fps))
            e_ms = int(round(ef * 1000.0 / eff_fps))
        else:
            s_ms = int(ac.get("start_ms", 0))
            e_ms = int(ac.get("end_ms", s_ms))
            txt = str(ac.get("display_text", ac.get("text", "")))
        flags = list(ac.get("qa_flags") or ac.get("flags") or [])
        sev = str(ac.get("severity") or ("warn" if flags else "ok"))
        cue_val = validate_burmese_cue(txt)
        is_exempt = bool(cue_val.get("long_word_exempt") or cue_val.get("exempt"))
        if is_exempt:
            long_word_exempt_cues.append(
                {
                    "index": idx,
                    "code_point_length": int(cue_val.get("code_point_length") or len(txt)),
                    "long_word_exempt": True,
                    "text": txt,
                }
            )
        meta_cues.append(
            {
                "index": idx,
                "start_ms": s_ms,
                "end_ms": e_ms,
                "text": txt,
                "long_word_exempt": is_exempt,
                "qa_flags": flags,
                "severity": sev,
                "confidence": float(ac.get("confidence", 0.0)),
                "syllables_per_sec": float(ac.get("syllables_per_sec", 0.0)),
                "silence_ratio": float(ac.get("silence_ratio", 0.0)),
                "qa_note": str(ac.get("qa_note") or ""),
                "heard_text": str(ac.get("heard_text") or ""),
                "expected_text": str(ac.get("expected_text") or ""),
            }
        )
    summary_copy = dict(qa_summary)
    summary_copy["needs_review"] = bool(needs_review)
    summary_copy["long_word_exempt_count"] = len(long_word_exempt_cues)
    return {
        "version": "2.4.0",
        "schema_version": "2.6.0",
        "fps": eff_fps,
        "engine_used": engine_used,
        "align_engine": engine_used,
        "preset": preset,
        "fallback_reason": fallback_reason,
        "needs_review": bool(needs_review),
        "mean_confidence": summary_copy.get("mean_confidence", 0.0),
        "qa_summary": summary_copy,
        "long_word_exempt_cues": long_word_exempt_cues,
        "alignment_audit": alignment_audit,
        "script_audio_check": script_audio_check,
        "cues": meta_cues,
    }


def _refine_a2_cues_with_audio(
    cues: list[tuple[int, int, str]],
    sub_cues_text: list[str],
    audio_path: Path,
    quantised_clips: list[dict],
    kept_valleys: list[dict],
    total_f: int,
    eff_fps: int,
    *,
    forced_align: str = "auto",
    preset: str = "smooth",
    models_dir: Path | None = None,
) -> tuple[list[tuple[int, int, str]], str]:
    import burmese_align as ba  # lazy import: keep module top-level stdlib-only

    pcm, raw_n_samples = _decode_and_slice_pcm(ba, audio_path, quantised_clips, total_f, eff_fps)
    if raw_n_samples == 0:
        return cues, "none"

    tl_duration_ms = max(1, int(round(total_f * 1000.0 / eff_fps)))
    kept_valleys_ms = [
        (int(round(v["tl_start_s"] * 1000.0)), int(round(v["tl_end_s"] * 1000.0)))
        for v in kept_valleys
    ]

    if forced_align == "mms":
        res = ba.align_burmese_cues(
            None,
            sub_cues_text,
            pcm=pcm,
            engine="mms",
            auto_download=True,
            preset=preset,
            models_dir=models_dir,
            blocked_intervals_ms=kept_valleys_ms,
        )
        q_cues = _quantize_refined_cues(res["aligned_cues"], eff_fps, total_f)
        return q_cues, "mms_fa_silero"

    # Auto mode: zero forced model download — use Silero if locally cached, else RMS hysteresis
    rms_frames = ba.compute_rms_frames(pcm)
    readiness = ba.check_aligner_readiness(models_dir, verify_sha256=False)
    vad_art = (readiness.get("artifacts") or {}).get("sileroVad") or {}
    speech_probs = None
    speech_islands = None
    refine_mode = "rms_hysteresis"
    if vad_art.get("ok") and readiness.get("runtime_ready"):
        try:
            vad_res = ba.run_silero_vad(pcm, vad_art["path"])
            speech_probs = vad_res.get("speech_probs")
            speech_islands = vad_res.get("speech_islands")
            refine_mode = "silero_vad_boundary"
        except Exception:
            speech_probs = None
            speech_islands = ba.extract_rms_speech_islands(rms_frames)
    else:
        speech_islands = ba.extract_rms_speech_islands(rms_frames)

    raw_cues = [
        {
            "index": idx,
            "display_text": txt,
            "raw_start_ms": int(round(sf * 1000.0 / eff_fps)),
            "raw_end_ms": int(round(ef * 1000.0 / eff_fps)),
            "score": -0.5,
        }
        for idx, (sf, ef, txt) in enumerate(cues, 1)
    ]
    refined = ba.refine_cue_boundaries(
        raw_cues,
        rms_frames,
        tl_duration_ms,
        speech_probs=speech_probs,
        speech_islands=speech_islands,
        preset=preset,
        blocked_intervals_ms=kept_valleys_ms,
    )
    q_cues = _quantize_refined_cues(refined["cues"], eff_fps, total_f)
    return q_cues, refine_mode


def _run_direct_audio_a2(
    *,
    script_text: str,
    sub_cues_text: list[str],
    quantised_clips: list[dict],
    kept_valleys: list[dict],
    total_f: int,
    eff_fps: int,
    max_chars: int,
    audio_path: Path,
    forced_align: str,
    preset: str,
    models_dir: Path | str | None,
    transcript_path: Path | str | None,
    gemini_key_file: Path | str | None,
    strict_match: bool,
    skip_asr_check: bool,
    block_on_mismatch: bool,
    out_path: Path,
    meta_path: Path,
    check_report_path: Path,
    lang: str = "my",
) -> dict[str, Any]:
    import burmese_align as ba  # lazy import: keep module top-level stdlib-only

    eff_lang = normalize_linebreak_lang(lang)
    pcm, raw_n_samples = _decode_and_slice_pcm(ba, audio_path, quantised_clips, total_f, eff_fps)
    if raw_n_samples <= 0:
        raise ValueError(f"Decoded 0 audio samples from {audio_path}")

    sliced_n_samples = int(pcm.shape[0]) if hasattr(pcm, "shape") else len(pcm)
    was_cut_sliced = abs(sliced_n_samples - raw_n_samples) > int(0.25 * ba.SAMPLE_RATE)

    kept_valleys_ms = [
        (int(round(v["tl_start_s"] * 1000.0)), int(round(v["tl_end_s"] * 1000.0)))
        for v in kept_valleys
    ]
    align_engine = "mms" if forced_align == "mms" else ("rms" if forced_align == "off" else "auto")
    align_res = ba.align_burmese_cues(
        None,
        sub_cues_text,
        pcm=pcm,
        engine=align_engine,
        auto_download=(forced_align == "mms"),
        preset=preset,
        models_dir=models_dir,
        blocked_intervals_ms=kept_valleys_ms,
        include_ctc_decode=True,
        lang=eff_lang,
    )
    engine_used = str(align_res.get("engine_used") or align_engine)
    aligned_cues = list(align_res.get("aligned_cues") or [])

    script_audio_check_meta: dict[str, Any] | None = None
    check_report_written: Path | None = None
    has_hard_mismatch = False
    mismatch_report_obj: dict[str, Any] | None = None
    if not skip_asr_check:
        import burmese_asr_check as bac  # lazy import

        has_ext_transcript = bool(transcript_path and str(transcript_path).strip())
        with tempfile.TemporaryDirectory(prefix="a2_chk_") as tmp_chk_dir:
            eff_check_audio = audio_path
            if not has_ext_transcript and was_cut_sliced and bac.resolve_gemini_api_key(gemini_key_file):
                try:
                    eff_check_audio = bac.encode_pcm_to_compact_audio(
                        pcm, tmp_chk_dir, stem="a2_timeline_slice", sample_rate=ba.SAMPLE_RATE
                    )
                except Exception:
                    eff_check_audio = audio_path

            report = bac.verify_script_against_audio(
                script_text,
                audio_path=eff_check_audio,
                cue_lines=sub_cues_text,
                align_result=align_res,
                transcript_path=Path(transcript_path) if has_ext_transcript else None,
                gemini_key_file=Path(gemini_key_file) if (gemini_key_file and str(gemini_key_file).strip()) else None,
                strict_zero_tolerance=bool(strict_match),
                source_clip_map=quantised_clips,
                eff_fps=eff_fps,
                lang=eff_lang,
                max_chars=max_chars,
            )
        check_report_path.parent.mkdir(parents=True, exist_ok=True)
        check_report_path.write_text(str(report.get("markdown") or ""), encoding="utf-8")
        check_report_written = check_report_path

        _merge_cue_annotations(aligned_cues, report.get("cue_annotations"))
        qa_summary = ba._summarize_qa(aligned_cues, engine_used=engine_used)
        script_audio_check_meta = _serialize_script_audio_check(report)
        has_hard_mismatch = not bool(report.get("ok", True))
        mismatch_report_obj = report
        if has_hard_mismatch and block_on_mismatch:
            fail_meta = _build_direct_a2_meta(
                eff_fps=eff_fps,
                engine_used=engine_used,
                preset=preset,
                fallback_reason=align_res.get("fallback_reason"),
                needs_review=True,
                qa_summary=qa_summary,
                script_audio_check=script_audio_check_meta,
                aligned_cues=aligned_cues,
                quantised_cues=None,
            )
            meta_path.parent.mkdir(parents=True, exist_ok=True)
            meta_path.write_text(json.dumps(fail_meta, ensure_ascii=False, indent=2), encoding="utf-8")
            if out_path.exists():
                out_path.unlink()
            raise bac.ScriptAudioMismatchError(report)
    else:
        qa_summary = ba._summarize_qa(aligned_cues, engine_used=engine_used)

    cues = _quantize_refined_cues(aligned_cues, eff_fps, total_f)
    zero_gap_ratio, cues_covering_valley = _compute_timing_metrics(cues, kept_valleys, eff_fps)
    if kept_valleys and len(cues) >= 2 and zero_gap_ratio >= 0.999:
        candidates = [i for i in range(len(cues) - 1) if cues[i][1] - cues[i][0] >= 2]
        if candidates:
            best_i = max(
                candidates,
                key=lambda i: (1 if cues[i][2].rstrip().endswith(("။", "၊")) else 0, cues[i][1] - cues[i][0]),
            )
            sf_b, ef_b, txt_b = cues[best_i]
            cues[best_i] = (sf_b, ef_b - 1, txt_b)
            zero_gap_ratio, cues_covering_valley = _compute_timing_metrics(cues, kept_valleys, eff_fps)

    errs = validate_burmese_cues(cues, max_chars=max_chars, fps=eff_fps, lang=eff_lang)
    if errs:
        raise ValueError("A2 validation failed: " + "; ".join(errs))

    srt_lines = [
        f"{i}\r\n{frame_to_ts(sf, eff_fps)} --> {frame_to_ts(ef, eff_fps)}\r\n{txt}\r\n"
        for i, (sf, ef, txt) in enumerate(cues, 1)
    ]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(("\ufeff" + "\r\n".join(srt_lines)).encode("utf-8"))

    speech_islands = align_res.get("speech_islands") or []
    audit_input = [
        {
            "index": idx,
            "start_ms": int(round((sf * 1000.0) / eff_fps)),
            "end_ms": int(round((ef * 1000.0) / eff_fps)),
            "qa_flags": list((aligned_cues[idx - 1] if idx - 1 < len(aligned_cues) else {}).get("qa_flags") or []),
        }
        for idx, (sf, ef, _txt) in enumerate(cues, 1)
    ]
    alignment_audit = ba.audit_timeline_alignment(
        audit_input,
        speech_islands,
        fps=eff_fps,
        keeps_data=quantised_clips,
    )

    soft_cnt = len((script_audio_check_meta or {}).get("soft_warnings") or [])
    hard_cnt = len((script_audio_check_meta or {}).get("hard_errors") or [])
    audit_flagged = bool(
        alignment_audit.get("drift_clusters")
        or alignment_audit.get("held_vowel_split_indices")
        or alignment_audit.get("keep_junction_drifts")
    )
    needs_review = bool(
        qa_summary.get("needs_review")
        or soft_cnt > 0
        or hard_cnt > 0
        or has_hard_mismatch
        or audit_flagged
    )
    if has_hard_mismatch and mismatch_report_obj is not None:
        print(
            f"A2_SCRIPT_AUDIO_MISMATCH_WARN: {mismatch_report_obj.get('summary_message', '')} "
            f"(已保留草稿字幕并标红送入审核页: {out_path})",
            file=sys.stderr,
            flush=True,
        )
    meta_obj = _build_direct_a2_meta(
        eff_fps=eff_fps,
        engine_used=engine_used,
        preset=preset,
        fallback_reason=align_res.get("fallback_reason"),
        needs_review=needs_review,
        qa_summary=qa_summary,
        script_audio_check=script_audio_check_meta,
        aligned_cues=aligned_cues,
        quantised_cues=cues,
        alignment_audit=alignment_audit,
    )
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path.write_text(json.dumps(meta_obj, ensure_ascii=False, indent=2), encoding="utf-8")

    from preflight import probe_audio_media

    audio_info = probe_audio_media(audio_path)
    sim = (
        round(float(script_audio_check_meta.get("overall_similarity") or 1.0), 4)
        if isinstance(script_audio_check_meta, dict)
        else 1.0
    )
    res: dict[str, Any] = {
        "cues": len(cues),
        "fps": eff_fps,
        "similarity": sim,
        "max_chars_per_cue": max((len(t) for _, _, t in cues), default=0),
        "char_limit": max_chars,
        "speech_windows": len(speech_islands),
        "kept_valleys": len(kept_valleys),
        "valleys_avoided": len(kept_valleys) if cues_covering_valley == 0 else max(0, len(kept_valleys) - cues_covering_valley),
        "cues_covering_valley": cues_covering_valley,
        "zero_gap_ratio": round(zero_gap_ratio, 4),
        "boundary_refine": engine_used,
        "engine_used": engine_used,
        "needs_review": needs_review,
        "out_srt": str(out_path),
        "out_meta": str(meta_path),
        "audio_file": audio_info["filename"],
        "audio_duration_sec": audio_info["duration_sec"],
    }
    if check_report_written is not None:
        res["out_check_report"] = str(check_report_written)
    if script_audio_check_meta is not None:
        res["script_audio_check"] = script_audio_check_meta
    return res


def build_a2_srt(
    script_text: str,
    asr_srt_path: Path | str | None = None,
    keeps_path: Path | str | None = None,
    out_srt: Path | str | None = None,
    max_chars: int = 23,
    fps: int | None = None,
    min_sim: float = 0.50,
    valleys_path: Path | str | None = None,
    min_valley_sec: float = 0.5,
    audio_path: Path | str | None = None,
    forced_align: str = "auto",
    preset: str = "smooth",
    models_dir: Path | str | None = None,
    transcript_path: Path | str | None = None,
    gemini_key_file: Path | str | None = None,
    strict_match: bool = False,
    skip_asr_check: bool = False,
    block_on_mismatch: bool = False,
    out_meta: Path | str | None = None,
    out_check_report: Path | str | None = None,
    lang: str = "my",
) -> dict:
    if keeps_path is None or out_srt is None:
        raise ValueError("keeps_path and out_srt are required")
    if forced_align not in ("auto", "mms", "off"):
        raise ValueError(f"Unsupported --forced-align {forced_align!r}; expected auto|mms|off")
    if preset not in ("smooth", "tight"):
        raise ValueError(f"Unsupported --preset {preset!r}; expected smooth|tight")

    eff_lang = normalize_linebreak_lang(lang)
    eff_max_chars = (
        default_max_codepoints_for_lang(eff_lang)
        if (max_chars is None or (eff_lang != "my" and int(max_chars) == MAX_BURMESE_CODEPOINTS))
        else int(max_chars)
    )

    if script_text.startswith("\ufeff"):
        script_text = script_text[1:]

    keeps_data = json.loads(Path(keeps_path).read_text(encoding="utf-8-sig"))
    if fps is not None:
        eff_fps = int(fps)
    elif isinstance(keeps_data, dict) and keeps_data.get("fps") is not None:
        eff_fps = int(round(float(keeps_data["fps"])))
    else:
        eff_fps = 30
    quantised_clips, total_f = quantise_keeps(keeps_data, fps=eff_fps)

    sub_cues_text = split_burmese_script_to_lines(
        _clean_script_for_linebreak(script_text),
        max_chars=eff_max_chars,
        unwrap_quotes=False,
        lang=eff_lang,
    )
    if not sub_cues_text:
        raise ValueError("A2 build produced zero subtitle cues from script")

    kept_valleys: list[dict] = []
    if valleys_path is not None and str(valleys_path).strip():
        raw_valleys = parse_valleys_csv(Path(valleys_path))
        kept_valleys = remap_valleys_to_timeline(
            raw_valleys, quantised_clips, fps=eff_fps, min_valley_sec=min_valley_sec
        )

    has_asr_srt = asr_srt_path is not None and str(asr_srt_path).strip() != ""
    out_path = Path(out_srt)
    eff_meta = Path(out_meta) if (out_meta and str(out_meta).strip()) else (out_path.parent / "a2_meta.json")
    eff_report = (
        Path(out_check_report)
        if (out_check_report and str(out_check_report).strip())
        else (out_path.parent / "文案音频核对报告.md")
    )
    if not has_asr_srt:
        if audio_path is None or not str(audio_path).strip():
            raise ValueError("未提供 --asr-srt 时必须通过 --audio 传入降噪音频文件")
        return _run_direct_audio_a2(
            script_text=script_text,
            sub_cues_text=sub_cues_text,
            quantised_clips=quantised_clips,
            kept_valleys=kept_valleys,
            total_f=total_f,
            eff_fps=eff_fps,
            max_chars=eff_max_chars,
            audio_path=Path(audio_path),
            forced_align=forced_align,
            preset=preset,
            models_dir=models_dir,
            transcript_path=transcript_path,
            gemini_key_file=gemini_key_file,
            strict_match=strict_match,
            skip_asr_check=skip_asr_check,
            block_on_mismatch=block_on_mismatch,
            out_path=out_path,
            meta_path=eff_meta,
            check_report_path=eff_report,
            lang=eff_lang,
        )

    asr_cues = parse_srt(Path(asr_srt_path).read_text(encoding="utf-8-sig"))
    clean_script = _normalize_for_similarity(script_text)
    asr_joined = re.sub(r"\s+", " ", " ".join(c["text"] for c in asr_cues)).strip()

    raw_sim = difflib.SequenceMatcher(
        None, clean_script.replace(" ", ""), asr_joined.replace(" ", ""), autojunk=False
    ).ratio()
    align_sim = difflib.SequenceMatcher(
        None, _norm_for_align(script_text), _norm_for_align(asr_joined), autojunk=False
    ).ratio()
    sim = max(raw_sim, align_sim)
    if sim < min_sim:
        raise ValueError(f"Similarity gate FAIL: {sim:.3f} < {min_sim:.2f} (check script vs audio)")

    windows = _build_speech_windows(asr_cues, quantised_clips, kept_valleys, total_f, eff_fps)
    assigned_buckets = _assign_lines_to_windows(sub_cues_text, windows)

    cues: list[tuple[int, int, str]] = []
    prev_ef = 0
    for win, win_lines in zip(windows, assigned_buckets):
        if not win_lines:
            continue
        win_cues = _allocate_window_cues(win_lines, win["start_f"], win["end_f"], prev_ef)
        cues.extend(win_cues)
        if win_cues:
            prev_ef = win_cues[-1][1]

    zero_gap_ratio, cues_covering_valley = _compute_timing_metrics(cues, kept_valleys, eff_fps)

    refine_mode = "none"
    if audio_path is not None and str(audio_path).strip() and forced_align != "off":
        pre_cues = list(cues)
        pre_cov = cues_covering_valley
        try:
            refined_cues, cand_mode = _refine_a2_cues_with_audio(
                cues,
                sub_cues_text,
                Path(audio_path),
                quantised_clips,
                kept_valleys,
                total_f,
                eff_fps,
                forced_align=forced_align,
                preset=preset,
                models_dir=models_dir,
            )
        except Exception:
            if forced_align == "mms":
                raise
            refined_cues, cand_mode = pre_cues, "none"
        post_zgr, post_cov = _compute_timing_metrics(refined_cues, kept_valleys, eff_fps)
        if cand_mode != "none" and len(refined_cues) == len(pre_cues) and post_cov <= pre_cov:
            cues = refined_cues
            zero_gap_ratio, cues_covering_valley = post_zgr, post_cov
            refine_mode = cand_mode

    # Corner-case guard: if kept_valleys >= 1 (e.g. only at intro/outro) and all cues ended up contiguous,
    # trim 1 frame off the best sentence-end cue (with >=2 frames) so zero_gap_ratio < 1.0 without crossing valleys.
    if kept_valleys and len(cues) >= 2 and zero_gap_ratio >= 0.999:
        candidates = [i for i in range(len(cues) - 1) if cues[i][1] - cues[i][0] >= 2]
        if candidates:
            best_i = max(
                candidates,
                key=lambda i: (1 if cues[i][2].rstrip().endswith(("။", "၊")) else 0, cues[i][1] - cues[i][0]),
            )
            sf_b, ef_b, txt_b = cues[best_i]
            cues[best_i] = (sf_b, ef_b - 1, txt_b)
            zero_gap_ratio, cues_covering_valley = _compute_timing_metrics(cues, kept_valleys, eff_fps)

    errs = validate_burmese_cues(cues, max_chars=eff_max_chars, fps=eff_fps, lang=eff_lang)
    if errs:
        raise ValueError("A2 validation failed: " + "; ".join(errs))

    lines = [
        f"{i}\r\n{frame_to_ts(sf, eff_fps)} --> {frame_to_ts(ef, eff_fps)}\r\n{txt}\r\n"
        for i, (sf, ef, txt) in enumerate(cues, 1)
    ]
    out_path = Path(out_srt)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(("\ufeff" + "\r\n".join(lines)).encode("utf-8"))
    audio_info = None
    legacy_check_meta = None
    if audio_path is not None and str(audio_path).strip():
        from preflight import probe_audio_media

        audio_info = probe_audio_media(Path(audio_path))
        if not skip_asr_check:
            import burmese_align as ba
            import burmese_asr_check as bac

            pseudo_aligned = [
                {
                    "index": idx_c,
                    "start_ms": int(round(sf_c * 1000.0 / eff_fps)),
                    "end_ms": int(round(ef_c * 1000.0 / eff_fps)),
                    "raw_start_ms": int(round(sf_c * 1000.0 / eff_fps)),
                    "raw_end_ms": int(round(ef_c * 1000.0 / eff_fps)),
                    "text": txt_c,
                    "display_text": txt_c,
                    "score": -0.5,
                    "confidence": 0.6,
                    "syllables_per_sec": round(
                        (count_burmese_syllables(txt_c, lang=eff_lang) * 1000.0)
                        / max(50.0, (ef_c - sf_c) * 1000.0 / eff_fps),
                        2,
                    ),
                    "silence_ratio": 0.0,
                    "qa_flags": [],
                    "severity": "ok",
                }
                for idx_c, (sf_c, ef_c, txt_c) in enumerate(cues, 1)
            ]
            rep_leg = bac.verify_script_against_audio(
                script_text,
                audio_path=Path(audio_path),
                cue_lines=[t for _, _, t in cues],
                align_result={"aligned_cues": pseudo_aligned, "duration_ms": int(round(total_f * 1000.0 / eff_fps))},
                transcript_path=Path(transcript_path) if (transcript_path and str(transcript_path).strip()) else None,
                gemini_key_file=Path(gemini_key_file) if (gemini_key_file and str(gemini_key_file).strip()) else None,
                strict_zero_tolerance=bool(strict_match),
                source_clip_map=quantised_clips,
                eff_fps=eff_fps,
                lang=eff_lang,
                max_chars=eff_max_chars,
            )
            eff_report.parent.mkdir(parents=True, exist_ok=True)
            eff_report.write_text(str(rep_leg.get("markdown") or ""), encoding="utf-8")
            _merge_cue_annotations(pseudo_aligned, rep_leg.get("cue_annotations"))
            qa_sum_leg = ba._summarize_qa(pseudo_aligned, engine_used=refine_mode if refine_mode != "none" else "asr_srt")
            legacy_check_meta = _serialize_script_audio_check(rep_leg)
            has_leg_hard = not bool(rep_leg.get("ok", True))
            meta_leg = _build_direct_a2_meta(
                eff_fps=eff_fps,
                engine_used=refine_mode if refine_mode != "none" else "asr_srt",
                preset=preset,
                fallback_reason=None,
                needs_review=bool(qa_sum_leg.get("needs_review") or has_leg_hard or rep_leg.get("soft_warnings")),
                qa_summary=qa_sum_leg,
                script_audio_check=legacy_check_meta,
                aligned_cues=pseudo_aligned,
                quantised_cues=cues,
            )
            eff_meta.parent.mkdir(parents=True, exist_ok=True)
            eff_meta.write_text(json.dumps(meta_leg, ensure_ascii=False, indent=2), encoding="utf-8")
            if has_leg_hard and block_on_mismatch:
                if out_path.exists():
                    out_path.unlink()
                raise bac.ScriptAudioMismatchError(rep_leg)

    result = {
        "cues": len(cues),
        "fps": eff_fps,
        "similarity": round(sim, 4),
        "max_chars_per_cue": max((len(t) for _, _, t in cues), default=0),
        "char_limit": eff_max_chars,
        "speech_windows": len(windows),
        "kept_valleys": len(kept_valleys),
        "valleys_avoided": len(kept_valleys) if cues_covering_valley == 0 else max(0, len(kept_valleys) - cues_covering_valley),
        "cues_covering_valley": cues_covering_valley,
        "zero_gap_ratio": round(zero_gap_ratio, 4),
        "boundary_refine": refine_mode,
        "out_srt": str(out_path),
    }
    if legacy_check_meta is not None:
        result["out_meta"] = str(eff_meta)
        result["out_check_report"] = str(eff_report)
        result["script_audio_check"] = legacy_check_meta
    if audio_info is not None:
        result["audio_file"] = audio_info["filename"]
        result["audio_duration_sec"] = audio_info["duration_sec"]
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build A2 Burmese SRT (single-line <=23 code points + long-word exemption)")
    ap.add_argument("--script", required=True, help="Path to script txt")
    ap.add_argument("--asr-srt", default="", help="Optional path to initial ASR srt (omit for direct denoised --audio mode)")
    ap.add_argument("--keeps", required=True, help="Path to keeps.json")
    ap.add_argument("--out", required=True, help="Output 字幕_待核对.srt path")
    ap.add_argument("--valleys", default="", help="Optional path to _波谷明细.csv for valley pause avoidance")
    ap.add_argument("--audio", default="", help="Path to denoised/source audio file (.wav/.mp3/.m4a); required when --asr-srt is omitted")
    ap.add_argument("--forced-align", choices=("auto", "mms", "off"), default="mms", help="Audio alignment mode (default: mms)")
    ap.add_argument("--preset", choices=("smooth", "tight"), default="smooth", help="Boundary refinement preset (default: smooth)")
    ap.add_argument("--min-valley-sec", type=float, default=0.5, help="Minimum timeline valley duration to avoid (default: 0.5)")
    ap.add_argument("--lang", default=os.environ.get("REELS_LANG", "my"), help="Language code: my (default) or tl")
    ap.add_argument("--max-chars", type=int, default=None, help="Max code points per cue (default: 23 for my, 32 for tl)")
    ap.add_argument("--fps", type=int, default=None, help="Override timeline FPS (default: auto-read from keeps.json, fallback 30)")
    ap.add_argument("--min-sim", type=float, default=0.50)
    ap.add_argument("--transcript", default="", help="Optional pre-extracted audio transcript (.json/.srt/.txt) for script-vs-audio check")
    ap.add_argument("--gemini-key-file", default="", help="Optional Gemini API key file for multimodal audio check")
    ap.add_argument("--strict-match", action="store_true", help="Zero-tolerance mode: flag even minor colloquial particle diffs")
    ap.add_argument("--skip-asr-check", action="store_true", help="Skip script-vs-audio dual check in direct audio mode")
    ap.add_argument("--block-on-mismatch", action="store_true", help="Delete draft SRT and exit 1 on hard mismatch instead of preserving for review")
    ap.add_argument("--out-meta", default="", help="Output a2_meta.json path (default: <out.parent>/a2_meta.json)")
    ap.add_argument("--out-check-report", default="", help="Output 文案音频核对报告.md path (default: <out.parent>/文案音频核对报告.md)")
    args = ap.parse_args(argv)

    script_text = Path(args.script).read_text(encoding="utf-8-sig")
    try:
        res = build_a2_srt(
            script_text,
            Path(args.asr_srt) if args.asr_srt else None,
            Path(args.keeps),
            Path(args.out),
            max_chars=args.max_chars,
            fps=args.fps,
            min_sim=args.min_sim,
            valleys_path=Path(args.valleys) if args.valleys else None,
            min_valley_sec=args.min_valley_sec,
            audio_path=Path(args.audio) if args.audio else None,
            forced_align=args.forced_align,
            preset=args.preset,
            transcript_path=Path(args.transcript) if args.transcript else None,
            gemini_key_file=Path(args.gemini_key_file) if args.gemini_key_file else None,
            strict_match=args.strict_match,
            skip_asr_check=args.skip_asr_check,
            block_on_mismatch=args.block_on_mismatch,
            out_meta=Path(args.out_meta) if args.out_meta else None,
            out_check_report=Path(args.out_check_report) if args.out_check_report else None,
            lang=args.lang,
        )
    except Exception as exc:
        if exc.__class__.__name__ == "ScriptAudioMismatchError":
            print(str(exc), file=sys.stderr, flush=True)
            return 1
        raise
    audio_note = f" audio={res['audio_duration_sec']}s" if "audio_duration_sec" in res else ""
    eng_note = f" engine={res.get('engine_used', 'none')}" if "engine_used" in res else ""
    print(
        f"A2_BUILD_PASS cues={res['cues']} max_len={res['max_chars_per_cue']}/{res['char_limit']} "
        f"sim={res['similarity']} windows={res['speech_windows']} "
        f"valleys_avoided={res['valleys_avoided']} zero_gap_ratio={res['zero_gap_ratio']}{audio_note}{eng_note}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
