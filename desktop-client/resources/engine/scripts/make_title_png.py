#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Render a 1080x1920 transparent Burmese title PNG in the top safe zone (A11).

Uses `mm_text_render` (with zero Zawgyi fonts, SFNT cmap routing, whole-run Myanmar shaping,
and color emoji tiles) and imports PIL lazily so stdlib `--help` / syntax checks succeed
even without Pillow installed.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
WF_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from burmese_linebreak import split_burmese_paragraph_to_atoms  # noqa: E402
import mm_text_render as mm  # noqa: E402


def parse_hex_rgba(raw: str, default_alpha: int = 255) -> tuple[int, int, int, int]:
    s = str(raw or "").strip().lstrip("#")
    if len(s) == 6:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), default_alpha)
    if len(s) == 8:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), int(s[6:8], 16))
    raise ValueError(f"Invalid hex color {raw!r}; expected #RRGGBB or #RRGGBBAA")


def _wrap_text_lines(
    text: str,
    main_font: Path,
    fb_font: Path,
    font_size: int,
    max_width: int,
) -> tuple[list[str], int]:
    """Wrap text along legal Burmese atom boundaries and scale down only if a single atom overflows."""
    raw_paras = [ln.strip() for ln in str(text or "").replace("\r\n", "\n").split("\n") if ln.strip()]
    if not raw_paras:
        return [], font_size

    eff_size = max(18, int(font_size))
    lines: list[str] = []

    for para in raw_paras:
        w_full = mm.measure(None, para, main_font, fb_font, eff_size)
        if w_full <= max_width:
            lines.append(para)
            continue

        atoms = split_burmese_paragraph_to_atoms(para)
        if not atoms:
            lines.append(para)
            continue

        cur = ""
        for atom in atoms:
            cand = f"{cur}{atom}" if cur else atom
            if cur and mm.measure(None, cand.rstrip(), main_font, fb_font, eff_size) > max_width:
                lines.append(cur.rstrip())
                cur = atom.lstrip()
            else:
                cur = cand
        if cur.strip():
            lines.append(cur.rstrip())

    # If any individual wrapped line still exceeds max_width (e.g. long unbreakable token), shrink cleanly
    widest = max(mm.measure(None, ln, main_font, fb_font, eff_size) for ln in lines)
    if widest > max_width and widest > 0:
        eff_size = max(22, int(eff_size * (max_width / widest) * 0.96))

    return lines, eff_size


def render_title_png(
    *,
    text: str,
    out_png: str | Path,
    subtitle: str = "",
    font_size: int = 60,
    top_y: int = 260,
    preset: str = "sans_bold",
    width: int = 1080,
    height: int = 1920,
    color: str = "#FFECAA",
    subtitle_color: str = "#FFFFFF",
    subtitle_size: int = 0,
    stroke_color: str = "#200E00",
    stroke_width: int = 5,
    box: bool = True,
    wf_root: Path | None = None,
) -> dict:
    """Render a transparent 1080x1920 RGBA title PNG using mm_text_render (lazy PIL import)."""
    clean_text = str(text or "").strip()
    if not clean_text:
        raise ValueError("--text must be non-empty")

    from PIL import Image, ImageDraw

    root = (wf_root or WF_ROOT).resolve()
    bundles = mm.resolve_fonts(preset, wf_root=root)
    main_font = bundles["main"]
    fb_font = bundles["fallback"]
    emoji_font = bundles["emoji"]

    pad_x = 56
    pad_y = 34
    max_box_w = max(240, int(width) - 120)
    max_text_w = max(200, max_box_w - (pad_x * 2 if box else 20))

    main_lines, eff_main_size = _wrap_text_lines(clean_text, main_font, fb_font, int(font_size), max_text_w)
    sub_text = str(subtitle or "").strip()
    target_sub_size = int(subtitle_size) if int(subtitle_size) > 0 else max(26, int(round(eff_main_size * 0.66)))
    sub_lines, eff_sub_size = (
        _wrap_text_lines(sub_text, main_font, fb_font, target_sub_size, max_text_w)
        if sub_text
        else ([], target_sub_size)
    )

    main_line_h = int(round(eff_main_size * 1.48))
    sub_line_h = int(round(eff_sub_size * 1.44))
    sub_gap = 18 if sub_lines else 0
    content_h = len(main_lines) * main_line_h + sub_gap + len(sub_lines) * sub_line_h

    box_top = max(20, min(int(height) - content_h - pad_y * 2 - 20, int(top_y)))
    box_bottom = box_top + content_h + (pad_y * 2 if box else 0)

    all_widths = [mm.measure(None, ln, main_font, fb_font, eff_main_size) for ln in main_lines] + [
        mm.measure(None, ln, main_font, fb_font, eff_sub_size) for ln in sub_lines
    ]
    widest = max(all_widths) if all_widths else 300.0
    box_w = min(max_box_w, max(420, int(round(widest + pad_x * 2))))
    x0 = (int(width) - box_w) // 2
    x1 = x0 + box_w

    img = Image.new("RGBA", (int(width), int(height)), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    if box:
        draw.rounded_rectangle(
            [x0, box_top, x1, box_bottom],
            radius=28,
            fill=(18, 22, 34, 182),
            outline=(255, 214, 102, 225),
            width=4,
        )

    main_rgba = parse_hex_rgba(color, 255)
    sub_rgba = parse_hex_rgba(subtitle_color, 245)
    stroke_rgba = parse_hex_rgba(stroke_color, 240)
    cx = int(width) // 2
    cur_y = box_top + (pad_y if box else 0)

    for ln in main_lines:
        cy = cur_y + main_line_h / 2.0
        mm.draw_mixed(
            img,
            (cx, cy),
            ln,
            main_font,
            fb_font,
            eff_main_size,
            main_rgba,
            align="center",
            anchor="lm",
            stroke_width=max(0, int(stroke_width)),
            stroke_fill=stroke_rgba,
            emoji_font=emoji_font,
        )
        cur_y += main_line_h

    if sub_lines:
        cur_y += sub_gap
        for ln in sub_lines:
            cy = cur_y + sub_line_h / 2.0
            mm.draw_mixed(
                img,
                (cx, cy),
                ln,
                main_font,
                fb_font,
                eff_sub_size,
                sub_rgba,
                align="center",
                anchor="lm",
                stroke_width=max(0, int(stroke_width) - 1),
                stroke_fill=stroke_rgba,
                emoji_font=emoji_font,
            )
            cur_y += sub_line_h

    out_p = Path(out_png).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_p, format="PNG")
    if not out_p.is_file() or out_p.stat().st_size == 0:
        raise RuntimeError(f"Failed writing title PNG: {out_p}")

    return {
        "ok": True,
        "out": str(out_p),
        "width": int(width),
        "height": int(height),
        "top_y": box_top,
        "font_size": eff_main_size,
        "subtitle_size": eff_sub_size if sub_lines else 0,
        "lines": main_lines,
        "subtitle_lines": sub_lines,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="[DEPRECATED: top title permanently disabled] Render transparent Burmese title PNG via mm_text_render (A11)"
    )
    ap.add_argument("--text", required=True, help="Main Burmese/mixed-script title text (supports \\n)")
    ap.add_argument("--subtitle", default="", help="Optional secondary subtitle text below main title")
    ap.add_argument("--out", required=True, help="Output transparent RGBA PNG path")
    ap.add_argument("--font-size", type=int, default=60, help="Main title font size in px (default: 60)")
    ap.add_argument("--top-y", type=int, default=260, help="Top Y offset in 1080x1920 frame (default: 260)")
    ap.add_argument(
        "--preset",
        choices=("sans_bold", "sans_extrabold", "serif", "serif_bold"),
        default="sans_bold",
        help="Font preset from mm_text_render (default: sans_bold)",
    )
    ap.add_argument("--color", default="#FFECAA", help="Main text hex color (default: #FFECAA)")
    ap.add_argument("--subtitle-color", default="#FFFFFF", help="Subtitle hex color (default: #FFFFFF)")
    ap.add_argument("--subtitle-size", type=int, default=0, help="Optional subtitle font size (default: 0.66x main)")
    ap.add_argument("--stroke-color", default="#200E00", help="Stroke hex color (default: #200E00)")
    ap.add_argument("--stroke-width", type=int, default=5, help="Stroke width in px (default: 5)")
    ap.add_argument("--no-box", action="store_true", help="Disable translucent rounded backdrop card")
    ap.add_argument("--width", type=int, default=1080, help="Canvas width (default: 1080)")
    ap.add_argument("--height", type=int, default=1920, help="Canvas height (default: 1920)")
    ap.add_argument("--wf-root", default="", help="Optional workflow root override for font lookup")
    args = ap.parse_args(argv)

    print(
        "WARNING: make_title_png.py is DEPRECATED — top title overlay is permanently disabled in v2.3.0+. "
        "Do not generate or attach title.png to video timelines.",
        file=sys.stderr,
    )

    res = render_title_png(
        text=args.text,
        out_png=args.out,
        subtitle=args.subtitle,
        font_size=args.font_size,
        top_y=args.top_y,
        preset=args.preset,
        width=args.width,
        height=args.height,
        color=args.color,
        subtitle_color=args.subtitle_color,
        subtitle_size=args.subtitle_size,
        stroke_color=args.stroke_color,
        stroke_width=args.stroke_width,
        box=not args.no_box,
        wf_root=Path(args.wf_root) if args.wf_root else None,
    )
    print(
        f"MAKE_TITLE_PNG_PASS: size={res['width']}x{res['height']} top_y={res['top_y']} "
        f"font_size={res['font_size']} lines={len(res['lines'])} -> {res['out']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
