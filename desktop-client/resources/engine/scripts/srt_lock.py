#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Lock a human-verified SRT file after DaVinci Resolve inspection.

- Auto-detects DaVinci's +01:00:00,000 timeline start offset and subtracts 3600s.
- Strips only HTML formatting tags (e.g. <b>, <i>, <u>, <font>) without touching
  any subtitle characters or performing Unicode normalization.
- Enforces single-line + max_chars (default 23 code points incl. spaces/marks; 0 disables)
  with long-word exemption when no legal break boundary (၊/။/space) exists inside.
- Validates sequential numbering, monotonic non-overlapping timestamps, and optional audio drift.
- Writes SRT_LOCKED.srt (UTF-8 with BOM + CRLF) and SRT_LOCKED.sha256 (JSON lock manifest).
"""
import argparse
import hashlib
import json
import math
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from burmese_linebreak import (
    MAX_BURMESE_CODEPOINTS,
    default_max_codepoints_for_lang,
    normalize_linebreak_lang,
    validate_burmese_cue,
)

TC_RE = re.compile(r"^(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})")
TAG_RE = re.compile(r"</?(?:b|i|u|font(?:\s+[^>]*)?)>", re.IGNORECASE)


def tc_to_ms(hh: str, mm: str, ss: str, mmm: str) -> int:
    return ((int(hh) * 3600) + (int(mm) * 60) + int(ss)) * 1000 + int(mmm)


def ms_to_tc(ms: int) -> str:
    if ms < 0:
        raise ValueError(f"Negative timestamp ms: {ms}")
    h = ms // 3600000
    rem = ms % 3600000
    m = rem // 60000
    rem %= 60000
    s = rem // 1000
    ms_part = rem % 1000
    return f"{h:02d}:{m:02d}:{s:02d},{ms_part:03d}"


def qframe(ms: int, fps: int = 30) -> int:
    return int(math.floor((ms / 1000.0) * fps + 0.5))


def parse_srt(raw_text: str):
    if raw_text.startswith("\ufeff"):
        raw_text = raw_text[1:]
    norm = re.sub(r"\A(?:\s*\n)+|(?:\n[ \t]*)+\Z", "", raw_text.replace("\r\n", "\n").replace("\r", "\n"))
    norm = norm.strip("\n")
    if not norm:
        raise ValueError("Input SRT is empty")
    blocks = re.split(r"\n{2,}", norm)
    cues = []
    for bi, blk in enumerate(blocks, 1):
        lines = blk.split("\n")
        if len(lines) < 3:
            raise ValueError(f"Malformed SRT block #{bi}: {blk!r}")
        idx_str = lines[0].strip()
        if not idx_str.isdigit():
            raise ValueError(f"Block #{bi} missing numeric index: {idx_str!r}")
        m = TC_RE.match(lines[1].strip())
        if not m:
            raise ValueError(f"Block #{bi} invalid timecode line: {lines[1]!r}")
        start_ms = tc_to_ms(m.group(1), m.group(2), m.group(3), m.group(4))
        end_ms = tc_to_ms(m.group(5), m.group(6), m.group(7), m.group(8))
        raw_body = "\n".join(lines[2:])
        clean_body = TAG_RE.sub("", raw_body)
        if not clean_body.strip():
            raise ValueError(f"Block #{bi} has empty subtitle text")
        cues.append({
            "orig_index": int(idx_str),
            "start_ms": start_ms,
            "end_ms": end_ms,
            "text": clean_body,
        })
    return cues


def validate_cue_rules(index: int, text: str, max_chars: int, single_line: bool, *, lang: str = "my") -> dict:
    if single_line and ("\n" in text or "\r" in text):
        raise ValueError(f"Cue #{index}: must be single-line, found newline in {text!r}")
    res = validate_burmese_cue(text, max_chars=max_chars, lang=lang)
    lstrip_txt = text.lstrip()
    if lstrip_txt and lstrip_txt[0] in "၊။,.:;!?)]}":
        res["errors"].append(f"starts with closing punctuation: {text!r}")
        res["ok"] = False
    if res["errors"]:
        raise ValueError(f"Cue #{index}: " + "; ".join(res["errors"]) + f": {text!r}")
    return res


def _read_fps_from_json(path: Path) -> int | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    raw = data.get("fps")
    if raw is None and isinstance(data.get("clips"), list) and data["clips"]:
        raw = data["clips"][0].get("fps")
    if raw is None:
        return None
    try:
        val = int(round(float(raw)))
    except (TypeError, ValueError):
        return None
    return val if 12 <= val <= 120 else None


def resolve_fps_from_project(
    input_srt: Path,
    out_dir: Path,
    *,
    explicit_fps: int | None = None,
    keeps_path: Path | None = None,
    clips_path: Path | None = None,
) -> tuple[int, str]:
    """Resolve timeline FPS: explicit > --clips > --keeps > sibling a2_meta/clips/keeps > 30."""
    if explicit_fps is not None:
        val = int(explicit_fps)
        if not (12 <= val <= 120):
            raise ValueError(f"Invalid --fps {val}; expected integer in [12, 120]")
        return val, "explicit"

    explicit_sources: list[tuple[Path, str]] = []
    if clips_path is not None:
        cp = Path(clips_path)
        if not cp.is_file():
            raise FileNotFoundError(f"--clips file not found: {cp}")
        explicit_sources.append((cp, f"clips:{cp.name}"))
    if keeps_path is not None:
        kp = Path(keeps_path)
        if not kp.is_file():
            raise FileNotFoundError(f"--keeps file not found: {kp}")
        explicit_sources.append((kp, f"keeps:{kp.name}"))
    for src_p, label in explicit_sources:
        v = _read_fps_from_json(src_p)
        if v is not None:
            return v, label

    out_p = Path(out_dir).resolve()
    in_p = Path(input_srt).resolve()
    probe_candidates = [
        (out_p / "a2_meta.json", "a2_meta.json"),
        (in_p.parent / "a2_meta.json", "a2_meta.json"),
        (out_p.parent / "01_A粗剪" / "clips.json", "01_A粗剪/clips.json"),
        (in_p.parent.parent / "01_A粗剪" / "clips.json", "01_A粗剪/clips.json"),
        (out_p.parent / "01_A粗剪" / "keeps.json", "01_A粗剪/keeps.json"),
        (in_p.parent.parent / "01_A粗剪" / "keeps.json", "01_A粗剪/keeps.json"),
    ]
    seen: set[Path] = set()
    for cand, label in probe_candidates:
        if cand in seen:
            continue
        seen.add(cand)
        v = _read_fps_from_json(cand)
        if v is not None:
            return v, label

    return 30, "default"


def lock_srt(
    input_srt: Path,
    out_dir: Path,
    fps: int | None = None,
    max_chars: int | None = None,
    single_line: bool = True,
    audio_dur_sec: float | None = None,
    *,
    keeps_path: Path | None = None,
    clips_path: Path | None = None,
    lang: str = "my",
) -> dict:
    eff_lang = normalize_linebreak_lang(lang)
    eff_max_chars = default_max_codepoints_for_lang(eff_lang) if max_chars is None else int(max_chars)
    eff_fps, fps_source = resolve_fps_from_project(
        input_srt,
        out_dir,
        explicit_fps=fps,
        keeps_path=keeps_path,
        clips_path=clips_path,
    )
    raw_bytes = input_srt.read_bytes()
    raw_text = raw_bytes.decode("utf-8")
    cues = parse_srt(raw_text)

    offset_ms = 0
    if cues[0]["start_ms"] >= 3600000:
        offset_ms = 3600000

    locked_cues = []
    warnings = []
    exempt_cues = []
    prev_end = 0
    for i, c in enumerate(cues, 1):
        s_ms = c["start_ms"] - offset_ms
        e_ms = c["end_ms"] - offset_ms
        if s_ms < 0 or e_ms <= s_ms:
            raise ValueError(f"Cue #{i}: invalid interval after offset [{s_ms}ms, {e_ms}ms]")
        if i > 1 and s_ms < prev_end - 1:
            raise ValueError(f"Cue #{i}: overlaps previous cue ({s_ms}ms < {prev_end}ms)")
        prev_end = e_ms
        text = c["text"]
        res = validate_cue_rules(i, text, max_chars=eff_max_chars, single_line=single_line, lang=eff_lang)
        if res["exempt"]:
            exempt_cues.append({
                "index": i,
                "char_len": len(text),
                "note": res["infos"][0] if res["infos"] else "长单词豁免",
            })
        for w in res["warnings"]:
            warnings.append(f"Cue #{i}: {w}")
        s_tc = ms_to_tc(s_ms)
        e_tc = ms_to_tc(e_ms)
        locked_cues.append({
            "index": i,
            "start_ms": s_ms,
            "end_ms": e_ms,
            "start_sec": round(s_ms / 1000.0, 3),
            "end_sec": round(e_ms / 1000.0, 3),
            "start_f": qframe(s_ms, eff_fps),
            "end_f": qframe(e_ms, eff_fps),
            "start_tc": s_tc,
            "end_tc": e_tc,
            "text": text,
            "char_len": len(text),
            "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        })

    if audio_dur_sec is not None and locked_cues[-1]["end_sec"] > audio_dur_sec + 0.5:
        warnings.append(
            f"Last cue ends at {locked_cues[-1]['end_sec']}s > audio_dur_sec {audio_dur_sec}s"
        )

    srt_lines = [
        f"{c['index']}\r\n{c['start_tc']} --> {c['end_tc']}\r\n{c['text'].replace(chr(10), chr(13)+chr(10))}\r\n\r\n"
        for c in locked_cues
    ]
    locked_bytes = ("\ufeff" + "".join(srt_lines)).encode("utf-8")
    file_sha256 = hashlib.sha256(locked_bytes).hexdigest()

    out_dir.mkdir(parents=True, exist_ok=True)
    locked_srt_path = out_dir / "SRT_LOCKED.srt"
    locked_srt_path.write_bytes(locked_bytes)

    manifest = {
        "schema_version": "2.0",
        "locked_at": datetime.now(timezone.utc).isoformat(),
        "source_file": str(input_srt),
        "fps": eff_fps,
        "fps_source": fps_source,
        "lang": eff_lang,
        "max_chars": eff_max_chars,
        "single_line": single_line,
        "offset_removed_ms": offset_ms,
        "cue_count": len(locked_cues),
        "max_cue_char_len": max(c["char_len"] for c in locked_cues),
        "exempt_cues": exempt_cues,
        "total_duration_sec": locked_cues[-1]["end_sec"],
        "total_frames_hint": locked_cues[-1]["end_f"],
        "warnings": warnings,
        "file_sha256": file_sha256,
        "cues": locked_cues,
    }
    lock_manifest_path = out_dir / "SRT_LOCKED.sha256"
    lock_manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Lock human-verified SRT (zero character changes)")
    ap.add_argument("input_srt", help="Path to human-verified .srt file")
    ap.add_argument("out_dir", help="Output directory for SRT_LOCKED.srt and SRT_LOCKED.sha256")
    ap.add_argument("--fps", type=int, default=None, help="Timeline FPS for frame hint (default: auto-read from --clips/--keeps/a2_meta/01_A粗剪, fallback 30)")
    ap.add_argument("--keeps", default=None, help="Optional keeps.json path for auto-reading timeline FPS")
    ap.add_argument("--clips", default=None, help="Optional clips.json path for auto-reading timeline FPS")
    ap.add_argument("--lang", default=os.environ.get("REELS_LANG", "my"), help="Language code: my (default) or tl")
    ap.add_argument("--max-chars", type=int, default=None, help="Max code points per line (0 disables; default 23 for my, 32 for tl)")
    ap.add_argument("--allow-multiline", action="store_true", help="Disable single-line check")
    ap.add_argument("--audio-dur-sec", type=float, default=None, help="Optional reference audio duration")
    args = ap.parse_args(argv)

    in_path = Path(args.input_srt)
    out_dir = Path(args.out_dir)
    if not in_path.exists():
        print(f"FAIL: input_srt not found: {in_path}", file=sys.stderr)
        return 2

    manifest = lock_srt(
        in_path, out_dir, fps=args.fps, max_chars=args.max_chars,
        single_line=not args.allow_multiline, audio_dur_sec=args.audio_dur_sec,
        keeps_path=Path(args.keeps) if args.keeps else None,
        clips_path=Path(args.clips) if args.clips else None,
        lang=args.lang,
    )
    print(
        f"LOCKED PASS: cues={manifest['cue_count']}, fps={manifest['fps']} ({manifest['fps_source']}), "
        f"max_len={manifest['max_cue_char_len']}/{manifest['max_chars']}, "
        f"offset_removed={manifest['offset_removed_ms']}ms, "
        f"sha256={manifest['file_sha256'][:16]}... -> {out_dir / 'SRT_LOCKED.srt'}"
    )
    if manifest["exempt_cues"]:
        exempt_desc = ", ".join(f"#{c['index']}({c['char_len']})" for c in manifest["exempt_cues"])
        print(f"INFO 长单词豁免 ({len(manifest['exempt_cues'])} 条): {exempt_desc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
