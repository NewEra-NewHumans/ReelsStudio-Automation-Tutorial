#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Oral-broadcast (口播线) Flow clip assembler & >=0.6s breath-pause cutter (W6).

Features:
- Discovers .mp4/.mov/.mkv clips in a Flow download directory and auto-extracts .zip archives.
- Orders clips either by explicit `--order` manifest (filenames list .txt/.json) or automatically
  by [zip entry order -> file mtime]. Writes `排序依据报告.md` and stops for user confirmation
  unless `--yes` or `--order` is passed.
- Uses `ffprobe` to read real frame counts, FPS, resolution, and stream codecs per clip; fails
  immediately if resolution or FPS mismatches across clips.
- Detects per-clip speech islands via 20ms RMS (`320`-sample stride at 16kHz) with `p15` adaptive
  noise-floor hysteresis + lazy offline Silero VAD union (when ONNX runtime & local model exist on
  disk, zero network downloads), merging micro-gaps `< 0.08s` and protecting soft Burmese onsets/tails.
- Automatically cuts `>= 0.60s` (`--pause-min-sec`, disable via `--no-breath-cut`) breath pauses across
  intro/outro (`>0.25s -> 0.12s`), cross-clip seams (`-> ~0.30s`), and intra-clip pauses (`0.30~0.40s`)
  with `12ms` anti-click `afade` via `-filter_complex_script`, preserving native `width x height @ fps`.
"""
import argparse
import array
import difflib
import json
import math
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path

from stage_timer import stage

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".m4v"}
SR = 16000
RMS_FRAME_MS = 20
WIN_SAMPLES = int(SR * RMS_FRAME_MS / 1000)  # 320 samples (20ms at 16kHz)

BREATH_CUT_VERSION = "2.5.0"
DEFAULT_PAUSE_MIN_SEC = 0.60
MICRO_GAP_MERGE_SEC = 0.08
EDGE_DEAD_AIR_TRIGGER_SEC = 0.25
EDGE_DEAD_AIR_PAD_SEC = 0.12
CROSS_CLIP_HALF_PAD_SEC = 0.15
AFADE_TRIM_SEC = 0.012


def _find_bin(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    win_cand = Path(r"C:\Users\Clara\ffmpeg\bin") / f"{name}.exe"
    try:
        if win_cand.is_file():
            return str(win_cand)
    except OSError:
        pass
    return name


def _fmt_iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def _parse_fps(rate_str: str) -> float:
    s = str(rate_str or "").strip()
    if "/" in s:
        num, den = s.split("/", 1)
        d = float(den)
        if d > 0:
            return float(num) / d
    try:
        v = float(s)
        if v > 0:
            return v
    except ValueError:
        pass
    return 0.0


def _select_clean_fps(v_stream: dict, frames: int = 0, dur: float = 0.0) -> float:
    """Prefer sane avg_frame_rate (<=120) over r_frame_rate so concat masters never report 240/1."""
    avg_fps = _parse_fps(v_stream.get("avg_frame_rate"))
    if 0.0 < avg_fps <= 120.0:
        return avg_fps
    r_fps = _parse_fps(v_stream.get("r_frame_rate"))
    if 0.0 < r_fps <= 120.0:
        return r_fps
    if frames > 0 and dur > 0.0:
        est = frames / dur
        if 0.0 < est <= 120.0:
            return est
    return 30.0


def _decode_zip_name(info: zipfile.ZipInfo) -> str:
    name = info.filename
    if not (info.flag_bits & 0x800):
        try:
            name = name.encode("cp437").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    return name


def discover_clips(
    input_dir: Path,
    extract_root: Path | None = None,
    *,
    stats: dict | None = None,
) -> list[dict]:
    """Discover loose videos and auto-extract .zip archives into extract_root preserving zip order.

    Deduplicates loose files in input_dir that share a basename with any extracted zip entry
    (keeping the zip entry and recording dedup_count in `stats` if provided).
    """
    in_dir = Path(input_dir).resolve()
    if not in_dir.is_dir():
        raise FileNotFoundError(f"Input directory not found: {in_dir}")

    ex_base = (Path(extract_root) if extract_root else (in_dir / "_extracted")).resolve()
    discovered: list[dict] = []
    seen_zip_keys: set[str] = set()

    def _name_key(name: str) -> str:
        return name.lower() if sys.platform.startswith("win") else name

    def _safe_zip_relpath(raw_name: str, is_symlink: bool = False) -> Path | None:
        if is_symlink:
            raise ValueError(f"Unsafe zip symlink entry: {raw_name}")
        norm = str(raw_name or "").replace("\\", "/")
        if not norm or "\x00" in norm or norm.startswith("/") or re.match(r"^[A-Za-z]:", norm):
            raise ValueError(f"Unsafe zip entry path: {raw_name}")
        parts = [pt for pt in norm.split("/") if pt not in ("", ".")]
        if not parts:
            return None
        if any(pt == ".." or ":" in pt for pt in parts):
            raise ValueError(f"Unsafe zip entry path: {raw_name}")
        if "__MACOSX" in parts or parts[-1].startswith("._"):
            return None
        return Path(*parts)

    zips = sorted(
        [p for p in in_dir.iterdir() if p.is_file() and p.suffix.lower() == ".zip"],
        key=lambda p: (p.stat().st_mtime, p.name),
    )
    for zp in zips:
        zip_mtime = zp.stat().st_mtime
        zip_dest = (ex_base / zp.stem).resolve()
        zip_dest.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zp, "r") as zf:
            for entry_idx, info in enumerate(zf.infolist()):
                if info.is_dir():
                    continue
                decoded = _decode_zip_name(info)
                is_symlink = stat.S_ISLNK((info.external_attr or 0) >> 16)
                rel_safe = _safe_zip_relpath(decoded, is_symlink=is_symlink)
                if rel_safe is None:
                    continue
                base_name = rel_safe.name
                if Path(base_name).suffix.lower() not in VIDEO_EXTS:
                    continue
                target = (zip_dest / rel_safe).resolve()
                try:
                    target.relative_to(zip_dest)
                except ValueError as exc:
                    raise ValueError(f"Unsafe zip entry path: {decoded}") from exc
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
                dt = info.date_time
                entry_ts = zip_mtime
                if dt and dt[0] >= 1980:
                    try:
                        entry_ts = datetime(*dt).timestamp()
                    except ValueError:
                        entry_ts = zip_mtime
                seen_zip_keys.add(_name_key(base_name))
                discovered.append({
                    "path": target,
                    "filename": base_name,
                    "origin": f"zip:{zp.name}#{entry_idx}",
                    "is_zip": True,
                    "zip_name": zp.name,
                    "zip_mtime": zip_mtime,
                    "entry_idx": entry_idx,
                    "mtime": entry_ts,
                    "sort_key": (0, zip_mtime, zp.name, entry_idx, base_name),
                    "reason": f"zip({zp.name}) 内第 {entry_idx + 1} 项 (zip修改时间 {_fmt_iso(zip_mtime)})",
                })

    dedup_count = 0
    dedup_files: list[str] = []
    loose_files = [
        p for p in in_dir.iterdir()
        if p.is_file() and p.suffix.lower() in VIDEO_EXTS and not p.name.startswith("._")
    ]
    for fp in sorted(loose_files, key=lambda p: (p.stat().st_mtime, p.name)):
        if _name_key(fp.name) in seen_zip_keys:
            dedup_count += 1
            dedup_files.append(fp.name)
            continue
        st_mtime = fp.stat().st_mtime
        discovered.append({
            "path": fp.resolve(),
            "filename": fp.name,
            "origin": "loose",
            "is_zip": False,
            "zip_name": None,
            "zip_mtime": None,
            "entry_idx": None,
            "mtime": st_mtime,
            "sort_key": (1, st_mtime, "", 0, fp.name),
            "reason": f"文件夹散片，按下载/修改时间 {_fmt_iso(st_mtime)}",
        })

    if stats is not None:
        stats["dedup_count"] = dedup_count
        stats["dedup_files"] = dedup_files

    return discovered


def _load_order_names(order_path: Path) -> list[str]:
    raw = order_path.read_text(encoding="utf-8-sig").strip()
    if order_path.suffix.lower() == ".json":
        data = json.loads(raw)
        if not isinstance(data, list) or not all(isinstance(x, str) for x in data):
            raise ValueError(f"Order JSON must be a list of filenames: {order_path}")
        return [Path(x.strip()).name for x in data if x.strip()]
    names = []
    for ln in raw.splitlines():
        s = ln.strip()
        if s and not s.startswith("#"):
            names.append(Path(s).name)
    return names


_SEQ_NUM_RE = re.compile(
    r"^(?:clip|seg|part|shot|scene|v|s|p|片段|第)?[_\-\s]*(\d{1,4})(?:[_\-\s.\)]|$)",
    re.IGNORECASE,
)


def _extract_explicit_seq_num(filename: str) -> int | None:
    stem = Path(filename).stem.strip()
    m = _SEQ_NUM_RE.match(stem)
    if m:
        return int(m.group(1))
    m_end = re.search(r"[_\-\s\(](\d{1,4})\)?$", stem)
    if m_end:
        # Ignore 8+ digit timestamps or hex hashes; only accept plausible sequence indices 1..999
        val = int(m_end.group(1))
        if 0 <= val <= 999 and not re.search(r"[0-9a-f]{8,}", stem, re.IGNORECASE):
            return val
    return None


def detect_unsafe_auto_order(items: list[dict]) -> tuple[bool, str]:
    """Detect whether automatic [zip -> mtime] sorting is unsafe for loose clips.

    Returns (is_unsafe, reason). Safe cases:
    - <= 1 clip
    - All clips come from a single zip archive preserving entry order
    - All loose clips carry distinct explicit sequence numbers (01_, 02_, ...)
    Unsafe cases:
    - 2+ loose clips share the same second-precision mtime (tie)
    - 2+ loose clips lack explicit numeric sequence prefixes (e.g. random Flow filenames)
    """
    if len(items) <= 1:
        return False, ""
    loose = [it for it in items if not it.get("is_zip")]
    if len(loose) <= 1:
        return False, ""

    seq_nums = [_extract_explicit_seq_num(it["filename"]) for it in loose]
    all_numbered = all(n is not None for n in seq_nums) and len(set(seq_nums)) == len(loose)
    if all_numbered:
        return False, ""

    sec_counts: dict[int, int] = {}
    for it in loose:
        sec = int(round(float(it.get("mtime") or 0.0)))
        sec_counts[sec] = sec_counts.get(sec, 0) + 1
    tied_groups = sum(1 for c in sec_counts.values() if c >= 2)
    if tied_groups > 0:
        return (
            True,
            f"检测到 {len(loose)} 个散片存在 {tied_groups} 组同秒 mtime 并列且缺少明确数字序号，自动按时间排序极易乱序",
        )
    return (
        True,
        f"检测到 {len(loose)} 个散片缺少明确数字序号（无法仅凭文件名/下载时间判断顺序），需显式 order.txt 或抽音频对照文案自动排序",
    )


def discover_existing_order_file(
    input_dir: Path,
    out_dir: Path,
    project_dir: Path | None = None,
) -> Path | None:
    """Auto-discover unified order manifest (order.txt / order_manifest.txt)."""
    cands = [
        out_dir / "order.txt",
        out_dir / "order_manifest.txt",
        input_dir / "order.txt",
        input_dir / "order_manifest.txt",
    ]
    if project_dir is not None:
        p = Path(project_dir)
        cands.extend([
            p / "01_A粗剪" / "order.txt",
            p / "01_A粗剪" / "order_manifest.txt",
            p / "00_原片" / "order.txt",
            p / "00_原片" / "order_manifest.txt",
        ])
    for cand in cands:
        try:
            if cand.is_file() and cand.stat().st_size > 0:
                return cand
        except OSError:
            continue
    return None


def _split_script_paragraphs(script_text: str) -> list[str]:
    try:
        from burmese_asr_check import _clean_script_paragraphs

        return _clean_script_paragraphs(script_text)
    except Exception:
        return [ln.strip() for ln in re.split(r"\r\n|\n|\r", script_text or "") if ln.strip()]


def _to_roman_clean(text: str) -> str:
    try:
        from burmese_text_align import prepare_dual_track_line

        dual = prepare_dual_track_line(text)
        raw = "".join(dual.get("roman_words") or [])
    except Exception:
        raw = text or ""
    return re.sub(r"[^a-z']", "", raw.lower())


def _extract_clip_audio_roman(clip_path: Path) -> tuple[str, str, str]:
    """Extract spoken romanized phonemes (and optional verbatim text) from one clip.

    Returns (roman_str, engine_used, raw_text).
    """
    ffmpeg = _find_bin("ffmpeg")
    with tempfile.TemporaryDirectory(prefix="kb_ord_") as td:
        wav_p = Path(td) / "clip.wav"
        proc = subprocess.run(
            [
                ffmpeg, "-nostdin", "-y", "-v", "error", "-i", str(clip_path),
                "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav_p),
            ],
            capture_output=True,
            timeout=60,
        )
        if proc.returncode != 0 or not wav_p.is_file():
            return "", "extract_failed", ""

        # Primary: offline local MMS-FA CTC phoneme decode (zero API cost)
        try:
            import burmese_align as ba

            res = ba.align_burmese_cues(
                wav_p,
                ["မြန်မာ"],
                engine="auto",
                auto_download=False,
                preset="smooth",
                include_ctc_decode=True,
            )
            ctc = (res or {}).get("ctc_decode") or {}
            full_rom = re.sub(r"[^a-z']", "", str(ctc.get("full_roman") or "").lower())
            if full_rom:
                return full_rom, "mms_ctc", ""
        except Exception:
            pass

        # Fallback: Gemini verbatim transcription if API key is configured
        try:
            from burmese_asr_check import resolve_gemini_api_key, transcribe_burmese_audio_gemini

            api_key = resolve_gemini_api_key()
            if api_key:
                tr = transcribe_burmese_audio_gemini(wav_p, api_key=api_key, timeout_sec=60, max_retries=1)
                raw_t = str(tr.get("text") or "").strip()
                if raw_t:
                    return _to_roman_clean(raw_t), "gemini", raw_t
        except Exception:
            pass

    return "", "unavailable", ""


def auto_order_clips_against_script(
    discovered: list[dict],
    script_text: str,
    out_dir: Path,
    *,
    clip_decoder=None,
    gemini_verifier=None,
) -> dict:
    """Match unnumbered loose Flow clips against Burmese script paragraphs via audio decoding.

    Detects and hard-stops on:
    - English / non-Burmese / unreadable low-confidence clips
    - Duplicate clips reading the same paragraph
    - Missing script paragraphs (e.g. 33 clips vs 34 paragraphs)
    """
    paragraphs = _split_script_paragraphs(script_text)
    if not paragraphs:
        return {
            "ok": False,
            "status": "ORDER_AUTO_NO_SCRIPT",
            "errors": ["文案为空，无法自动听辨排序"],
            "ordered_names": [],
        }

    para_romans = [_to_roman_clean(p) for p in paragraphs]
    decode_fn = clip_decoder or _extract_clip_audio_roman

    clip_matches: list[dict] = []
    errors: list[str] = []
    unreadable_clips: list[str] = []
    english_clips: list[str] = []

    for it in discovered:
        rom, eng, raw_txt = decode_fn(Path(it["path"]))
        if not rom and not raw_txt:
            unreadable_clips.append(it["filename"])
            clip_matches.append({
                "item": it,
                "filename": it["filename"],
                "engine": eng,
                "best_para_idx": None,
                "best_sim": 0.0,
                "raw_text": raw_txt,
                "roman": rom,
            })
            continue

        # Score against every script paragraph
        scores = [
            difflib.SequenceMatcher(None, rom, pr, autojunk=False).ratio() if (rom and pr) else 0.0
            for pr in para_romans
        ]
        best_idx = max(range(len(scores)), key=lambda idx: scores[idx])
        best_sim = round(scores[best_idx], 4)

        # Low-confidence secondary Gemini check (if available) to catch English / misread clips
        if best_sim < 0.42:
            ver_txt = raw_txt
            if not ver_txt and gemini_verifier is not None:
                try:
                    ver_txt = str(gemini_verifier(Path(it["path"])) or "").strip()
                except Exception:
                    ver_txt = ""
            elif not ver_txt and eng != "gemini":
                try:
                    from burmese_asr_check import resolve_gemini_api_key, transcribe_burmese_audio_gemini

                    key = resolve_gemini_api_key()
                    if key:
                        tr = transcribe_burmese_audio_gemini(Path(it["path"]), api_key=key, timeout_sec=60, max_retries=1)
                        ver_txt = str(tr.get("text") or "").strip()
                except Exception:
                    ver_txt = ""
            if ver_txt:
                raw_txt = ver_txt
                ascii_letters = sum(1 for ch in ver_txt if "a" <= ch.lower() <= "z")
                myanmar_chars = sum(1 for ch in ver_txt if "\u1000" <= ch <= "\u109F")
                if ascii_letters >= 12 and ascii_letters > myanmar_chars * 2:
                    english_clips.append(f"{it['filename']}（疑为英语/非缅语：「{ver_txt[:40]}」）")
                else:
                    ver_rom = _to_roman_clean(ver_txt)
                    if ver_rom:
                        v_scores = [
                            difflib.SequenceMatcher(None, ver_rom, pr, autojunk=False).ratio() if pr else 0.0
                            for pr in para_romans
                        ]
                        v_best = max(range(len(v_scores)), key=lambda idx: v_scores[idx])
                        if v_scores[v_best] > best_sim:
                            best_idx = v_best
                            best_sim = round(v_scores[v_best], 4)
                            rom = ver_rom

        clip_matches.append({
            "item": it,
            "filename": it["filename"],
            "engine": eng,
            "best_para_idx": best_idx if best_sim >= 0.25 else None,
            "best_sim": best_sim,
            "raw_text": raw_txt,
            "roman": rom,
        })

    if unreadable_clips:
        errors.append(
            f"以下 {len(unreadable_clips)} 个片段无法提取/解码语音（请确认本地模型或音轨有效）: {', '.join(unreadable_clips[:8])}"
        )
    if english_clips:
        errors.append(f"检出疑似英语/非缅语异常片段: {'; '.join(english_clips)}")

    low_conf = [m for m in clip_matches if m["best_para_idx"] is None and m["filename"] not in unreadable_clips]
    if low_conf:
        errors.append(
            "以下片段与文案所有段落相似度过低 (<0.25)，疑似错片或非本片内容: "
            + ", ".join(f"{m['filename']}(sim={m['best_sim']:.2f})" for m in low_conf[:8])
        )

    by_para: dict[int, list[dict]] = {}
    for m in clip_matches:
        if m["best_para_idx"] is not None:
            by_para.setdefault(m["best_para_idx"], []).append(m)

    dup_paras = {p_i: lst for p_i, lst in by_para.items() if len(lst) > 1}
    if dup_paras:
        dup_desc = [
            f"第 {p_i + 1} 段命中 {len(lst)} 个片段 ({', '.join(x['filename'] for x in lst)})"
            for p_i, lst in sorted(dup_paras.items())
        ]
        errors.append("检出重复念同一段落的片段: " + "；".join(dup_desc))

    missing_paras = [idx for idx in range(len(paragraphs)) if idx not in by_para]
    if missing_paras:
        miss_desc = [
            f"第 {idx + 1} 段「{paragraphs[idx][:24]}」"
            for idx in missing_paras[:10]
        ]
        errors.append(
            f"检出缺片：文案共 {len(paragraphs)} 段，缺少 {len(missing_paras)} 段（{'、'.join(miss_desc)}）"
        )

    report_path = out_dir / "自动排序对照报告.md"
    rep_lines = [
        "# 口播散片自动听辨排序对照报告",
        "",
        f"- 结论：**{'PASS' if not errors else 'FAIL（已硬停拦截）'}**",
        f"- 发现片段数：`{len(discovered)}` | 文案段落数：`{len(paragraphs)}`",
        "",
    ]
    if errors:
        rep_lines.append("## ❌ 拦截原因")
        for e in errors:
            rep_lines.append(f"- {e}")
        rep_lines.append("")
    rep_lines.extend([
        "## 片段匹配明细",
        "",
        "| 文案段号 | 片段文件名 | 相似度 | 解码引擎 | 对应文案前 28 字 |",
        "|---:|---|---:|---|---|",
    ])
    for m in sorted(clip_matches, key=lambda x: (999999 if x["best_para_idx"] is None else x["best_para_idx"], x["filename"])):
        p_i = m["best_para_idx"]
        p_disp = f"第 {p_i + 1} 段" if p_i is not None else "未匹配"
        p_txt = paragraphs[p_i][:28].replace("|", "\\|") if p_i is not None else "—"
        rep_lines.append(f"| {p_disp} | `{m['filename']}` | {m['best_sim']:.2f} | {m['engine']} | {p_txt} |")
    report_path.write_text("\n".join(rep_lines) + "\n", encoding="utf-8")

    if errors:
        return {
            "ok": False,
            "status": "AUTO_ORDER_BLOCKED",
            "errors": errors,
            "report": str(report_path),
            "missing_paragraphs": [i + 1 for i in missing_paras],
            "duplicate_paragraphs": {i + 1: [x["filename"] for x in lst] for i, lst in dup_paras.items()},
            "english_clips": english_clips,
            "ordered_names": [],
        }

    ordered_names = [by_para[i][0]["filename"] for i in range(len(paragraphs))]
    order_txt_path = out_dir / "order.txt"
    order_txt_path.write_text("\n".join(ordered_names) + "\n", encoding="utf-8")
    return {
        "ok": True,
        "status": "AUTO_ORDERED",
        "order_file": str(order_txt_path),
        "report": str(report_path),
        "ordered_names": ordered_names,
        "errors": [],
    }


def sort_discovered_clips(items: list[dict], order_list: list[str] | None = None) -> tuple[list[dict], str]:
    """Order discovered clips by explicit manifest list or [zip order -> loose mtime]."""
    if order_list is not None:
        by_name: dict[str, list[dict]] = {}
        for it in items:
            by_name.setdefault(it["filename"], []).append(it)
        ordered = []
        for idx, name in enumerate(order_list, 1):
            bucket = by_name.get(name)
            if not bucket:
                raise ValueError(f"Clip '{name}' from order manifest not found among discovered clips")
            chosen = dict(bucket.pop(0))
            chosen["reason"] = f"人工/清单指定第 {idx} 位 ({chosen['origin']})"
            ordered.append(chosen)
        return ordered, "manifest"

    ordered = [dict(it) for it in sorted(items, key=lambda x: x["sort_key"])]
    return ordered, "auto_mtime_zip"


def _safe_float(val, default: float = 0.0) -> float:
    if val in (None, "", "N/A"):
        return default
    try:
        v = float(val)
        return v if math.isfinite(v) else default
    except (TypeError, ValueError):
        return default


def probe_clip(clip_path: Path) -> dict:
    """Read real frame count, fps, resolution, and audio/video codecs via ffprobe."""
    ffprobe = _find_bin("ffprobe")
    cmd = [
        ffprobe,
        "-v", "error",
        "-show_entries", "stream=index,codec_type,codec_name,profile,width,height,r_frame_rate,avg_frame_rate,nb_frames,duration,time_base,start_time,pix_fmt,sample_rate,channels",
        "-show_entries", "format=duration",
        "-of", "json",
        str(clip_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed on {clip_path} (exit {proc.returncode}):\n{proc.stderr}")

    info = json.loads(proc.stdout or "{}")
    streams = info.get("streams") or []
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if v_stream is None:
        raise ValueError(f"No video stream in {clip_path}")

    width = int(v_stream.get("width") or 0)
    height = int(v_stream.get("height") or 0)
    avg_fps = _parse_fps(v_stream.get("avg_frame_rate"))
    r_fps = _parse_fps(v_stream.get("r_frame_rate"))
    fps = 0.0
    if 0.0 < avg_fps <= 120.0:
        fps = avg_fps
    elif 0.0 < r_fps <= 120.0:
        fps = r_fps
    dur = _safe_float(v_stream.get("duration"), 0.0) or _safe_float((info.get("format") or {}).get("duration"), 0.0)
    v_dur = _safe_float(v_stream.get("duration"), 0.0) or dur
    a_dur = _safe_float(a_stream.get("duration"), 0.0) if a_stream else 0.0
    v_time_base = str(v_stream.get("time_base") or "")
    a_time_base = str(a_stream.get("time_base") or "") if a_stream else ""
    v_start_time = _safe_float(v_stream.get("start_time"), 0.0)
    a_start_time = _safe_float(a_stream.get("start_time"), 0.0) if a_stream else 0.0
    v_profile = str(v_stream.get("profile") or "")
    a_profile = str(a_stream.get("profile") or "") if a_stream else ""

    raw_nb = str(v_stream.get("nb_frames") or "").strip()
    if raw_nb.isdigit() and int(raw_nb) > 0:
        frames = int(raw_nb)
    else:
        pkt_proc = subprocess.run(
            [
                ffprobe, "-v", "error", "-select_streams", "v:0",
                "-count_packets", "-show_entries", "stream=nb_read_packets",
                "-of", "json", str(clip_path),
            ],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        frames = 0
        if pkt_proc.returncode == 0:
            p_st = (json.loads(pkt_proc.stdout or "{}").get("streams") or [{}])[0]
            if str(p_st.get("nb_read_packets") or "").isdigit():
                frames = int(p_st["nb_read_packets"])
        if frames <= 0 and dur > 0:
            est_fps = fps if fps > 0.0 else 30.0
            frames = max(1, int(round(dur * est_fps)))

    if fps <= 0.0 and frames > 0 and dur > 0.0:
        est = frames / dur
        if 0.0 < est <= 120.0:
            fps = est
    if fps <= 0.0:
        fps = 30.0

    if dur <= 0 and frames > 0 and fps > 0:
        dur = frames / fps
    if v_dur <= 0:
        v_dur = dur

    return {
        "width": width,
        "height": height,
        "fps": round(fps, 4),
        "frames": int(frames),
        "duration_sec": round(dur, 4),
        "video_duration_sec": round(v_dur, 4),
        "audio_duration_sec": round(a_dur, 4),
        "video_time_base": v_time_base,
        "audio_time_base": a_time_base,
        "video_start_time": round(v_start_time, 6),
        "audio_start_time": round(a_start_time, 6),
        "vcodec": str(v_stream.get("codec_name") or ""),
        "vprofile": v_profile,
        "pix_fmt": str(v_stream.get("pix_fmt") or ""),
        "has_audio": a_stream is not None,
        "acodec": str(a_stream.get("codec_name") or "") if a_stream else None,
        "aprofile": a_profile,
        "sample_rate": int(a_stream.get("sample_rate") or 0) if a_stream else 0,
        "channels": int(a_stream.get("channels") or 0) if a_stream else 0,
    }


def validate_clip_compatibility(probed_clips: list[dict]) -> tuple[bool, list[str]]:
    """Verify uniform resolution/fps across clips; return (can_stream_copy, mismatch_reasons)."""
    if not probed_clips:
        raise ValueError("Clip list is empty")
    ref = probed_clips[0]
    ref_wh = (ref["width"], ref["height"])
    ref_fps = float(ref["fps"])
    reencode_reasons: list[str] = []

    for c in probed_clips:
        if c.get("has_audio"):
            v_d = float(c.get("video_duration_sec") or c.get("duration_sec") or 0.0)
            a_d = float(c.get("audio_duration_sec") or 0.0)
            if a_d > 0.0 and v_d > 0.0 and abs(a_d - v_d) > 0.02:
                reencode_reasons.append(
                    f"{c['filename']} av_dur_mismatch(audio={a_d:.4f}s vs video={v_d:.4f}s)"
                )
            v_st = float(c.get("video_start_time") or 0.0)
            a_st = float(c.get("audio_start_time") or 0.0)
            if abs(a_st - v_st) > 0.02:
                reencode_reasons.append(
                    f"{c['filename']} av_start_offset(audio={a_st:.4f}s vs video={v_st:.4f}s)"
                )

    for c in probed_clips[1:]:
        wh = (c["width"], c["height"])
        if wh != ref_wh:
            raise ValueError(
                f"Resolution mismatch: {c['filename']} is {wh[0]}x{wh[1]}, expected {ref_wh[0]}x{ref_wh[1]}"
            )
        fps_delta = abs(float(c["fps"]) - ref_fps)
        if fps_delta > 0.05:
            raise ValueError(
                f"FPS mismatch: {c['filename']} is {c['fps']}fps, expected {ref_fps}fps"
            )
        if fps_delta > 0.005:
            reencode_reasons.append(f"{c['filename']} fps_drift({c['fps']} vs {ref_fps})")
        for field in ("vcodec", "pix_fmt", "has_audio", "acodec", "sample_rate", "channels"):
            if c.get(field) != ref.get(field):
                reencode_reasons.append(f"{c['filename']} {field}={c.get(field)!r} != {ref.get(field)!r}")
        for opt_field in ("video_time_base", "audio_time_base", "vprofile", "aprofile"):
            cv = str(c.get(opt_field) or "")
            rv = str(ref.get(opt_field) or "")
            if cv and rv and cv != rv:
                reencode_reasons.append(f"{c['filename']} {opt_field}={cv!r} != {rv!r}")

    return len(reencode_reasons) == 0, reencode_reasons


def _attach_timeline_islands(
    speech_islands: list[dict],
    cursor_f: int,
    frames: int,
) -> list[dict]:
    """Return clip-clamped speech_islands enriched with timeline_start_f/timeline_end_f."""
    out: list[dict] = []
    for isl in speech_islands:
        sf = int(isl.get("start_f") or 0)
        ef = int(isl.get("end_f") or 0)
        if frames > 0:
            sf = max(0, min(sf, frames))
            ef = max(sf, min(ef, frames))
        if ef <= sf:
            continue
        s_sec = float(isl.get("start_sec") or 0.0)
        e_sec = float(isl.get("end_sec") or 0.0)
        d_sec = round(max(0.0, e_sec - s_sec), 3)
        out.append({
            "start_sec": round(s_sec, 3),
            "end_sec": round(e_sec, 3),
            "start_f": sf,
            "end_f": ef,
            "timeline_start_f": cursor_f + sf,
            "timeline_end_f": cursor_f + ef,
            "duration_sec": d_sec,
        })
    return out


def compute_rms_spans(
    pcm_f32le: bytes,
    duration_sec: float,
    fps: float = 30.0,
    *,
    pad_ms: int = 40,
    merge_gap_ms: int = 200,
    min_speech_ms: int = 100,
    soft_extend_ms: int = 0,
) -> dict:
    """Compute 20ms RMS speech islands with p15 adaptive noise-floor hysteresis from mono 16kHz f32le PCM."""
    if not pcm_f32le:
        return {
            "rms_peak": 0.0,
            "noise_floor": 0.002,
            "speech_start_sec": 0.0,
            "speech_end_sec": 0.0,
            "active_dur_sec": 0.0,
            "speech_start_f": 0,
            "speech_end_f": 0,
            "speech_islands": [],
        }
    samples = array.array("f")
    usable = (len(pcm_f32le) // 4) * 4
    if usable == 0:
        return {
            "rms_peak": 0.0,
            "noise_floor": 0.002,
            "speech_start_sec": 0.0,
            "speech_end_sec": 0.0,
            "active_dur_sec": 0.0,
            "speech_start_f": 0,
            "speech_end_f": 0,
            "speech_islands": [],
        }
    samples.frombytes(pcm_f32le[:usable])
    n_win = len(samples) // WIN_SAMPLES
    if n_win == 0 and len(samples) > 0:
        n_win = 1
    prof: list[float] = []
    for wi in range(n_win):
        seg = samples[wi * WIN_SAMPLES : (wi + 1) * WIN_SAMPLES]
        if not seg:
            prof.append(0.0)
        else:
            sq = sum(x * x for x in seg)
            prof.append(math.sqrt(sq / len(seg)))

    peak = max(prof) if prof else 0.0
    sorted_prof = sorted(prof)
    p15_idx = min(len(sorted_prof) - 1, int(len(sorted_prof) * 0.15)) if sorted_prof else 0
    p15 = sorted_prof[p15_idx] if sorted_prof else 0.002
    noise_floor = min(0.03, max(0.002, p15))

    start_thr = max(noise_floor * 2.2, peak * 0.14, 0.012)
    end_thr = max(noise_floor * 1.5, peak * 0.08, 0.008)

    raw_islands_ms: list[tuple[int, int]] = []
    active = False
    start_idx = 0
    for idx, val in enumerate(prof):
        if not active and val >= start_thr:
            active = True
            start_idx = idx
        elif active and val < end_thr:
            active = False
            raw_islands_ms.append((start_idx * RMS_FRAME_MS, idx * RMS_FRAME_MS))
    if active:
        raw_islands_ms.append((start_idx * RMS_FRAME_MS, len(prof) * RMS_FRAME_MS))

    merged_ms: list[list[int]] = []
    for s_ms, e_ms in raw_islands_ms:
        if merged_ms and s_ms - merged_ms[-1][1] <= merge_gap_ms:
            merged_ms[-1][1] = max(merged_ms[-1][1], e_ms)
        else:
            merged_ms.append([s_ms, e_ms])

    eff_dur = float(duration_sec) if duration_sec and duration_sec > 0 else (len(samples) / float(SR))
    total_ms = max(0, int(round(eff_dur * 1000.0)))
    max_f = max(0, int(round(eff_dur * fps))) if eff_dur > 0 else 0
    soft_thr = max(noise_floor * 1.6, 0.008)
    max_ext_win = max(0, int(soft_extend_ms) // RMS_FRAME_MS)

    padded_ms: list[list[int]] = []
    for s_ms, e_ms in merged_ms:
        if e_ms - s_ms < min_speech_ms:
            continue
        if max_ext_win > 0 and prof:
            s_i = max(0, min(len(prof), s_ms // RMS_FRAME_MS))
            e_i = max(s_i, min(len(prof), e_ms // RMS_FRAME_MS))
            ext_b = 0
            while ext_b < max_ext_win and s_i > 0 and prof[s_i - 1] >= soft_thr:
                s_i -= 1
                ext_b += 1
            ext_f = 0
            while ext_f < max_ext_win and e_i < len(prof) and prof[e_i] >= soft_thr:
                e_i += 1
                ext_f += 1
            s_ms = s_i * RMS_FRAME_MS
            e_ms = e_i * RMS_FRAME_MS
        ps = max(0, s_ms - pad_ms)
        pe = min(total_ms, e_ms + pad_ms) if total_ms > 0 else (e_ms + pad_ms)
        if pe <= ps:
            continue
        if padded_ms and ps <= padded_ms[-1][1]:
            padded_ms[-1][1] = max(padded_ms[-1][1], pe)
        else:
            padded_ms.append([ps, pe])

    speech_islands: list[dict] = []
    for ps, pe in padded_ms:
        s_sec = round(ps / 1000.0, 3)
        e_sec = round(pe / 1000.0, 3)
        if e_sec <= s_sec:
            continue
        sf = int(round(s_sec * fps))
        ef = max(sf + 1, int(round(e_sec * fps)))
        if max_f > 0:
            sf = max(0, min(sf, max_f))
            ef = max(sf, min(ef, max_f))
            if ef <= sf:
                continue
        speech_islands.append({
            "start_sec": s_sec,
            "end_sec": e_sec,
            "start_f": sf,
            "end_f": ef,
            "timeline_start_f": sf,
            "timeline_end_f": ef,
            "duration_sec": round(e_sec - s_sec, 3),
        })

    if speech_islands:
        sp_s_sec = speech_islands[0]["start_sec"]
        sp_e_sec = speech_islands[-1]["end_sec"]
        act_dur = round(sum(isl["duration_sec"] for isl in speech_islands), 3)
        sp_s_f = speech_islands[0]["start_f"]
        sp_e_f = speech_islands[-1]["end_f"]
    else:
        sp_s_sec, sp_e_sec, act_dur = 0.0, 0.0, 0.0
        sp_s_f, sp_e_f = 0, 0

    return {
        "rms_peak": round(peak, 4),
        "noise_floor": round(noise_floor, 6),
        "speech_start_sec": round(sp_s_sec, 3),
        "speech_end_sec": round(sp_e_sec, 3),
        "active_dur_sec": round(act_dur, 3),
        "speech_start_f": sp_s_f,
        "speech_end_f": sp_e_f,
        "speech_islands": speech_islands,
    }


def _resolve_local_silero_vad_onnx(models_dir: str | Path | None = None) -> Path | None:
    """Locate an already-cached local Silero VAD ONNX model without creating folders or downloading."""
    roots: list[Path] = []
    if models_dir is not None and str(models_dir).strip():
        roots.append(Path(models_dir).expanduser())
    env_dir = os.environ.get("BURMASUB_MODELS_DIR", "").strip()
    if env_dir:
        roots.append(Path(env_dir).expanduser())
    appdata = os.environ.get("APPDATA", "").strip()
    if appdata:
        roots.append(Path(appdata) / "BurmaSub Studio" / "models")
    elif sys.platform == "darwin":
        roots.append(Path.home() / "Library" / "Application Support" / "BurmaSub Studio" / "models")
    else:
        roots.append(Path.home() / ".config" / "BurmaSub Studio" / "models")
    roots.append(Path.home() / ".cache" / "mm-subtitle-cloud" / "models")
    roots.append(Path(__file__).resolve().parent.parent / "models")

    for r in roots:
        cand = r / "silero-vad" / "model.onnx"
        try:
            if cand.is_file() and cand.stat().st_size > 100_000:
                return cand.resolve()
        except OSError:
            continue
    return None


def _run_local_silero_vad_spans(
    pcm_f32le: bytes,
    duration_sec: float,
    *,
    models_dir: str | Path | None = None,
) -> list[tuple[float, float]] | None:
    """Run offline Silero VAD lazily ONLY if onnxruntime, numpy, and local model.onnx already exist."""
    if not pcm_f32le:
        return None
    vad_onnx = _resolve_local_silero_vad_onnx(models_dir)
    if vad_onnx is None:
        return None
    usable = (len(pcm_f32le) // 4) * 4
    if usable == 0:
        return None
    try:
        script_dir = str(Path(__file__).resolve().parent)
        if script_dir not in sys.path:
            sys.path.insert(0, script_dir)
        import burmese_align as _ba  # lazy import: keep top-level stdlib-only
        if _ba._try_get_ort() is None or _ba._try_get_np() is None:
            return None
        samples_f32 = array.array("f")
        samples_f32.frombytes(pcm_f32le[:usable])
        if sys.byteorder != "little":
            samples_f32.byteswap()
        vad_out = _ba.run_silero_vad(
            samples_f32,
            vad_onnx,
            start_threshold=0.35,
            end_threshold=0.20,
            min_speech_ms=60,
            merge_gap_ms=80,
            pad_ms=0,
        )
        spans: list[tuple[float, float]] = []
        for seg in vad_out.get("speech_islands") or []:
            s_sec = max(0.0, float(seg.get("start_ms", 0)) / 1000.0)
            e_sec = float(seg.get("end_ms", 0)) / 1000.0
            if duration_sec and duration_sec > 0:
                e_sec = min(float(duration_sec), e_sec)
            if e_sec > s_sec:
                spans.append((s_sec, e_sec))
        return spans
    except Exception:
        return None


def union_refine_speech_spans(
    rms_islands: list[dict] | list[tuple[float, float]],
    vad_spans: list[tuple[float, float]] | None,
    duration_sec: float,
    fps: float = 30.0,
    *,
    micro_gap_sec: float = MICRO_GAP_MERGE_SEC,
) -> list[dict]:
    """Union RMS & VAD speech spans and merge micro-gaps (< 0.08s) to protect soft Burmese onsets/tails."""
    raw: list[tuple[float, float]] = []
    for item in rms_islands or []:
        if isinstance(item, dict):
            s_v = float(item.get("start_sec") or 0.0)
            e_v = float(item.get("end_sec") or 0.0)
        else:
            s_v, e_v = float(item[0]), float(item[1])
        if e_v > s_v:
            raw.append((max(0.0, s_v), e_v))
    for s_v, e_v in vad_spans or []:
        if e_v > s_v:
            raw.append((max(0.0, float(s_v)), float(e_v)))
    if not raw:
        return []

    eff_dur = float(duration_sec) if duration_sec and duration_sec > 0 else max(e for _, e in raw)
    max_f = max(0, int(round(eff_dur * fps))) if eff_dur > 0 else 0
    raw.sort(key=lambda x: (x[0], x[1]))
    merged: list[list[float]] = []
    for s_v, e_v in raw:
        s_c = max(0.0, min(s_v, eff_dur)) if eff_dur > 0 else max(0.0, s_v)
        e_c = max(s_c, min(e_v, eff_dur)) if eff_dur > 0 else max(s_c, e_v)
        if e_c <= s_c:
            continue
        if merged and (s_c - merged[-1][1]) < micro_gap_sec:
            merged[-1][1] = max(merged[-1][1], e_c)
        else:
            merged.append([s_c, e_c])

    out: list[dict] = []
    for s_c, e_c in merged:
        s_sec = round(s_c, 3)
        e_sec = round(e_c, 3)
        if e_sec <= s_sec:
            continue
        sf = int(round(s_sec * fps))
        ef = max(sf + 1, int(round(e_sec * fps)))
        if max_f > 0:
            sf = max(0, min(sf, max_f))
            ef = max(sf, min(ef, max_f))
            if ef <= sf:
                continue
        out.append({
            "start_sec": s_sec,
            "end_sec": e_sec,
            "start_f": sf,
            "end_f": ef,
            "timeline_start_f": sf,
            "timeline_end_f": ef,
            "duration_sec": round(e_sec - s_sec, 3),
        })
    return out


def detect_clip_speech_spans(
    pcm_f32le: bytes,
    duration_sec: float,
    fps: float = 30.0,
    *,
    models_dir: str | Path | None = None,
) -> dict:
    """Detect clip speech spans by combining 20ms soft-extended RMS hysteresis with lazy local Silero VAD."""
    rms = compute_rms_spans(
        pcm_f32le,
        duration_sec,
        fps=fps,
        pad_ms=0,
        merge_gap_ms=int(round(MICRO_GAP_MERGE_SEC * 1000)),
        min_speech_ms=80,
        soft_extend_ms=60,
    )
    if not pcm_f32le:
        rms["vad_used"] = False
        return rms
    usable = (len(pcm_f32le) // 4)
    eff_dur = float(duration_sec) if duration_sec and duration_sec > 0 else (usable / float(SR))
    vad_spans = _run_local_silero_vad_spans(pcm_f32le, eff_dur, models_dir=models_dir)
    islands = union_refine_speech_spans(
        rms["speech_islands"], vad_spans, eff_dur, fps=fps, micro_gap_sec=MICRO_GAP_MERGE_SEC
    )
    if islands:
        sp_s_sec = islands[0]["start_sec"]
        sp_e_sec = islands[-1]["end_sec"]
        act_dur = round(sum(isl["duration_sec"] for isl in islands), 3)
        sp_s_f = islands[0]["start_f"]
        sp_e_f = islands[-1]["end_f"]
    else:
        sp_s_sec, sp_e_sec, act_dur = 0.0, 0.0, 0.0
        sp_s_f, sp_e_f = 0, 0
    return {
        "rms_peak": rms["rms_peak"],
        "noise_floor": rms["noise_floor"],
        "speech_start_sec": round(sp_s_sec, 3),
        "speech_end_sec": round(sp_e_sec, 3),
        "active_dur_sec": round(act_dur, 3),
        "speech_start_f": sp_s_f,
        "speech_end_f": sp_e_f,
        "speech_islands": islands,
        "vad_used": vad_spans is not None,
    }


def _extract_pcm_f32le(clip_path: Path) -> bytes | None:
    ffmpeg = _find_bin("ffmpeg")
    try:
        proc = subprocess.run(
            [ffmpeg, "-v", "error", "-i", str(clip_path), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
            capture_output=True,
        )
    except OSError:
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout


def analyze_clip_rms(clip_path: Path, has_audio: bool, duration_sec: float, fps: float = 30.0) -> dict:
    if not has_audio:
        return detect_clip_speech_spans(b"", duration_sec, fps=fps)
    pcm = _extract_pcm_f32le(clip_path)
    if pcm is None:
        return detect_clip_speech_spans(b"", duration_sec, fps=fps)
    return detect_clip_speech_spans(pcm, duration_sec, fps=fps)


def _normalize_orig_islands(raw_islands: list[dict], orig_frames: int, eff_fps: float) -> list[dict]:
    clip_dur = orig_frames / eff_fps
    out: list[dict] = []
    for isl in raw_islands or []:
        if not isinstance(isl, dict):
            continue
        s_sec = max(0.0, min(clip_dur, float(isl.get("start_sec") or 0.0)))
        e_sec = max(s_sec, min(clip_dur, float(isl.get("end_sec") or 0.0)))
        if e_sec <= s_sec:
            continue
        sf = int(isl.get("start_f") if isl.get("start_f") is not None else round(s_sec * eff_fps))
        ef = int(isl.get("end_f") if isl.get("end_f") is not None else max(sf + 1, round(e_sec * eff_fps)))
        sf = max(0, min(sf, orig_frames))
        ef = max(sf, min(ef, orig_frames))
        if ef <= sf:
            continue
        out.append({"start_sec": s_sec, "end_sec": e_sec, "start_f": sf, "end_f": ef})
    out.sort(key=lambda x: (x["start_sec"], x["end_sec"]))
    return out


def _remap_clip_speech_islands(
    orig_islands: list[dict],
    kept_pairs: list[tuple[int, int]],
    tl_start_f: int,
    eff_fps: float,
) -> list[dict]:
    """Remap source-clip speech islands onto the post-cut clip-local & master timeline frame space."""
    total_post_f = sum(out_f - in_f for in_f, out_f in kept_pairs)
    post_dur = total_post_f / eff_fps
    remapped: list[dict] = []
    local_cursor = 0
    for in_f, out_f in kept_pairs:
        seg_len = out_f - in_f
        sub_in_s = in_f / eff_fps
        sub_out_s = out_f / eff_fps
        local_s_sec = local_cursor / eff_fps
        for isl in orig_islands:
            ov_sf = max(in_f, int(isl["start_f"]))
            ov_ef = min(out_f, int(isl["end_f"]))
            ov_s = max(sub_in_s, float(isl["start_sec"]))
            ov_e = min(sub_out_s, float(isl["end_sec"]))
            if ov_ef <= ov_sf or ov_e <= ov_s:
                continue
            new_sf = max(0, min(total_post_f, local_cursor + (ov_sf - in_f)))
            new_ef = max(new_sf, min(total_post_f, local_cursor + (ov_ef - in_f)))
            if new_ef <= new_sf:
                continue
            new_s_sec = round(max(0.0, min(post_dur, local_s_sec + (ov_s - sub_in_s))), 3)
            new_e_sec = round(max(new_s_sec, min(post_dur, local_s_sec + (ov_e - sub_in_s))), 3)
            if new_e_sec <= new_s_sec:
                new_e_sec = round(min(post_dur, new_ef / eff_fps), 3)
            if remapped and new_sf <= remapped[-1]["end_f"]:
                remapped[-1]["end_f"] = max(remapped[-1]["end_f"], new_ef)
                remapped[-1]["timeline_end_f"] = tl_start_f + remapped[-1]["end_f"]
                remapped[-1]["end_sec"] = max(remapped[-1]["end_sec"], new_e_sec)
                remapped[-1]["duration_sec"] = round(
                    max(0.0, remapped[-1]["end_sec"] - remapped[-1]["start_sec"]), 3
                )
            else:
                remapped.append({
                    "start_sec": new_s_sec,
                    "end_sec": new_e_sec,
                    "start_f": new_sf,
                    "end_f": new_ef,
                    "timeline_start_f": tl_start_f + new_sf,
                    "timeline_end_f": tl_start_f + new_ef,
                    "duration_sec": round(max(0.0, new_e_sec - new_s_sec), 3),
                })
        local_cursor += seg_len
    return remapped


def plan_breath_cuts(
    clips: list[dict],
    ref_fps: float,
    *,
    pause_min_sec: float = DEFAULT_PAUSE_MIN_SEC,
    breath_cut_enabled: bool = True,
) -> tuple[list[dict], dict]:
    """Plan frame-quantized kept_subclips across ordered clips [0..N-1] and remap clip metadata."""
    eff_fps = float(ref_fps) if 0.0 < float(ref_fps) <= 120.0 else 30.0
    p_min = max(0.05, float(pause_min_sec))
    n_clips = len(clips)

    orig_f_list: list[int] = []
    norm_islands_list: list[list[dict]] = []
    for c in clips:
        orig_f = max(1, int(c.get("orig_frames") or c.get("frames") or 1))
        orig_f_list.append(orig_f)
        src_isl = c.get("orig_speech_islands") if "orig_speech_islands" in c else c.get("speech_islands", [])
        norm_islands_list.append(_normalize_orig_islands(src_isl, orig_f, eff_fps))

    all_kept: list[list[tuple[int, int]]] = []
    for i, c in enumerate(clips):
        orig_f = orig_f_list[i]
        clip_dur = orig_f / eff_fps
        islands = norm_islands_list[i]
        if not breath_cut_enabled:
            all_kept.append([(0, orig_f)])
            continue
        if not islands:
            print(
                f"WARNING: clip #{i + 1} ({c.get('filename', '')}) has 0 detected speech islands; "
                f"keeping full [0, {orig_f}) frames",
                file=sys.stderr,
            )
            all_kept.append([(0, orig_f)])
            continue

        first_s = islands[0]["start_sec"]
        last_e = islands[-1]["end_sec"]
        start_sec = 0.0
        if i == 0:
            if first_s > EDGE_DEAD_AIR_TRIGGER_SEC:
                start_sec = max(0.0, first_s - EDGE_DEAD_AIR_PAD_SEC)
        elif norm_islands_list[i - 1]:
            prev_dur = orig_f_list[i - 1] / eff_fps
            prev_tail = max(0.0, prev_dur - norm_islands_list[i - 1][-1]["end_sec"])
            if (prev_tail + max(0.0, first_s)) >= p_min - 1e-9:
                start_sec = max(0.0, first_s - CROSS_CLIP_HALF_PAD_SEC)

        end_sec = clip_dur
        if i == n_clips - 1:
            if (clip_dur - last_e) > EDGE_DEAD_AIR_TRIGGER_SEC:
                end_sec = min(clip_dur, last_e + EDGE_DEAD_AIR_PAD_SEC)
        elif norm_islands_list[i + 1]:
            tail_sil = max(0.0, clip_dur - last_e)
            next_head = max(0.0, norm_islands_list[i + 1][0]["start_sec"])
            if (tail_sil + next_head) >= p_min - 1e-9:
                end_sec = min(clip_dur, last_e + CROSS_CLIP_HALF_PAD_SEC)

        sub_secs: list[tuple[float, float]] = []
        cur_s = start_sec
        for k in range(len(islands) - 1):
            cur_e_sp = islands[k]["end_sec"]
            nxt_s_sp = islands[k + 1]["start_sec"]
            gap = nxt_s_sp - cur_e_sp
            if gap >= p_min - 1e-9:
                if gap < 1.00 - 1e-9:
                    half_m = 0.15
                elif gap < 1.50 - 1e-9:
                    half_m = 0.175
                else:
                    half_m = 0.20
                half_m = min(half_m, max(0.0, gap * 0.5))
                cut_out = min(clip_dur, max(cur_s, cur_e_sp + half_m))
                sub_secs.append((cur_s, cut_out))
                cur_s = max(cut_out, min(clip_dur, max(0.0, nxt_s_sp - half_m)))
        sub_secs.append((cur_s, max(cur_s, end_sec)))

        raw_f: list[tuple[int, int]] = []
        for s_v, e_v in sub_secs:
            in_f = max(0, min(orig_f - 1, int(round(s_v * eff_fps))))
            out_f = max(in_f + 1, min(orig_f, int(round(e_v * eff_fps))))
            raw_f.append((in_f, out_f))
        raw_f.sort(key=lambda x: (x[0], x[1]))
        merged_f: list[list[int]] = []
        for in_f, out_f in raw_f:
            if merged_f and in_f <= merged_f[-1][1] + 1:
                merged_f[-1][1] = max(merged_f[-1][1], out_f)
            else:
                merged_f.append([in_f, out_f])
        all_kept.append([(a, b) for a, b in merged_f] if merged_f else [(0, orig_f)])

    intro_cut = 1 if (n_clips > 0 and all_kept[0][0][0] > 0) else 0
    outro_cut = 1 if (n_clips > 0 and all_kept[-1][-1][1] < orig_f_list[-1]) else 0
    intra_cuts = sum(max(0, len(kp) - 1) for kp in all_kept)
    cross_cuts = sum(
        1
        for i in range(max(0, n_clips - 1))
        if (all_kept[i][-1][1] < orig_f_list[i] or all_kept[i + 1][0][0] > 0)
    )
    cuts_count = intro_cut + outro_cut + intra_cuts + cross_cuts
    subclips_count = sum(len(kp) for kp in all_kept)
    orig_total_frames = sum(orig_f_list)

    out_clips: list[dict] = []
    tl_cursor = 0
    for i, c in enumerate(clips):
        item = dict(c)
        item.pop("orig_speech_islands", None)
        orig_f = orig_f_list[i]
        orig_dur = round(float(c.get("orig_duration_sec") or c.get("duration_sec") or (orig_f / eff_fps)), 4)
        kp = all_kept[i]
        post_f = sum(out_f - in_f for in_f, out_f in kp)
        kept_records: list[dict] = []
        sub_tl = tl_cursor
        for in_f, out_f in kp:
            seg_f = out_f - in_f
            kept_records.append({
                "in_f": in_f,
                "out_f": out_f,
                "tl_start_f": sub_tl,
                "tl_end_f": sub_tl + seg_f,
            })
            sub_tl += seg_f
        remapped_isl = _remap_clip_speech_islands(norm_islands_list[i], kp, tl_cursor, eff_fps)
        if remapped_isl:
            sp_s_sec = remapped_isl[0]["start_sec"]
            sp_e_sec = remapped_isl[-1]["end_sec"]
            act_dur = round(sum(x["duration_sec"] for x in remapped_isl), 3)
            sp_sf = remapped_isl[0]["start_f"]
            sp_ef = remapped_isl[-1]["end_f"]
        else:
            sp_s_sec, sp_e_sec, act_dur = 0.0, 0.0, 0.0
            sp_sf, sp_ef = 0, 0
        item["orig_frames"] = orig_f
        item["orig_duration_sec"] = orig_dur
        item["frames"] = post_f
        item["duration_sec"] = round(post_f / eff_fps, 4)
        item["start_frame"] = tl_cursor
        item["end_frame"] = tl_cursor + post_f
        item["kept_subclips"] = kept_records
        item["speech_islands"] = remapped_isl
        item["speech_start_sec"] = round(sp_s_sec, 3)
        item["speech_end_sec"] = round(sp_e_sec, 3)
        item["active_dur_sec"] = round(act_dur, 3)
        item["speech_start_f"] = sp_sf
        item["speech_end_f"] = sp_ef
        item["timeline_speech_start_f"] = tl_cursor + sp_sf
        item["timeline_speech_end_f"] = tl_cursor + sp_ef
        out_clips.append(item)
        tl_cursor += post_f

    trimmed_frames = max(0, orig_total_frames - tl_cursor)
    stats = {
        "cuts_count": int(cuts_count),
        "subclips_count": int(subclips_count),
        "orig_total_frames": int(orig_total_frames),
        "master_frames": int(tl_cursor),
        "trimmed_frames": int(trimmed_frames),
        "trimmed_sec": round(trimmed_frames / eff_fps, 3),
    }
    return out_clips, stats


def write_order_report(
    report_path: Path,
    clips: list[dict],
    order_source: str,
    confirmed: bool,
    concat_mode: str,
    dedup_count: int = 0,
    *,
    breath_cut_enabled: bool = True,
    pause_min_sec: float = DEFAULT_PAUSE_MIN_SEC,
    breath_cut_stats: dict | None = None,
) -> None:
    report_path.parent.mkdir(parents=True, exist_ok=True)
    total_f = sum(c["frames"] for c in clips)
    ref = clips[0]
    eff_fps = float(ref["fps"]) if float(ref["fps"]) > 0 else 30.0
    dedup_note = f" | 去重跳过同名散片：`{dedup_count}` 个" if dedup_count > 0 else ""
    lines = [
        "# Flow 切片排序与音频语音区间报告",
        "",
        f"- 状态：**{'已确认执行拼接' if confirmed else '待用户确认顺序（尚未生成母版）'}**",
        f"- 排序依据：`{order_source}`（规则：zip 内条目顺序 → 散片文件下载/修改时间；或 `--order` 清单）",
        f"- 分辨率/帧率：`{ref['width']}x{ref['height']} @ {ref['fps']}fps`",
        f"- 切片数量：`{len(clips)}` 段 | 合计真实帧数：`{total_f}` 帧 | 拼接模式：`{concat_mode}`{dedup_note}",
        "",
        "| 顺位 | 文件名 | 来源 | 帧数 (起..止) | 时长(s) | 语音区间(s) | 峰值RMS | 排序说明 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for c in clips:
        orig_f = int(c.get("orig_frames") or c["frames"])
        f_note = f"{c['frames']}/{orig_f}" if orig_f != c["frames"] else f"{c['frames']}"
        lines.append(
            f"| {c['index']} | `{c['filename']}` | `{c['origin']}` | "
            f"{f_note} ({c['start_frame']}..{c['end_frame']}) | {c['duration_sec']:.2f} | "
            f"{c['speech_start_sec']:.2f}~{c['speech_end_sec']:.2f} | {c['rms_peak']:.4f} | {c['reason']} |"
        )

    st = breath_cut_stats or {}
    orig_tot = int(st.get("orig_total_frames") or sum(int(c.get("orig_frames") or c["frames"]) for c in clips))
    post_tot = int(st.get("master_frames") or total_f)
    trim_f = int(st.get("trimmed_frames") or max(0, orig_tot - post_tot))
    trim_s = float(st.get("trimmed_sec") if st.get("trimmed_sec") is not None else round(trim_f / eff_fps, 3))
    cuts_n = int(st.get("cuts_count") or 0)
    subs_n = int(st.get("subclips_count") or sum(len(c.get("kept_subclips") or [1]) for c in clips))
    lines.extend([
        "",
        "## 气口粗剪摘要",
        "",
        (
            f"- 气口粗剪：**已启用**（阈值 `>= {pause_min_sec:.2f}s`，首尾保护垫 `0.12s`，跨片/片内保留 `0.30s~0.40s` 自然呼吸余量，`12ms` 防爆音微淡入淡出）"
            if breath_cut_enabled
            else "- 气口粗剪：**已关闭**（`--no-breath-cut`，原长无损拼接）"
        ),
        f"- 帧数与时长变化：原始 `{orig_tot}` 帧（`{orig_tot / eff_fps:.2f}s`） → 粗剪后 `{post_tot}` 帧（`{post_tot / eff_fps:.2f}s`）",
        f"- 气口剪辑统计：剪点 `{cuts_n}` 处 | 保留子片段 `{subs_n}` 段 | 累计剪除静音 `{trim_f}` 帧（`{trim_s:.2f}s`）",
    ])
    for c in clips:
        subs = c.get("kept_subclips") or []
        orig_f = int(c.get("orig_frames") or c["frames"])
        if subs and (len(subs) > 1 or subs[0].get("in_f", 0) > 0 or subs[-1].get("out_f", orig_f) < orig_f):
            spans_txt = ", ".join(f"[{s['in_f']}..{s['out_f']})" for s in subs)
            lines.append(f"  - 第 {c['index']} 段 `{c['filename']}`：原始 `{orig_f}f` → 保留 `{c['frames']}f` {spans_txt}")

    if not confirmed:
        lines.extend([
            "",
            "> 请核对上表顺位：若确认无误，请追加 `--yes` 重新运行；如需调整顺序，请将期望文件名按行写入 `order.txt` 并传 `--order order.txt`。",
        ])
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _concat_master(clips: list[dict], out_mp4: Path, can_copy: bool, ref_fps: float) -> str:
    ffmpeg = _find_bin("ffmpeg")
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    eff_fps = float(ref_fps) if 0.0 < float(ref_fps) <= 120.0 else 30.0
    expected_frames = sum(int(c["frames"]) for c in clips)
    tol = max(0.15, 2.0 / max(1e-6, eff_fps))

    if can_copy:
        list_path = out_mp4.parent / "_concat_list.txt"
        list_lines = []
        for c in clips:
            posix = Path(c["path"]).resolve().as_posix().replace("'", r"'\''")
            list_lines.append(f"file '{posix}'")
        list_path.write_text("\n".join(list_lines) + "\n", encoding="utf-8")
        try:
            proc = subprocess.run(
                [ffmpeg, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(list_path), "-c", "copy", str(out_mp4)],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            if proc.returncode == 0 and out_mp4.is_file() and out_mp4.stat().st_size > 0:
                copy_meta = probe_clip(out_mp4)
                copy_frames = int(copy_meta["frames"])
                copy_expected_dur = copy_frames / max(1e-6, eff_fps)
                copy_drift = abs(float(copy_meta["duration_sec"]) - copy_expected_dur)
                copy_v_dur = float(copy_meta.get("video_duration_sec") or copy_meta.get("duration_sec") or 0.0)
                copy_a_dur = float(copy_meta.get("audio_duration_sec") or 0.0)
                av_drift = (
                    abs(copy_a_dur - copy_v_dur)
                    if (copy_meta.get("has_audio") and copy_a_dur > 0.0 and copy_v_dur > 0.0)
                    else 0.0
                )
                if copy_drift <= tol and abs(copy_frames - expected_frames) <= 1 and av_drift <= 0.04:
                    return "copy"
                print(
                    f"WARNING: copy concat drift (pts={copy_drift:.4f}s/tol={tol:.4f}s, "
                    f"av={av_drift:.4f}s/0.04s, frames {copy_frames} vs {expected_frames}); "
                    "falling back to CFR reencode",
                    file=sys.stderr,
                )
                out_mp4.unlink(missing_ok=True)
        finally:
            if list_path.exists():
                list_path.unlink()

    # Clean CFR re-encode fallback when stream copy has PTS/duration drift or incompatible streams
    inputs: list[str] = []
    fc_parts: list[str] = []
    concat_inputs: list[str] = []
    fps_int = max(1, int(round(eff_fps)))
    fps_expr = str(fps_int) if abs(eff_fps - fps_int) < 0.01 else f"{eff_fps:.6f}"
    any_audio = any(c["has_audio"] for c in clips)
    for i, c in enumerate(clips):
        inputs.extend(["-i", str(c["path"])])
        clip_frames = max(1, int(c.get("frames") or round(float(c["duration_sec"]) * eff_fps)))
        clip_dur = clip_frames / eff_fps
        fc_parts.append(f"[{i}:v]setpts=N/{eff_fps:.6f}/TB,setsar=1,format=yuv420p[v{i}]")
        concat_inputs.append(f"[v{i}]")
        if any_audio:
            if c["has_audio"]:
                fc_parts.append(
                    f"[{i}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
                    f"asetpts=PTS-STARTPTS,apad=whole_dur={clip_dur:.6f},atrim=0:{clip_dur:.6f},"
                    f"asetpts=PTS-STARTPTS[a{i}]"
                )
            else:
                fc_parts.append(f"anullsrc=r=48000:cl=stereo:d={clip_dur:.6f}[a{i}]")
            concat_inputs.append(f"[a{i}]")

    a_opt = "1" if any_audio else "0"
    map_tail = "[catv][outa]" if any_audio else "[catv]"
    fc_parts.append(f"{''.join(concat_inputs)}concat=n={len(clips)}:v=1:a={a_opt}{map_tail}")
    fc_parts.append(f"[catv]setpts=N/{eff_fps:.6f}/TB[outv]")
    cmd = [
        ffmpeg, "-y", "-v", "error", *inputs,
        "-filter_complex", ";".join(fc_parts),
        "-map", "[outv]",
    ]
    if any_audio:
        cmd.extend(["-map", "[outa]", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"])
    else:
        cmd.append("-an")
    cmd.extend([
        "-r", fps_expr,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
        str(out_mp4),
    ])
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0 or not out_mp4.is_file() or out_mp4.stat().st_size == 0:
        raise RuntimeError(f"FFmpeg reencode concat failed (exit {proc.returncode}):\n{proc.stderr}")
    return "reencode"


def _render_breath_cut_master(clips: list[dict], out_mp4: Path, ref_fps: float) -> str:
    """Render frame-accurate breath-cut 母版.mp4 via UTF-8 -filter_complex_script with 12ms anti-click afade."""
    ffmpeg = _find_bin("ffmpeg")
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    eff_fps = float(ref_fps) if 0.0 < float(ref_fps) <= 120.0 else 30.0
    fps_int = max(1, int(round(eff_fps)))
    fps_expr = str(fps_int) if abs(eff_fps - fps_int) < 0.01 else f"{eff_fps:.6f}"

    sub_entries: list[dict] = []
    for c in clips:
        orig_f = max(1, int(c.get("orig_frames") or c.get("frames") or 1))
        subs = c.get("kept_subclips") or [{"in_f": 0, "out_f": orig_f}]
        for sc in subs:
            in_f = int(sc["in_f"])
            out_f = int(sc["out_f"])
            if out_f <= in_f:
                continue
            sub_entries.append({
                "clip": c,
                "in_f": in_f,
                "out_f": out_f,
                "orig_f": orig_f,
                "head_trimmed": in_f > 0,
                "tail_trimmed": out_f < orig_f,
            })
    if not sub_entries:
        raise ValueError("No kept subclips to render")

    inputs: list[str] = []
    fc_parts: list[str] = []
    concat_inputs: list[str] = []
    m_total = len(sub_entries)
    for m, sub in enumerate(sub_entries):
        c = sub["clip"]
        in_f = sub["in_f"]
        out_f = sub["out_f"]
        seg_frames = out_f - in_f
        in_s = in_f / eff_fps
        out_s = out_f / eff_fps
        seg_dur = seg_frames / eff_fps
        fade_in = sub["head_trimmed"] or (m > 0 and sub_entries[m - 1]["tail_trimmed"])
        fade_out = sub["tail_trimmed"] or (m + 1 < m_total and sub_entries[m + 1]["head_trimmed"])

        inputs.extend(["-i", str(c["path"])])
        fc_parts.append(
            f"[{m}:v]trim=start_frame={in_f}:end_frame={out_f},"
            f"setpts=PTS-STARTPTS,setpts=N/{eff_fps:.6f}/TB,setsar=1,format=yuv420p[v{m}]"
        )
        if c.get("has_audio"):
            a_chain = [
                f"atrim=start={in_s:.6f}:end={out_s:.6f}",
                "asetpts=PTS-STARTPTS",
                "aformat=sample_rates=48000:channel_layouts=stereo",
                f"apad=whole_dur={seg_dur:.6f}",
                f"atrim=0:{seg_dur:.6f}",
                "asetpts=PTS-STARTPTS",
            ]
            fade_d = min(AFADE_TRIM_SEC, seg_dur * 0.4)
            if fade_in and fade_d >= 0.001:
                a_chain.append(f"afade=t=in:st=0:d={fade_d:.6f}")
            if fade_out and fade_d >= 0.001:
                a_chain.append(f"afade=t=out:st={max(0.0, seg_dur - fade_d):.6f}:d={fade_d:.6f}")
            fc_parts.append(f"[{m}:a]{','.join(a_chain)}[a{m}]")
        else:
            fc_parts.append(f"anullsrc=r=48000:cl=stereo:d={seg_dur:.6f}[a{m}]")
        concat_inputs.extend([f"[v{m}]", f"[a{m}]"])

    fc_parts.append(f"{''.join(concat_inputs)}concat=n={m_total}:v=1:a=1[catv][outa]")
    fc_parts.append(f"[catv]setpts=N/{eff_fps:.6f}/TB[outv]")

    fc_script_path = out_mp4.parent / f".tmp_breath_cut_{os.getpid()}.fc.txt"
    fc_script_path.write_text(";\n".join(fc_parts) + "\n", encoding="utf-8")
    try:
        cmd = [
            ffmpeg, "-y", "-v", "error", *inputs,
            "-filter_complex_script", str(fc_script_path),
            "-map", "[outv]", "-map", "[outa]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
            "-r", fps_expr,
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            str(out_mp4),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    finally:
        fc_script_path.unlink(missing_ok=True)
    if proc.returncode != 0 or not out_mp4.is_file() or out_mp4.stat().st_size == 0:
        raise RuntimeError(f"FFmpeg breath-cut render failed (exit {proc.returncode}):\n{proc.stderr}")
    return "breath_cut"


def extract_master_audio(master_mp4: Path, out_dir: Path) -> Path:
    """Extract lightweight stitched review audio atomically (mono 44.1kHz 64k MP3, fallback AAC M4A)."""
    ffmpeg = _find_bin("ffmpeg")
    out_p = Path(out_dir).resolve()
    out_p.mkdir(parents=True, exist_ok=True)
    mp3_path = out_p / "母版_音频.mp3"
    m4a_path = out_p / "母版_音频.m4a"
    tmp_mp3 = out_p / ".tmp_母版_音频.mp3"
    tmp_m4a = out_p / ".tmp_母版_音频.m4a"

    cmd_mp3 = [
        ffmpeg, "-y", "-v", "error",
        "-i", str(master_mp4),
        "-vn", "-ac", "1", "-ar", "44100",
        "-c:a", "libmp3lame", "-b:a", "64k",
        str(tmp_mp3),
    ]
    proc = subprocess.run(cmd_mp3, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode == 0 and tmp_mp3.is_file() and tmp_mp3.stat().st_size > 0:
        os.replace(tmp_mp3, mp3_path)
        m4a_path.unlink(missing_ok=True)
        return mp3_path
    tmp_mp3.unlink(missing_ok=True)

    cmd_m4a = [
        ffmpeg, "-y", "-v", "error",
        "-i", str(master_mp4),
        "-vn", "-ac", "1", "-ar", "44100",
        "-c:a", "aac", "-b:a", "64k",
        str(tmp_m4a),
    ]
    proc2 = subprocess.run(cmd_m4a, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc2.returncode == 0 and tmp_m4a.is_file() and tmp_m4a.stat().st_size > 0:
        os.replace(tmp_m4a, m4a_path)
        mp3_path.unlink(missing_ok=True)
        return m4a_path
    tmp_m4a.unlink(missing_ok=True)
    raise RuntimeError(
        f"Failed to extract master review audio from {master_mp4}: "
        f"libmp3lame exit {proc.returncode} ({proc.stderr.strip()}); "
        f"aac exit {proc2.returncode} ({proc2.stderr.strip()})"
    )


def try_reuse_existing(
    out_p: Path,
    ordered: list[dict],
    *,
    breath_cut_enabled: bool = True,
    pause_min_sec: float = DEFAULT_PAUSE_MIN_SEC,
) -> dict | None:
    """Return reused assemble result if 母版.mp4, clips.json, keeps.json, and breath-cut config match."""
    master_mp4 = out_p / "母版.mp4"
    clips_json_p = out_p / "clips.json"
    keeps_json_p = out_p / "keeps.json"
    if not (
        master_mp4.is_file()
        and master_mp4.stat().st_size > 0
        and clips_json_p.is_file()
        and keeps_json_p.is_file()
    ):
        return None
    try:
        clips_data = json.loads(clips_json_p.read_text(encoding="utf-8-sig"))
        keeps_data = json.loads(keeps_json_p.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None

    if clips_data.get("breath_cut_version") != BREATH_CUT_VERSION:
        return None
    if clips_data.get("breath_cut_enabled") is not bool(breath_cut_enabled):
        return None
    cached_pause_min = clips_data.get("pause_min_sec")
    if cached_pause_min is None:
        return None
    try:
        if abs(float(cached_pause_min) - float(pause_min_sec)) > 1e-6:
            return None
    except (TypeError, ValueError):
        return None

    existing_clips = clips_data.get("clips")
    if not isinstance(existing_clips, list) or not existing_clips:
        return None
    if [c.get("filename") for c in existing_clips] != [it["filename"] for it in ordered]:
        return None

    master_mtime = master_mp4.stat().st_mtime
    for ec, it in zip(existing_clips, ordered):
        cur_p = Path(it["path"])
        try:
            cur_st = cur_p.stat()
        except OSError:
            return None
        if ec.get("file_size") is not None:
            if int(ec["file_size"]) != cur_st.st_size:
                return None
        elif not it.get("is_zip") and cur_st.st_mtime > master_mtime + 1.0:
            return None

    w = int(clips_data.get("width") or existing_clips[0].get("width") or 0)
    h = int(clips_data.get("height") or existing_clips[0].get("height") or 0)

    keeps_dirty = False
    if w > 0 and keeps_data.get("width") != w:
        keeps_data["width"] = w
        keeps_dirty = True
    if h > 0 and keeps_data.get("height") != h:
        keeps_data["height"] = h
        keeps_dirty = True
    if keeps_dirty:
        keeps_json_p.write_text(json.dumps(keeps_data, ensure_ascii=False, indent=2), encoding="utf-8")

    if "master_has_audio" in clips_data:
        master_has_audio = bool(clips_data["master_has_audio"])
    elif all("has_audio" in c for c in existing_clips):
        master_has_audio = any(bool(c["has_audio"]) for c in existing_clips)
    else:
        try:
            master_has_audio = bool(probe_clip(master_mp4).get("has_audio"))
        except Exception:
            master_has_audio = False

    clips_dirty = False
    audio_path: Path | None = None
    if master_has_audio:
        # Prefer fresh out_p/母版_音频.* with mtime >= master_mp4.mtime over stale external paths
        cand_paths: list[Path] = [out_p / "母版_音频.mp3", out_p / "母版_音频.m4a"]
        existing_audio_str = str(clips_data.get("master_audio") or "").strip()
        if existing_audio_str:
            ep = Path(existing_audio_str)
            if ep not in cand_paths:
                cand_paths.append(ep)
        for cand in cand_paths:
            try:
                if cand.is_file() and cand.stat().st_size > 0 and cand.stat().st_mtime >= master_mtime - 0.5:
                    audio_path = cand.resolve()
                    break
            except OSError:
                continue
        if audio_path is None:
            audio_path = extract_master_audio(master_mp4, out_p)
        if clips_data.get("master_audio") != str(audio_path):
            clips_data["master_audio"] = str(audio_path)
            clips_dirty = True
    else:
        if clips_data.get("master_audio") != "":
            clips_data["master_audio"] = ""
            clips_dirty = True

    if w > 0 and clips_data.get("width") != w:
        clips_data["width"] = w
        clips_dirty = True
    if h > 0 and clips_data.get("height") != h:
        clips_data["height"] = h
        clips_dirty = True
    if clips_data.get("master_has_audio") != master_has_audio:
        clips_data["master_has_audio"] = master_has_audio
        clips_dirty = True

    for ec, it in zip(existing_clips, ordered):
        needs_island_backfill = not isinstance(ec.get("speech_islands"), list)
        needs_nf_backfill = "noise_floor" not in ec or ec.get("noise_floor") is None
        if not needs_island_backfill and not needs_nf_backfill:
            continue
        c_fps = float(ec.get("fps") or clips_data.get("fps") or 30.0)
        c_dur = float(ec.get("duration_sec") or 0.0)
        c_frames = int(ec.get("frames") or 0)
        c_start_f = int(ec.get("start_frame") or 0)
        c_has_audio = bool(ec.get("has_audio", master_has_audio))
        recomputed = None
        if needs_island_backfill and c_has_audio and Path(it["path"]).is_file():
            pcm_res = _extract_pcm_f32le(Path(it["path"]))
            if pcm_res:
                recomputed = compute_rms_spans(pcm_res, c_dur, fps=c_fps)
        if recomputed is not None:
            ec["rms_peak"] = recomputed["rms_peak"]
            ec["noise_floor"] = recomputed["noise_floor"]
            ec["speech_start_sec"] = recomputed["speech_start_sec"]
            ec["speech_end_sec"] = recomputed["speech_end_sec"]
            ec["active_dur_sec"] = recomputed["active_dur_sec"]
            sp_sf = min(c_frames, recomputed["speech_start_f"]) if c_frames > 0 else recomputed["speech_start_f"]
            sp_ef = min(c_frames, recomputed["speech_end_f"]) if c_frames > 0 else recomputed["speech_end_f"]
            ec["speech_start_f"] = sp_sf
            ec["speech_end_f"] = sp_ef
            ec["timeline_speech_start_f"] = c_start_f + sp_sf
            ec["timeline_speech_end_f"] = c_start_f + sp_ef
            ec["speech_islands"] = _attach_timeline_islands(
                recomputed["speech_islands"], c_start_f, c_frames
            )
        else:
            if needs_island_backfill:
                sp_s = float(ec.get("speech_start_sec") or 0.0)
                sp_e = float(ec.get("speech_end_sec") or 0.0)
                sf = int(ec["speech_start_f"]) if "speech_start_f" in ec else int(round(sp_s * c_fps))
                ef = int(ec["speech_end_f"]) if "speech_end_f" in ec else int(round(sp_e * c_fps))
                if c_frames > 0:
                    sf = max(0, min(sf, c_frames))
                    ef = max(sf, min(ef, c_frames))
                if sp_e > sp_s and ef > sf:
                    ec["speech_islands"] = [{
                        "start_sec": round(sp_s, 3),
                        "end_sec": round(sp_e, 3),
                        "start_f": sf,
                        "end_f": ef,
                        "timeline_start_f": c_start_f + sf,
                        "timeline_end_f": c_start_f + ef,
                        "duration_sec": round(sp_e - sp_s, 3),
                    }]
                else:
                    ec["speech_islands"] = []
            if needs_nf_backfill:
                ec["noise_floor"] = 0.002
        clips_dirty = True

    if clips_dirty:
        clips_json_p.write_text(json.dumps(clips_data, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "ok": True,
        "status": "REUSED",
        "reused": True,
        "clips_count": len(existing_clips),
        "fps": int(clips_data.get("fps") or keeps_data.get("fps") or 30),
        "width": w,
        "height": h,
        "total_frames": int(clips_data.get("total_frames") or 0),
        "master_frames": int(clips_data.get("master_frames") or 0),
        "expected_duration_sec": float(clips_data.get("expected_duration_sec") or 0.0),
        "actual_duration_sec": float(clips_data.get("actual_duration_sec") or 0.0),
        "pts_drift_sec": float(clips_data.get("pts_drift_sec") or 0.0),
        "dedup_count": int(clips_data.get("dedup_count") or 0),
        "concat_mode": str(clips_data.get("concat_mode") or "reused"),
        "breath_cut_version": str(clips_data.get("breath_cut_version") or BREATH_CUT_VERSION),
        "breath_cut_enabled": bool(clips_data.get("breath_cut_enabled", breath_cut_enabled)),
        "pause_min_sec": float(clips_data.get("pause_min_sec", pause_min_sec)),
        "breath_cut_stats": dict(clips_data.get("breath_cut_stats") or {}),
        "master_mp4": str(master_mp4),
        "master_audio": str(audio_path) if audio_path else "",
        "keeps_json": str(keeps_json_p),
        "clips_json": str(clips_json_p),
        "report": str(clips_data.get("report_file") or (out_p / "排序依据报告.md")),
    }


def assemble_clips(
    input_dir: str | Path,
    out_dir: str | Path,
    *,
    order_file: str | Path | None = None,
    yes: bool = False,
    project_dir: str | Path | None = None,
    reuse_existing: bool = False,
    pause_min_sec: float = DEFAULT_PAUSE_MIN_SEC,
    no_breath_cut: bool = False,
    script_file: str | Path | None = None,
    force_unsafe_order: bool = False,
) -> dict:
    in_p = Path(input_dir).resolve()
    out_p = Path(out_dir).resolve()
    out_p.mkdir(parents=True, exist_ok=True)
    breath_cut_enabled = not bool(no_breath_cut)
    eff_pause_min = float(pause_min_sec)
    ctx = stage("A1_KB_ASSEMBLE", project_dir) if project_dir else nullcontext()

    with ctx:
        discover_stats: dict = {}
        discovered = discover_clips(in_p, extract_root=out_p / "_extracted", stats=discover_stats)
        if not discovered:
            raise ValueError(f"No video clips or .zip archives found in {input_dir}")
        dedup_count = int(discover_stats.get("dedup_count", 0))

        eff_order_file = Path(order_file) if order_file else discover_existing_order_file(
            in_p, out_p, Path(project_dir) if project_dir else None
        )
        order_list = _load_order_names(eff_order_file) if eff_order_file else None
        auto_order_source_override: str | None = None

        if order_list is None and not force_unsafe_order:
            is_unsafe, unsafe_reason = detect_unsafe_auto_order(discovered)
            if is_unsafe:
                # Attempt automatic audio-to-script ordering before blocking
                script_cand: Path | None = None
                if script_file and Path(script_file).is_file():
                    script_cand = Path(script_file)
                else:
                    for sc in (
                        in_p / "文案.txt",
                        (Path(project_dir) / "00_原片" / "文案.txt") if project_dir else None,
                    ):
                        if sc is not None and sc.is_file():
                            script_cand = sc
                            break

                if script_cand is not None:
                    script_txt = script_cand.read_text(encoding="utf-8-sig")
                    auto_res = auto_order_clips_against_script(discovered, script_txt, out_p)
                    if not auto_res.get("ok"):
                        return {
                            "ok": False,
                            "status": auto_res.get("status", "AUTO_ORDER_BLOCKED"),
                            "order_source": "unsafe_blocked",
                            "report": auto_res.get("report", str(out_p / "自动排序对照报告.md")),
                            "errors": auto_res.get("errors") or [unsafe_reason],
                            "clips": discovered,
                            "total_frames": 0,
                        }
                    order_list = auto_res["ordered_names"]
                    auto_order_source_override = "auto_audio_script"
                else:
                    report_path = out_p / "排序依据报告.md"
                    report_path.write_text(
                        "# 口播切片排序硬停拦截\n\n"
                        f"- ❌ 原因：{unsafe_reason}\n"
                        "- 解决方式：① 提供 `--order order.txt` 显式顺序清单；或 ② 提供 `--script 00_原片/文案.txt` 由脚本抽音频对照文案自动生成 `order.txt`。\n",
                        encoding="utf-8",
                    )
                    return {
                        "ok": False,
                        "status": "ORDER_UNSAFE_BLOCKED",
                        "order_source": "unsafe_blocked",
                        "report": str(report_path),
                        "errors": [unsafe_reason],
                        "clips": discovered,
                        "total_frames": 0,
                    }

        ordered, order_source = sort_discovered_clips(discovered, order_list=order_list)
        if auto_order_source_override:
            order_source = auto_order_source_override

        if reuse_existing:
            reused = try_reuse_existing(
                out_p,
                ordered,
                breath_cut_enabled=breath_cut_enabled,
                pause_min_sec=eff_pause_min,
            )
            if reused is not None:
                return reused

        raw_enriched: list[dict] = []
        raw_cursor_f = 0
        for idx, item in enumerate(ordered, 1):
            meta = probe_clip(item["path"])
            rms = analyze_clip_rms(item["path"], meta["has_audio"], meta["duration_sec"], fps=meta["fps"])
            frames = int(meta["frames"])
            raw_islands = list(rms.get("speech_islands", []))
            clip_islands = _attach_timeline_islands(raw_islands, raw_cursor_f, frames)
            sp_sf = min(frames, int(rms["speech_start_f"])) if frames > 0 else int(rms["speech_start_f"])
            sp_ef = min(frames, int(rms["speech_end_f"])) if frames > 0 else int(rms["speech_end_f"])
            clip_rms = dict(rms)
            clip_rms["speech_start_f"] = sp_sf
            clip_rms["speech_end_f"] = sp_ef
            clip_rms["speech_islands"] = clip_islands
            raw_enriched.append({
                "index": idx,
                "filename": item["filename"],
                "path": str(item["path"]),
                "file_size": item["path"].stat().st_size,
                "origin": item["origin"],
                "reason": item["reason"],
                "mtime": item["mtime"],
                "mtime_iso": _fmt_iso(item["mtime"]),
                **meta,
                **clip_rms,
                "orig_frames": frames,
                "orig_duration_sec": float(meta["duration_sec"]),
                "orig_speech_islands": raw_islands,
                "start_frame": raw_cursor_f,
                "end_frame": raw_cursor_f + frames,
                "timeline_speech_start_f": raw_cursor_f + sp_sf,
                "timeline_speech_end_f": raw_cursor_f + sp_ef,
            })
            raw_cursor_f += frames

        can_copy, reencode_reasons = validate_clip_compatibility(raw_enriched)
        ref_fps = float(raw_enriched[0]["fps"]) if 0.0 < float(raw_enriched[0]["fps"]) <= 120.0 else 30.0
        enriched, breath_stats = plan_breath_cuts(
            raw_enriched,
            ref_fps,
            pause_min_sec=eff_pause_min,
            breath_cut_enabled=breath_cut_enabled,
        )
        cursor_f = int(breath_stats["master_frames"])
        cuts_count = int(breath_stats["cuts_count"])
        planned_mode = "breath_cut" if cuts_count > 0 else ("copy" if can_copy else "reencode")
        confirmed = bool(yes or order_list is not None)
        report_path = out_p / "排序依据报告.md"
        write_order_report(
            report_path,
            enriched,
            order_source,
            confirmed,
            planned_mode,
            dedup_count=dedup_count,
            breath_cut_enabled=breath_cut_enabled,
            pause_min_sec=eff_pause_min,
            breath_cut_stats=breath_stats,
        )

        if not confirmed:
            return {
                "ok": False,
                "status": "CONFIRM_ORDER_REQUIRED",
                "order_source": order_source,
                "report": str(report_path),
                "clips": enriched,
                "total_frames": cursor_f,
                "orig_total_frames": int(breath_stats["orig_total_frames"]),
                "breath_cut_enabled": breath_cut_enabled,
                "pause_min_sec": eff_pause_min,
                "breath_cut_stats": breath_stats,
                "dedup_count": dedup_count,
            }

        master_mp4 = out_p / "母版.mp4"
        if cuts_count > 0:
            actual_mode = _render_breath_cut_master(enriched, master_mp4, ref_fps)
        else:
            actual_mode = _concat_master(enriched, master_mp4, can_copy, ref_fps)
        master_meta = probe_clip(master_mp4)
        master_frames = int(master_meta["frames"])
        if abs(master_frames - cursor_f) > 1:
            raise RuntimeError(
                f"Master frame count mismatch: assembled {master_frames} != sum(clips) {cursor_f}"
            )

        cand_fps = float(enriched[0]["fps"])
        if not (0.0 < cand_fps <= 120.0):
            m_fps = float(master_meta.get("fps") or 0.0)
            cand_fps = m_fps if (0.0 < m_fps <= 120.0) else 30.0
        fps_int = max(1, int(round(cand_fps)))

        if master_frames != cursor_f and enriched:
            delta_f = master_frames - cursor_f
            last_c = enriched[-1]
            if last_c["frames"] + delta_f >= 1:
                last_c["frames"] += delta_f
                last_c["end_frame"] += delta_f
                last_c["duration_sec"] = round(last_c["frames"] / cand_fps, 4)
                if last_c.get("kept_subclips"):
                    last_c["kept_subclips"][-1]["out_f"] = max(
                        last_c["kept_subclips"][-1]["in_f"] + 1,
                        last_c["kept_subclips"][-1]["out_f"] + delta_f,
                    )
                    last_c["kept_subclips"][-1]["tl_end_f"] += delta_f
                cursor_f = sum(int(c["frames"]) for c in enriched)

        breath_stats["master_frames"] = int(master_frames)
        breath_stats["trimmed_frames"] = max(0, int(breath_stats["orig_total_frames"]) - int(master_frames))
        breath_stats["trimmed_sec"] = round(breath_stats["trimmed_frames"] / cand_fps, 3)

        if actual_mode != planned_mode or master_frames != int(cursor_f):
            write_order_report(
                report_path,
                enriched,
                order_source,
                confirmed,
                actual_mode,
                dedup_count=dedup_count,
                breath_cut_enabled=breath_cut_enabled,
                pause_min_sec=eff_pause_min,
                breath_cut_stats=breath_stats,
            )

        expected_dur_sec = round(master_frames / cand_fps, 4)
        actual_dur_sec = round(float(master_meta["duration_sec"]), 4)
        pts_drift_sec = round(abs(float(master_meta["duration_sec"]) - (master_frames / cand_fps)), 4)
        tol_sec = max(0.15, 2.0 / cand_fps)
        if pts_drift_sec > tol_sec:
            raise RuntimeError(
                f"Master PTS/duration drift {pts_drift_sec:.4f}s > tolerance {tol_sec:.4f}s "
                f"(actual={actual_dur_sec:.4f}s, expected={expected_dur_sec:.4f}s)"
            )
        keeps_end_sec = round(master_frames / float(fps_int), 6)
        total_dur_sec = round(master_frames / max(1, fps_int), 3)
        ref = enriched[0]
        master_has_audio = bool(master_meta.get("has_audio"))
        audio_path = extract_master_audio(master_mp4, out_p) if master_has_audio else None

        keeps_data = {
            "fps": fps_int,
            "width": int(ref["width"]),
            "height": int(ref["height"]),
            "media_name": master_mp4.name,
            "keeps": [[0.0, keeps_end_sec]],
        }
        (out_p / "keeps.json").write_text(json.dumps(keeps_data, ensure_ascii=False, indent=2), encoding="utf-8")

        clips_data = {
            "schema_version": "1.0",
            "breath_cut_version": BREATH_CUT_VERSION,
            "breath_cut_enabled": breath_cut_enabled,
            "pause_min_sec": eff_pause_min,
            "breath_cut_stats": breath_stats,
            "fps": fps_int,
            "width": int(ref["width"]),
            "height": int(ref["height"]),
            "total_frames": cursor_f,
            "orig_total_frames": int(breath_stats["orig_total_frames"]),
            "master_frames": master_frames,
            "total_duration_sec": total_dur_sec,
            "expected_duration_sec": expected_dur_sec,
            "actual_duration_sec": actual_dur_sec,
            "pts_drift_sec": pts_drift_sec,
            "dedup_count": dedup_count,
            "concat_mode": actual_mode,
            "reencode_reasons": reencode_reasons,
            "order_source": order_source,
            "master_file": str(master_mp4),
            "master_has_audio": master_has_audio,
            "master_audio": str(audio_path) if audio_path else "",
            "report_file": str(report_path),
            "clips": enriched,
        }
        (out_p / "clips.json").write_text(json.dumps(clips_data, ensure_ascii=False, indent=2), encoding="utf-8")

        return {
            "ok": True,
            "status": "ASSEMBLED",
            "reused": False,
            "clips_count": len(enriched),
            "fps": fps_int,
            "width": int(ref["width"]),
            "height": int(ref["height"]),
            "total_frames": cursor_f,
            "orig_total_frames": int(breath_stats["orig_total_frames"]),
            "master_frames": master_frames,
            "expected_duration_sec": expected_dur_sec,
            "actual_duration_sec": actual_dur_sec,
            "pts_drift_sec": pts_drift_sec,
            "dedup_count": dedup_count,
            "concat_mode": actual_mode,
            "breath_cut_version": BREATH_CUT_VERSION,
            "breath_cut_enabled": breath_cut_enabled,
            "pause_min_sec": eff_pause_min,
            "breath_cut_stats": breath_stats,
            "master_mp4": str(master_mp4),
            "master_audio": str(audio_path) if audio_path else "",
            "keeps_json": str(out_p / "keeps.json"),
            "clips_json": str(out_p / "clips.json"),
            "report": str(report_path),
        }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Assemble oral-broadcast Flow clips with automatic >=0.60s breath-pause cutting (stops for order confirm unless --yes/--order)"
    )
    ap.add_argument(
        "--input-dir",
        "--clips-dir",
        dest="input_dir",
        default="",
        help="Flow download directory containing clips and/or .zip archives (defaults to <project-dir>/00_原片)",
    )
    ap.add_argument(
        "--out-dir",
        default="",
        help="Output 01_A粗剪 directory for 母版.mp4, keeps.json, clips.json (defaults to <project-dir>/01_A粗剪)",
    )
    ap.add_argument("--order", default="", help="Optional order manifest (.txt filenames per line, or .json list)")
    ap.add_argument("--yes", action="store_true", help="Skip interactive order confirmation and proceed immediately")
    ap.add_argument("--reuse-existing", action="store_true", help="Reuse existing 母版.mp4/clips.json/keeps.json if discovered clips & breath-cut options match")
    ap.add_argument("--project-dir", default="", help="Optional project root directory to append timing to 交接状态.md")
    ap.add_argument(
        "--pause-min-sec",
        type=float,
        default=DEFAULT_PAUSE_MIN_SEC,
        help=f"Minimum breath pause duration in seconds to trim (default: {DEFAULT_PAUSE_MIN_SEC:.2f})",
    )
    ap.add_argument(
        "--no-breath-cut",
        action="store_true",
        default=False,
        help="Disable automatic breath-pause cutting and concatenate clips at original length",
    )
    ap.add_argument("--srt", default="", help="Optional legacy compatibility subtitle path (ignored by W6 assembler)")
    ap.add_argument("--script", default="", help="Optional Burmese script .txt used for automatic audio-to-script ordering when clips are unnumbered")
    ap.add_argument("--force-unsafe-order", action="store_true", help="Explicitly bypass unsafe mtime-tie/unnumbered clip hard-stop (not recommended)")
    args = ap.parse_args(argv)

    input_dir = args.input_dir or (str(Path(args.project_dir) / "00_原片") if args.project_dir else "")
    out_dir = args.out_dir or (str(Path(args.project_dir) / "01_A粗剪") if args.project_dir else "")
    if not input_dir:
        ap.error("the following arguments are required: --input-dir (or --clips-dir / --project-dir)")
    if not out_dir:
        ap.error("the following arguments are required: --out-dir (or --project-dir)")

    res = assemble_clips(
        input_dir,
        out_dir,
        order_file=args.order or None,
        yes=args.yes,
        project_dir=args.project_dir or None,
        reuse_existing=args.reuse_existing,
        pause_min_sec=args.pause_min_sec,
        no_breath_cut=args.no_breath_cut,
        script_file=args.script or None,
        force_unsafe_order=bool(args.force_unsafe_order),
    )
    if not res["ok"]:
        st_code = res.get("status") or "CONFIRM_ORDER_REQUIRED"
        errs = res.get("errors") or []
        print(f"{st_code}: clips={len(res['clips'])} total_frames={res.get('total_frames', 0)} report={res['report']}")
        if errs:
            for e in errs:
                print(f"  - {e}", file=sys.stderr)
        if Path(res["report"]).is_file():
            print(Path(res["report"]).read_text(encoding="utf-8"))
        return 2

    st = res.get("breath_cut_stats") or {}
    print(
        f"KB_ASSEMBLE_PASS: clips={res['clips_count']} total_frames={res['total_frames']} "
        f"master_frames={res['master_frames']} cuts={st.get('cuts_count', 0)} "
        f"trimmed_sec={st.get('trimmed_sec', 0.0):.2f}s concat_mode={res['concat_mode']} -> {res['master_mp4']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
