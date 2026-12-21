#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Shared Burmese/mixed-script PIL text rendering utilities (cross-platform Windows/Linux).

Eliminates duplicated `runs_of` / font-routing / emoji-tile logic across C1, C2, C3, and
oral-broadcast scripts:
- Zero Zawgyi fonts (blacklist gate).
- Whole-run Burmese rendering (`runs_of`) with pure-Python TTF/OTF cmap routing (never
  splitting Myanmar combining marks from their base consonants; zero `.notdef` boxes).
- Cross-platform font lookup reading `assets_catalog/fonts_config.json` + OS font dirs.
- Unified `measure()`, `emoji_tile()`, and `draw_mixed()` supporting alignment, anchors,
  strokes, keyword highlight colors, and color emoji compositing.
"""
import argparse
import json
import os
import re
import struct
import sys
from pathlib import Path

WF_ROOT = Path(__file__).resolve().parent.parent
BURMESE_FONT_BLACKLIST_RE = re.compile(r"padauk-zawgyi|zawgyi|^ayar|^retper", re.I)
MYANMAR_COMBINING_RE = re.compile(
    r"[\u102B-\u103E\u1056-\u1059\u105E-\u1060\u1062-\u1064\u1067-\u106D"
    r"\u1071-\u1074\u1082-\u108D\u108F\u109A-\u109D\uAA70\uAA7B-\uAA7D]"
)
FB_PUNCT_CHARS = set("\"'“”‘’:;()[]{}<>,-–—!?0123456789")

DEFAULT_FONT_CONFIG = {
    "relative_search_dirs": [
        "render_engine/fonts",
        "assets_catalog/fonts",
        "外部素材库/fonts",
        "../Reels工作室_网站源码与字幕样式库/public/r2/fonts",
        "../3套流程打包/Muse_自动剪辑_终版交付包/Muse_自动剪辑_部署总包/04_assets/fonts",
        "../Muse协同资料包_mmreels-studio/02_Muse无损渲染执行引擎/fonts",
    ],
    "roles": {
        "myanmar_sans_bold": [
            "NotoSansMyanmar-Bold.ttf",
            "NotoSansMyanmarUI-Bold.ttf",
            "NotoSansMyanmar-ExtraBold.ttf",
            "Padauk-Bold.ttf",
            "PadaukBook-Bold.ttf",
            "mmrtextb.ttf",
            "mmrtext.ttf",
        ],
        "myanmar_sans_extrabold": [
            "NotoSansMyanmar-ExtraBold.ttf",
            "NotoSansMyanmarUI-ExtraBold.ttf",
            "NotoSansMyanmar-Black.ttf",
            "NotoSansMyanmar-Bold.ttf",
            "NotoSansMyanmarUI-Bold.ttf",
            "mmrtextb.ttf",
        ],
        "myanmar_serif": [
            "NotoSerifMyanmar-Regular.ttf",
            "NotoSerifMyanmar-Bold.ttf",
            "NotoSansMyanmar-Regular.ttf",
            "mmrtext.ttf",
        ],
        "myanmar_serif_bold": [
            "NotoSerifMyanmar-Bold.ttf",
            "NotoSerifMyanmar-ExtraBold.ttf",
            "NotoSansMyanmar-Bold.ttf",
            "mmrtextb.ttf",
        ],
        "fallback_sans_bold": ["DejaVuSans-Bold.ttf", "NotoSans-Bold.ttf", "segoeuib.ttf", "arialbd.ttf"],
        "fallback_serif": ["DejaVuSerif.ttf", "NotoSerif-Regular.ttf", "segoeui.ttf", "arial.ttf"],
        "fallback_serif_bold": ["DejaVuSerif-Bold.ttf", "NotoSerif-Bold.ttf", "segoeuib.ttf", "arialbd.ttf"],
        "emoji": ["NotoColorEmoji.ttf", "seguiemj.ttf", "Apple Color Emoji.ttc"],
    },
}

PRESET_ROLES = {
    "sans_bold": ("myanmar_sans_bold", "fallback_sans_bold"),
    "sans_extrabold": ("myanmar_sans_extrabold", "fallback_sans_bold"),
    "serif": ("myanmar_serif", "fallback_serif"),
    "serif_bold": ("myanmar_serif_bold", "fallback_serif_bold"),
}

_FONT_CACHE: dict[tuple[str, int], object] = {}
_CMAP_CACHE: dict[str, frozenset[int]] = {}
_DIR_INDEX_CACHE: dict[tuple[str, ...], dict[str, Path]] = {}
_EMOJI_TILE_CACHE: dict[tuple[str, int, str], object] = {}
_PROBE_DRAW: object = None


def _require_pil():
    from PIL import Image, ImageDraw, ImageFont

    return Image, ImageDraw, ImageFont


def _get_probe_draw():
    global _PROBE_DRAW
    if _PROBE_DRAW is None:
        Image, ImageDraw, _ = _require_pil()
        _PROBE_DRAW = ImageDraw.Draw(Image.new("RGBA", (16, 16)))
    return _PROBE_DRAW


def load_font_config(wf_root: Path | None = None) -> dict:
    root = (wf_root or WF_ROOT).resolve()
    cfg_path = root / "assets_catalog" / "fonts_config.json"
    if cfg_path.is_file():
        return json.loads(cfg_path.read_text(encoding="utf-8"))
    return DEFAULT_FONT_CONFIG


def _system_font_dirs(wf_root: Path | None = None) -> list[Path]:
    root = (wf_root or WF_ROOT).resolve()
    cfg = load_font_config(root)
    dirs: list[Path] = []

    for env_key in ("MM_FONT_DIR", "REELS_FONT_DIR"):
        raw_env = os.environ.get(env_key, "").strip()
        if raw_env:
            for seg in raw_env.split(os.pathsep):
                if seg.strip():
                    dirs.append(Path(seg.strip()))

    for rel in cfg.get("relative_search_dirs", []):
        dirs.append((root / rel).resolve())

    if sys.platform.startswith("win"):
        win_dir = Path(os.environ.get("WINDIR", r"C:\Windows"))
        dirs.append(win_dir / "Fonts")
        local_app = os.environ.get("LOCALAPPDATA", "")
        if local_app:
            dirs.append(Path(local_app) / "Microsoft" / "Windows" / "Fonts")
    elif sys.platform == "darwin":
        dirs.extend([
            Path("/System/Library/Fonts"),
            Path("/Library/Fonts"),
            Path.home() / "Library" / "Fonts",
        ])
    else:
        dirs.extend([
            Path("/usr/share/fonts"),
            Path("/usr/local/share/fonts"),
            Path.home() / ".local" / "share" / "fonts",
            Path.home() / ".fonts",
        ])

    seen: set[str] = set()
    unique_dirs: list[Path] = []
    for d in dirs:
        try:
            resolved = str(d.resolve())
        except OSError:
            resolved = str(d)
        if resolved not in seen and d.is_dir():
            seen.add(resolved)
            unique_dirs.append(d)
    return unique_dirs


def _index_font_dirs(dirs: list[Path]) -> dict[str, Path]:
    key = tuple(str(d) for d in dirs)
    cached = _DIR_INDEX_CACHE.get(key)
    if cached is not None:
        return cached
    index: dict[str, Path] = {}
    for d in dirs:
        try:
            for p in d.rglob("*"):
                if p.suffix.lower() in (".ttf", ".otf", ".ttc") and p.is_file():
                    low = p.name.lower()
                    if low not in index:
                        index[low] = p
        except OSError:
            continue
    _DIR_INDEX_CACHE[key] = index
    return index


def resolve_font(
    role: str,
    override: str | Path | None = None,
    wf_root: Path | None = None,
    required: bool = True,
) -> Path | None:
    """Resolve a font role cleanly across Windows/Linux/macOS with Zawgyi blacklist gate."""
    is_myanmar_role = role.startswith("myanmar_")
    if override:
        ov_path = Path(override)
        if ov_path.is_file():
            if is_myanmar_role and BURMESE_FONT_BLACKLIST_RE.search(ov_path.stem):
                raise ValueError(f"Blocked blacklisted Zawgyi font for {role}: {ov_path}")
            return ov_path.resolve()

    root = (wf_root or WF_ROOT).resolve()
    cfg = load_font_config(root)
    candidates = cfg.get("roles", {}).get(role) or DEFAULT_FONT_CONFIG["roles"].get(role, [])
    if not candidates:
        if required:
            raise ValueError(f"Unknown font role: {role}")
        return None

    dirs = _system_font_dirs(root)
    idx = _index_font_dirs(dirs)
    for name in candidates:
        hit = idx.get(name.lower())
        if hit and hit.is_file():
            if is_myanmar_role and BURMESE_FONT_BLACKLIST_RE.search(hit.stem):
                continue
            return hit.resolve()

    if required:
        searched = ", ".join(str(d) for d in dirs[:6])
        raise FileNotFoundError(
            f"Could not find font for role '{role}' (tried {candidates}; searched: {searched})"
        )
    return None


def resolve_fonts(preset: str = "sans_bold", wf_root: Path | None = None) -> dict[str, Path | None]:
    """Return {'main': Path, 'fallback': Path, 'emoji': Path | None} for a named style preset."""
    if preset not in PRESET_ROLES:
        raise ValueError(f"Unknown font preset '{preset}'; valid: {sorted(PRESET_ROLES)}")
    main_role, fb_role = PRESET_ROLES[preset]
    return {
        "main": resolve_font(main_role, wf_root=wf_root, required=True),
        "fallback": resolve_font(fb_role, wf_root=wf_root, required=True),
        "emoji": resolve_font("emoji", wf_root=wf_root, required=False),
    }


def _parse_cmap_from_sfnt(raw: bytes) -> frozenset[int]:
    """Parse TTF/OTF/TTC binary cmap subtables (format 4 & format 12) without external packages."""
    if len(raw) < 12:
        return frozenset()
    sfnt_off = 0
    if raw[:4] == b"ttcf":
        if len(raw) < 16:
            return frozenset()
        num_fonts = struct.unpack_from(">I", raw, 8)[0]
        if num_fonts < 1:
            return frozenset()
        sfnt_off = struct.unpack_from(">I", raw, 12)[0]

    if len(raw) < sfnt_off + 12:
        return frozenset()
    num_tables = struct.unpack_from(">H", raw, sfnt_off + 4)[0]
    cmap_off = None
    for ti in range(num_tables):
        rec_off = sfnt_off + 12 + ti * 16
        if rec_off + 16 > len(raw):
            break
        tag = raw[rec_off : rec_off + 4]
        if tag == b"cmap":
            cmap_off = struct.unpack_from(">I", raw, rec_off + 8)[0]
            break
    if cmap_off is None or cmap_off + 4 > len(raw):
        return frozenset()

    num_subtables = struct.unpack_from(">H", raw, cmap_off + 2)[0]
    subtables: list[tuple[int, int, int, int]] = []
    priority_map = {
        (3, 10): 0,
        (0, 4): 1,
        (0, 6): 2,
        (3, 1): 3,
        (0, 3): 4,
        (0, 2): 5,
        (0, 1): 6,
        (0, 0): 7,
    }
    for si in range(num_subtables):
        rec = cmap_off + 4 + si * 8
        if rec + 8 > len(raw):
            break
        pid, eid, rel_off = struct.unpack_from(">HHI", raw, rec)
        prio = priority_map.get((pid, eid))
        if prio is not None:
            subtables.append((prio, pid, eid, cmap_off + rel_off))

    cps: set[int] = set()
    for _, _, _, sub_off in sorted(subtables):
        if sub_off + 4 > len(raw):
            continue
        fmt = struct.unpack_from(">H", raw, sub_off)[0]
        if fmt == 12 and sub_off + 16 <= len(raw):
            num_groups = struct.unpack_from(">I", raw, sub_off + 12)[0]
            for gi in range(num_groups):
                goff = sub_off + 16 + gi * 12
                if goff + 12 > len(raw):
                    break
                start_c, end_c, _ = struct.unpack_from(">III", raw, goff)
                for cp in range(start_c, min(end_c, 0x10FFFF) + 1):
                    cps.add(cp)
            if cps:
                break
        elif fmt == 4 and sub_off + 14 <= len(raw):
            seg_count_x2 = struct.unpack_from(">H", raw, sub_off + 6)[0]
            seg_count = seg_count_x2 // 2
            end_codes_off = sub_off + 14
            start_codes_off = end_codes_off + seg_count * 2 + 2
            id_delta_off = start_codes_off + seg_count * 2
            id_range_off = id_delta_off + seg_count * 2
            if id_range_off + seg_count * 2 > len(raw):
                continue
            for si in range(seg_count):
                end_c = struct.unpack_from(">H", raw, end_codes_off + si * 2)[0]
                start_c = struct.unpack_from(">H", raw, start_codes_off + si * 2)[0]
                delta = struct.unpack_from(">h", raw, id_delta_off + si * 2)[0]
                rng_off_pos = id_range_off + si * 2
                rng_off = struct.unpack_from(">H", raw, rng_off_pos)[0]
                if start_c == 0xFFFF and end_c == 0xFFFF:
                    continue
                for cp in range(start_c, end_c + 1):
                    if rng_off == 0:
                        gid = (cp + delta) & 0xFFFF
                    else:
                        glyph_ptr = rng_off_pos + rng_off + 2 * (cp - start_c)
                        if glyph_ptr + 2 > len(raw):
                            continue
                        raw_gid = struct.unpack_from(">H", raw, glyph_ptr)[0]
                        gid = ((raw_gid + delta) & 0xFFFF) if raw_gid != 0 else 0
                    if gid != 0:
                        cps.add(cp)
            if cps:
                break
    return frozenset(cps)


def get_cmap_codepoints(font_path: str | Path) -> frozenset[int]:
    """Return cached set of Unicode code points supported by a TrueType/OpenType font."""
    key = str(Path(font_path).resolve())
    cached = _CMAP_CACHE.get(key)
    if cached is not None:
        return cached
    try:
        raw = Path(key).read_bytes()
        cps = _parse_cmap_from_sfnt(raw)
        if not cps:
            cps = frozenset(set(range(0x1000, 0x10A0)) | set(range(0xAA60, 0xAA80)) | {0x20, 0xA0})
    except OSError:
        cps = frozenset(set(range(0x1000, 0x10A0)) | set(range(0xAA60, 0xAA80)) | {0x20, 0xA0})
    _CMAP_CACHE[key] = cps
    return cps


def get_font(font_path: str | Path, size: int):
    key = (str(Path(font_path)), int(size))
    if key not in _FONT_CACHE:
        _, _, ImageFont = _require_pil()
        _FONT_CACHE[key] = ImageFont.truetype(key[0], key[1])
    return _FONT_CACHE[key]


def is_emoji(ch: str) -> bool:
    cp = ord(ch)
    return cp > 0xFFFF or (0x2600 <= cp <= 0x27BF)


def runs_of(
    text: str,
    main_font: str | Path | None = None,
    keyword: str = "",
) -> list[tuple[str, bool, str]]:
    """Split text into contiguous shaped runs: [(run_text, is_keyword, kind), ...].

    kind is one of:
    - 'my': primary Burmese font (whitespace & Myanmar combining marks stay in 'my')
    - 'fb': fallback font for glyphs absent from main_font's cmap
    - 'emoji': discrete color emoji cluster (never merged across adjacent emojis)
    """
    if not text:
        return []
    if keyword and keyword in text:
        idx = text.index(keyword)
        spans = [(text[:idx], False), (keyword, True), (text[idx + len(keyword) :], False)]
    else:
        spans = [(text, False)]

    cmap = get_cmap_codepoints(main_font) if main_font else None
    out: list[tuple[str, bool, str]] = []

    for seg, is_kw in spans:
        if not seg:
            continue
        cur = ""
        cur_kind: str | None = None
        for ch in seg:
            if ch in ("\uFE0F", "\u200D") and cur_kind == "emoji":
                cur += ch
                continue
            if is_emoji(ch):
                if cur:
                    out.append((cur, is_kw, cur_kind or "my"))
                    cur = ""
                cur = ch
                cur_kind = "emoji"
                continue
            if cur_kind == "emoji":
                out.append((cur, is_kw, "emoji"))
                cur = ""
                cur_kind = None

            if MYANMAR_COMBINING_RE.match(ch) or ch.isspace():
                kind = "my"
            elif cmap is not None:
                kind = "fb" if (ord(ch) not in cmap) else "my"
            else:
                kind = "fb" if (ch in FB_PUNCT_CHARS) else "my"

            if cur_kind is None or cur_kind == kind:
                cur_kind = kind
                cur += ch
            else:
                out.append((cur, is_kw, cur_kind))
                cur = ch
                cur_kind = kind

        if cur:
            out.append((cur, is_kw, cur_kind or "my"))

    return out


def emoji_tile(ch: str, target_h: int, emoji_font: str | Path | None = None):
    """Render a transparent color RGBA emoji tile scaled cleanly to target_h."""
    target_h = max(1, int(target_h))
    ef_path = resolve_font("emoji", override=emoji_font, required=False)
    if ef_path is None:
        return None

    cache_key = (ch, target_h, str(ef_path))
    if cache_key in _EMOJI_TILE_CACHE:
        cached = _EMOJI_TILE_CACHE[cache_key]
        return cached.copy() if cached is not None else None

    Image, ImageDraw, ImageFont = _require_pil()
    ef = None
    for strike in (109, target_h, 72):
        try:
            ef = ImageFont.truetype(str(ef_path), strike)
            break
        except OSError:
            continue
    if ef is None:
        return None

    tile = Image.new("RGBA", (180, 180), (0, 0, 0, 0))
    td = ImageDraw.Draw(tile)
    try:
        td.text((16, 16), ch, font=ef, embedded_color=True)
    except (TypeError, OSError):
        td.text((16, 16), ch, font=ef, fill=(255, 255, 255, 255))

    bbox = tile.getbbox()
    if not bbox:
        _EMOJI_TILE_CACHE[cache_key] = None
        return None
    tile = tile.crop(bbox)
    w = max(1, int(round(tile.width * target_h / max(1, tile.height))))
    resized = tile.resize((w, target_h), Image.LANCZOS)
    _EMOJI_TILE_CACHE[cache_key] = resized
    return resized.copy()


def measure(
    draw,
    text: str,
    main_font: str | Path,
    fb_font: str | Path,
    size: int,
    *,
    keyword: str = "",
    emoji_scale: float = 1.0,
    runs: list[tuple[str, bool, str]] | None = None,
) -> float:
    """Measure pixel advance width of mixed Myanmar/fallback/emoji text."""
    d = draw if draw is not None else _get_probe_draw()
    run_list = runs if runs is not None else runs_of(text, main_font=main_font, keyword=keyword)
    total = 0.0
    for run_text, _, kind in run_list:
        if kind == "emoji":
            total += size * emoji_scale
        else:
            f = get_font(fb_font if kind == "fb" else main_font, size)
            total += d.textlength(run_text, font=f)
    return float(total)


def _composite_tile(base_img, tile, dest_x: int, dest_y: int) -> None:
    if base_img.mode == "RGBA" and dest_x >= 0 and dest_y >= 0:
        if dest_x + tile.width <= base_img.width and dest_y + tile.height <= base_img.height:
            base_img.alpha_composite(tile, dest=(dest_x, dest_y))
            return
    base_img.paste(tile, (dest_x, dest_y), tile)


def draw_mixed(
    target,
    pos: tuple[float, float],
    text: str,
    main_font: str | Path,
    fb_font: str | Path,
    size: int,
    fill=(255, 255, 255, 255),
    *,
    keyword: str = "",
    keyword_fill=(255, 213, 74, 255),
    align: str = "left",
    anchor: str = "la",
    stroke_width: int = 0,
    stroke_fill=(0, 0, 0, 255),
    emoji_font: str | Path | None = None,
    emoji_scale: float = 1.0,
    img=None,
) -> float:
    """Render mixed Myanmar/fallback/emoji text and return its total pixel width."""
    Image, ImageDraw, _ = _require_pil()
    if isinstance(target, Image.Image):
        base_img = target
        draw = ImageDraw.Draw(target)
    else:
        draw = target
        base_img = img if img is not None else getattr(draw, "_image", None)

    run_list = runs_of(text, main_font=main_font, keyword=keyword)
    total = measure(
        draw, text, main_font, fb_font, size,
        keyword=keyword, emoji_scale=emoji_scale, runs=run_list,
    )
    x, y = float(pos[0]), float(pos[1])
    if align == "center":
        x -= total / 2.0
    elif align == "right":
        x -= total

    for run_text, is_kw, kind in run_list:
        if kind == "emoji":
            tile_h = max(1, int(round(size * emoji_scale)))
            tile = emoji_tile(run_text, tile_h, emoji_font=emoji_font)
            if tile is not None and base_img is not None:
                if anchor.endswith("s"):
                    ty = int(round(y - size * 0.86))
                elif anchor.endswith("m"):
                    ty = int(round(y - tile.height / 2.0))
                elif anchor.endswith("d"):
                    ty = int(round(y - tile.height))
                else:
                    ty = int(round(y))
                _composite_tile(base_img, tile, int(round(x)), ty)
            x += size * emoji_scale
        else:
            f = get_font(fb_font if kind == "fb" else main_font, size)
            cur_fill = keyword_fill if is_kw else fill
            kw_args = {"font": f, "fill": cur_fill, "anchor": anchor}
            if stroke_width > 0:
                kw_args["stroke_width"] = stroke_width
                kw_args["stroke_fill"] = stroke_fill
            draw.text((x, y), run_text, **kw_args)
            x += draw.textlength(run_text, font=f)
    return float(total)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Shared Burmese mixed-script PIL text rendering utilities")
    ap.add_argument("--check-fonts", action="store_true", help="Resolve and print all font roles for current OS")
    ap.add_argument("--render-test", default="", help="Optional PNG path to render torture string + emoji check")
    args = ap.parse_args(argv)

    cfg = load_font_config()
    resolved = {}
    missing = []
    for role in cfg.get("roles", {}):
        p = resolve_font(role, required=False)
        resolved[role] = str(p) if p else None
        if p is None and role != "emoji":
            missing.append(role)

    if args.check_fonts:
        print(json.dumps({"platform": sys.platform, "resolved": resolved, "missing": missing}, ensure_ascii=False, indent=2))
        return 1 if missing else 0

    if args.render_test:
        Image, _, _ = _require_pil()
        fonts = resolve_fonts("sans_bold")
        canvas = Image.new("RGBA", (1080, 360), (20, 26, 38, 255))
        sample_1 = 'သင်္ကြန်မိုး ရွှေမြို့တော် ဣန္ဒြေ သန္ဓေ ဘုရားသခင် ကောင်းချီးပေးပါစေ၊ "အာမင်" လို့'
        sample_2 = "😭ဘုရားသခင်က 🙏 သင့်ကို ချစ်တယ်။"
        draw_mixed(
            canvas, (540, 120), sample_1, fonts["main"], fonts["fallback"], 24,
            keyword="အာမင်", align="center", anchor="lm", stroke_width=3, emoji_font=fonts["emoji"],
        )
        draw_mixed(
            canvas, (540, 240), sample_2, fonts["main"], fonts["fallback"], 44,
            keyword="ဘုရားသခင်", align="center", anchor="lm", stroke_width=4, emoji_font=fonts["emoji"],
        )
        out_p = Path(args.render_test)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        canvas.save(out_p)
        print(f"RENDER_TEST_PASS -> {out_p}")
        return 0

    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
