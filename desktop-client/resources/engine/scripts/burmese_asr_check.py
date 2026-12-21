#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Burmese script-vs-audio dual-check & graded mismatch diagnostic engine (stdlib only).

Combines Gemini multimodal verbatim Burmese transcription (or pre-extracted `.json`/`.srt`/`.txt`
transcript) with local MMS-FA + Silero VAD CTC acoustic verification (`burmese_align.py`):
- 4 Hard Error codes (`ok=False`, blocks pipeline before generating misaligned subtitles):
  1. `AUDIO_SCRIPT_MISMATCH` (`音频与文案完全不匹配`)
  2. `MISSING_SENTENCE`      (`漏读整句`)
  3. `EXTRA_SPEECH`          (`多读内容`)
  4. `WRONG_WORDS`           (`实词明显读错/改词`)
- Soft Warnings (`ok=True`, highlighted yellow in `#/review` via `minor_text_diff`):
  - `MINOR_COLLOQUIAL_DIFF`  (`轻微口语/尾音差异`)
"""
from __future__ import annotations

import argparse
import array
import base64
import difflib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.error
import urllib.request
import wave
from pathlib import Path
from typing import Any

_SCRIPT_DIR = Path(__file__).resolve().parent
_WF_ROOT = _SCRIPT_DIR.parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from burmese_linebreak import (  # noqa: E402
    MAX_BURMESE_CODEPOINTS,
    sanitize_burmese_raw_input,
    split_burmese_script_to_lines,
    strip_decorative_emojis,
    strip_trailing_hashtags,
)
from burmese_text_align import (  # noqa: E402
    MYANMAR_CONSONANTS,
    MYANMAR_INDEP_VOWELS,
    MYANMAR_LIGATURES,
    apply_pronunciation_dict,
    count_burmese_syllables,
    expand_burmese_numbers,
    is_likely_zawgyi,
    normalize_spreadsheet_cell_quotes,
    prepare_dual_track_line,
    uroman_myanmar,
    zawgyi_to_unicode_fallback,
)
from srt_lock import parse_srt  # noqa: E402

MAX_INLINE_AUDIO_BYTES = 19 * 1024 * 1024

HARD_ERROR_LABELS: dict[str, str] = {
    "DIVINE_NAME_ERROR": "涉及神的词有误",
    "SCRIPTURE_ERROR": "经文有误",
    "AUDIO_SCRIPT_MISMATCH": "音频与文案完全不匹配",
    "MISSING_SENTENCE": "漏读整句",
    "EXTRA_SPEECH": "多读内容",
    "WRONG_WORDS": "实词明显读错/改词",
    "ALIGNMENT_SQUEEZE": "连续挤压错位",
}

HARD_ERROR_TO_CUE_FLAG: dict[str, str] = {
    "DIVINE_NAME_ERROR": "divine_name_error",
    "SCRIPTURE_ERROR": "scripture_error",
    "AUDIO_SCRIPT_MISMATCH": "audio_script_mismatch",
    "MISSING_SENTENCE": "missing_sentence",
    "EXTRA_SPEECH": "extra_speech",
    "WRONG_WORDS": "wrong_words",
    "ALIGNMENT_SQUEEZE": "alignment_squeeze",
}

# Sacred divine terms (ordered longest-first so compound titles match before shorter bases)
DIVINE_NAME_TERMS: tuple[tuple[str, str], ...] = (
    ("အိုသခင်ဘုရား", "主啊"),
    ("ကောင်းကင်ခမည်းတော်", "天父"),
    ("အိုခမည်းတော်", "父啊"),
    ("ထာဝရဘုရား", "耶和华"),
    ("သခင်ဘုရား", "主"),
    ("ဘုရားသခင်", "神/上帝"),
    ("အိုအဘ", "父啊"),
    ("ယေရှု", "耶稣"),
    ("သခင်", "主"),
)

_BRACKET_SPAN_RE = re.compile(
    r"\([^()]*\)|（[^（）]*）|\[[^\[\]]*\]|【[^【】]*】"
)
_SCRIPTURE_CITATION_RE = re.compile(
    r"(?:[\u1000-\u109F\u4e00-\u9fffA-Za-z0-9\s]{0,28}?)?"
    r"(?:(?:အခန်းကြီး|အခန်း)\s*[0-9\u1040-\u1049]+\s*(?:အခန်းငယ်|အငယ်)\s*[0-9\u1040-\u1049]+(?:\s*[-–~]\s*[0-9\u1040-\u1049]+)?"
    r"|[0-9\u1040-\u1049]{1,3}\s*[:：]\s*[0-9\u1040-\u1049]{1,3}(?:\s*[-–~]\s*[0-9\u1040-\u1049]{1,3})?)"
)
_JSON_DEBRIS_RE = re.compile(
    r'(?:"start_sec"|"end_sec"|"segments"|"transcript"|startsec|endsec|\{\s*"segments")',
    re.IGNORECASE,
)
_SCRIPTURE_QUOTE_MARK_RE = re.compile(r'[“”「」『』"]')

SOFT_WARNING_LABELS: dict[str, str] = {
    "MINOR_COLLOQUIAL_DIFF": "轻微口语/尾音差异",
}

COLLOQUIAL_PARTICLES: tuple[str, ...] = (
    "ပါတယ်",
    "ပါ",
    "တယ်",
    "နော်",
    "လေ",
    "ပေါ့",
    "ဗျာ",
    "ရှင်",
    "ခဲ့",
    "ပြီ",
    "ဦး",
)
_COLLOQUIAL_PARTICLE_SET = frozenset(COLLOQUIAL_PARTICLES)

_AUDIO_MIME_MAP: dict[str, str] = {
    ".mp3": "audio/mp3",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".mp4": "audio/mp4",
    ".aac": "audio/aac",
    ".ogg": "audio/ogg",
    ".opus": "audio/ogg",
    ".flac": "audio/flac",
    ".webm": "audio/webm",
}


class _CueAnnotationsDict(dict):
    """Dict keyed by 1-based int `cue_index` that also accepts str key lookups (`'1'` -> `1`)."""

    @staticmethod
    def _coerce(key: Any) -> Any:
        if isinstance(key, int):
            return key
        if isinstance(key, str) and key.isdigit():
            return int(key)
        return key

    def __getitem__(self, key: Any) -> Any:
        return super().__getitem__(self._coerce(key))

    def __setitem__(self, key: Any, value: Any) -> None:
        super().__setitem__(self._coerce(key), value)

    def __contains__(self, key: object) -> bool:
        return super().__contains__(self._coerce(key))

    def get(self, key: Any, default: Any = None) -> Any:
        return super().get(self._coerce(key), default)


class ScriptAudioMismatchError(ValueError):
    """Raised when hard script-vs-audio mismatches block A2 subtitle generation."""

    def __init__(
        self,
        message_or_report: str | dict[str, Any],
        report: dict[str, Any] | None = None,
    ) -> None:
        if isinstance(message_or_report, dict):
            rep = message_or_report
            msg = str(rep.get("summary_message") or "检测到录音实读内容与文案存在硬性不符")
        else:
            rep = report if isinstance(report, dict) else {}
            msg = str(message_or_report)
        self.report: dict[str, Any] = rep
        self.markdown: str = str(rep.get("markdown") or "")
        self.hard_errors: list[dict[str, Any]] = list(rep.get("hard_errors") or [])
        self.soft_warnings: list[dict[str, Any]] = list(rep.get("soft_warnings") or [])
        detail_lines = [str(e.get("message") or "") for e in self.hard_errors if e.get("message")]
        full_msg = msg
        if detail_lines and not any(dl in msg for dl in detail_lines[:1]):
            full_msg = msg + "\n" + "\n".join(f"  - {dl}" for dl in detail_lines[:10])
        super().__init__(full_msg)


def fmt_mmss_cs(ms: int | float) -> str:
    """Format milliseconds as `MM:SS.xx` (centiseconds)."""
    val_ms = max(0.0, float(ms))
    total_cs = int(round(val_ms / 10.0))
    mins, rem_cs = divmod(total_cs, 6000)
    secs, cs = divmod(rem_cs, 100)
    return f"{mins:02d}:{secs:02d}.{cs:02d}"


def format_time_range_ms(start_ms: int | float, end_ms: int | float) -> str:
    s_ms = max(0, int(round(float(start_ms))))
    e_ms = max(s_ms, int(round(float(end_ms))))
    return f"{fmt_mmss_cs(s_ms)} - {fmt_mmss_cs(e_ms)}"


def timeline_ms_to_source_ms(
    tl_ms: int | float,
    source_clip_map: list[dict[str, Any]] | None,
    eff_fps: int = 30,
) -> int:
    """Convert edited timeline milliseconds back to original source audio milliseconds."""
    ms_val = max(0.0, float(tl_ms))
    if not source_clip_map:
        return int(round(ms_val))
    fps = max(1, int(eff_fps))
    tl_s = ms_val / 1000.0
    for idx, c in enumerate(source_clip_map):
        tl_start_s = float(c.get("tl_start_s", c.get("start_f", 0) / float(fps)))
        tl_end_s = float(c.get("tl_end_s", c.get("end_f", 0) / float(fps)))
        orig_start_s = (
            float(c["in_f"]) / float(fps)
            if "in_f" in c and c["in_f"] is not None
            else float(c.get("orig_start_s", 0.0))
        )
        orig_end_s = (
            float(c["out_f"]) / float(fps)
            if "out_f" in c and c["out_f"] is not None
            else float(c.get("orig_end_s", orig_start_s + max(0.0, tl_end_s - tl_start_s)))
        )
        is_last = idx == len(source_clip_map) - 1
        if tl_s <= tl_end_s + 1e-6 or is_last:
            clip_dur = max(0.0, tl_end_s - tl_start_s)
            off_s = max(0.0, min(clip_dur, tl_s - tl_start_s))
            src_s = min(max(orig_start_s, orig_end_s), orig_start_s + off_s)
            return max(0, int(round(src_s * 1000.0)))
    return int(round(ms_val))


def _normalize_segment_item(seg: dict[str, Any]) -> dict[str, Any] | None:
    raw_txt = str(seg.get("text", seg.get("transcript", "")) or "").strip()
    if not raw_txt:
        return None
    if seg.get("start_ms") is not None:
        start_ms = max(0, int(round(float(seg["start_ms"]))))
    elif seg.get("start_sec") is not None:
        start_ms = max(0, int(round(float(seg["start_sec"]) * 1000.0)))
    elif seg.get("start") is not None:
        start_ms = max(0, int(round(float(seg["start"]) * 1000.0)))
    else:
        start_ms = 0

    if seg.get("end_ms") is not None:
        end_ms = max(start_ms, int(round(float(seg["end_ms"]))))
    elif seg.get("end_sec") is not None:
        end_ms = max(start_ms, int(round(float(seg["end_sec"]) * 1000.0)))
    elif seg.get("end") is not None:
        end_ms = max(start_ms, int(round(float(seg["end"]) * 1000.0)))
    else:
        end_ms = start_ms

    return {
        "start_ms": start_ms,
        "end_ms": end_ms,
        "start_sec": round(start_ms / 1000.0, 3),
        "end_sec": round(end_ms / 1000.0, 3),
        "text": raw_txt,
    }


def _normalize_transcript_data(data: Any, *, source: str = "memory") -> dict[str, Any]:
    if isinstance(data, str):
        txt = data.lstrip("\ufeff").strip()
        segs = [
            {"start_ms": 0, "end_ms": 0, "start_sec": 0.0, "end_sec": 0.0, "text": ln.strip()}
            for ln in re.split(r"\r\n|\n|\r", txt)
            if ln.strip()
        ]
        return {"text": " ".join(s["text"] for s in segs), "segments": segs, "source": source}

    if isinstance(data, list):
        segs = []
        for item in data:
            if isinstance(item, dict):
                norm = _normalize_segment_item(item)
                if norm is not None:
                    segs.append(norm)
            elif isinstance(item, str) and item.strip():
                segs.append({"start_ms": 0, "end_ms": 0, "start_sec": 0.0, "end_sec": 0.0, "text": item.strip()})
        return {
            "text": " ".join(s["text"] for s in segs).strip(),
            "segments": segs,
            "source": source,
        }

    if isinstance(data, dict):
        raw_segs = data.get("segments")
        if raw_segs is None and isinstance(data.get("cues"), list):
            raw_segs = data["cues"]
        segs = []
        if isinstance(raw_segs, list):
            for item in raw_segs:
                if isinstance(item, dict):
                    norm = _normalize_segment_item(item)
                    if norm is not None:
                        segs.append(norm)
        raw_text = str(data.get("text") or "").strip()
        if not raw_text and segs:
            raw_text = " ".join(s["text"] for s in segs).strip()
        elif raw_text and not segs:
            segs = [
                {"start_ms": 0, "end_ms": 0, "start_sec": 0.0, "end_sec": 0.0, "text": ln.strip()}
                for ln in re.split(r"\r\n|\n|\r", raw_text)
                if ln.strip()
            ]
        return {
            "text": raw_text,
            "segments": segs,
            "source": str(data.get("source") or source),
        }

    raise ValueError(f"Unsupported transcript data type: {type(data).__name__}")


def load_transcript_input(path: str | Path) -> dict[str, Any]:
    """Load Burmese transcript from `.json`, `.srt` (`srt_lock.parse_srt`), or `.txt`."""
    fp = Path(path)
    if not fp.is_file():
        raise FileNotFoundError(f"Transcript file not found: {fp}")
    raw = fp.read_text(encoding="utf-8-sig")
    suffix = fp.suffix.lower()

    if suffix == ".json":
        parsed = json.loads(raw) if raw.strip() else {"text": "", "segments": []}
        return _normalize_transcript_data(parsed, source=str(fp))

    if suffix == ".srt":
        if not raw.strip():
            return {"text": "", "segments": [], "source": str(fp)}
        cues = parse_srt(raw)
        segs = [
            {
                "start_ms": int(c["start_ms"]),
                "end_ms": int(c["end_ms"]),
                "start_sec": round(int(c["start_ms"]) / 1000.0, 3),
                "end_sec": round(int(c["end_ms"]) / 1000.0, 3),
                "text": str(c["text"]).replace("\r\n", " ").replace("\n", " ").strip(),
            }
            for c in cues
            if str(c.get("text", "")).strip()
        ]
        return {
            "text": " ".join(s["text"] for s in segs).strip(),
            "segments": segs,
            "source": str(fp),
        }

    return _normalize_transcript_data(raw, source=str(fp))


def _read_key_from_file(key_path: Path) -> str | None:
    try:
        if not key_path.is_file():
            return None
        for raw_ln in key_path.read_text(encoding="utf-8-sig").splitlines():
            ln = raw_ln.strip()
            if not ln or ln.startswith("#"):
                continue
            if "=" in ln and ln.split("=", 1)[0].strip() in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "API_KEY"):
                ln = ln.split("=", 1)[1].strip()
            ln = ln.strip("\"'").strip()
            if ln:
                return ln
    except OSError:
        return None
    return None


def resolve_gemini_api_key(explicit_key_file: str | Path | None = None) -> str | None:
    if (os.environ.get("REELS_OFFLINE") or "").strip() in ("1", "true", "yes"):
        return None  # v0.2.0 离线守卫：Gemini 联网双检已移除，改本地 ASR/声学核对，音频不上传
    """Resolve Gemini API key without ever printing or logging secret values."""
    if explicit_key_file is not None and str(explicit_key_file).strip():
        exp_path = Path(explicit_key_file).expanduser()
        key = _read_key_from_file(exp_path)
        if key:
            return key

    if (os.environ.get("BURMESE_ASR_NO_AUTO_GEMINI") or "").strip() in ("1", "true", "yes"):
        return None

    for env_name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        val = (os.environ.get(env_name) or "").strip()
        if val:
            return val

    for cand in (
        Path.home() / ".muse_harness" / "gemini_api_key",
        _WF_ROOT / ".gemini_api_key",
    ):
        key = _read_key_from_file(cand)
        if key:
            return key

    return None


def _redact_secret(text: str, secret: str | None) -> str:
    if not text or not secret:
        return text
    return text.replace(secret, "***REDACTED***")


def _strip_json_fence(raw_text: str) -> str:
    s = raw_text.strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.IGNORECASE)
        s = re.sub(r"\s*```$", "", s)
    return s.strip()


def _looks_like_json_debris(text: str) -> bool:
    s = str(text or "")
    if not s:
        return False
    return bool(_JSON_DEBRIS_RE.search(s))


def _recover_truncated_gemini_segments(raw_text: str) -> list[dict[str, Any]]:
    """Safely salvage complete segment JSON objects from a truncated Gemini JSON array."""
    segs: list[dict[str, Any]] = []
    if not raw_text or '"text"' not in raw_text:
        return segs
    dec = json.JSONDecoder()
    idx = 0
    n = len(raw_text)
    while idx < n:
        pos = raw_text.find("{", idx)
        if pos < 0:
            break
        try:
            obj, end_pos = dec.raw_decode(raw_text, pos)
        except json.JSONDecodeError:
            idx = pos + 1
            continue
        if isinstance(obj, dict) and isinstance(obj.get("text"), str) and obj["text"].strip():
            norm = _normalize_segment_item(obj)
            if norm is not None and not _looks_like_json_debris(norm["text"]):
                segs.append(norm)
        idx = max(pos + 1, end_pos)
    return segs


def strip_bracketed_content(text: str) -> str:
    """Remove parenthetical/bracketed content for verification (unread notes are exempt)."""
    s = str(text or "")
    for _ in range(3):
        nxt = _BRACKET_SPAN_RE.sub(" ", s)
        if nxt == s:
            break
        s = nxt
    return re.sub(r"\s+", " ", s).strip()


def strip_scripture_citations(text: str) -> str:
    """Remove Bible book + chapter:verse citations for verification (unread citations are exempt)."""
    s = str(text or "")
    # Only strip when a chapter:verse or Burmese chapter/verse pattern is actually matched
    cleaned = _SCRIPTURE_CITATION_RE.sub(" ", s)
    return re.sub(r"\s+", " ", cleaned).strip()


def prepare_expected_check_text(text: str) -> str:
    """Strip unread-exempt brackets and scripture citations from expected script text."""
    return strip_scripture_citations(strip_bracketed_content(text))


def _fold_latin_accents_asr(text: str) -> str:
    if not text:
        return ""
    return "".join(
        ch for ch in unicodedata.normalize("NFKD", text)
        if unicodedata.category(ch) != "Mn"
    )


def _normalize_asr_lang(lang: str | None = "my") -> str:
    s = str(lang or "").strip().lower()
    if not s or s in ("my", "my-mm", "burmese"):
        return "my"
    if s in ("tl", "fil", "tl-ph", "fil-ph", "tagalog", "filipino"):
        return "tl"
    return s


def extract_divine_terms(
    text: str,
    *,
    lang: str = "my",
    divine_terms: list[Any] | tuple[Any, ...] | None = None,
) -> list[tuple[str, str]]:
    """Extract ordered sacred divine terms using longest-match scanning (Burmese default or custom per-language list)."""
    eff_lang = _normalize_asr_lang(lang)
    s = _prepare_clean_burmese(text, lang=eff_lang)
    if eff_lang == "my" and divine_terms is None:
        found: list[tuple[str, str]] = []
        i = 0
        n = len(s)
        while i < n:
            matched = False
            for term, label in DIVINE_NAME_TERMS:
                if s.startswith(term, i):
                    found.append((term, label))
                    i += len(term)
                    matched = True
                    break
            if not matched:
                i += 1
        return found

    pairs: list[tuple[str, str]] = []
    for entry in (divine_terms or ()):
        if isinstance(entry, (list, tuple)) and len(entry) >= 2:
            t, lbl = str(entry[0] or "").strip(), str(entry[1] or "").strip()
        elif isinstance(entry, dict):
            t = str(entry.get("term") or "").strip()
            lbl = str(entry.get("label") or t).strip()
        elif isinstance(entry, str) and entry.strip():
            t = entry.strip()
            lbl = t
        else:
            continue
        if t:
            pairs.append((t, lbl or t))
    if not pairs:
        return []

    pairs.sort(key=lambda x: len(x[0]), reverse=True)
    matches: list[tuple[int, str, str]] = []
    used_spans: list[tuple[int, int]] = []
    for term, label in pairs:
        pat = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(term)}(?![A-Za-z0-9_])", re.IGNORECASE)
        for m in pat.finditer(s):
            ms, me = m.span()
            if any(not (me <= us or ms >= ue) for us, ue in used_spans):
                continue
            used_spans.append((ms, me))
            matches.append((ms, m.group(0), label))
    matches.sort(key=lambda x: x[0])
    return [(t, lbl) for _, t, lbl in matches]


def _is_predominantly_ascii_english(text: str) -> bool:
    s = str(text or "").strip()
    if not s:
        return False
    ascii_letters = sum(1 for ch in s if "a" <= ch.lower() <= "z")
    myanmar_chars = sum(1 for ch in s if "\u1000" <= ch <= "\u109F")
    return ascii_letters >= 6 and ascii_letters > myanmar_chars * 2


WAV_AUTO_TRANSCODE_BYTES = 2 * 1024 * 1024
_GEMINI_RETRYABLE_HTTP_CODES = frozenset({429, 500, 502, 503, 504})


def _resolve_ffmpeg_bin() -> str | None:
    env_p = (os.environ.get("FFMPEG_PATH") or "").strip()
    if env_p and os.path.isfile(env_p):
        return env_p
    return shutil.which("ffmpeg")


def encode_pcm_to_compact_audio(
    pcm: Any,
    out_dir: str | Path,
    *,
    stem: str = "timeline_check_audio",
    sample_rate: int = 16000,
) -> Path:
    """Encode 16kHz mono float32/int16 PCM slice into a compact MP3 (or WAV fallback if FFmpeg absent)."""
    out_root = Path(out_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    sr = max(8000, int(sample_rate))

    if isinstance(pcm, (bytes, bytearray, memoryview)):
        s16_bytes = bytes(pcm)
    elif hasattr(pcm, "dtype") and hasattr(pcm, "tobytes"):
        import numpy as np  # lazy import

        arr = np.asarray(pcm, dtype=np.float32).reshape(-1)
        clipped = np.clip(arr, -1.0, 1.0)
        s16_bytes = (clipped * 32767.0).astype("<i2").tobytes()
    else:
        arr_i16 = array.array(
            "h",
            (max(-32767, min(32767, int(round(float(v) * 32767.0)))) for v in pcm),
        )
        if sys.byteorder != "little":
            arr_i16.byteswap()
        s16_bytes = arr_i16.tobytes()

    ffmpeg_bin = _resolve_ffmpeg_bin()
    if ffmpeg_bin:
        mp3_p = out_root / f"{stem}.mp3"
        proc = subprocess.run(
            [
                ffmpeg_bin,
                "-nostdin",
                "-y",
                "-f",
                "s16le",
                "-ar",
                str(sr),
                "-ac",
                "1",
                "-i",
                "pipe:0",
                "-vn",
                "-c:a",
                "libmp3lame",
                "-b:a",
                "48k",
                str(mp3_p),
            ],
            input=s16_bytes,
            capture_output=True,
            timeout=120,
        )
        if proc.returncode == 0 and mp3_p.is_file() and mp3_p.stat().st_size > 0:
            return mp3_p

    wav_p = out_root / f"{stem}.wav"
    with wave.open(str(wav_p), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(s16_bytes)
    return wav_p


def _prepare_inline_audio_bytes(src: Path) -> tuple[bytes, str]:
    """Read audio bytes for Gemini inline upload, auto-transcoding large/WAV files to 16kHz 48kbps MP3."""
    size_bytes = src.stat().st_size
    if size_bytes <= 0:
        raise ValueError(f"Audio file is empty: {src}")
    suffix = src.suffix.lower()
    needs_transcode = size_bytes > MAX_INLINE_AUDIO_BYTES or (
        suffix == ".wav" and size_bytes > WAV_AUTO_TRANSCODE_BYTES
    )
    if needs_transcode:
        ffmpeg_bin = _resolve_ffmpeg_bin()
        if ffmpeg_bin:
            with tempfile.TemporaryDirectory(prefix="bac_mp3_") as td:
                tmp_mp3 = Path(td) / "compact.mp3"
                proc = subprocess.run(
                    [
                        ffmpeg_bin,
                        "-nostdin",
                        "-y",
                        "-i",
                        str(src),
                        "-vn",
                        "-ar",
                        "16000",
                        "-ac",
                        "1",
                        "-c:a",
                        "libmp3lame",
                        "-b:a",
                        "48k",
                        str(tmp_mp3),
                    ],
                    capture_output=True,
                    timeout=180,
                )
                if proc.returncode == 0 and tmp_mp3.is_file():
                    mp3_bytes = tmp_mp3.read_bytes()
                    if 0 < len(mp3_bytes) <= MAX_INLINE_AUDIO_BYTES:
                        return mp3_bytes, "audio/mp3"

    if size_bytes > MAX_INLINE_AUDIO_BYTES:
        raise ValueError(
            f"Audio file size {size_bytes}B exceeds inline Gemini limit ({MAX_INLINE_AUDIO_BYTES}B)"
        )
    mime_type = _AUDIO_MIME_MAP.get(suffix, "audio/mp3")
    return src.read_bytes(), mime_type


DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
GEMINI_MODEL_FALLBACKS: tuple[str, ...] = (
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-2.5-flash",
)


def _resolve_gemini_model_candidates(requested_model: str | None = None) -> list[str]:
    primary = str(
        requested_model
        or os.environ.get("BURMESE_ASR_GEMINI_MODEL")
        or DEFAULT_GEMINI_MODEL
    ).strip() or DEFAULT_GEMINI_MODEL
    out: list[str] = [primary]
    for cand in GEMINI_MODEL_FALLBACKS:
        if cand not in out:
            out.append(cand)
    return out


def transcribe_burmese_audio_gemini(
    audio_path: str | Path,
    *,
    api_key: str,
    model: str | None = None,
    timeout_sec: int = 180,
    max_retries: int = 2,
    retry_delays_sec: tuple[float, ...] = (1.5, 3.5),
    lang: str = "my",
) -> dict[str, Any]:
    """Transcribe speech verbatim via Gemini generateContent REST API with 404 model fallback."""
    if not api_key or not str(api_key).strip():
        raise ValueError("Missing Gemini API key")
    clean_key = str(api_key).strip()
    src = Path(audio_path)
    if not src.is_file():
        raise FileNotFoundError(f"Audio file not found: {src}")

    eff_lang = _normalize_asr_lang(lang)
    raw_bytes, mime_type = _prepare_inline_audio_bytes(src)
    audio_b64 = base64.b64encode(raw_bytes).decode("ascii")
    if eff_lang == "tl":
        prompt = (
            "You are a strict verbatim Tagalog / Filipino speech transcriber.\n"
            "Listen carefully to the audio and transcribe ONLY the exact Tagalog/Filipino words (and any spoken English words) actually spoken.\n"
            "CRITICAL RULES:\n"
            "1. Do NOT guess, complete, translate, or hallucinate any unread words.\n"
            "2. Transcribe spoken numbers, particles (po, ba, na, etc.), and any extra spoken phrases verbatim.\n"
            "3. Return ONLY valid JSON with exact schema:\n"
            '{"segments": [{"start_sec": 0.0, "end_sec": 2.5, "text": "..."}]}'
        )
    else:
        prompt = (
            "You are a strict verbatim Burmese (Myanmar Unicode) speech transcriber.\n"
            "Listen carefully to the audio and transcribe ONLY the exact Burmese words actually spoken.\n"
            "CRITICAL RULES:\n"
            "1. Do NOT guess, complete, or hallucinate any unread words.\n"
            "2. Transcribe spoken numbers, colloquial particles, and any extra spoken phrases verbatim in Myanmar Unicode.\n"
            "3. Return ONLY valid JSON with exact schema:\n"
            '{"segments": [{"start_sec": 0.0, "end_sec": 2.5, "text": "..."}]}'
        )
    payload_bytes = json.dumps(
        {
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"inline_data": {"mime_type": mime_type, "data": audio_b64}},
                        {"text": prompt},
                    ],
                }
            ],
            "generationConfig": {
                "temperature": 0.0,
                "responseMimeType": "application/json",
            },
        }
    ).encode("utf-8")

    candidates_models = _resolve_gemini_model_candidates(model)
    primary_model = candidates_models[0]
    used_model = primary_model
    resp_body = ""
    attempts_total = max(1, int(max_retries) + 1)

    for m_idx, cand_model in enumerate(candidates_models):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{cand_model}:generateContent"
        try_next_model_404 = False
        for attempt_idx in range(attempts_total):
            req = urllib.request.Request(
                url,
                data=payload_bytes,
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": clean_key,
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                    resp_body = resp.read().decode("utf-8", errors="replace")
                used_model = cand_model
                break
            except urllib.error.HTTPError as exc:
                err_body = ""
                try:
                    err_body = exc.read().decode("utf-8", errors="replace")[:400]
                except Exception:
                    err_body = ""
                if exc.code == 404 and m_idx + 1 < len(candidates_models):
                    try_next_model_404 = True
                    break
                if exc.code in _GEMINI_RETRYABLE_HTTP_CODES and attempt_idx + 1 < attempts_total:
                    delay = retry_delays_sec[min(attempt_idx, len(retry_delays_sec) - 1)] if retry_delays_sec else 1.5
                    if delay > 0:
                        time.sleep(delay)
                    continue
                safe_msg = _redact_secret(f"Gemini ({cand_model}) HTTP {exc.code}: {err_body}", clean_key)
                raise RuntimeError(safe_msg) from None
            except urllib.error.URLError as exc:
                if attempt_idx + 1 < attempts_total:
                    delay = retry_delays_sec[min(attempt_idx, len(retry_delays_sec) - 1)] if retry_delays_sec else 1.5
                    if delay > 0:
                        time.sleep(delay)
                    continue
                safe_msg = _redact_secret(f"Gemini ({cand_model}) request failed: {exc}", clean_key)
                raise RuntimeError(safe_msg) from None
            except Exception as exc:
                safe_msg = _redact_secret(f"Gemini ({cand_model}) request failed: {exc}", clean_key)
                raise RuntimeError(safe_msg) from None

        if resp_body or not try_next_model_404:
            break

    resp_json = json.loads(resp_body)
    candidates = resp_json.get("candidates") or []
    parts_text: list[str] = []
    for cand in candidates:
        content = (cand or {}).get("content") or {}
        for part in content.get("parts") or []:
            if isinstance(part, dict) and part.get("text"):
                parts_text.append(str(part["text"]))
    joined_out = _strip_json_fence("\n".join(parts_text))
    if not joined_out:
        raise RuntimeError("Gemini returned empty transcription response")
    truncated_recovered = False
    try:
        parsed_out = json.loads(joined_out)
    except json.JSONDecodeError:
        salvaged = _recover_truncated_gemini_segments(joined_out)
        if salvaged:
            parsed_out = {"segments": salvaged}
            truncated_recovered = True
        else:
            raise RuntimeError(
                f"Gemini ({used_model}) 返回截断或损坏 JSON，拒绝将 JSON 原始碎片冒充实读文本"
            ) from None
    norm = _normalize_transcript_data(parsed_out, source=f"gemini:{used_model}")
    if _looks_like_json_debris(norm.get("text") or ""):
        raise RuntimeError(
            f"Gemini ({used_model}) 转写结果含 JSON 键名碎片，已拦截并降级"
        )
    norm["model"] = used_model
    if truncated_recovered:
        norm["truncated_recovered"] = True
    if used_model != primary_model:
        norm["fallback_from_model"] = primary_model
    return norm


_PUNCT_SPACE_STRIP_RE = re.compile(
    r"""[\s။၊….,!?;:"'“”‘’()\[\]{}<>«»/\\|@#$%^&*_+=~`—–\-\ufeff]+"""
)
_SENTENCE_SPLIT_RE = re.compile(r"[^။.!?]+[။.!?]*[”\"')\]]*")
_CLAUSE_SPLIT_RE = re.compile(r"[^၊။.!?\n]+[၊။.!?]*[”\"')\]]*")
_BURMESE_NUMBER_SYLLABLES = frozenset({
    "သုည", "တစ်", "နှစ်", "သုံး", "လေး", "ငါး", "ခြောက်", "ခုနစ်", "ရှစ်", "ကိုး",
    "ဆယ်", "ဆယ့်", "ရာ", "ထောင်", "သောင်း", "သိန်း", "သန်း", "ကုဋေ",
})


def _is_killed_consonant(text: str, idx: int) -> bool:
    n = len(text)
    if idx + 1 >= n:
        return False
    nxt = text[idx + 1]
    if nxt in ("\u103A", "\u1039"):
        return True
    if nxt == "\u1037" and idx + 2 < n and text[idx + 2] == "\u103A":
        return True
    return False


def _prepare_clean_burmese(text: str, *, lang: str = "my") -> str:
    eff_lang = _normalize_asr_lang(lang)
    s = unicodedata.normalize("NFC", (text or "").lstrip("\ufeff"))
    if eff_lang == "my":
        if is_likely_zawgyi(s):
            s = zawgyi_to_unicode_fallback(s)
        s = strip_decorative_emojis(s)
        s = apply_pronunciation_dict(s)
        s = expand_burmese_numbers(s)
        return s
    s = strip_decorative_emojis(s)
    s = apply_pronunciation_dict(s)
    s = _fold_latin_accents_asr(s)
    return s


def split_burmese_syllable_tokens(text: str, *, lang: str = "my") -> list[str]:
    """Segment Burmese syllables or Latin/Tagalog word tokens cleanly."""
    eff_lang = _normalize_asr_lang(lang)
    s = _prepare_clean_burmese(text, lang=eff_lang)
    tokens: list[str] = []
    cur = ""
    n = len(s)
    i = 0
    while i < n:
        ch = s[i]
        if _PUNCT_SPACE_STRIP_RE.match(ch):
            if cur:
                tokens.append(cur)
                cur = ""
            i += 1
            continue
        if ("a" <= ch.lower() <= "z") or ch.isdigit():
            if cur and not cur[-1].isascii():
                tokens.append(cur)
                cur = ""
            cur += ch.lower()
            i += 1
            continue
        is_base = (
            ch in MYANMAR_CONSONANTS
            or ch in MYANMAR_INDEP_VOWELS
            or ch in MYANMAR_LIGATURES
            or ("\u1040" <= ch <= "\u1049")
        )
        if is_base:
            prev_is_virama = bool(cur and cur[-1] == "\u1039")
            is_coda = ch in MYANMAR_CONSONANTS and _is_killed_consonant(s, i)
            if cur and not prev_is_virama and not is_coda:
                tokens.append(cur)
                cur = ch
            else:
                cur += ch
        else:
            cur += ch
        i += 1
    if cur:
        tokens.append(cur)
    return tokens


def _normalize_verbatim_compare(text: str, *, lang: str = "my") -> str:
    s = _prepare_clean_burmese(text, lang=lang)
    return _PUNCT_SPACE_STRIP_RE.sub("", s).lower()


def _normalize_minor_tone_aa(syl: str) -> str:
    s = syl.replace("\u102B", "\u102C")
    s = s.replace("\u1037", "").replace("\u1038", "")
    return s


def _extract_content_info(text: str, *, lang: str = "my") -> tuple[list[str], str, list[str]]:
    """Return `(content_syllables, content_joined, number_syllables)` after stripping colloquial particles."""
    eff_lang = _normalize_asr_lang(lang)
    raw_syls = split_burmese_syllable_tokens(text, lang=eff_lang)
    content_syls: list[str] = []
    num_syls: list[str] = []
    if eff_lang != "my":
        for tok in raw_syls:
            if tok.isdigit():
                num_syls.append(tok)
            if tok:
                content_syls.append(tok)
        return content_syls, "".join(content_syls), num_syls
    for idx, syl in enumerate(raw_syls):
        if syl in _BURMESE_NUMBER_SYLLABLES:
            num_syls.append(_normalize_minor_tone_aa(syl))
        prev_syl = raw_syls[idx - 1] if idx > 0 else ""
        if syl == "ရှင်" and prev_syl == "အ":
            content_syls.append(_normalize_minor_tone_aa(syl))
            continue
        if syl in _COLLOQUIAL_PARTICLE_SET:
            continue
        norm_s = _normalize_minor_tone_aa(syl)
        if norm_s:
            content_syls.append(norm_s)
    return content_syls, "".join(content_syls), num_syls


def _count_syllable_edits(exp_syls: list[str], heard_syls: list[str]) -> int:
    sm = difflib.SequenceMatcher(None, exp_syls, heard_syls, autojunk=False)
    edits = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "equal":
            edits += max(i2 - i1, j2 - j1)
    return edits


def _clean_script_paragraphs(script_text: str) -> list[str]:
    unwrapped = normalize_spreadsheet_cell_quotes(script_text or "")
    paras: list[str] = []
    for raw_p in re.split(r"\r\n|\n|\r", unwrapped):
        if not raw_p.strip():
            continue
        p = strip_decorative_emojis(sanitize_burmese_raw_input(raw_p)).strip()
        if p:
            paras.append(p)
    if not paras:
        return []
    stripped = strip_trailing_hashtags("\n".join(paras))
    return [p for p in stripped.split("\n") if p.strip()]


def _build_script_cue_records(
    script_text: str,
    cue_lines: list[str] | None,
    align_result: dict[str, Any] | None,
    source_clip_map: list[dict[str, Any]] | None,
    eff_fps: int,
    scripture_cue_indices: set[int] | None = None,
    *,
    lang: str = "my",
    max_chars: int | None = None,
) -> list[dict[str, Any]]:
    eff_lang = _normalize_asr_lang(lang)
    paras = _clean_script_paragraphs(script_text)
    clean_joined = "\n".join(paras)
    if cue_lines is None:
        lines = (
            split_burmese_script_to_lines(clean_joined, max_chars=max_chars, unwrap_quotes=False, lang=eff_lang)
            if clean_joined
            else []
        )
    else:
        lines = list(cue_lines)

    # Build flat character span map of (paragraph, sentence, is_scripture_sent) across clean_joined without whitespace
    sent_spans: list[tuple[int, int, int, int, bool]] = []
    cursor = 0
    for p_idx, para in enumerate(paras, 1):
        para_has_cite = bool(_SCRIPTURE_CITATION_RE.search(para))
        sents = [m.group(0).strip() for m in _SENTENCE_SPLIT_RE.finditer(para) if m.group(0).strip()]
        if not sents:
            sents = [para]
        for s_idx, sent in enumerate(sents, 1):
            compact = re.sub(r"\s+", "", sent)
            n_ch = max(1, len(compact))
            is_scr_sent = bool(
                _SCRIPTURE_CITATION_RE.search(sent)
                or (para_has_cite and _SCRIPTURE_QUOTE_MARK_RE.search(sent))
                or ("ကျမ်းစာ" in sent)
                or ("သမ္မာကျမ်း" in sent)
            )
            sent_spans.append((cursor, cursor + n_ch, p_idx, s_idx, is_scr_sent))
            cursor += n_ch

    aligned_cues = (align_result or {}).get("aligned_cues") or []
    dur_ms = int((align_result or {}).get("duration_ms") or max(1000, len(lines) * 2000))
    n_lines = max(1, len(lines))
    exp_scr_set = set(scripture_cue_indices or set())

    records: list[dict[str, Any]] = []
    cue_char_pos = 0
    for idx, line_txt in enumerate(lines, 1):
        compact_ln = re.sub(r"\s+", "", strip_decorative_emojis(line_txt))
        ln_len = len(compact_ln)
        mid_pos = cue_char_pos + max(0, ln_len // 2)
        cue_char_pos += ln_len

        p_num, s_num, is_scr = 1, 1, False
        for cs, ce, pi, si, scr_flag in sent_spans:
            if cs <= mid_pos < ce:
                p_num, s_num, is_scr = pi, si, scr_flag
                break
        else:
            if sent_spans:
                p_num, s_num, is_scr = sent_spans[-1][2], sent_spans[-1][3], sent_spans[-1][4]

        if idx in exp_scr_set or _SCRIPTURE_CITATION_RE.search(line_txt):
            is_scr = True

        ac = aligned_cues[idx - 1] if idx - 1 < len(aligned_cues) else None
        if isinstance(ac, dict):
            tl_s = int(ac.get("start_ms", 0))
            tl_e = int(ac.get("end_ms", tl_s))
        else:
            tl_s = int(round(((idx - 1) / n_lines) * dur_ms))
            tl_e = int(round((idx / n_lines) * dur_ms))

        src_s = timeline_ms_to_source_ms(tl_s, source_clip_map, eff_fps=eff_fps)
        src_e = max(src_s, timeline_ms_to_source_ms(tl_e, source_clip_map, eff_fps=eff_fps))
        check_txt = prepare_expected_check_text(line_txt)
        dual = prepare_dual_track_line(check_txt or line_txt, lang=eff_lang)
        syl_cnt = count_burmese_syllables(dual["align_text"] or check_txt, lang=eff_lang) if check_txt else 0
        records.append({
            "cue_index": idx,
            "paragraph": p_num,
            "sentence": s_num,
            "text": line_txt,
            "check_text": check_txt,
            "is_scripture": is_scr,
            "tl_start_ms": tl_s,
            "tl_end_ms": tl_e,
            "start_ms": src_s,
            "end_ms": src_e,
            "time_range": format_time_range_ms(src_s, src_e),
            "syllable_count": syl_cnt,
            "roman_text": "".join(dual["roman_words"]) if check_txt else "",
            "align_cue": ac if isinstance(ac, dict) else None,
        })
    return records


def _make_issue_dict(
    code: str,
    *,
    paragraph: int,
    sentence: int,
    cue_index: int,
    start_ms: int,
    end_ms: int,
    expected_text: str,
    heard_text: str,
    detail: str = "",
    cue_indices: list[int] | None = None,
) -> dict[str, Any]:
    type_label = HARD_ERROR_LABELS.get(code) or SOFT_WARNING_LABELS.get(code) or code
    tr = format_time_range_ms(start_ms, end_ms)
    exp_clean = (expected_text or "").strip()
    hrd_clean = (heard_text or "").strip()
    eff_indices = sorted({int(x) for x in (cue_indices or [cue_index]) if int(x) >= 1}) or [int(cue_index)]
    cue_label = (
        f"#{eff_indices[0]}~#{eff_indices[-1]}"
        if len(eff_indices) > 1 and eff_indices[-1] != eff_indices[0]
        else f"#{int(cue_index)}"
    )
    msg = (
        f"[{type_label}] 第 {paragraph} 段第 {sentence} 句（字幕 {cue_label}, {tr}）: "
        f"原文案「{exp_clean}」 vs 音频实读「{hrd_clean}」"
    )
    if detail:
        msg = f"{msg}（{detail}）"
    return {
        "code": code,
        "type": code,
        "type_label": type_label,
        "paragraph": int(paragraph),
        "sentence": int(sentence),
        "cue_index": int(cue_index),
        "end_cue_index": int(eff_indices[-1]),
        "cue_indices": eff_indices,
        "start_ms": int(start_ms),
        "end_ms": int(end_ms),
        "time_range": tr,
        "expected_text": exp_clean,
        "heard_text": hrd_clean,
        "detail": detail,
        "message": msg,
    }


def _cue_fa_confidence(rec: dict[str, Any]) -> float | None:
    ac = rec.get("align_cue")
    if not isinstance(ac, dict):
        return None
    if ac.get("confidence") is not None:
        try:
            return float(ac["confidence"])
        except (TypeError, ValueError):
            return None
    if ac.get("score") is not None:
        try:
            sc = float(ac["score"])
            return math.exp(sc) if sc > -50.0 else 0.0
        except (TypeError, ValueError):
            return None
    return None


def _check_transcript_against_cues(
    cue_records: list[dict[str, Any]],
    transcript_obj: dict[str, Any],
    *,
    strict_zero_tolerance: bool = False,
    lang: str = "my",
    divine_terms: list[Any] | tuple[Any, ...] | None = None,
) -> dict[str, Any]:
    eff_lang = _normalize_asr_lang(lang)
    hard_errors: list[dict[str, Any]] = []
    soft_warnings: list[dict[str, Any]] = []
    ignored_artifacts: list[dict[str, Any]] = []
    cue_annotations: _CueAnnotationsDict = _CueAnnotationsDict()

    full_script_text = re.sub(
        r"\s+", " ", " ".join(r.get("check_text", r["text"]) for r in cue_records if r.get("check_text", r["text"]))
    ).strip()
    full_trans_text = str(transcript_obj.get("text") or "").strip()

    norm_script = _normalize_verbatim_compare(full_script_text, lang=eff_lang)
    norm_trans = _normalize_verbatim_compare(full_trans_text, lang=eff_lang)
    _, content_script, _ = _extract_content_info(full_script_text, lang=eff_lang)
    _, content_trans, _ = _extract_content_info(full_trans_text, lang=eff_lang)

    if not norm_script and not norm_trans:
        return {
            "overall_similarity": 1.0,
            "hard_errors": hard_errors,
            "soft_warnings": soft_warnings,
            "ignored_artifacts": ignored_artifacts,
            "cue_annotations": cue_annotations,
        }

    raw_sim = difflib.SequenceMatcher(None, norm_script, norm_trans, autojunk=False).ratio()
    cnt_sim = (
        difflib.SequenceMatcher(None, content_script, content_trans, autojunk=False).ratio()
        if (content_script or content_trans)
        else raw_sim
    )
    overall_sim = round(max(raw_sim, cnt_sim), 4)

    if norm_script and overall_sim < 0.45:
        first_rec = cue_records[0] if cue_records else {
            "paragraph": 1, "sentence": 1, "cue_index": 1, "start_ms": 0, "end_ms": 0, "text": full_script_text[:60]
        }
        last_end_ms = cue_records[-1]["end_ms"] if cue_records else 0
        hard_errors.append(
            _make_issue_dict(
                "AUDIO_SCRIPT_MISMATCH",
                paragraph=first_rec["paragraph"],
                sentence=first_rec["sentence"],
                cue_index=first_rec["cue_index"],
                start_ms=first_rec["start_ms"],
                end_ms=last_end_ms,
                expected_text=full_script_text[:80],
                heard_text=full_trans_text[:80] or "（无匹配语音内容）",
                detail=f"全文相似度 {overall_sim:.2f} < 0.45",
            )
        )
        return {
            "overall_similarity": overall_sim,
            "hard_errors": hard_errors,
            "soft_warnings": soft_warnings,
            "ignored_artifacts": ignored_artifacts,
            "cue_annotations": cue_annotations,
        }

    script_syl_items: list[dict[str, Any]] = []
    cue_syl_ranges: list[tuple[int, int]] = []
    for rec in cue_records:
        s0 = len(script_syl_items)
        check_t = rec.get("check_text", rec["text"])
        syls = split_burmese_syllable_tokens(check_t, lang=eff_lang) if check_t else []
        for syl in syls:
            script_syl_items.append({
                "cue_index": rec["cue_index"],
                "raw": syl,
                "key": _normalize_minor_tone_aa(syl) if eff_lang == "my" else syl,
                "matched": False,
                "heard_syls": [],
            })
        cue_syl_ranges.append((s0, len(script_syl_items)))

    trans_syl_items: list[dict[str, Any]] = []
    segs = transcript_obj.get("segments") or []
    if segs:
        for seg in segs:
            for syl in split_burmese_syllable_tokens(str(seg.get("text") or ""), lang=eff_lang):
                trans_syl_items.append({
                    "raw": syl,
                    "key": _normalize_minor_tone_aa(syl) if eff_lang == "my" else syl,
                    "start_ms": int(seg.get("start_ms", 0)),
                    "end_ms": int(seg.get("end_ms", 0)),
                })
    else:
        for syl in split_burmese_syllable_tokens(full_trans_text, lang=eff_lang):
            trans_syl_items.append({
                "raw": syl,
                "key": _normalize_minor_tone_aa(syl) if eff_lang == "my" else syl,
                "start_ms": 0,
                "end_ms": 0,
            })

    s_keys = [x["key"] for x in script_syl_items]
    t_keys = [x["key"] for x in trans_syl_items]
    opcodes = difflib.SequenceMatcher(None, s_keys, t_keys, autojunk=False).get_opcodes()

    def _emit_extra_speech(anchor_syl_idx: int, extra_items: list[dict[str, Any]]) -> None:
        joiner = "" if eff_lang == "my" else " "
        extra_txt = joiner.join(x["raw"] for x in extra_items).strip()
        extra_spaced = " ".join(x["raw"] for x in extra_items).strip()
        if count_burmese_syllables(extra_txt, lang=eff_lang) < 6 and len(extra_items) < 6:
            return
        if cue_records:
            if anchor_syl_idx < len(script_syl_items):
                c_idx = script_syl_items[anchor_syl_idx]["cue_index"]
            else:
                c_idx = script_syl_items[-1]["cue_index"] if script_syl_items else 1
            rec_ref = cue_records[c_idx - 1]
        else:
            rec_ref = {"paragraph": 1, "sentence": 1, "cue_index": 1, "start_ms": 0, "end_ms": 0}

        # Cross-check with MMS-FA acoustic confidence: suppress Gemini English translation hallucinations (Burmese only)
        if eff_lang == "my" and _is_predominantly_ascii_english(extra_spaced):
            fa_conf = _cue_fa_confidence(rec_ref)
            if fa_conf is not None and fa_conf > 0.80:
                ignored_artifacts.append({
                    "cue_index": rec_ref["cue_index"],
                    "text": extra_spaced,
                    "fa_confidence": round(fa_conf, 4),
                    "reason": "MMS-FA 声学对齐高置信 (>0.80)，判为 Gemini 英语翻译幻觉伪影，不标红",
                })
                return

        t_starts = [x["start_ms"] for x in extra_items if x["end_ms"] > 0 or x["start_ms"] > 0]
        t_ends = [x["end_ms"] for x in extra_items if x["end_ms"] > 0]
        s_ms = min(t_starts) if t_starts else rec_ref["start_ms"]
        e_ms = max(t_ends) if t_ends else max(s_ms, rec_ref["end_ms"])
        hard_errors.append(
            _make_issue_dict(
                "EXTRA_SPEECH",
                paragraph=rec_ref["paragraph"],
                sentence=rec_ref["sentence"],
                cue_index=rec_ref["cue_index"],
                start_ms=s_ms,
                end_ms=e_ms,
                expected_text="",
                heard_text=extra_txt,
                detail=f"多读 {len(extra_items)} 音节",
            )
        )

    for tag, i1, i2, j1, j2 in opcodes:
        if tag == "equal":
            for d in range(i2 - i1):
                script_syl_items[i1 + d]["matched"] = True
                script_syl_items[i1 + d]["heard_syls"].append(trans_syl_items[j1 + d])
        elif tag == "insert":
            ins_items = trans_syl_items[j1:j2]
            if len(ins_items) >= 6:
                _emit_extra_speech(i1, ins_items)
            elif script_syl_items:
                target_i = (i1 - 1) if i1 > 0 else 0
                script_syl_items[target_i]["heard_syls"].extend(ins_items)
        elif tag == "replace":
            i_len = i2 - i1
            j_len = j2 - j1
            if j_len - i_len >= 6 and j_len >= 6:
                map_items = trans_syl_items[j1 : j1 + i_len]
                extra_items = trans_syl_items[j1 + i_len : j2]
                for d, ti in enumerate(map_items):
                    script_syl_items[i1 + d]["heard_syls"].append(ti)
                _emit_extra_speech(i2 - 1 if i2 > 0 else 0, extra_items)
            elif i_len - j_len >= 6 and i_len >= 6:
                # Symmetric missing-clause guard: map heard syllables only to the leading j_len
                # script syllables instead of smearing them across the missing tail syllables.
                for d, ti in enumerate(trans_syl_items[j1:j2]):
                    script_syl_items[i1 + d]["heard_syls"].append(ti)
            elif i_len > 0 and j_len > 0:
                for pos, ti in enumerate(trans_syl_items[j1:j2]):
                    mapped_off = min(i_len - 1, int((pos * i_len) // j_len))
                    script_syl_items[i1 + mapped_off]["heard_syls"].append(ti)

    # Group contiguous missing cues first so split >=6-syllable clauses are caught accurately
    def _is_cue_missing_cand(tot_cnt: int, mat_cnt: int, hrd_cnt: int) -> bool:
        if tot_cnt <= 0:
            return False
        low_match = (mat_cnt / tot_cnt) < 0.25 or (mat_cnt <= 1 and tot_cnt >= 4)
        return low_match and hrd_cnt < max(2, int(math.ceil(tot_cnt * 0.35)))

    missing_cue_indices: set[int] = set()
    idx_cursor = 0
    while idx_cursor < len(cue_records):
        s0, s1 = cue_syl_ranges[idx_cursor]
        tot_s = s1 - s0
        mat_s = sum(1 for k in range(s0, s1) if script_syl_items[k]["matched"])
        hrd_s = sum(len(script_syl_items[k]["heard_syls"]) for k in range(s0, s1))
        is_cand_missing = _is_cue_missing_cand(tot_s, mat_s, hrd_s)
        if not is_cand_missing:
            idx_cursor += 1
            continue
        grp_end = idx_cursor + 1
        while grp_end < len(cue_records):
            gs0, gs1 = cue_syl_ranges[grp_end]
            gt = gs1 - gs0
            gm = sum(1 for k in range(gs0, gs1) if script_syl_items[k]["matched"])
            gh = sum(len(script_syl_items[k]["heard_syls"]) for k in range(gs0, gs1))
            if _is_cue_missing_cand(gt, gm, gh):
                grp_end += 1
            else:
                break
        grp_recs = cue_records[idx_cursor:grp_end]
        grp_syl_total = sum(cue_syl_ranges[k][1] - cue_syl_ranges[k][0] for k in range(idx_cursor, grp_end))
        if grp_syl_total >= 6:
            first_r = grp_recs[0]
            last_r = grp_recs[-1]
            exp_joined = " ".join(r["text"].strip() for r in grp_recs)
            hrd_joined = "".join(
                t["raw"]
                for k in range(cue_syl_ranges[idx_cursor][0], cue_syl_ranges[grp_end - 1][1])
                for t in script_syl_items[k]["heard_syls"]
            )
            grp_cue_ids = [r["cue_index"] for r in grp_recs]
            hard_errors.append(
                _make_issue_dict(
                    "MISSING_SENTENCE",
                    paragraph=first_r["paragraph"],
                    sentence=first_r["sentence"],
                    cue_index=first_r["cue_index"],
                    cue_indices=grp_cue_ids,
                    start_ms=first_r["start_ms"],
                    end_ms=last_r["end_ms"],
                    expected_text=exp_joined,
                    heard_text=hrd_joined or "（未读/漏读）",
                    detail=f"漏读 {grp_syl_total} 音节",
                )
            )
            for r in grp_recs:
                missing_cue_indices.add(r["cue_index"])
        idx_cursor = grp_end

    # Per-cue sacred divine-name check, scripture accuracy, word accuracy & colloquial particle check
    for rec_i, rec in enumerate(cue_records):
        c_idx = rec["cue_index"]
        if c_idx in missing_cue_indices:
            # Also check if a missing scripture cue should be highlighted as SCRIPTURE_ERROR or DIVINE_NAME_ERROR
            check_m = rec.get("check_text", rec["text"])
            found_m_terms = extract_divine_terms(check_m, lang=eff_lang, divine_terms=divine_terms)
            if found_m_terms:
                missing_terms = "、".join(f"{t}({lbl})" for t, lbl in found_m_terms)
                hard_errors.append(
                    _make_issue_dict(
                        "DIVINE_NAME_ERROR",
                        paragraph=rec["paragraph"],
                        sentence=rec["sentence"],
                        cue_index=c_idx,
                        start_ms=rec["start_ms"],
                        end_ms=rec["end_ms"],
                        expected_text=rec["text"],
                        heard_text="（漏读）",
                        detail=f"涉及神的称呼词漏读：{missing_terms}",
                    )
                )
            elif rec.get("is_scripture") and check_m:
                hard_errors.append(
                    _make_issue_dict(
                        "SCRIPTURE_ERROR",
                        paragraph=rec["paragraph"],
                        sentence=rec["sentence"],
                        cue_index=c_idx,
                        start_ms=rec["start_ms"],
                        end_ms=rec["end_ms"],
                        expected_text=rec["text"],
                        heard_text="（经文漏读）",
                        detail="圣经经文正文漏读",
                    )
                )
            continue
        s0, s1 = cue_syl_ranges[rec_i]
        if s1 <= s0:
            continue
        check_txt = rec.get("check_text", rec["text"])
        if not check_txt:
            continue
        heard_items = [t for k in range(s0, s1) for t in script_syl_items[k]["heard_syls"]]
        heard_joiner = "" if eff_lang == "my" else " "
        heard_txt = heard_joiner.join(t["raw"] for t in heard_items).strip()

        # Priority 1: Sacred divine-name verification (exact match required)
        exp_divine = extract_divine_terms(check_txt, lang=eff_lang, divine_terms=divine_terms)
        hrd_divine = extract_divine_terms(heard_txt, lang=eff_lang, divine_terms=divine_terms)
        if exp_divine and [t.lower() for t, _ in exp_divine] != [t.lower() for t, _ in hrd_divine]:
            exp_desc = "、".join(f"{t}({lbl})" for t, lbl in exp_divine)
            hrd_desc = "、".join(f"{t}({lbl})" for t, lbl in hrd_divine) or "（未读出/读错）"
            hard_errors.append(
                _make_issue_dict(
                    "DIVINE_NAME_ERROR",
                    paragraph=rec["paragraph"],
                    sentence=rec["sentence"],
                    cue_index=c_idx,
                    start_ms=rec["start_ms"],
                    end_ms=rec["end_ms"],
                    expected_text=rec["text"],
                    heard_text=heard_txt or "（空）",
                    detail=f"涉及神的词有误：原文「{exp_desc}」 vs 实读「{hrd_desc}」",
                )
            )
            continue

        exp_verb = _normalize_verbatim_compare(check_txt, lang=eff_lang)
        hrd_verb = _normalize_verbatim_compare(heard_txt, lang=eff_lang)
        if exp_verb == hrd_verb:
            continue

        err_code_for_cue = "SCRIPTURE_ERROR" if rec.get("is_scripture") else "WRONG_WORDS"

        if strict_zero_tolerance:
            hard_errors.append(
                _make_issue_dict(
                    err_code_for_cue,
                    paragraph=rec["paragraph"],
                    sentence=rec["sentence"],
                    cue_index=c_idx,
                    start_ms=rec["start_ms"],
                    end_ms=rec["end_ms"],
                    expected_text=rec["text"],
                    heard_text=heard_txt or "（空）",
                    detail="圣经经文字词差异" if err_code_for_cue == "SCRIPTURE_ERROR" else "零容忍严格模式检测到字词差异",
                )
            )
            continue

        exp_cnt_syls, exp_cnt_str, exp_nums = _extract_content_info(check_txt, lang=eff_lang)
        hrd_cnt_syls, hrd_cnt_str, hrd_nums = _extract_content_info(heard_txt, lang=eff_lang)
        content_sim = (
            difflib.SequenceMatcher(None, exp_cnt_str, hrd_cnt_str, autojunk=False).ratio()
            if (exp_cnt_str or hrd_cnt_str)
            else 1.0
        )
        syl_edits = _count_syllable_edits(exp_cnt_syls, hrd_cnt_syls)
        number_mismatch = exp_nums != hrd_nums

        # Scripture body uses slightly tighter threshold (2 content syllable edits or < 0.78 sim)
        is_scripture_mismatch = bool(
            rec.get("is_scripture")
            and (number_mismatch or syl_edits >= 2 or (exp_cnt_str and content_sim < 0.78))
        )
        if is_scripture_mismatch or number_mismatch or syl_edits >= 3 or (exp_cnt_str and content_sim < 0.68):
            reason = (
                "经文数字/数量读错" if (rec.get("is_scripture") and number_mismatch)
                else ("数字/数量读错" if number_mismatch
                      else (f"经文正文差异 {syl_edits} 音节, 相似度 {content_sim:.2f}" if rec.get("is_scripture")
                            else f"实词差异 {syl_edits} 音节, 内容相似度 {content_sim:.2f}"))
            )
            hard_errors.append(
                _make_issue_dict(
                    err_code_for_cue,
                    paragraph=rec["paragraph"],
                    sentence=rec["sentence"],
                    cue_index=c_idx,
                    start_ms=rec["start_ms"],
                    end_ms=rec["end_ms"],
                    expected_text=rec["text"],
                    heard_text=heard_txt or "（未匹配）",
                    detail=reason,
                )
            )
        else:
            warn_item = _make_issue_dict(
                "MINOR_COLLOQUIAL_DIFF",
                paragraph=rec["paragraph"],
                sentence=rec["sentence"],
                cue_index=c_idx,
                start_ms=rec["start_ms"],
                end_ms=rec["end_ms"],
                expected_text=rec["text"],
                heard_text=heard_txt,
                detail=f"口语助词/尾音微差, 内容相似度 {content_sim:.2f}",
            )
            soft_warnings.append(warn_item)
            cue_annotations[c_idx] = {
                "qa_flags": ["minor_text_diff"],
                "qa_note": f"轻微口语/尾音差异：音频实读「{heard_txt}」",
                "heard_text": heard_txt,
            }

    divine_terms_total = sum(len(extract_divine_terms(r.get("check_text", r["text"]), lang=eff_lang, divine_terms=divine_terms)) for r in cue_records)
    divine_cues_total = sum(1 for r in cue_records if extract_divine_terms(r.get("check_text", r["text"]), lang=eff_lang, divine_terms=divine_terms))
    scripture_cues_total = sum(1 for r in cue_records if r.get("is_scripture") and str(r.get("check_text", r["text"])).strip())
    divine_err_cnt = sum(1 for e in hard_errors if str(e.get("code") or e.get("type") or "") == "DIVINE_NAME_ERROR")
    scripture_err_cnt = sum(1 for e in hard_errors if str(e.get("code") or e.get("type") or "") == "SCRIPTURE_ERROR")

    return {
        "overall_similarity": overall_sim,
        "hard_errors": hard_errors,
        "soft_warnings": soft_warnings,
        "ignored_artifacts": ignored_artifacts,
        "cue_annotations": cue_annotations,
        "divine_terms_checked_count": divine_terms_total,
        "divine_cues_checked_count": divine_cues_total,
        "divine_error_count": divine_err_cnt,
        "scripture_cues_checked_count": scripture_cues_total,
        "scripture_error_count": scripture_err_cnt,
    }


def _subtract_intervals(
    span_start: int,
    span_end: int,
    covered: list[tuple[int, int]],
) -> list[tuple[int, int]]:
    if span_end <= span_start:
        return []
    pieces: list[tuple[int, int]] = [(span_start, span_end)]
    for cs, ce in covered:
        if ce <= cs:
            continue
        nxt: list[tuple[int, int]] = []
        for s, e in pieces:
            if ce <= s or cs >= e:
                nxt.append((s, e))
            else:
                if cs > s:
                    nxt.append((s, cs))
                if ce < e:
                    nxt.append((ce, e))
        pieces = nxt
    return pieces


def _clean_roman(s: str | None) -> str:
    return re.sub(r"[^a-z']", "", (s or "").lower())


def _check_acoustics_against_cues(
    cue_records: list[dict[str, Any]],
    align_result: dict[str, Any],
    *,
    gemini_used: bool,
    source_clip_map: list[dict[str, Any]] | None = None,
    eff_fps: int = 30,
    existing_hard_errors: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    from burmese_align import decode_ctc_window

    hard_errors: list[dict[str, Any]] = []
    soft_warnings: list[dict[str, Any]] = []
    ctc_decode = align_result.get("ctc_decode")
    has_ctc = isinstance(ctc_decode, dict)

    existing_codes_by_cue: set[tuple[str, int]] = set()
    has_existing_global_mismatch = False
    for err in existing_hard_errors or []:
        code = str(err.get("code") or "")
        if code == "AUDIO_SCRIPT_MISMATCH":
            has_existing_global_mismatch = True
        existing_codes_by_cue.add((code, int(err.get("cue_index") or 0)))

    expected_roman = "".join(_clean_roman(r["roman_text"]) for r in cue_records)
    roman_overall_sim: float | None = None

    if has_ctc:
        full_roman = _clean_roman(str(ctc_decode.get("full_roman") or ""))
        if expected_roman or full_roman:
            roman_overall_sim = round(
                difflib.SequenceMatcher(None, expected_roman, full_roman, autojunk=False).ratio(),
                4,
            )
        else:
            roman_overall_sim = 1.0

        if (
            len(expected_roman) >= 25
            and roman_overall_sim < 0.35
            and not has_existing_global_mismatch
        ):
            first_r = cue_records[0] if cue_records else {
                "paragraph": 1, "sentence": 1, "cue_index": 1, "start_ms": 0, "end_ms": 0, "text": ""
            }
            last_end = cue_records[-1]["end_ms"] if cue_records else 0
            hard_errors.append(
                _make_issue_dict(
                    "AUDIO_SCRIPT_MISMATCH",
                    paragraph=first_r["paragraph"],
                    sentence=first_r["sentence"],
                    cue_index=first_r["cue_index"],
                    start_ms=first_r["start_ms"],
                    end_ms=last_end,
                    expected_text=re.sub(r"\s+", " ", "".join(r["text"] for r in cue_records)).strip()[:80],
                    heard_text=f"[CTC音素: {full_roman[:60] or '空'}]",
                    detail=f"CTC 全片音素相似度 {roman_overall_sim:.2f} < 0.35",
                )
            )
            return {
                "roman_similarity": roman_overall_sim,
                "hard_errors": hard_errors,
                "soft_warnings": soft_warnings,
            }

    # 1. Acoustic MISSING_SENTENCE check (per cue or contiguous silent/squeezed cues >= 6 syllables)
    def _cue_acoustically_missing(rec: dict[str, Any]) -> tuple[bool, str]:
        ac = rec.get("align_cue")
        if not isinstance(ac, dict):
            return False, ""
        raw_s = int(ac.get("raw_start_ms", ac.get("start_ms", 0)))
        raw_e = int(ac.get("raw_end_ms", ac.get("end_ms", 0)))
        score = float(ac.get("score", 0.0))
        sil_ratio = float(ac.get("silence_ratio", 0.0))
        squeezed_or_silent = (raw_e - raw_s < 120) or (sil_ratio >= 0.80)
        if not (squeezed_or_silent and score < -4.5):
            return False, ""
        hrd_rom = _clean_roman(
            str(ac.get("heard_roman") or "")
            if ac.get("heard_roman") is not None
            else (decode_ctc_window(ctc_decode, raw_s, raw_e) if has_ctc else "")
        )
        exp_rom = _clean_roman(rec["roman_text"])
        rom_sim = (
            difflib.SequenceMatcher(None, exp_rom, hrd_rom, autojunk=False).ratio()
            if (exp_rom or hrd_rom)
            else 0.0
        )
        return rom_sim < 0.20, hrd_rom

    missing_ac_cues: set[int] = set()
    i = 0
    while i < len(cue_records):
        ok_m, hrd_r0 = _cue_acoustically_missing(cue_records[i])
        if not ok_m:
            i += 1
            continue
        j = i + 1
        hrd_parts = [hrd_r0] if hrd_r0 else []
        while j < len(cue_records):
            ok_next, hrd_rn = _cue_acoustically_missing(cue_records[j])
            if not ok_next:
                break
            if hrd_rn:
                hrd_parts.append(hrd_rn)
            j += 1
        grp = cue_records[i:j]
        tot_syl = sum(int(r["syllable_count"]) for r in grp)
        first_c = grp[0]
        last_c = grp[-1]
        if tot_syl >= 6 and ("MISSING_SENTENCE", first_c["cue_index"]) not in existing_codes_by_cue:
            grp_ids = [r["cue_index"] for r in grp]
            hard_errors.append(
                _make_issue_dict(
                    "MISSING_SENTENCE",
                    paragraph=first_c["paragraph"],
                    sentence=first_c["sentence"],
                    cue_index=first_c["cue_index"],
                    cue_indices=grp_ids,
                    start_ms=first_c["start_ms"],
                    end_ms=last_c["end_ms"],
                    expected_text=" ".join(r["text"].strip() for r in grp),
                    heard_text=f"[静音/未检出对应语音 {''.join(hrd_parts)}]" if hrd_parts else "（静音/漏读）",
                    detail="声学强制对齐检出该句静音或被挤压",
                )
            )
            for r in grp:
                missing_ac_cues.add(r["cue_index"])
        i = j

    # 2. Acoustic EXTRA_SPEECH check via Silero VAD speech_islands + CTC window >= 8 roman chars
    speech_islands = align_result.get("speech_islands") or []
    if speech_islands and has_ctc:
        covered_spans: list[tuple[int, int]] = []
        for rec in cue_records:
            if rec["cue_index"] in missing_ac_cues:
                continue
            ac = rec.get("align_cue")
            if not isinstance(ac, dict):
                continue
            c_s = int(ac.get("start_ms", 0))
            c_e = int(ac.get("end_ms", 0))
            r_s = int(ac.get("raw_start_ms", c_s))
            r_e = int(ac.get("raw_end_ms", c_e))
            lo = max(0, min(c_s, r_s if r_e > r_s else c_s) - 150)
            hi = max(c_e, r_e if r_e > r_s else c_e) + 150
            if hi > lo:
                covered_spans.append((lo, hi))
        covered_spans.sort()

        for isl in speech_islands:
            if not isinstance(isl, dict):
                continue
            isl_s = int(round(float(isl.get("start_ms", isl.get("startMs", 0)))))
            isl_e = int(round(float(isl.get("end_ms", isl.get("endMs", 0)))))
            for u_s, u_e in _subtract_intervals(isl_s, isl_e, covered_spans):
                if u_e - u_s < 1200:
                    continue
                win_roman = _clean_roman(decode_ctc_window(ctc_decode, u_s, u_e))
                if len(win_roman) < 8:
                    continue
                src_u_s = timeline_ms_to_source_ms(u_s, source_clip_map, eff_fps=eff_fps)
                src_u_e = max(src_u_s, timeline_ms_to_source_ms(u_e, source_clip_map, eff_fps=eff_fps))
                nearest_rec = (
                    min(
                        cue_records,
                        key=lambda r: min(abs(r["tl_start_ms"] - u_e), abs(r["tl_end_ms"] - u_s)),
                    )
                    if cue_records
                    else {"paragraph": 1, "sentence": 1, "cue_index": 1}
                )
                hard_errors.append(
                    _make_issue_dict(
                        "EXTRA_SPEECH",
                        paragraph=nearest_rec["paragraph"],
                        sentence=nearest_rec["sentence"],
                        cue_index=nearest_rec["cue_index"],
                        start_ms=src_u_s,
                        end_ms=src_u_e,
                        expected_text="",
                        heard_text=f"[多读语音音素: {win_roman}]",
                        detail=f"未覆盖语音段 {(u_e - u_s) / 1000.0:.2f}s, CTC 检出 {len(win_roman)} 个音素字符",
                    )
                )

    # 2b. Contiguous squeeze / confidence-collapse cluster check (Video 8 waveform-stealing missing sentence)
    existing_missing_cues: set[int] = set(missing_ac_cues)
    for err in existing_hard_errors or []:
        if str(err.get("code") or "") in ("MISSING_SENTENCE", "AUDIO_SCRIPT_MISMATCH"):
            for cid in err.get("cue_indices") or [err.get("cue_index")]:
                if cid:
                    existing_missing_cues.add(int(cid))

    def _extract_cue_metrics(rec: dict[str, Any]) -> tuple[bool, float, float, float, str]:
        ac = rec.get("align_cue")
        if not isinstance(ac, dict):
            return False, 0.0, 1.0, 0.0, "ok"
        raw_s = int(ac.get("raw_start_ms", ac.get("start_ms", 0)))
        raw_e = int(ac.get("raw_end_ms", ac.get("end_ms", 0)))
        fin_s = int(ac.get("start_ms", raw_s))
        fin_e = int(ac.get("end_ms", raw_e))
        has_span = (raw_e > raw_s) or (fin_e > fin_s)
        score = float(ac.get("score", 0.0))
        if ac.get("confidence") is not None:
            conf = float(ac.get("confidence", 0.0))
            if score == 0.0 and 0.0 < conf < 1.0:
                score = math.log(max(1e-6, conf))
            elif score == 0.0 and conf <= 0.0:
                score = -12.0
        else:
            conf = math.exp(score) if score > -50.0 else 0.0
        sps = float(ac.get("syllables_per_sec") or 0.0)
        if sps <= 0.0:
            dur_ms = max(50, (raw_e - raw_s) if raw_e > raw_s else (fin_e - fin_s))
            sps = round((int(rec["syllable_count"]) * 1000.0) / dur_ms, 2)
        sev = str(ac.get("severity") or (ac.get("qa") or {}).get("severity") or "ok")
        return has_span and score > -50.0, score, conf, sps, sev

    normal_sps_vals = sorted(
        sps
        for rec in cue_records
        for ok_m, sc, cf, sps, _sv in [_extract_cue_metrics(rec)]
        if ok_m and sc >= -2.5 and cf >= 0.08 and 1.5 <= sps <= 12.0
    )
    if normal_sps_vals:
        baseline_sps = normal_sps_vals[len(normal_sps_vals) // 2]
    else:
        qa_sum = align_result.get("qa_summary") or {}
        baseline_sps = float(qa_sum.get("mean_syllables_per_sec") or 6.5) or 6.5
    baseline_sps = max(4.5, min(9.0, baseline_sps))

    squeeze_flagged_cues: set[int] = set()
    n_recs = len(cue_records)
    idx_sq = 0
    while idx_sq < n_recs:
        ok0, sc0, cf0, _sps0, sv0 = _extract_cue_metrics(cue_records[idx_sq])
        is_bad0 = ok0 and (sc0 < -3.5 or cf0 < 0.035 or sv0 == "error")
        if not is_bad0 or cue_records[idx_sq]["cue_index"] in existing_missing_cues:
            idx_sq += 1
            continue
        end_sq = idx_sq + 1
        bridged = 0
        while end_sq < n_recs:
            if cue_records[end_sq]["cue_index"] in existing_missing_cues:
                break
            okn, scn, cfn, _spsn, svn = _extract_cue_metrics(cue_records[end_sq])
            is_badn = okn and (scn < -3.5 or cfn < 0.035 or svn == "error")
            if is_badn:
                end_sq += 1
                continue
            # Allow bridging at most 1 intermediate weak cue (e.g. Video 8 #121 conf=0.1046)
            if bridged == 0 and okn and cfn < 0.20 and (end_sq + 1) < n_recs:
                ok_nx, sc_nx, cf_nx, _sps_nx, sv_nx = _extract_cue_metrics(cue_records[end_sq + 1])
                if ok_nx and (sc_nx < -3.5 or cf_nx < 0.035 or sv_nx == "error"):
                    bridged += 1
                    end_sq += 2
                    continue
            break

        cluster = cue_records[idx_sq:end_sq]
        metrics_list = [_extract_cue_metrics(r) for r in cluster]
        bad_cnt = sum(1 for ok_m, sc, cf, _sp, sv in metrics_list if ok_m and (sc < -3.5 or cf < 0.035 or sv == "error"))
        severe_cnt = sum(
            1
            for r, (ok_m, sc, cf, _sp, _sv) in zip(cluster, metrics_list)
            if ok_m and (sc < -4.8 or cf < 0.01 or float((r.get("align_cue") or {}).get("gop_delta", 0.0)) < -3.8)
        )
        tot_cluster_syls = sum(int(r["syllable_count"]) for r in cluster)
        sps_list = [sp for _ok, _sc, _cf, sp, _sv in metrics_list if sp > 0]
        max_sps = max(sps_list, default=0.0)
        fast_cnt = sum(1 for sp in sps_list if sp >= max(8.5, baseline_sps * 1.25))

        cluster_rom_sim = 1.0
        if has_ctc:
            c_ac0 = cluster[0].get("align_cue") or {}
            c_ac1 = cluster[-1].get("align_cue") or {}
            w_s = int(c_ac0.get("raw_start_ms", c_ac0.get("start_ms", 0)))
            w_e = int(c_ac1.get("raw_end_ms", c_ac1.get("end_ms", 0)))
            hrd_c_rom = _clean_roman(decode_ctc_window(ctc_decode, w_s, w_e))
            exp_c_rom = "".join(_clean_roman(r["roman_text"]) for r in cluster)
            if exp_c_rom or hrd_c_rom:
                cluster_rom_sim = difflib.SequenceMatcher(None, exp_c_rom, hrd_c_rom, autojunk=False).ratio()

        has_squeeze_signal = (
            max_sps >= max(9.5, baseline_sps * 1.35)
            or fast_cnt >= 2
            or (has_ctc and cluster_rom_sim < 0.38)
        )
        if (bad_cnt >= 4 or (bad_cnt >= 3 and tot_cluster_syls >= 14)) and severe_cnt >= 2 and has_squeeze_signal:
            first_sq = cluster[0]
            last_sq = cluster[-1]
            sq_ids = [r["cue_index"] for r in cluster]
            mean_cf = sum(cf for _ok, _sc, cf, _sp, _sv in metrics_list) / max(1, len(metrics_list))
            hard_errors.append(
                _make_issue_dict(
                    "ALIGNMENT_SQUEEZE",
                    paragraph=first_sq["paragraph"],
                    sentence=first_sq["sentence"],
                    cue_index=first_sq["cue_index"],
                    cue_indices=sq_ids,
                    start_ms=first_sq["start_ms"],
                    end_ms=last_sq["end_ms"],
                    expected_text=" ".join(r["text"].strip() for r in cluster),
                    heard_text="（疑似中间漏读导致多条文案被强行挤压进相邻语音波形）",
                    detail=(
                        f"连续 {len(cluster)} 条低置信挤压 (均置信度 {mean_cf:.4f}, "
                        f"峰值语速 {max_sps:.2f} 音节/秒 vs 基准 {baseline_sps:.2f})"
                    ),
                )
            )
            squeeze_flagged_cues.update(sq_ids)
        idx_sq = end_sq

    # 3. Acoustic-only WRONG_WORDS fallback when Gemini transcript is unavailable (includes short-cue pair aggregation)
    if not gemini_used:
        skip_ww = missing_ac_cues | squeeze_flagged_cues
        k_idx = 0
        while k_idx < len(cue_records):
            rec = cue_records[k_idx]
            c_idx = rec["cue_index"]
            if c_idx in skip_ww:
                k_idx += 1
                continue
            ac = rec.get("align_cue")
            if not isinstance(ac, dict):
                k_idx += 1
                continue

            # Pair two adjacent low-score short cues (< 5 syllables) so <=23cp short splits don't evade check
            grp_ww = [rec]
            if int(rec["syllable_count"]) < 5:
                sc_cur = float(ac.get("score", 0.0))
                gop_cur = float(ac.get("gop_delta", 0.0))
                if (sc_cur < -4.5 or gop_cur < -3.6) and (k_idx + 1) < len(cue_records):
                    nxt_rec = cue_records[k_idx + 1]
                    nxt_ac = nxt_rec.get("align_cue")
                    if (
                        nxt_rec["cue_index"] not in skip_ww
                        and isinstance(nxt_ac, dict)
                        and (float(nxt_ac.get("score", 0.0)) < -4.5 or float(nxt_ac.get("gop_delta", 0.0)) < -3.6)
                    ):
                        grp_ww.append(nxt_rec)
                if sum(int(x["syllable_count"]) for x in grp_ww) < 5:
                    k_idx += 1
                    continue

            acs = [x["align_cue"] for x in grp_ww if isinstance(x.get("align_cue"), dict)]
            has_hrd_field = any(a.get("heard_roman") is not None for a in acs) or has_ctc
            if not has_hrd_field or not acs:
                k_idx += 1
                continue

            mean_score = sum(float(a.get("score", 0.0)) for a in acs) / len(acs)
            mean_gop = sum(float(a.get("gop_delta", 0.0)) for a in acs) / len(acs)
            hrd_parts_ww = []
            for a in acs:
                rs = int(a.get("raw_start_ms", a.get("start_ms", 0)))
                re_ = int(a.get("raw_end_ms", a.get("end_ms", 0)))
                hrd_parts_ww.append(
                    str(a.get("heard_roman") or "")
                    if a.get("heard_roman") is not None
                    else (decode_ctc_window(ctc_decode, rs, re_) if has_ctc else "")
                )
            hrd_rom = _clean_roman("".join(hrd_parts_ww))
            exp_rom = "".join(_clean_roman(x["roman_text"]) for x in grp_ww)
            rom_sim = (
                difflib.SequenceMatcher(None, exp_rom, hrd_rom, autojunk=False).ratio()
                if (exp_rom or hrd_rom)
                else 1.0
            )
            if (mean_score < -5.2 or mean_gop < -4.2) and rom_sim < 0.28:
                ww_ids = [x["cue_index"] for x in grp_ww]
                hard_errors.append(
                    _make_issue_dict(
                        "WRONG_WORDS",
                        paragraph=grp_ww[0]["paragraph"],
                        sentence=grp_ww[0]["sentence"],
                        cue_index=grp_ww[0]["cue_index"],
                        cue_indices=ww_ids,
                        start_ms=grp_ww[0]["start_ms"],
                        end_ms=grp_ww[-1]["end_ms"],
                        expected_text=" ".join(x["text"].strip() for x in grp_ww),
                        heard_text=f"[实读音素: {hrd_rom or '不匹配'}]",
                        detail=f"CTC 声学得分 {mean_score:.2f}, 音素相似度 {rom_sim:.2f} < 0.28",
                    )
                )
                k_idx += len(grp_ww)
                continue
            k_idx += 1

    return {
        "roman_similarity": roman_overall_sim,
        "hard_errors": hard_errors,
        "soft_warnings": soft_warnings,
    }


def _populate_hard_error_cue_annotations(
    cue_annotations: _CueAnnotationsDict,
    hard_errors: list[dict[str, Any]],
) -> None:
    """Attach per-cue red flags (`missing_sentence`, `extra_speech`, `wrong_words`, `alignment_squeeze`) for `#/review`."""
    for err in hard_errors:
        code = str(err.get("code") or "")
        flag = HARD_ERROR_TO_CUE_FLAG.get(code, "wrong_words")
        lbl = str(err.get("type_label") or HARD_ERROR_LABELS.get(code) or code)
        exp_t = str(err.get("expected_text") or "").strip()
        hrd_t = str(err.get("heard_text") or "").strip()
        det = str(err.get("detail") or "").strip()
        note = f"[{lbl}] 原文案「{exp_t}」 vs 音频实读「{hrd_t}」"
        if det:
            note = f"{note}（{det}）"
        c_ids = err.get("cue_indices") or ([int(err["cue_index"])] if err.get("cue_index") else [])
        for raw_cid in c_ids:
            cid = int(raw_cid)
            if cid < 1:
                continue
            prev = cue_annotations.get(cid)
            if isinstance(prev, dict):
                flags = list(prev.get("qa_flags") or [])
                if flag not in flags:
                    flags.append(flag)
                notes = [str(prev.get("qa_note") or "").strip(), note]
                merged_note = "；".join(x for x in notes if x)
                cue_annotations[cid] = {
                    **prev,
                    "severity": "error",
                    "qa_flags": flags,
                    "qa_note": merged_note,
                    "heard_text": hrd_t or str(prev.get("heard_text") or ""),
                    "expected_text": exp_t or str(prev.get("expected_text") or ""),
                }
            else:
                cue_annotations[cid] = {
                    "severity": "error",
                    "qa_flags": [flag],
                    "qa_note": note,
                    "heard_text": hrd_t,
                    "expected_text": exp_t,
                }


def format_mismatch_report_md(report: dict[str, Any]) -> str:
    """Render a Chinese Markdown report (`# 文案与降噪音频一致性核对报告`) for CLI & `#/review`."""
    ok = bool(report.get("ok", False))
    hard_errors = list(report.get("hard_errors") or [])
    soft_warnings = list(report.get("soft_warnings") or [])
    gemini_used = bool(report.get("gemini_used", False))
    acoustic_used = bool(report.get("acoustic_used", False))
    raw_sim = report.get("overall_similarity")
    checker_status = str(report.get("checker_status") or ("ok" if gemini_used else "degraded"))
    checker_label = str(report.get("checker_status_label") or ("正常" if checker_status == "ok" else f"降级（{checker_status}）"))
    sim_display = "不可用" if raw_sim is None else f"{float(raw_sim):.4f}"

    engines: list[str] = []
    if gemini_used:
        engines.append("Gemini 逐字语音转写")
    if acoustic_used:
        engines.append("MMS-FA + Silero VAD 声学对齐")
    engine_str = " + ".join(engines) if engines else "静态文本基线"
    status_str = (
        "✅ 核对通过"
        if ok
        else f"❌ 检出 {len(hard_errors)} 处文案与音频差异（已保留草稿并标红送入审核页复核）"
    )

    lines = [
        "# 文案与降噪音频一致性核对报告",
        "",
    ]
    if not gemini_used:
        deg_reason = str(
            report.get("degraded_reason")
            or report.get("gemini_error")
            or "当前账号未配置 Gemini API Key"
        ).strip()
        lines.extend([
            f"> ⚠️ **未走 Gemini 逐字转写（已降级本地声学兜底）**：{deg_reason}",
            "",
        ])
    lines.extend([
        f"- **核对器状态**：`{checker_label}`",
        f"- **核对结论**：{status_str}",
        f"- **检测引擎**：{engine_str}",
        f"- **整体匹配度**：`{sim_display}`",
        f"- **硬性差异标注**：`{len(hard_errors)}` 处",
        f"- **轻微口语差异提示**：`{len(soft_warnings)}` 处",
    ])
    if report.get("gemini_error"):
        lines.append(f"- **Gemini 备注**：`{report['gemini_error']}`（已自动切换本地声学兜底）")
    lines.append("")

    first_30s = report.get("first_30s_comparison")
    if isinstance(first_30s, dict) and (first_30s.get("script") or first_30s.get("heard")):
        lines.extend([
            "## 🔎 首 30 秒实读 vs 原文案快速对照（低相似度定性用）",
            "",
            f"- **原文案开头**：「{first_30s.get('script', '')}」",
            f"- **音频首 30 秒实读**：「{first_30s.get('heard', '')}」",
            "",
        ])

    if hard_errors:
        lines.append("## ❌ 文案与音频硬性差异明细（已保留字幕草稿并进审核页标红，支持人工修改/豁免/放行）")
        lines.append("")
        for idx, item in enumerate(hard_errors, 1):
            t_lbl = item.get("type_label") or HARD_ERROR_LABELS.get(str(item.get("code")), "硬性差异")
            p = item.get("paragraph", 1)
            s = item.get("sentence", 1)
            c_i = item.get("cue_index", 1)
            end_c_i = item.get("end_cue_index", c_i)
            cue_disp = f"#{c_i}~#{end_c_i}" if end_c_i and int(end_c_i) != int(c_i) else f"#{c_i}"
            tr = item.get("time_range", "00:00.00 - 00:00.00")
            exp_t = item.get("expected_text", "")
            hrd_t = item.get("heard_text", "")
            lines.extend([
                f"### {idx}. [{t_lbl}]",
                f"- **错误类型**：`{item.get('code', '')}`（{t_lbl}）",
                f"- **原文位置**：第 {p} 段第 {s} 句（字幕 {cue_disp}）",
                f"- **音频时间**：`{tr}`",
                f"- **原文案**：「{exp_t}」",
                f"- **音频实读**：「{hrd_t}」",
                "",
            ])

    if soft_warnings:
        lines.append("## ⚠️ 轻微口语/尾音差异提示（允许放行，已在网页审查页标黄复核）")
        lines.append("")
        for idx, item in enumerate(soft_warnings, 1):
            p = item.get("paragraph", 1)
            s = item.get("sentence", 1)
            c_i = item.get("cue_index", 1)
            tr = item.get("time_range", "00:00.00 - 00:00.00")
            exp_t = item.get("expected_text", "")
            hrd_t = item.get("heard_text", "")
            lines.extend([
                f"- **提示 #{idx}**｜第 {p} 段第 {s} 句（字幕 #{c_i}，`{tr}`）：原文案「{exp_t}」 vs 音频实读「{hrd_t}」",
            ])
        lines.append("")

    if not hard_errors and not soft_warnings:
        lines.append("> 录音实读内容与缅文定稿正文逐句一致，未检出漏读、多读或错读。")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def verify_script_against_audio(
    script_text: str,
    *,
    audio_path: str | Path | None = None,
    cue_lines: list[str] | None = None,
    align_result: dict[str, Any] | None = None,
    transcript_path: str | Path | None = None,
    transcript_data: dict[str, Any] | list[Any] | str | None = None,
    gemini_key_file: str | Path | None = None,
    auto_gemini: bool = True,
    strict_zero_tolerance: bool = False,
    source_clip_map: list[dict[str, Any]] | None = None,
    eff_fps: int = 30,
    require_gemini: bool = False,
    lang: str = "my",
    max_chars: int | None = None,
    divine_terms: list[Any] | tuple[Any, ...] | None = None,
) -> dict[str, Any]:
    """Verify script text against audio via Gemini transcript + MMS-FA CTC dual-check."""
    eff_lang = _normalize_asr_lang(lang)
    paras = _clean_script_paragraphs(script_text or "")
    clean_joined = "\n".join(paras)
    eff_cue_lines = (
        list(cue_lines)
        if cue_lines is not None
        else (
            split_burmese_script_to_lines(clean_joined, max_chars=max_chars, unwrap_quotes=False, lang=eff_lang)
            if clean_joined
            else []
        )
    )

    transcript_obj: dict[str, Any] | None = None
    gemini_used = False
    gemini_error: str | None = None
    checker_status = "ok"
    checker_status_label = "正常"

    if transcript_data is not None:
        cand_tr = _normalize_transcript_data(transcript_data, source="transcript_data")
        if _looks_like_json_debris(cand_tr.get("text") or ""):
            gemini_error = "转写文本包含原始 JSON 键名碎片（start_sec/end_sec/segments），已拒绝作为实读文本"
            checker_status = "degraded_parse_error"
            checker_status_label = "降级-转写解析异常"
        else:
            transcript_obj = cand_tr
            gemini_used = True
    elif transcript_path is not None and str(transcript_path).strip():
        cand_tr = load_transcript_input(transcript_path)
        if _looks_like_json_debris(cand_tr.get("text") or ""):
            gemini_error = "转写文件包含原始 JSON 键名碎片，已拒绝作为实读文本"
            checker_status = "degraded_parse_error"
            checker_status_label = "降级-转写解析异常"
        else:
            transcript_obj = cand_tr
            gemini_used = True
    elif auto_gemini and audio_path is not None and str(audio_path).strip():
        api_key = resolve_gemini_api_key(gemini_key_file)
        if api_key:
            try:
                transcript_obj = transcribe_burmese_audio_gemini(audio_path, api_key=api_key, lang=eff_lang)
                gemini_used = True
                if transcript_obj.get("truncated_recovered"):
                    checker_status = "ok_recovered"
                    checker_status_label = "正常（已自动修复截断片段）"
            except Exception as exc:
                gemini_error = _redact_secret(str(exc), api_key)
                if "JSON" in gemini_error or "碎片" in gemini_error:
                    checker_status = "degraded_parse_error"
                    checker_status_label = "降级-Gemini JSON 截断/解析失败"
                else:
                    checker_status = "degraded_api_error"
                    checker_status_label = "降级-Gemini 接口失败/限流"
                if require_gemini:
                    raise
        elif require_gemini:
            raise RuntimeError("require_gemini=True but no Gemini API key resolved")
        else:
            checker_status = "degraded_no_key"
            checker_status_label = "降级-未配置 Gemini Key"
    elif not auto_gemini:
        checker_status = "degraded_disabled"
        checker_status_label = "降级-仅本地声学"

    eff_align = align_result
    if eff_align is None and audio_path is not None and str(audio_path).strip():
        ap_obj = Path(audio_path)
        if ap_obj.is_file() and eff_cue_lines:
            try:
                import burmese_align as ba

                eff_align = ba.align_burmese_cues(
                    ap_obj,
                    eff_cue_lines,
                    engine="auto",
                    auto_download=False,
                    preset="smooth",
                    include_ctc_decode=True,
                    lang=eff_lang,
                )
            except Exception:
                if not gemini_used:
                    raise
                eff_align = None

    acoustic_used = bool(
        isinstance(eff_align, dict)
        and (
            eff_align.get("aligned_cues")
            or eff_align.get("ctc_decode") is not None
            or eff_align.get("speech_islands")
        )
    )

    cue_records = _build_script_cue_records(
        script_text or "",
        eff_cue_lines,
        eff_align,
        source_clip_map,
        eff_fps=eff_fps,
        lang=eff_lang,
        max_chars=max_chars,
    )

    hard_errors: list[dict[str, Any]] = []
    soft_warnings: list[dict[str, Any]] = []
    ignored_artifacts: list[dict[str, Any]] = []
    cue_annotations: _CueAnnotationsDict = _CueAnnotationsDict()
    overall_sim: float | None = None

    if transcript_obj is not None:
        tr_res = _check_transcript_against_cues(
            cue_records,
            transcript_obj,
            strict_zero_tolerance=strict_zero_tolerance,
            lang=eff_lang,
            divine_terms=divine_terms,
        )
        overall_sim = float(tr_res["overall_similarity"])
        hard_errors.extend(tr_res["hard_errors"])
        soft_warnings.extend(tr_res["soft_warnings"])
        ignored_artifacts.extend(tr_res.get("ignored_artifacts") or [])
        for c_k, ann in tr_res["cue_annotations"].items():
            cue_annotations[c_k] = ann

    if acoustic_used and isinstance(eff_align, dict):
        ac_res = _check_acoustics_against_cues(
            cue_records,
            eff_align,
            gemini_used=gemini_used,
            source_clip_map=source_clip_map,
            eff_fps=eff_fps,
            existing_hard_errors=hard_errors,
        )
        hard_errors.extend(ac_res["hard_errors"])
        soft_warnings.extend(ac_res["soft_warnings"])
        if overall_sim is None:
            if ac_res["roman_similarity"] is not None:
                overall_sim = float(ac_res["roman_similarity"])
            elif checker_status != "degraded_parse_error":
                qa_sum = eff_align.get("qa_summary") or {}
                overall_sim = round(float(qa_sum.get("mean_confidence", 1.0 if not hard_errors else 0.0)), 4)

    if overall_sim is None and checker_status == "ok":
        overall_sim = 1.0 if not hard_errors else 0.0

    # Sort critical sacred/scripture errors to the top so reviewers see them first
    _PRIORITY_ORDER = {
        "DIVINE_NAME_ERROR": 0,
        "SCRIPTURE_ERROR": 1,
        "AUDIO_SCRIPT_MISMATCH": 2,
        "MISSING_SENTENCE": 3,
        "ALIGNMENT_SQUEEZE": 4,
        "WRONG_WORDS": 5,
        "EXTRA_SPEECH": 6,
    }
    hard_errors.sort(key=lambda e: (_PRIORITY_ORDER.get(str(e.get("code") or ""), 99), int(e.get("cue_index") or 0)))

    if hard_errors:
        _populate_hard_error_cue_annotations(cue_annotations, hard_errors)

    first_30s_comparison: dict[str, str] | None = None
    if transcript_obj is not None and overall_sim is not None and overall_sim < 0.45:
        segs_all = transcript_obj.get("segments") or []
        heard_30_parts = [
            str(s.get("text") or "").strip()
            for s in segs_all
            if int(s.get("start_ms", 0)) <= 30000 and str(s.get("text") or "").strip()
        ]
        heard_30 = " ".join(heard_30_parts).strip() or str(transcript_obj.get("text") or "")[:160]
        script_30_parts = [
            str(r.get("text") or "").strip()
            for r in cue_records
            if int(r.get("start_ms", 0)) <= 30000 and str(r.get("text") or "").strip()
        ]
        script_30 = " ".join(script_30_parts).strip() or clean_joined[:160]
        first_30s_comparison = {
            "script": script_30[:220],
            "heard": heard_30[:220],
        }

    degraded_local_only = not gemini_used
    if degraded_local_only:
        if gemini_error:
            degraded_reason = f"Gemini 请求失败或解析降级，已自动切换本地声学兜底 ({gemini_error})"
        elif not auto_gemini:
            degraded_reason = "已显式禁用 Gemini 在线转写，使用本地声学兜底"
        else:
            degraded_reason = "当前账号未配置 Gemini API Key，已降级本地声学兜底"
    else:
        degraded_reason = None

    ok = len(hard_errors) == 0
    deg_prefix = "⚠️ 未走 Gemini 逐字转写（已降级本地声学兜底）｜" if degraded_local_only else ""
    if ok:
        if soft_warnings:
            summary_msg = f"{deg_prefix}文案与音频核对通过（含 {len(soft_warnings)} 处轻微口语/尾音差异提示）"
        else:
            summary_msg = f"{deg_prefix}文案与音频逐句核对通过（0 处硬性差异）"
    else:
        top_preview = "；".join(e["message"] for e in hard_errors[:3])
        summary_msg = f"{deg_prefix}检测到 {len(hard_errors)} 处文案与音频硬性不符：{top_preview}"

    divine_terms_total = sum(len(extract_divine_terms(r.get("check_text", r["text"]), lang=eff_lang, divine_terms=divine_terms)) for r in cue_records)
    divine_cues_total = sum(1 for r in cue_records if extract_divine_terms(r.get("check_text", r["text"]), lang=eff_lang, divine_terms=divine_terms))
    scripture_cues_total = sum(1 for r in cue_records if r.get("is_scripture") and str(r.get("check_text", r["text"])).strip())
    divine_err_cnt = sum(1 for e in hard_errors if str(e.get("code") or e.get("type") or "") == "DIVINE_NAME_ERROR")
    scripture_err_cnt = sum(1 for e in hard_errors if str(e.get("code") or e.get("type") or "") == "SCRIPTURE_ERROR")

    report: dict[str, Any] = {
        "ok": ok,
        "checker_status": checker_status,
        "checker_status_label": checker_status_label,
        "gemini_used": gemini_used,
        "acoustic_used": acoustic_used,
        "degraded_local_only": degraded_local_only,
        "degraded_reason": degraded_reason,
        "overall_similarity": round(float(overall_sim), 4) if overall_sim is not None else None,
        "hard_errors": hard_errors,
        "soft_warnings": soft_warnings,
        "ignored_artifacts": ignored_artifacts,
        "first_30s_comparison": first_30s_comparison,
        "cue_annotations": cue_annotations,
        "divine_terms_checked_count": divine_terms_total,
        "divine_cues_checked_count": divine_cues_total,
        "divine_error_count": divine_err_cnt,
        "scripture_cues_checked_count": scripture_cues_total,
        "scripture_error_count": scripture_err_cnt,
        "summary_message": summary_msg,
    }
    if gemini_error:
        report["gemini_error"] = gemini_error
    report["markdown"] = format_mismatch_report_md(report)
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Burmese script-vs-audio dual-check diagnostic CLI (Gemini + MMS-FA CTC)"
    )
    ap.add_argument("--script", required=True, help="Path to Burmese script .txt file")
    ap.add_argument("--audio", default="", help="Optional path to denoised audio (.mp3/.wav/.m4a)")
    ap.add_argument("--transcript", default="", help="Optional pre-extracted transcript (.json/.srt/.txt)")
    ap.add_argument("--gemini-key-file", default="", help="Optional file containing Gemini API key")
    ap.add_argument("--no-auto-gemini", action="store_true", help="Disable automatic Gemini audio API call")
    ap.add_argument("--strict", action="store_true", help="Zero-tolerance mode (treat particle diffs as hard errors)")
    ap.add_argument("--lang", default=os.environ.get("REELS_LANG", "my"), help="Language code: my (default) or tl")
    ap.add_argument("--out-report", default="", help="Optional path to write Markdown report")
    ap.add_argument("--out-json", default="", help="Optional path to write JSON report")
    args = ap.parse_args(argv)

    script_txt = Path(args.script).read_text(encoding="utf-8-sig")
    rep = verify_script_against_audio(
        script_txt,
        audio_path=Path(args.audio) if args.audio else None,
        transcript_path=Path(args.transcript) if args.transcript else None,
        gemini_key_file=Path(args.gemini_key_file) if args.gemini_key_file else None,
        auto_gemini=not args.no_auto_gemini,
        strict_zero_tolerance=bool(args.strict),
        lang=args.lang,
    )
    if args.out_report:
        rp = Path(args.out_report)
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(rep["markdown"], encoding="utf-8")
    if args.out_json:
        jp = Path(args.out_json)
        jp.parent.mkdir(parents=True, exist_ok=True)
        payload = {k: v for k, v in rep.items() if k != "markdown"}
        jp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    if rep["ok"]:
        print(f"ASR_CHECK_PASS: {rep['summary_message']}")
        return 0
    print(rep["markdown"], file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
