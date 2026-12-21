#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Verify that SRT_LOCKED.srt and downstream SRT/JSON artifacts remain 100% locked."""
import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

from srt_lock import parse_srt, ms_to_tc, validate_cue_rules


def verify_against_lock(locked_dir: Path, target_path: Path | None = None,
                        max_chars: int | None = None, *, lang: str | None = None) -> tuple[bool, list[str]]:
    errors: list[str] = []
    srt_path = locked_dir / "SRT_LOCKED.srt"
    manifest_path = locked_dir / "SRT_LOCKED.sha256"

    if not srt_path.exists() or not manifest_path.exists():
        return False, [f"Missing SRT_LOCKED.srt or SRT_LOCKED.sha256 in {locked_dir}"]

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    actual_sha = hashlib.sha256(srt_path.read_bytes()).hexdigest()
    if actual_sha != manifest.get("file_sha256"):
        errors.append(f"SRT_LOCKED.srt SHA-256 mismatch: {actual_sha} != {manifest.get('file_sha256')}")

    eff_lang = str(lang or manifest.get("lang") or os.environ.get("REELS_LANG") or "my").strip() or "my"
    eff_max = manifest.get("max_chars", 29) if max_chars is None else max_chars
    eff_single = manifest.get("single_line", True)

    locked_cues = manifest.get("cues", [])
    for lc in locked_cues:
        try:
            validate_cue_rules(lc["index"], lc["text"], max_chars=eff_max, single_line=eff_single, lang=eff_lang)
        except ValueError as ex:
            errors.append(str(ex))

    if target_path is None:
        return len(errors) == 0, errors

    if not target_path.exists():
        return False, [f"Target file not found: {target_path}"]

    suffix = target_path.suffix.lower()
    if suffix == ".srt":
        parsed = parse_srt(target_path.read_bytes().decode("utf-8"))
        if len(parsed) != len(locked_cues):
            errors.append(f"Cue count mismatch: {len(parsed)} != {len(locked_cues)}")
            return False, errors
        for lc, pc in zip(locked_cues, parsed):
            if pc["text"] != lc["text"]:
                errors.append(f"Cue #{lc['index']} text modified: {pc['text']!r} != {lc['text']!r}")
            s_tc = ms_to_tc(pc["start_ms"])
            e_tc = ms_to_tc(pc["end_ms"])
            if s_tc != lc["start_tc"] or e_tc != lc["end_tc"]:
                errors.append(
                    f"Cue #{lc['index']} timestamp modified: "
                    f"{s_tc}-->{e_tc} != {lc['start_tc']}-->{lc['end_tc']}"
                )
    elif suffix == ".json":
        data = json.loads(target_path.read_text(encoding="utf-8"))
        if data.get("srt_sha256") != manifest.get("file_sha256"):
            errors.append(
                f"{target_path.name} srt_sha256 mismatch: "
                f"{data.get('srt_sha256')} != {manifest.get('file_sha256')}"
            )
        if isinstance(data.get("cues"), list) and data["cues"]:
            if len(data["cues"]) != len(locked_cues):
                errors.append(f"{target_path.name} cue count mismatch: {len(data['cues'])} != {len(locked_cues)}")
            else:
                for lc, dc in zip(locked_cues, data["cues"]):
                    if "text" in dc and dc["text"] != lc["text"]:
                        errors.append(f"Cue #{lc['index']} text mismatch in {target_path.name}")
                    if "start_tc" in dc and dc["start_tc"] != lc["start_tc"]:
                        errors.append(f"Cue #{lc['index']} start_tc mismatch in {target_path.name}")
                    if "end_tc" in dc and dc["end_tc"] != lc["end_tc"]:
                        errors.append(f"Cue #{lc['index']} end_tc mismatch in {target_path.name}")
    else:
        errors.append(f"Unsupported target type: {target_path}")

    return len(errors) == 0, errors


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Verify locked SRT integrity and downstream artifacts")
    ap.add_argument("locked_dir", help="Directory containing SRT_LOCKED.srt and SRT_LOCKED.sha256")
    ap.add_argument("target", nargs="?", default=None, help="Optional downstream .srt or .json file to verify")
    ap.add_argument("--max-chars", type=int, default=None, help="Override max chars check (0 disables)")
    args = ap.parse_args(argv)

    ok, errs = verify_against_lock(
        Path(args.locked_dir),
        Path(args.target) if args.target else None,
        max_chars=args.max_chars,
    )
    if ok:
        target_label = args.target if args.target else "SRT_LOCKED"
        print(f"VERIFY_LOCK PASS: {target_label}")
        return 0
    for e in errs:
        print(f"FAIL: {e}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
