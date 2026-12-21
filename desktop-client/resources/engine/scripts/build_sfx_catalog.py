#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Scan C:\\Users\\Clara\\reels-studio\\音效合集 and generate assets_catalog/sfx_catalog.json (stdlib only)."""
import argparse
import json
import math
import struct
from pathlib import Path

DEFAULT_SFX_DIR = Path(r"C:\Users\Clara\reels-studio\音效合集")

# 26 core SFX roles (levels updated per 2026-11-27 audio audit E8)
ROLE_SPECS = {
    "hit_big":        {"filename": "【重击震撼】深沉电影大鼓低频轰鸣.mp3", "zapsplat": False, "db": -4.0, "align": "start", "offset": -1, "lane": 1},
    "hit_epic":       {"filename": "【重击震撼】深渊史诗重低音轰鸣巨响_需署名Zapsplat.mp3", "zapsplat": True, "db": -5.0, "align": "start", "offset": -1, "lane": 1, "len": 120},
    "hit_dark":       {"filename": "【重击震撼】强风拉升蓄力接阴沉重低音爆破_需署名Zapsplat.mp3", "zapsplat": True, "db": -6.0, "align": "start", "offset": 0, "lane": 1, "len": 150},
    "rise_suck":      {"filename": "【转场呼啸】长蓄力反向吸入聚气转场.wav", "zapsplat": False, "db": -8.0, "align": "end", "offset": 0, "lane": 1},
    "whoosh_hit":     {"filename": "【转场呼啸】急速呼啸掠过接低频重击.wav", "zapsplat": False, "db": -6.0, "align": "peak", "fallback": "end", "offset": 0, "lane": 1},
    "whoosh_soft":    {"filename": "【转场呼啸】宽广轻柔微风扫过转场.wav", "zapsplat": False, "db": -7.0, "align": "peak", "fallback": "center", "offset": 0, "lane": 1},
    "whoosh_short":   {"filename": "【转场呼啸】短促低沉空气衣袂划过转场.mp3", "zapsplat": False, "db": -8.0, "align": "center", "offset": 0, "lane": 1},
    "swish_fast":     {"filename": "【转场呼啸】高速清脆嗖一下闪切风声.wav", "zapsplat": False, "db": -8.0, "align": "peak", "fallback": "center", "offset": 0, "lane": 1},
    "ui_swipe":       {"filename": "【转场呼啸】清脆刷一声界面弹出微风转场_需署名Zapsplat.mp3", "zapsplat": True, "db": -8.0, "align": "center", "offset": 0, "lane": 1},
    "paper_tick":     {"filename": "【转场呼啸】短促轻脆纸卡划过微响.mp3", "zapsplat": False, "db": -9.0, "align": "start", "offset": 0, "lane": 2},
    "pop":            {"filename": "【叮声提示】明亮圆润按钮点击轻啵声_需署名Zapsplat.mp3", "zapsplat": True, "db": -8.0, "align": "start", "offset": 0, "lane": 2},
    "sparkle":        {"filename": "【叮声提示】清脆粒子微光闪烁弹出提示音_需署名Zapsplat.mp3", "zapsplat": True, "db": -8.0, "align": "start", "offset": 0, "lane": 2},
    "ding_list":      {"filename": "【叮声提示】温润单声中高音铜铃叮声.mp3", "zapsplat": False, "db": -5.0, "align": "start", "offset": 0, "lane": 2, "len": 75},
    "bowl":           {"filename": "【叮声提示】清脆高音按铃叮声_长尾泛音.mp3", "zapsplat": False, "db": -6.0, "align": "start", "offset": 0, "lane": 2},
    "snap_sparkle":   {"filename": "【生活拟音】清脆单声响指_带空间混响.mp3", "zapsplat": False, "db": -8.0, "align": "start", "offset": 0, "lane": 2},
    "amen_correct":   {"filename": "【叮声提示】温暖双音正确互动提示音.mp3", "zapsplat": False, "db": -6.0, "align": "start", "offset": 0, "lane": 2},
    "page_flip":      {"filename": "【生活拟音】连续自然翻书翻圣经纸页声.wav", "zapsplat": False, "db": -7.0, "align": "start", "offset": -24, "lane": 2, "len": 60},
    "page_flip_fast": {"filename": "【生活拟音】快速哗啦翻动纸本书页声_需署名Zapsplat.mp3", "zapsplat": True, "db": -7.0, "align": "start", "offset": -6, "lane": 2},
    "knock":          {"filename": "【生活拟音】真实木门三连敲门声.mp3", "zapsplat": False, "db": -6.0, "align": "start", "offset": 0, "lane": 2},
    "glitch":         {"filename": "【生活拟音】无线电信号干扰电流刺啦故障声_需署名Zapsplat.mp3", "zapsplat": True, "db": -10.0, "align": "start", "offset": 0, "lane": 2},
    "water_echo":     {"filename": "【生活拟音】空谷混响水滴木击回声.mp3", "zapsplat": False, "db": -8.0, "align": "start", "offset": 0, "lane": 2},
    "typing":         {"filename": "【生活拟音】笔记本键盘清脆连续打字声.wav", "zapsplat": False, "db": -12.0, "align": "start", "offset": 0, "lane": 2},
    "shutter":        {"filename": "【相机快门】机械相机三声咔嚓快门_需署名Zapsplat.mp3", "zapsplat": True, "db": -7.0, "align": "start", "offset": 0, "lane": 2, "len": 30},
    "thunder":        {"filename": "【雷雨环境】炸雷起手与远处滚雷风雨声.mp3", "zapsplat": False, "db": -9.0, "align": "start", "offset": 0, "lane": 3},
    "suspense_bed":   {"filename": "【情绪配乐】低沉大提琴小调钢琴悬疑铺底.mp3", "zapsplat": False, "db": -18.0, "align": "start", "offset": 0, "lane": 3},
    "tick_bed":       {"filename": "【时钟倒数】清脆时钟秒针匀速滴答声.mp3", "zapsplat": False, "db": -14.0, "align": "start", "offset": 0, "lane": 3},
}


def parse_wav(buf: bytes) -> dict | None:
    if len(buf) < 12 or buf[:4] != b"RIFF" or buf[8:12] != b"WAVE":
        return None
    p = 12
    fmt = None
    data_off, data_len = 0, 0
    while p + 8 <= len(buf):
        cid = buf[p:p + 4]
        sz = struct.unpack_from("<I", buf, p + 4)[0]
        if cid == b"fmt " and p + 24 <= len(buf):
            tag, ch, sr, byte_rate, block, bits = struct.unpack_from("<HHIIHH", buf, p + 8)
            fmt = (tag, ch, sr, byte_rate, block, bits)
        elif cid == b"data":
            data_off = p + 8
            data_len = min(sz, len(buf) - data_off)
            break
        p += 8 + sz + (sz & 1)
    if not fmt or not data_off or fmt[3] == 0:
        return None
    tag, ch, sr, byte_rate, block, bits = fmt
    sec = data_len / byte_rate
    peak_sec = None
    bps = bits // 8
    if bps in (2, 3, 4) and block > 0:
        n = data_len // block
        max_amp, max_i = 0, 0
        stride = max(1, n // 200000)  # fast scan preserving peak precision within ~1ms
        for i in range(0, n, stride):
            o = data_off + i * block
            if bps == 2:
                v = abs(struct.unpack_from("<h", buf, o)[0]) / 32768.0
            elif bps == 3:
                b = buf[o:o + 3]
                val = int.from_bytes(b, "little", signed=True)
                v = abs(val) / 8388608.0
            else:
                v = abs(struct.unpack_from("<f" if tag == 3 else "<i", buf, o)[0])
                if tag != 3:
                    v /= 2147483648.0
            if v > max_amp:
                max_amp, max_i = v, i
        peak_sec = round(max_i / sr, 4)
    return {"sec": round(sec, 4), "sr": sr, "ch": ch, "bits": bits, "peak_sec": peak_sec}


def parse_aiff(buf: bytes) -> dict | None:
    if len(buf) < 12 or buf[:4] != b"FORM":
        return None
    p = 12
    while p + 8 <= len(buf):
        cid = buf[p:p + 4]
        sz = struct.unpack_from(">I", buf, p + 4)[0]
        if cid == b"COMM" and p + 26 <= len(buf):
            ch, frames, bits = struct.unpack_from(">HIH", buf, p + 8)
            exp = (((buf[p + 16] & 0x7F) << 8) | buf[p + 17]) - 16383
            mant = struct.unpack_from(">Q", buf, p + 18)[0]
            sr = round(mant * (2.0 ** (exp - 63)))
            if sr > 0:
                return {"sec": round(frames / sr, 4), "sr": sr, "ch": ch, "bits": bits, "peak_sec": None}
        p += 8 + sz + (sz & 1)
    return None


def parse_mp3(buf: bytes) -> dict | None:
    p = 0
    if len(buf) >= 10 and buf[:3] == b"ID3":
        sz = ((buf[6] & 0x7F) << 21) | ((buf[7] & 0x7F) << 14) | ((buf[8] & 0x7F) << 7) | (buf[9] & 0x7F)
        p = 10 + sz + (10 if (buf[5] & 0x10) else 0)
    br1 = [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320]
    br2 = [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160]
    sr_tbl = {3: [44100, 48000, 32000], 2: [22050, 24000, 16000], 0: [11025, 12000, 8000]}
    samples, sr, ch, frames = 0, 0, 2, 0
    n = len(buf)
    while p + 4 <= n:
        if buf[p] != 0xFF or (buf[p + 1] & 0xE0) != 0xE0:
            p += 1
            continue
        b1, b2 = buf[p + 1], buf[p + 2]
        ver = (b1 >> 3) & 3
        layer = (b1 >> 1) & 3
        bri = b2 >> 4
        sri = (b2 >> 2) & 3
        pad = (b2 >> 1) & 1
        if ver == 1 or layer != 1 or bri == 0 or bri == 15 or sri == 3:
            p += 1
            continue
        rate = sr_tbl[ver][sri]
        br = (br1 if ver == 3 else br2)[bri] * 1000
        flen = ((144 if ver == 3 else 72) * br) // rate + pad
        if flen < 4:
            p += 1
            continue
        sr = rate
        ch = 1 if (buf[p + 3] >> 6) == 3 else 2
        samples += 1152 if ver == 3 else 576
        frames += 1
        p += flen
    if not frames or sr == 0:
        return None
    return {"sec": round(samples / sr, 4), "sr": sr, "ch": ch, "bits": 16, "peak_sec": None}


def probe_audio_info(file_path: Path) -> dict | None:
    ext = file_path.suffix.lower()
    if ext not in (".wav", ".mp3", ".aiff", ".aif"):
        return None
    buf = file_path.read_bytes()
    if ext == ".wav":
        return parse_wav(buf)
    if ext in (".aiff", ".aif"):
        return parse_aiff(buf)
    return parse_mp3(buf)


def build_catalog(sfx_dir: Path, out_json: Path) -> dict:
    all_files = []
    by_name = {}
    for fp in sorted(sfx_dir.rglob("*")):
        if not fp.is_file():
            continue
        rel = str(fp.relative_to(sfx_dir)).replace("\\", "/")
        requires_zap = "需要署名" in rel or "需署名" in fp.name
        info = probe_audio_info(fp)
        rec = {
            "filename": fp.name,
            "rel_path": rel,
            "full_path": str(fp),
            "requires_zapsplat_attribution": requires_zap,
            "size_bytes": fp.stat().st_size,
            "audio_info": info,
        }
        all_files.append(rec)
        by_name[fp.name] = rec

    roles = {}
    for role, spec in ROLE_SPECS.items():
        match = by_name.get(spec["filename"])
        roles[role] = {
            **spec,
            "full_path": match["full_path"] if match else "",
            "rel_path": match["rel_path"] if match else "",
            "audio_info": match["audio_info"] if match else None,
        }

    catalog = {
        "schema_version": "2.0",
        "source_dir": str(sfx_dir),
        "drive_folder_id_hint": "1C8vkVfxtKI1Un-VvbNBxG0QzFF4YBCCS",
        "zapsplat_attribution_text": "Sound effects obtained from https://www.zapsplat.com",
        "total_files": len(all_files),
        "role_count": len(roles),
        "roles": roles,
        "files": all_files,
    }
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")
    return catalog


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build assets_catalog/sfx_catalog.json")
    ap.add_argument("--sfx-dir", default=str(DEFAULT_SFX_DIR))
    ap.add_argument(
        "--out",
        default=str(Path(__file__).resolve().parent.parent / "assets_catalog" / "sfx_catalog.json"),
    )
    args = ap.parse_args(argv)
    cat = build_catalog(Path(args.sfx_dir), Path(args.out))
    missing = [r for r, v in cat["roles"].items() if not v["full_path"]]
    print(f"SFX_CATALOG_PASS: files={cat['total_files']}, roles={cat['role_count']}, missing_roles={len(missing)} -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
