#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Canonical Burmese subtitle line splitter & validator (<=23 code points + long-word exemption).

1:1 Python port of `public/vk-burmese-engine.js`:
- Zero Unicode normalization (raw input code point order preserved 100%).
- Zero space insertion; leading/trailing/consecutive spaces preserved.
- CSV outer quote unwrapping (`"..."` + `""` -> `"`).
- Break boundaries strictly at ASCII space, `၊` (U+104A), or `။` (U+104B) (+ closing quotes).
- Syntactic binding lock: `လို့` / closing punct bind backwards; list prefixes & `ရဲ့`/`၏` bind forwards when <= max_chars.
- Single unbreakable atom > max_chars receives long-word exemption on its own line.
- Break immediately after sentence stop (`၊`/`။`) when cur.rstrip() >= 10 code points.
"""
import argparse
import json
import re
import sys
from pathlib import Path

MAX_BURMESE_CODEPOINTS = 23
MAX_BURMESE_EXEMPT_CODEPOINTS = 32
MAX_TL_CODEPOINTS = 32
MAX_TL_EXEMPT_CODEPOINTS = 41
CLOSE_QUOTES = '”"\')]'

LANGUAGE_LINEBREAK_PROFILES = {
    "my": {
        "code": "my",
        "max_codepoints": 23,
        "max_exempt_codepoints": 32,
        "break_chars": (" ", "၊", "။"),
        "sentence_end": ("။",),
        "close_quotes": CLOSE_QUOTES,
        "is_burmese": True,
    },
    "tl": {
        "code": "tl",
        "max_codepoints": 32,
        "max_exempt_codepoints": 41,
        "break_chars": (" ", ",", ".", "?", "!", ";", ":"),
        "sentence_end": (".", "?", "!"),
        "close_quotes": "\"')]",
        "is_burmese": False,
    },
}


def normalize_linebreak_lang(raw_lang: str | None = "my") -> str:
    s = str(raw_lang or "").strip().lower()
    if not s or s in ("my", "my-mm", "burmese"):
        return "my"
    if s in ("tl", "fil", "tl-ph", "fil-ph", "tagalog", "filipino"):
        return "tl"
    return s


def resolve_linebreak_profile(lang: str | None = "my") -> dict:
    code = normalize_linebreak_lang(lang)
    return LANGUAGE_LINEBREAK_PROFILES.get(code, LANGUAGE_LINEBREAK_PROFILES["my"])


def default_max_codepoints_for_lang(lang: str | None = "my") -> int:
    return int(resolve_linebreak_profile(lang)["max_codepoints"])


def _build_sentence_end_re(prof: dict) -> re.Pattern[str]:
    if prof.get("is_burmese", True):
        return SENT_END_RE
    stops = [ch for ch in (prof.get("sentence_end") or (".", "?", "!")) if ch]
    close_q = prof.get("close_quotes") or CLOSE_QUOTES
    stop_cls = "".join(re.escape(c) for c in stops)
    close_cls = f"[{''.join(re.escape(c) for c in close_q)}]*" if close_q else ""
    return re.compile(rf"[{stop_cls}]{close_cls}\s*\Z")

ORPHAN_MARK_START_RE = re.compile(
    r"^[\u102B-\u103E\u1056-\u1059\u105E-\u1060\u1062-\u1064\u1067-\u106D\u1071-\u1074\u1082-\u108D\u108F\u109A-\u109D\uAA70\uAA7B-\uAA7D]"
)
LEADING_LO_RE = re.compile(r"^\u101C\u102D\u102F\u1037(?:\s|\Z|[\u104A\u104B”\"')\]]+)")
LO_ATOM_RE = re.compile(r"^(?:လို့[၊။]?\s*|[၊။”\"')\]]+\s*)\Z")
PREFIX_ATOM_RE = re.compile(
    r"^(?:[၀-၉0-9]+[၊။.]|ပထမ၊|ဒုတိယ၊|တတိယ၊|စတုတ္ထ၊|ပဉ္စမ၊|မအိပ်ခင်၊|[-–—•📖]+)\s*\Z"
)
GEN_ATOM_RE = re.compile(r"(?:ရဲ့|၏)\s*\Z")
CLOSE_AFTER_STOP_RE = re.compile(r"[၊။][”\"')\]]+\Z")
SENT_END_RE = re.compile(r"[၊။][”\"')\]]*\s*\Z")

# Core decorative emoji / pictograph / symbol / variation-selector / tag characters.
# Explicitly excludes Myanmar blocks (U+1000..U+109F, U+AA60..U+AA7F, U+A9E0..U+A9FF),
# dotted circle U+25CC (checked by validate_burmese_cue), ASCII, quotes, dashes, and bullet U+2022.
_EMOJI_CORE_CLASS = (
    r"\U0001F000-\U0001FAFF"
    r"\U000E0020-\U000E007F"
    r"\U000E0100-\U000E01EF"
    r"\u2600-\u27BF"
    r"\u203C\u2049\u2122\u2139\u2194-\u21AA"
    r"\u231A-\u231B\u2328\u23CF\u23E9-\u23FA"
    r"\u24C2\u25AA-\u25CB\u25CD-\u25FE"
    r"\u2934-\u2935\u2B05-\u2B07\u2B1B-\u2B1C\u2B50\u2B55"
    r"\u3030\u303D\u3297\u3299"
    r"\uFE00-\uFE0F"
    r"\u20E3"
    r"\uFFFD"
)
# Only strip ZWJ (\u200D) when adjacent to a core emoji/symbol char — preserves Myanmar ZWJ.
_EMOJI_CLUSTER_PAT = rf"(?:\u200D*[{_EMOJI_CORE_CLASS}]+\u200D*)+"
DECORATIVE_EMOJI_CHAR_CLASS = _EMOJI_CORE_CLASS
DECORATIVE_EMOJI_RE = re.compile(_EMOJI_CLUSTER_PAT)
_DECORATIVE_EMOJI_BASE_RE = re.compile(
    r"[\U0001F000-\U0001FAFF\u2600-\u27BF\u203C\u2049\u2122\u2139\u2194-\u21AA"
    r"\u231A-\u231B\u2328\u23CF\u23E9-\u23FA\u24C2\u25AA-\u25CB\u25CD-\u25FE"
    r"\u2934-\u2935\u2B05-\u2B07\u2B1B-\u2B1C\u2B50\u2B55\u3030\u303D\u3297\u3299\uFFFD]"
)
_LEADING_EMOJI_RE = re.compile(rf"^[ \t]*(?:{_EMOJI_CLUSTER_PAT}[ \t]?)+")
_TRAILING_EMOJI_RE = re.compile(rf"(?:[ \t]?{_EMOJI_CLUSTER_PAT})+$")
_NO_SPACE_BEFORE_PUNCT = set("၊။,.:;!?)]}”’»")
_NO_SPACE_AFTER_OPEN = set("([{“‘«")


def count_decorative_emojis(text: str) -> int:
    """Count decorative social-copy emoji symbols in text (ignoring modifiers like FE0F/200D)."""
    if not isinstance(text, str) or not text:
        return 0
    clusters = DECORATIVE_EMOJI_RE.findall(text)
    if not clusters:
        return 0
    base_cnt = len(_DECORATIVE_EMOJI_BASE_RE.findall(text))
    return max(base_cnt, len(clusters))


def _should_insert_space_for_emoji(s: str, start: int, end: int) -> bool:
    prev_ch = s[start - 1] if start > 0 else ""
    next_ch = s[end] if end < len(s) else ""
    if not prev_ch or prev_ch.isspace() or not next_ch or next_ch.isspace():
        return False
    # Never split a Myanmar combining mark from its base or insert space before closing punctuation
    if ORPHAN_MARK_START_RE.match(next_ch):
        return False
    if next_ch in _NO_SPACE_BEFORE_PUNCT:
        return False
    # Never insert space right after an opening quote/bracket
    if prev_ch in _NO_SPACE_AFTER_OPEN:
        return False
    # Parity-aware ASCII straight quotes (" and '): no space after opening quote or before closing quote
    if prev_ch in ('"', "'") and s[:start].count(prev_ch) % 2 == 1:
        return False
    if next_ch in ('"', "'") and s[:start].count(next_ch) % 2 == 1:
        return False
    return True


def _strip_decorative_emojis_line(line: str) -> str:
    if not DECORATIVE_EMOJI_RE.search(line):
        return line
    if not DECORATIVE_EMOJI_RE.sub("", line).strip():
        return ""
    s = _LEADING_EMOJI_RE.sub("", line)
    s = _TRAILING_EMOJI_RE.sub("", s)
    while True:
        m = DECORATIVE_EMOJI_RE.search(s)
        if not m:
            break
        start, end = m.span()
        prev_ch = s[start - 1] if start > 0 else ""
        next_ch = s[end] if end < len(s) else ""
        if _should_insert_space_for_emoji(s, start, end):
            s = s[:start] + " " + s[end:]
        elif prev_ch and prev_ch.isspace() and next_ch and next_ch.isspace():
            s = s[:start] + s[end + 1 :]
        else:
            s = s[:start] + s[end:]
    return s


def strip_decorative_emojis(text: str) -> str:
    """Strip decorative emojis/pictographs/variation selectors without altering Myanmar/ASCII text.

    - Preserves non-emoji text verbatim (exact no-op when no decorative emojis are present).
    - Replaces an emoji cluster between two non-whitespace characters with a single space `" "`.
    - Strips leading emoji + its immediately following single space so lines begin cleanly.
    - Returns `""` for emoji-only lines.
    """
    if not isinstance(text, str) or not text:
        return "" if text is None else str(text)
    if not DECORATIVE_EMOJI_RE.search(text):
        return text
    if "\n" not in text and "\r" not in text:
        return _strip_decorative_emojis_line(text)
    parts = re.split(r"(\r\n|\n|\r)", text)
    out: list[str] = []
    for idx, part in enumerate(parts):
        out.append(part if idx % 2 == 1 else _strip_decorative_emojis_line(part))
    return "".join(out)


def count_burmese_codepoints(text: str) -> int:
    """Count Unicode code points (Python str length equals JS Array.from(s).length for BMP/non-BMP)."""
    if text is None:
        return 0
    return len(str(text))


def sanitize_burmese_raw_input(raw_text: str) -> str:
    """Strip outer CSV quotes and unescape doubled quotes only when wrapping the whole paragraph."""
    if not isinstance(raw_text, str):
        return ""
    s = raw_text
    if len(s) >= 2 and s.startswith('"') and s.endswith('"'):
        s = s[1:-1].replace('""', '"')
    return s


_TRAILING_HASHTAGS_LINE_RE = re.compile(
    r"(^|[\s\u200b\ufeff၊။!?.…,:;)\]}>”’\"'\-–—])((?:[#\uFF03][^\s#\uFF03]+)(?:[\s\u200b]+[#\uFF03][^\s#\uFF03]+)*)[\s\u200b]*$"
)


def strip_trailing_hashtags(text: str) -> str:
    """Strip unspoken trailing social-media hashtags (`#tag ...`) placed after spoken script content.

    Only removes `#...` / `＃...` runs at the end of the text (including trailing hashtag-only lines),
    while leaving any spoken content and mid-script characters untouched.
    """
    if not isinstance(text, str) or not text:
        return "" if text is None else str(text)
    if "#" not in text and "\uFF03" not in text:
        return text

    parts = re.split(r"(\r\n|\n|\r)", text)
    paras = [parts[i] for i in range(0, len(parts), 2)]
    seps = [parts[i] for i in range(1, len(parts), 2)]

    while paras:
        idx = len(paras) - 1
        cur = paras[idx]
        if not cur.strip():
            paras.pop()
            if seps and len(seps) >= len(paras):
                seps.pop()
            continue
        cleaned = _TRAILING_HASHTAGS_LINE_RE.sub(r"\1", cur).rstrip(" \t\u200b")
        if cleaned == "":
            paras.pop()
            if seps and len(seps) >= len(paras):
                seps.pop()
            continue
        paras[idx] = cleaned
        break

    if not paras:
        return ""
    out: list[str] = []
    for i, p in enumerate(paras):
        out.append(p)
        if i < len(seps) and i < len(paras) - 1:
            out.append(seps[i])
    return "".join(out)


def split_burmese_paragraph_to_atoms(para: str, *, lang: str = "my") -> list[str]:
    """Split a paragraph into indivisible break-boundary atoms (preserving all spaces and code points)."""
    prof = resolve_linebreak_profile(lang)
    break_chars = set(prof["break_chars"])
    has_space_break = " " in break_chars
    non_space_breaks = break_chars - {" "}
    close_quotes = set(prof["close_quotes"])

    def _ends_with_stop_plus_close(cur_str: str) -> bool:
        k = len(cur_str) - 1
        if k < 1 or cur_str[k] not in close_quotes:
            return False
        while k >= 0 and cur_str[k] in close_quotes:
            k -= 1
        return k >= 0 and cur_str[k] in non_space_breaks

    out: list[str] = []
    cur = ""
    chars = list(str("" if para is None else para))
    n = len(chars)
    for i, ch in enumerate(chars):
        cur += ch
        nx = chars[i + 1] if i + 1 < n else None
        if ch == " " and has_space_break:
            if nx != " ":
                out.append(cur)
                cur = ""
        elif ch in non_space_breaks:
            if nx is None:
                continue
            if nx in close_quotes or (nx == " " and has_space_break):
                continue
            out.append(cur)
            cur = ""
        elif ch in close_quotes and _ends_with_stop_plus_close(cur):
            if nx is not None and not (nx == " " and has_space_break) and nx not in close_quotes:
                out.append(cur)
                cur = ""
    if cur:
        out.append(cur)
    return out


def bind_burmese_atoms(atom_list: list[str], max_chars: int = MAX_BURMESE_CODEPOINTS, *, lang: str = "my") -> list[str]:
    """Bind trailing particles backwards and list prefixes / genitives forwards within max_chars (Burmese only)."""
    if max_chars <= 0:
        joined = "".join(atom_list)
        return [joined] if joined else []

    prof = resolve_linebreak_profile(lang)
    if not prof.get("is_burmese", True):
        # 菲律宾语 (Tagalog/Taglish)：小词与后词绑定不单独起行/落行尾；
        # 经文章节引用（如 Juan 3:16）不拆；数字与量词尽量同行。
        TL_SMALL = {"ang", "ng", "sa", "na", "ay", "at", "o", "ni", "si", "mga", "kay", "para", "dahil", "kung", "nang", "pa", "rin", "din", "lang", "ba", "po"}
        out_tl: list[str] = []
        i = 0
        atoms = list(atom_list)
        while i < len(atoms):
            t = atoms[i]
            while i + 1 < len(atoms):
                word = t.strip().strip(",.!?;:").lower().split()[-1] if t.strip() else ""
                nxt = atoms[i + 1]
                scripture_ref = bool(re.search(r"\d+:\d+\s*$", nxt)) and bool(re.search(r"[A-Za-zÀ-ÿ]+\s*$", t.rstrip()))
                if (word in TL_SMALL or scripture_ref) and count_burmese_codepoints(t + nxt) <= max_chars:
                    i += 1; t += atoms[i]; continue
                break
            # 小词开头的绑定组尽量并入前一原子，避免新行以小词起行
            first_word = t.strip().strip(",.!?;:").lower().split()[0] if t.strip() else ""
            if out_tl and first_word in TL_SMALL and count_burmese_codepoints(out_tl[-1] + t) <= max_chars:
                out_tl[-1] += t
            else:
                out_tl.append(t)
            i += 1
        return out_tl

    step1: list[str] = []
    for t in atom_list:
        if LO_ATOM_RE.search(t) and step1 and count_burmese_codepoints(step1[-1] + t) <= max_chars:
            step1[-1] += t
            continue
        step1.append(t)

    step2: list[str] = []
    i = 0
    n = len(step1)
    while i < n:
        t = step1[i]
        while (
            (PREFIX_ATOM_RE.search(t) or GEN_ATOM_RE.search(t))
            and i + 1 < n
            and count_burmese_codepoints(t + step1[i + 1]) <= max_chars
        ):
            i += 1
            t += step1[i]
        step2.append(t)
        i += 1
    return step2


def split_burmese_script_to_lines(
    raw_script: str,
    max_chars: int | None = None,
    *,
    unwrap_quotes: bool = True,
    lang: str = "my",
) -> list[str]:
    """Split multi-paragraph script into single-line cues (<= max_chars or long-word exemption)."""
    prof = resolve_linebreak_profile(lang)
    eff_max = int(prof["max_codepoints"]) if max_chars is None else int(max_chars)
    sent_end_re = _build_sentence_end_re(prof)
    raw_paras = re.split(r"\r\n|\n|\r", "" if raw_script is None else str(raw_script))
    result_lines: list[str] = []

    for raw_para in raw_paras:
        if raw_para == "":
            continue
        para = sanitize_burmese_raw_input(raw_para) if unwrap_quotes else raw_para
        if para == "":
            continue
        if eff_max <= 0:
            result_lines.append(para)
            continue

        para_out: list[str] = []
        cur = ""
        for at in bind_burmese_atoms(split_burmese_paragraph_to_atoms(para, lang=lang), max_chars=eff_max, lang=lang):
            if count_burmese_codepoints(at) > eff_max:
                if cur:
                    para_out.append(cur)
                    cur = ""
                para_out.append(at)
                continue
            if cur and count_burmese_codepoints(cur + at) > eff_max:
                para_out.append(cur)
                cur = ""
            cur += at
            if sent_end_re.search(cur) and count_burmese_codepoints(cur.rstrip()) >= 10:
                para_out.append(cur)
                cur = ""
        if cur:
            para_out.append(cur)

        if "".join(para_out) != para:
            raise ValueError("CONCAT FAIL: split_burmese_script_to_lines modified characters")
        result_lines.extend(para_out)

    return result_lines


def validate_burmese_cue(line: str, max_chars: int | None = None, *, lang: str = "my") -> dict:
    """Validate a single subtitle cue (trailing/leading spaces allowed, long-word exempt)."""
    prof = resolve_linebreak_profile(lang)
    eff_max = int(prof["max_codepoints"]) if max_chars is None else int(max_chars)
    is_burmese = bool(prof.get("is_burmese", True))
    s = "" if line is None else str(line)
    cp_len = count_burmese_codepoints(s)
    tokens = [tok for tok in re.split(r"\s+", s) if tok]
    errors: list[str] = []
    warnings: list[str] = []
    infos: list[str] = []
    exempt = False

    if is_burmese:
        if "\u25CC" in s:
            errors.append("ASSERT_NO_ORPHAN_MARK: Contains dotted circle ◌ (U+25CC)")
        if ORPHAN_MARK_START_RE.search(s):
            errors.append("ASSERT_NO_ORPHAN_MARK: Line starts with orphan combining mark")
        if s.endswith("\u1039"):
            errors.append("ASSERT_NO_ORPHAN_MARK: Line ends with dangling Virama (U+1039)")
        for tok in tokens:
            if ORPHAN_MARK_START_RE.search(tok):
                errors.append(f'ASSERT_NO_ORPHAN_MARK: Token "{tok}" starts with orphan combining mark')
            if tok.endswith("\u1039"):
                errors.append(f'ASSERT_NO_ORPHAN_MARK: Token "{tok}" ends with dangling Virama (U+1039)')

        if LEADING_LO_RE.search(s.lstrip()):
            warnings.append("ASSERT_NO_LEADING_LO: Line starts with quotative particle လို့")

    if eff_max > 0 and cp_len > eff_max:
        atom_count = len(split_burmese_paragraph_to_atoms(s.strip(), lang=lang))
        max_exempt = int(prof.get("max_exempt_codepoints") or max(eff_max + 9, MAX_BURMESE_EXEMPT_CODEPOINTS))
        if atom_count > 1:
            errors.append(
                f"ASSERT_LEN_EXCEEDS_{eff_max}: {cp_len} 码位 > {eff_max} 且存在合法断行边界"
            )
        elif max_exempt > 0 and cp_len > max_exempt:
            errors.append(
                f"ASSERT_EXEMPT_TOO_LONG: {cp_len} 码位 > {max_exempt} 码位真长词豁免上限（疑似无空格粘连句，须人工补空格或分段）"
            )
        else:
            exempt = True
            boundary_hint = "၊/။/空格" if is_burmese else "空格/标点"
            infos.append(f"真长词豁免: {cp_len} 码位（无 {boundary_hint} 边界可拆且 ≤{max_exempt} 码位，整词保留）")

    return {
        "ok": len(errors) == 0,
        "code_point_length": cp_len,
        "exempt": exempt,
        "long_word_exempt": exempt,
        "errors": errors,
        "warnings": warnings,
        "infos": infos,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Subtitle canonical line splitter & validator (code points + long-word exemption)"
    )
    ap.add_argument("--input", "-i", help="Path to UTF-8 text file (reads stdin if omitted)")
    ap.add_argument("--lang", default="my", help="Language code: my (default 23) or tl (default 32)")
    ap.add_argument("--max-chars", type=int, default=None, help="Max code points per cue (default: 23 for my, 32 for tl; 0 disables)")
    ap.add_argument("--validate", action="store_true", help="Validate existing lines instead of splitting paragraphs")
    ap.add_argument("--json", action="store_true", help="Output JSON result")
    args = ap.parse_args(argv)

    eff_lang = normalize_linebreak_lang(args.lang)
    eff_max = default_max_codepoints_for_lang(eff_lang) if args.max_chars is None else int(args.max_chars)

    if args.input:
        raw = Path(args.input).read_text(encoding="utf-8-sig")
    else:
        raw = sys.stdin.read()

    if args.validate:
        lines = [ln for ln in re.split(r"\r\n|\n|\r", raw) if ln != ""]
        results = [{"line": ln, **validate_burmese_cue(ln, max_chars=eff_max, lang=eff_lang)} for ln in lines]
        ok = all(r["ok"] for r in results)
        if args.json:
            print(json.dumps({"ok": ok, "lang": eff_lang, "count": len(results), "results": results}, ensure_ascii=False, indent=2))
        else:
            for idx, r in enumerate(results, 1):
                status = "EXEMPT" if r["exempt"] else ("PASS" if r["ok"] else "FAIL")
                print(f"[{idx}] {status} len={r['code_point_length']} {r['line']}")
                for msg in r["errors"] + r["warnings"] + r["infos"]:
                    print(f"    - {msg}")
        return 0 if ok else 1

    lines = split_burmese_script_to_lines(raw, max_chars=eff_max, lang=eff_lang)
    if args.json:
        print(json.dumps({"count": len(lines), "lang": eff_lang, "max_chars": eff_max, "lines": lines}, ensure_ascii=False, indent=2))
    else:
        for ln in lines:
            print(ln)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
