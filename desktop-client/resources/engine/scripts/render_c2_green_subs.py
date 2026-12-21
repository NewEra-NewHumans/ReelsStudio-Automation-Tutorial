#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""C2 green-screen subtitle renderer: delegates 100% to official render_engine via render_subs.py.

NO PIL subtitle drawing allowed (zero E3 tofu boxes, zero re-segmentation).
Reads main_s_code from srt_master.json and enforces render_cues.json == SRT_LOCKED.sha256.
"""
import argparse
import json
from pathlib import Path

from render_subs import render_subtitles


def render_c2_green(
    *,
    locked_sha: str | Path,
    master_path: str | Path,
    keeps_path: str | Path,
    out_mp4: str | Path,
    code: str = "",
    base_url: str = "",
    offline: bool = False,
    fps: int = 0,
    width: int = 0,
    height: int = 0,
    lang: str = "",
) -> dict:
    sha_p = Path(locked_sha).resolve()
    master = json.loads(Path(master_path).read_text(encoding="utf-8"))
    s_code = (code or master.get("main_s_code") or "").strip()
    if not s_code:
        raise ValueError(f"Missing main_s_code in {master_path} and no --code override provided")

    eff_width = int(width) if int(width or 0) > 0 else int(master.get("width") or 1080)
    eff_height = int(height) if int(height or 0) > 0 else int(master.get("height") or 1920)

    return render_subtitles(
        code=s_code,
        out_mp4=out_mp4,
        locked_sha=sha_p,
        srt_path=sha_p.parent / "SRT_LOCKED.srt",
        mode="green",
        keeps_path=keeps_path,
        fps=fps or None,
        width=eff_width,
        height=eff_height,
        base_url=base_url or None,
        offline=offline,
        lang=lang,
        cues_json=master_path,
    )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="C2 green-screen subtitle renderer (wraps scripts/render_subs.py)")
    ap.add_argument("--locked-sha", required=True, help="Path to 03_人工核对/SRT_LOCKED.sha256")
    ap.add_argument("--master", required=True, help="Path to 04_B语义/srt_master.json")
    ap.add_argument("--keeps", required=True, help="Path to 01_A粗剪/keeps.json")
    ap.add_argument("--out", required=True, help="Output 05_C素材/绿背字幕/subs_green.mp4 path")
    ap.add_argument("--code", default="", help="Optional S-code override (default: master main_s_code)")
    ap.add_argument("--base-url", default="", help="Optional studio cloud base URL")
    ap.add_argument("--lang", default="", help="Language code (my / tl)")
    ap.add_argument("--offline", action="store_true", help="Force bundled offline render_engine styles & fonts")
    ap.add_argument("--fps", type=int, default=0, help="Optional FPS override")
    ap.add_argument("--width", type=int, default=0, help="Optional output width (default: from srt_master.json or 1080)")
    ap.add_argument("--height", type=int, default=0, help="Optional output height (default: from srt_master.json or 1920)")
    args = ap.parse_args(argv)

    res = render_c2_green(
        locked_sha=args.locked_sha,
        master_path=args.master,
        keeps_path=args.keeps,
        out_mp4=args.out,
        code=args.code,
        base_url=args.base_url,
        offline=args.offline,
        fps=args.fps,
        width=args.width,
        height=args.height,
        lang=args.lang,
    )
    print(
        f"C2_RENDER_PASS: code={res['code']} cues={res['cues']} "
        f"frames={res['actual_frames']} render_cues_verified=PASS -> {res['out']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
