#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""BurmaSub Studio v0.1.3 pure-Python stdlib dual-track Burmese text & romanization engine.

1:1 Python port of `src/shared/burmese-text.ts`, `src/shared/clipboard-parser.ts`,
and `src/main/settings-store.ts` (DEFAULT_PRONUNCIATION_DICT):
- RFC-4180 Google Sheets multiline cell quote unwrapping (`normalize_spreadsheet_cell_quotes`)
- Conservative Zawgyi heuristic & 23-mapping fallback converter (`is_likely_zawgyi`, `zawgyi_to_unicode_fallback`)
- ReDoS-guarded pronunciation dictionary (`DEFAULT_PRONUNCIATION_DICT`, `apply_pronunciation_dict`)
- Positional Burmese number expander 0..99,999,999, decimals, %, Bible verses (`expand_burmese_numbers`)
- USC ISI uroman Myanmar romanizer matching MMS-FA vocab `[a-z' ]` (`uroman_myanmar`)
- Dual-track line builder keeping `display_text` 100% verbatim (`prepare_dual_track_line`)
- Myanmar syllable counter respecting stacked `U+1039` virama and `U+1037+U+103A` (`count_burmese_syllables`)

Pure Python stdlib only — zero third-party or ML dependencies.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections.abc import Iterable, Mapping
from typing import Any

MYANMAR_CONSONANTS: dict[str, str] = {
    "က": "k",
    "ခ": "kh",
    "ဂ": "g",
    "ဃ": "gh",
    "င": "ng",
    "စ": "c",
    "ဆ": "ch",
    "ဇ": "j",
    "ဈ": "jh",
    "ဉ": "nya",
    "ည": "nnya",
    "ဋ": "tt",
    "ဌ": "tth",
    "ဍ": "dd",
    "ဎ": "ddh",
    "ဏ": "nn",
    "တ": "t",
    "ထ": "th",
    "ဒ": "d",
    "ဓ": "dh",
    "န": "n",
    "ပ": "p",
    "ဖ": "ph",
    "ဗ": "b",
    "ဘ": "bh",
    "မ": "m",
    "ယ": "y",
    "ရ": "r",
    "လ": "l",
    "ဝ": "w",
    "သ": "s",
    "ဟ": "h",
    "ဠ": "ll",
    "ဿ": "s",
}

MYANMAR_INDEP_VOWELS: dict[str, str] = {
    "အ": "a",
    "ဢ": "a",
    "ဣ": "i",
    "ဤ": "ii",
    "ဥ": "u",
    "ဦ": "uu",
    "ဧ": "e",
    "ဨ": "e",
    "ဩ": "o",
    "ဪ": "au",
}

MYANMAR_DEP_VOWELS: dict[str, str] = {
    "ါ": "aa",
    "ာ": "aa",
    "ိ": "i",
    "ီ": "ii",
    "ု": "u",
    "ူ": "uu",
    "ေ": "e",
    "ဲ": "ai",
    "ဳ": "ii",
    "ဴ": "o",
    "ဵ": "e",
}

MYANMAR_MEDIALS: dict[str, str] = {
    "ျ": "ya",
    "ြ": "ra",
    "ွ": "wa",
    "ှ": "ha",
}

MYANMAR_LIGATURES: dict[str, str] = {
    "၌": "nai",
    "၍": "jwe",
    "၎": "legau",
    "၏": "i",
}

MYANMAR_TONE_MARKS = frozenset({"့", "း"})
MYANMAR_KILLERS = frozenset({"်", "္"})

MYANMAR_DIGIT_WORDS: tuple[str, ...] = (
    "သုည",
    "တစ်",
    "နှစ်",
    "သုံး",
    "လေး",
    "ငါး",
    "ခြောက်",
    "ခုနစ်",
    "ရှစ်",
    "ကိုး",
)

_PLACE_UNITS: tuple[tuple[int, str], ...] = (
    (10_000_000, "ကုဋေ"),
    (1_000_000, "သန်း"),
    (100_000, "သိန်း"),
    (10_000, "သောင်း"),
    (1_000, "ထောင်"),
    (100, "ရာ"),
)

# Default loanword/brand phonetic replacements for the Alignment Track only.
# Includes the core social/tech entries (Facebook, YouTube, TikTok, Telegram, 5G, AI, Wi-Fi)
# plus the remaining BurmaSub Studio v0.1.3 settings-store defaults (Live, VIP, OK, Online, Admin).
DEFAULT_PRONUNCIATION_DICT: list[dict[str, Any]] = [
    {
        "id": "dict-facebook",
        "pattern": "Facebook",
        "replacement": "ဖေ့စ်ဘွတ်ခ်",
        "enabled": True,
        "is_regex": False,
        "case_sensitive": False,
        "notes": "Social platform",
    },
    {
        "id": "dict-youtube",
        "pattern": "YouTube",
        "replacement": "ယူကျု့",
        "enabled": True,
        "is_regex": False,
        "case_sensitive": False,
        "notes": "Video platform",
    },
    {
        "id": "dict-tiktok",
        "pattern": "TikTok",
        "replacement": "တစ်တော့ခ်",
        "enabled": True,
        "is_regex": False,
        "case_sensitive": False,
        "notes": "Short-video platform",
    },
    {
        "id": "dict-telegram",
        "pattern": "Telegram",
        "replacement": "တယ်လီဂရမ်",
        "enabled": True,
        "is_regex": False,
        "case_sensitive": False,
        "notes": "Messaging platform",
    },
    {
        "id": "dict-5g",
        "pattern": "5G",
        "replacement": "ဖိုက်ဂျီ",
        "enabled": True,
        "is_regex": False,
        "case_sensitive": False,
        "notes": "Network generation",
    },
    {
        "id": "dict-ai",
        "pattern": "AI",
        "replacement": "အေအိုင်",
        "enabled": True,
        "is_regex": False,
        "case_sensitive": False,
        "notes": "Abbreviation",
    },
    {
        "id": "dict-wifi",
        "pattern": "Wi-Fi",
        "replacement": "ဝိုင်ဖိုင်",
        "enabled": True,
        "is_regex": False,
        "case_sensitive": False,
        "notes": "Wireless network",
    },
    {
        "id": "dict-live",
        "pattern": "Live",
        "replacement": "လိုက်ဖ်",
        "enabled": True,
        "is_regex": False,
        "case_sensitive": False,
        "notes": "Livestream",
    },
    {
        "id": "dict-vip",
        "pattern": "VIP",
        "replacement": "ဗွီအိုင်ပီ",
        "enabled": True,
        "is_regex": False,
        "case_sensitive": False,
        "notes": "Abbreviation",
    },
    {
        "id": "dict-ok",
        "pattern": "OK",
        "replacement": "အိုကေ",
        "enabled": True,
        "is_regex": False,
        "case_sensitive": False,
        "notes": "Loanword",
    },
    {
        "id": "dict-online",
        "pattern": "Online",
        "replacement": "အွန်လိုင်း",
        "enabled": True,
        "is_regex": False,
        "case_sensitive": False,
        "notes": "Loanword",
    },
    {
        "id": "dict-admin",
        "pattern": "Admin",
        "replacement": "အက်ဒ်မင်",
        "enabled": True,
        "is_regex": False,
        "case_sensitive": False,
        "notes": "Role",
    },
]

_BURMESE_CHAR_RE = re.compile(r"[\u1000-\u109F\uAA60-\uAA7F]")
_SENTENCE_PUNCT_RE = re.compile(r"[။.!?]")
_OUTER_REPEATED_START_RE = re.compile(r'^"{2,}')
_OUTER_REPEATED_END_RE = re.compile(r'"{2,}$')
_MULTI_QUOTE_RE = re.compile(r'"{2,}')

# Conservative Zawgyi heuristics (mirrors burmese-text.ts:151-167)
_ZG_EXCLUSIVE_RE = re.compile(
    r"[\u1060-\u1097\u1033\u1034]|\u104E(?!\u1004\u103A\u1038)"
)
_ZG_LEADING_ORDER_RE = re.compile(
    r'(?:^|[\s\u102B-\u1038\u103A\u104A-\u104F"\'(«\[])[\u1031\u103C][\u1000-\u1021]'
)
_ZG_TRAILING_1039_RE = re.compile(r"\u1039(?![\u1000-\u1021\u103F])")

_ZAWGYI_MAP: tuple[tuple[str, str], ...] = (
    ("\u1064", "\u1004\u103A\u1039"),
    ("\u106A", "ဉ"),
    ("\u106B", "ည"),
    ("\u106E", "ဏ္ဍ"),
    ("\u106F", "ဏ္ဌ"),
    ("\u107D", "ျ"),
    ("\u107E", "ြ"),
    ("\u107F", "ြ"),
    ("\u1080", "ြ"),
    ("\u1081", "ြ"),
    ("\u1082", "ြ"),
    ("\u1083", "ြ"),
    ("\u1084", "ြ"),
    ("\u108A", "ွှ"),
    ("\u108B", "\u1004\u103A\u1039\u102D"),
    ("\u108C", "\u1004\u103A\u1039\u102E"),
    ("\u108D", "\u1004\u103A\u1039\u1036"),
    ("\u108E", "ိံ"),
    ("\u1094", "့"),
    ("\u1095", "့"),
    ("\u1033", "ု"),
    ("\u1034", "ူ"),
    ("\u104E", "၎"),
)

_ZG_REORDER_103C_RE = re.compile(
    r'(^|[\s\u102B-\u1038\u103A\u104A-\u104F"\'(«\[])(\u103C)([\u1000-\u1021])'
)
_ZG_REORDER_1031_RE = re.compile(
    r'(^|[\s\u102B-\u1038\u103A\u104A-\u104F"\'(«\[])(\u1031)([\u1000-\u1021][\u103B-\u103E]*)'
)

_MYANMAR_DIGIT_TRANS = str.maketrans("၀၁၂၃၄၅၆၇၈၉", "0123456789")
_NUMBER_PATTERN_RE = re.compile(r"(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?(%)?")

MAX_DICT_REGEX_LEN = 200
_NESTED_QUANTIFIER_RE = re.compile(r"\([^)]*[+*?]\)[+*?{]")
_ASCII_WORD_RE = re.compile(r"^[a-zA-Z0-9_]+$")

# Unicode Extended_Pictographic + VS16 + ZWJ equivalent for Python stdlib re
_PICTOGRAPHIC_RE = re.compile(
    r"[\U0001F000-\U0001FAFF"
    r"\U000E0020-\U000E007F"
    r"\U000E0100-\U000E01EF"
    r"\u2600-\u27BF"
    r"\u203C\u2049\u2122\u2139\u2194-\u21AA"
    r"\u231A-\u231B\u2328\u23CF\u23E9-\u23FA"
    r"\u24C2\u25AA-\u25CB\u25CD-\u25FE"
    r"\u2934-\u2935\u2B05-\u2B07\u2B1B-\u2B1C\u2B50\u2B55"
    r"\u3030\u303D\u3297\u3299"
    r"\uFE0E\uFE0F\u200D\u20E3]"
)

_PAREN_NOTE_RE = re.compile(r"[(\uFF08][^()\uFF08\uFF09]{1,80}[)\uFF09]")
_ALIGNABLE_CONTENT_RE = re.compile(r"[a-zA-Z0-9\u1000-\u109F]")
_TRAILING_PAREN_RE = re.compile(
    r"[(\uFF08][^()\uFF08\uFF09]{1,80}[)\uFF09][\s။၊.,!?;:\"'“”‘’]*$"
)
_LEADING_PAREN_RE = re.compile(
    r"^[\s။၊.,!?;:\"'“”‘’]*[(\uFF08][^()\uFF08\uFF09]{1,80}[)\uFF09]"
)
_ALIGN_PUNCT_STRIP_RE = re.compile(
    r"""[။၊….,!?;:"'“”‘’()\[\]{}<>«»/\\|@#$%^&*_+=~`—–-]"""
)
_SYLLABLE_LATIN_OR_NUM_RE = re.compile(
    r"[a-zA-Z0-9]+(?:[.,:'][a-zA-Z0-9]+)*|[\u1040-\u1049]+(?:[.,:][\u1040-\u1049]+)*"
)


def has_burmese_script(
    raw_script: str | None,
    script_lines: Iterable[str] | None = None,
) -> bool:
    """Return True iff the script (or any prepared subtitle line) contains Myanmar Unicode chars."""
    if _BURMESE_CHAR_RE.search("" if raw_script is None else str(raw_script)):
        return True
    if script_lines is not None:
        for line in script_lines:
            if _BURMESE_CHAR_RE.search("" if line is None else str(line)):
                return True
    return False


def _unwrap_single_rfc4180_envelope(text: str) -> str | None:
    """Unwrap a strict single RFC-4180 outer quote envelope only if index 0 closes at the final char."""
    n = len(text)
    if n < 2 or not text.startswith('"') or not text.endswith('"'):
        return None
    inner: list[str] = []
    i = 1
    while i < n:
        ch = text[i]
        if ch == '"':
            if i == n - 1:
                return "".join(inner)
            if text[i + 1] == '"':
                inner.append('"')
                i += 2
                continue
            return None
        inner.append(ch)
        i += 1
    return None


def normalize_spreadsheet_cell_quotes(text: str | None) -> str:
    """Unwrap repeated Google Sheet / RFC-4180 quote envelopes before line splitting.

    Runs up to 4 passes gated by `should_unwrap` from `clipboard-parser.ts:211-219`,
    collapsing repeated consecutive `""` / `\"\"\"` down to `"` only when at least
    one envelope was unwrapped, without corrupting legitimate single-line `"quote"` dialogs.
    """
    current = ("" if text is None else str(text)).lstrip("\ufeff")
    current = current.replace("\r\n", "\n").replace("\r", "\n")

    unwrapped_count = 0
    for _ in range(4):
        trimmed = current.strip()
        decoded = _unwrap_single_rfc4180_envelope(trimmed)
        if decoded is None:
            break

        has_multi_sentence = len(_SENTENCE_PUNCT_RE.findall(decoded)) >= 2
        is_outer_repeated = bool(
            _OUTER_REPEATED_START_RE.search(trimmed)
            and _OUTER_REPEATED_END_RE.search(trimmed)
        )
        should_unwrap = (
            ("\n" in decoded)
            or ('""' in decoded)
            or has_multi_sentence
            or is_outer_repeated
        )
        if not should_unwrap:
            break
        current = decoded.strip()
        unwrapped_count += 1

    return _MULTI_QUOTE_RE.sub('"', current) if unwrapped_count > 0 else current


def is_likely_zawgyi(text: str | None) -> bool:
    """Conservative Zawgyi vs standard Myanmar Unicode heuristic (zero false positives on conjuncts)."""
    if not text:
        return False
    s = str(text)
    return bool(
        _ZG_EXCLUSIVE_RE.search(s)
        or _ZG_LEADING_ORDER_RE.search(s)
        or _ZG_TRAILING_1039_RE.search(s)
    )


def zawgyi_to_unicode_fallback(text: str | None) -> str:
    """Convert common Zawgyi codepoints & visual-order signs (U+103C, U+1031, U+1039) to Unicode."""
    s = "" if text is None else str(text)
    if not s:
        return ""
    for zg, uni in _ZAWGYI_MAP:
        if zg in s:
            s = s.replace(zg, uni)
    s = _ZG_REORDER_103C_RE.sub(r"\1\3\2", s)
    s = _ZG_REORDER_1031_RE.sub(r"\1\3\2", s)
    s = _ZG_TRAILING_1039_RE.sub("\u103A", s)
    return s


def _digit_word(d: int) -> str:
    if 0 <= d < len(MYANMAR_DIGIT_WORDS):
        return MYANMAR_DIGIT_WORDS[d]
    return ""


def _read_digit_by_digit(digit_str: str) -> str:
    return " ".join(w for ch in digit_str if ch.isdigit() and (w := _digit_word(int(ch))))


def integer_to_burmese_words(n: int) -> str:
    """Convert a non-negative integer (0..99,999,999) to positional Burmese spoken words."""
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        return ""
    if n == 0:
        return _digit_word(0)
    if n > 99_999_999:
        return _read_digit_by_digit(str(n))

    rem = n
    parts: list[str] = []
    for divisor, unit_word in _PLACE_UNITS:
        if rem >= divisor:
            q, rem = divmod(rem, divisor)
            parts.append(f"{_digit_word(q)}{unit_word}")

    if rem >= 10:
        tens, units = divmod(rem, 10)
        if tens == 1:
            parts.append("တစ်ဆယ်" if units == 0 else f"ဆယ့်{_digit_word(units)}")
        else:
            parts.append(
                f"{_digit_word(tens)}ဆယ်"
                if units == 0
                else f"{_digit_word(tens)}ဆယ့်{_digit_word(units)}"
            )
        rem = 0

    if rem > 0:
        parts.append(_digit_word(rem))

    return "".join(parts)


def expand_burmese_numbers(text: str | None) -> str:
    """Expand Myanmar/ASCII numerals (0..99,999,999), decimals, percentages, and Bible verses to Burmese words."""
    normalized = ("" if text is None else str(text)).translate(_MYANMAR_DIGIT_TRANS)

    def _replace(match: re.Match[str]) -> str:
        raw_int = match.group(1)
        raw_dec = match.group(2)
        pct = match.group(3)
        clean_int = raw_int.replace(",", "")
        if len(clean_int) > 1 and clean_int.startswith("0"):
            int_words = _read_digit_by_digit(clean_int)
        else:
            val = int(clean_int)
            int_words = (
                integer_to_burmese_words(val)
                if val <= 99_999_999
                else _read_digit_by_digit(clean_int)
            )
        result = int_words
        if raw_dec is not None:
            result = f"{result} ဒသမ {_read_digit_by_digit(raw_dec)}"
        if pct == "%":
            result = f"{result} ရာခိုင်နှုန်း"
        return result

    return _NUMBER_PATTERN_RE.sub(_replace, normalized)


def is_safe_user_regex(pattern: str) -> bool:
    """Reject overly long or nested-quantifier user regex patterns to guard against ReDoS."""
    if not pattern or len(pattern) > MAX_DICT_REGEX_LEN:
        return False
    if _NESTED_QUANTIFIER_RE.search(pattern):
        return False
    return True


def _iter_dict_entries(custom_dict: Any) -> list[dict[str, Any]]:
    """Normalize dict[str, str] or list[PronunciationEntry] into canonical entry dicts."""
    source = DEFAULT_PRONUNCIATION_DICT if custom_dict is None else custom_dict
    entries: list[dict[str, Any]] = []
    if isinstance(source, Mapping):
        for pat, val in source.items():
            if isinstance(val, Mapping):
                entries.append({
                    "pattern": str(val.get("pattern", pat)),
                    "replacement": str(val.get("replacement", "")),
                    "enabled": bool(val.get("enabled", True)),
                    "is_regex": bool(val.get("is_regex", val.get("isRegex", False))),
                    "case_sensitive": bool(val.get("case_sensitive", val.get("caseSensitive", False))),
                })
            else:
                entries.append({
                    "pattern": str(pat),
                    "replacement": str(val),
                    "enabled": True,
                    "is_regex": False,
                    "case_sensitive": False,
                })
        return entries

    for item in source:
        if isinstance(item, Mapping):
            entries.append({
                "pattern": str(item.get("pattern", "")),
                "replacement": str(item.get("replacement", "")),
                "enabled": bool(item.get("enabled", True)),
                "is_regex": bool(item.get("is_regex", item.get("isRegex", False))),
                "case_sensitive": bool(item.get("case_sensitive", item.get("caseSensitive", False))),
            })
        elif isinstance(item, (tuple, list)) and len(item) >= 2:
            entries.append({
                "pattern": str(item[0]),
                "replacement": str(item[1]),
                "enabled": True,
                "is_regex": False,
                "case_sensitive": False,
            })
    return entries


def apply_pronunciation_dict(
    text: str | None,
    custom_dict: Any = None,
) -> str:
    """Apply phonetic replacements for English/loanwords on the alignment track (ReDoS-guarded)."""
    out = "" if text is None else str(text)
    for entry in _iter_dict_entries(custom_dict):
        pattern = entry["pattern"]
        if not entry["enabled"] or not pattern:
            continue
        flags = 0 if entry["case_sensitive"] else re.IGNORECASE
        if entry["is_regex"]:
            if not is_safe_user_regex(pattern):
                continue
            try:
                compiled = re.compile(pattern, flags)
            except re.error:
                continue
        else:
            escaped = re.escape(pattern)
            if _ASCII_WORD_RE.match(pattern):
                pat_str = rf"(?<![A-Za-z0-9_]){escaped}(?![A-Za-z0-9_])"
            else:
                pat_str = escaped
            compiled = re.compile(pat_str, flags)
        rep = entry["replacement"]
        out = compiled.sub(lambda _m, r=rep: r, out)
    return out


def _is_killed_consonant_at(text: str, consonant_idx: int) -> bool:
    """True when consonant at `consonant_idx` is killed by U+103A, U+1039, or U+1037+U+103A."""
    n = len(text)
    if consonant_idx + 1 >= n:
        return False
    nxt = text[consonant_idx + 1]
    if nxt in ("\u103A", "\u1039"):
        return True
    if nxt == "\u1037" and consonant_idx + 2 < n and text[consonant_idx + 2] == "\u103A":
        return True
    return False


def uroman_myanmar(text: str | None) -> str:
    """Romanize Myanmar script via BurmaSub/USC ISI uroman rules -> lowercase `[a-z' ]`."""
    s = "" if text is None else str(text)
    if not s:
        return ""
    tokens: list[str] = []
    n = len(s)

    for i, ch in enumerate(s):
        if ch in MYANMAR_CONSONANTS or ch in MYANMAR_MEDIALS:
            base = MYANMAR_CONSONANTS.get(ch) or MYANMAR_MEDIALS.get(ch, "")
            nxt = s[i + 1] if i + 1 < n else None
            nxt2 = s[i + 2] if i + 2 < n else None
            suppress_inherent_a = nxt is not None and (
                nxt in MYANMAR_MEDIALS
                or nxt in MYANMAR_DEP_VOWELS
                or nxt in MYANMAR_KILLERS
                or (nxt == "\u1037" and nxt2 == "\u103A")
            )
            if suppress_inherent_a:
                tokens.append(base[:-1] if base.endswith("a") else base)
            else:
                tokens.append(base if base.endswith("a") else base + "a")
            continue

        indep = MYANMAR_INDEP_VOWELS.get(ch)
        if indep is not None:
            tokens.append(indep)
            continue

        dep = MYANMAR_DEP_VOWELS.get(ch)
        if dep is not None:
            tokens.append(dep)
            continue

        lig = MYANMAR_LIGATURES.get(ch)
        if lig is not None:
            tokens.append(lig)
            continue

        if ch == "ံ":
            tokens.append("n")
            continue

        if ch in MYANMAR_TONE_MARKS or ch in MYANMAR_KILLERS:
            continue

        if ("a" <= ch <= "z") or ("A" <= ch <= "Z") or ch == "'":
            tokens.append(ch.lower())
            continue

        tokens.append(" ")

    joined = "".join(tokens).lower()
    cleaned = re.sub(r"[^a-z' ]", " ", joined)
    return re.sub(r"\s+", " ", cleaned).strip()


_TL_VOWEL_GROUP_RE = re.compile(r"[aeiouAEIOU]+")


def normalize_align_lang(raw_lang: str | None = "my") -> str:
    s = str(raw_lang or "").strip().lower()
    if not s or s in ("my", "my-mm", "burmese"):
        return "my"
    if s in ("tl", "fil", "tl-ph", "fil-ph", "tagalog", "filipino"):
        return "tl"
    return s


def _fold_latin_accents(text: str) -> str:
    if not text:
        return ""
    return "".join(
        ch for ch in unicodedata.normalize("NFKD", text)
        if unicodedata.category(ch) != "Mn"
    )


def count_burmese_syllables(text: str | None, *, lang: str = "my") -> int:
    """Count Myanmar syllables + Latin/numeral runs (or Tagalog/Latin vowel-group syllables)."""
    s = ("" if text is None else str(text)).strip()
    if not s:
        return 0
    eff_lang = normalize_align_lang(lang)
    count = 0
    for i, ch in enumerate(s):
        if ch in MYANMAR_INDEP_VOWELS or ch in MYANMAR_LIGATURES:
            count += 1
            continue
        if ch in MYANMAR_CONSONANTS:
            if _is_killed_consonant_at(s, i):
                continue
            count += 1
    latin_or_num = _SYLLABLE_LATIN_OR_NUM_RE.findall(s)
    if eff_lang == "my":
        count += len(latin_or_num)
    else:
        for tok in latin_or_num:
            if re.search(r"[a-zA-Z]", tok):
                vg = _TL_VOWEL_GROUP_RE.findall(_fold_latin_accents(tok))
                count += max(1, len(vg))
            else:
                count += 1
    return count


def prepare_dual_track_line(
    raw_line: str | None,
    custom_dict: Any = None,
    ignore_parens: bool = True,
    *,
    lang: str = "my",
) -> dict[str, Any]:
    """Prepare verbatim `display_text` and cleaned/expanded/romanized alignment track.

    `display_text` is NEVER modified or Unicode-normalized.
    """
    eff_lang = normalize_align_lang(lang)
    display_text = "" if raw_line is None else str(raw_line)
    align_text = unicodedata.normalize("NFKC", display_text.strip())
    converted_zawgyi = False
    if eff_lang == "my":
        converted_zawgyi = is_likely_zawgyi(align_text)
        if converted_zawgyi:
            align_text = zawgyi_to_unicode_fallback(align_text)

    align_text = _PICTOGRAPHIC_RE.sub(" ", align_text)

    has_ignored_leading_paren = False
    has_ignored_trailing_paren = False
    if ignore_parens:
        pre_paren = align_text.strip()
        without_parens = _PAREN_NOTE_RE.sub(" ", align_text)
        if _ALIGNABLE_CONTENT_RE.search(without_parens):
            has_ignored_trailing_paren = bool(_TRAILING_PAREN_RE.search(pre_paren))
            has_ignored_leading_paren = bool(_LEADING_PAREN_RE.search(pre_paren))
            align_text = without_parens

    align_text = apply_pronunciation_dict(align_text, custom_dict)
    if eff_lang == "my":
        align_text = expand_burmese_numbers(align_text)
    else:
        align_text = _fold_latin_accents(align_text)
    align_text = _ALIGN_PUNCT_STRIP_RE.sub(" ", align_text)
    align_text = re.sub(r"\s+", " ", align_text).strip()

    align_words = [w for w in align_text.split() if w]
    if eff_lang == "my":
        roman_words = [
            rw
            for w in align_words
            if (rw := re.sub(r"\s+", "", uroman_myanmar(w)))
        ]
    else:
        roman_words = [
            rw
            for w in align_words
            if (rw := re.sub(r"[^a-z']", "", _fold_latin_accents(w).lower()))
        ]

    return {
        "display_text": display_text,
        "align_text": align_text,
        "align_words": align_words,
        "roman_words": roman_words,
        "converted_zawgyi": converted_zawgyi,
        "has_ignored_leading_paren": has_ignored_leading_paren,
        "has_ignored_trailing_paren": has_ignored_trailing_paren,
        "alignment_note_only": len(roman_words) == 0,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Dual-track alignment text & uroman CLI (pure Python stdlib)"
    )
    ap.add_argument("--text", default=None, help="Input text string (reads stdin if omitted)")
    ap.add_argument("--lang", default="my", help="Language code: my (default) or tl")
    ap.add_argument("--unwrap-quotes", action="store_true", help="Run Google Sheet RFC-4180 quote unwrapper")
    ap.add_argument("--no-ignore-parens", action="store_true", help="Keep parenthesized notes on alignment track")
    args = ap.parse_args(argv)

    raw = args.text if args.text is not None else sys.stdin.read()
    if args.unwrap_quotes:
        raw = normalize_spreadsheet_cell_quotes(raw)
    result = prepare_dual_track_line(raw, ignore_parens=not args.no_ignore_parens, lang=args.lang)
    result["syllable_count"] = count_burmese_syllables(result["align_text"] or result["display_text"], lang=args.lang)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
