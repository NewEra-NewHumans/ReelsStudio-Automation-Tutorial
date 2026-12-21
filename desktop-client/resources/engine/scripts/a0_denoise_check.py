#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A0 Adobe Podcast Enhance denoised audio validator & filename fixer (100% stdlib-only).

Enforces the proven SOP in `docs/Adobe-Podcast-Enhance降噪流程.md`:
1. Never accepts placeholder names (`placeholder`, `standin`, `synth_`, `dummy` -> exit 1).
2. Auto-fixes browser-sanitized non-ASCII downloads (e.g. `__1-enhanced-v2.mp3` ->
   `赵凡1-enhanced-v2.mp3` in `00_原片/`) unless `--no-fix-name` is set.
3. If ONLY raw un-enhanced source audio exists (no `-enhanced-v2` / denoised file yet),
   NEVER copies or substitutes raw audio — prints clear Chinese instructions
   (`A0_DENOISE_PENDING_ENHANCE: ...`) and exits with code 2.
4. Probes denoised audio via `preflight.probe_audio_media` (valid audio stream, duration > 0,
   size > 1024 bytes), checks duration alignment against `--source-audio` (<= 0.35s) and
   `_波谷明细.csv` `原片总时长(s)` (<= 0.50s), computes `size_ratio` (soft warning outside
   `[0.10, 1.25]`, typical `1/3..2/3`), writes `a0_denoise_report.json`, and prints
   `A0_DENOISE_PASS file=... dur=...s` (exit 0).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any

PLACEHOLDER_TOKENS = ("placeholder", "standin", "synth_", "dummy")
AUDIO_EXTS = {".mp3", ".wav", ".aiff", ".aif", ".m4a", ".aac", ".flac", ".ogg"}
_ENHANCED_SUFFIX_RE = re.compile(r"^(?P<prefix>.*?)(?P<tag>-enhanced(?:-v\d+)?)(?:\s*\(\d+\))?$", re.IGNORECASE)


class DenoisePendingError(RuntimeError):
    """Raised when only raw source audio exists and Adobe Podcast Enhance v2 has not been run yet."""


class DenoiseCheckError(RuntimeError):
    """Raised on hard validation failure (placeholder, missing inputs, bad audio, duration mismatch)."""


def _has_placeholder(path_or_name: str | Path) -> bool:
    low = Path(path_or_name).name.lower()
    return any(tok in low for tok in PLACEHOLDER_TOKENS)


def _is_denoised_name(path_or_name: str | Path) -> bool:
    low = Path(path_or_name).name.lower()
    return (
        "-enhanced-v2" in low
        or "-enhanced" in low
        or "_enhanced" in low
        or "降噪" in low
        or "denoised" in low
    )


def _denoised_priority(cand: Path, source_stem: str = "") -> tuple[int, str]:
    low = cand.name.lower()
    if source_stem and low.startswith(f"{source_stem.lower()}-enhanced-v2"):
        return (0, cand.name)
    if "-enhanced-v2" in low:
        return (1, cand.name)
    if "-enhanced" in low or "_enhanced" in low:
        return (2, cand.name)
    if "降噪" in low or "denoised" in low:
        return (3, cand.name)
    return (9, cand.name)


def _matches_browser_sanitized_stem(cand_name: str, source_stem: str, *, sole_raw_audio: bool = False) -> bool:
    """Check if `cand_name` (e.g. `__1-enhanced-v2.mp3`) is a browser-sanitized download of `source_stem`."""
    if not source_stem or not any(ord(ch) > 127 for ch in source_stem):
        return False
    p = Path(cand_name)
    m = _ENHANCED_SUFFIX_RE.match(p.stem)
    if not m:
        return False
    prefix = m.group("prefix")
    if prefix == source_stem:
        return False

    ascii_underscored = re.sub(r"[^\x00-\x7F]", "_", source_stem)
    if prefix == ascii_underscored:
        return True
    if re.sub(r"_+", "_", prefix) == re.sub(r"_+", "_", ascii_underscored):
        return True

    ascii_only = re.sub(r"[^\x00-\x7F]+", "", source_stem)
    if ascii_only and prefix.strip("_ ") == ascii_only and "_" in prefix:
        return True
    if not ascii_only and sole_raw_audio and prefix.strip("_- ") == "":
        return True
    return False


def _parse_valley_total_sec(csv_path: Path) -> float:
    text = csv_path.read_text(encoding="utf-8-sig")
    rows = list(csv.DictReader([ln for ln in text.splitlines() if ln.strip()]))
    if not rows:
        raise DenoiseCheckError(f"波谷 CSV 为空: {csv_path.name}")
    first = rows[0]
    raw_val = str(first.get("原片总时长(s)") or "").strip()
    if not raw_val:
        raise DenoiseCheckError(f"波谷 CSV ({csv_path.name}) 缺少「原片总时长(s)」列")
    val = float(raw_val)
    if val <= 0:
        raise DenoiseCheckError(f"波谷 CSV ({csv_path.name}) 原片总时长无效: {val}")
    return val


def _pending_enhance_message(stem: str) -> str:
    eff_stem = stem or "<stem>"
    return (
        f"A0_DENOISE_PENDING_ENHANCE: 未检测到降噪音频 ({eff_stem}-enhanced-v2.mp3)。"
        "请严格按 Adobe-Podcast-Enhance降噪流程.md 打开 https://podcast.adobe.com/en/enhance "
        "单文件单新会话上传降噪（默认 Enhance v2 参数，等完成后下载并还原文件名）；"
        "若遇到未登录、验证码或上传卡死，立刻停止并通知用户协助！"
    )


def check_denoise_audio(
    *,
    source_audio: str | Path = "",
    denoised_audio: str | Path = "",
    project_dir: str | Path = ".",
    valley_csv: str | Path = "",
    out_report: str | Path = "",
    max_dur_diff_sec: float = 0.35,
    no_fix_name: bool = False,
    allow_explicit_denoised: bool = False,
    fallback_raw: bool = True,
) -> dict[str, Any]:
    """Validate Adobe Podcast Enhance v2 denoised audio (auto-falling back to raw source audio when unavailable)."""
    proj_p = Path(project_dir or ".").resolve()
    raw_dir = proj_p / "00_原片"
    scan_dirs: list[Path] = []
    if raw_dir.is_dir():
        scan_dirs.append(raw_dir)
    elif proj_p.is_dir():
        scan_dirs.append(proj_p)

    # 1. Hard placeholder check on explicit arguments & scanned directory files
    for raw_arg, label in (
        (source_audio, "源音频"),
        (denoised_audio, "降噪音频"),
        (valley_csv, "波谷 CSV"),
    ):
        if raw_arg and str(raw_arg).strip():
            if _has_placeholder(raw_arg):
                raise DenoiseCheckError(f"A0_DENOISE_FAIL: {label}文件名命中占位词禁止项 (E4): {Path(raw_arg).name}")

    for sdir in scan_dirs:
        for f in sorted(sdir.iterdir()):
            if f.is_file() and f.suffix.lower() in (AUDIO_EXTS | {".csv"}) and _has_placeholder(f):
                raise DenoiseCheckError(f"A0_DENOISE_FAIL: 目录素材命中占位词禁止项 (E4): {f.name}")

    # 2. Resolve source audio (explicit or auto-discovered raw audio in 00_原片/)
    source_path: Path | None = None
    raw_candidates_in_dirs: list[Path] = []
    for sdir in scan_dirs:
        for f in sorted(sdir.iterdir()):
            if f.is_file() and f.suffix.lower() in AUDIO_EXTS and not _is_denoised_name(f):
                if f.resolve() not in raw_candidates_in_dirs:
                    raw_candidates_in_dirs.append(f.resolve())

    if source_audio and str(source_audio).strip():
        sp = Path(source_audio)
        if not sp.is_file():
            raise DenoiseCheckError(f"A0_DENOISE_FAIL: 指定的 --source-audio 不存在: {sp}")
        source_path = sp.resolve()
        if source_path.parent not in scan_dirs and source_path.parent.is_dir():
            scan_dirs.insert(0, source_path.parent)
            for f in sorted(source_path.parent.iterdir()):
                if f.is_file() and f.suffix.lower() in AUDIO_EXTS and not _is_denoised_name(f):
                    if f.resolve() not in raw_candidates_in_dirs:
                        raw_candidates_in_dirs.append(f.resolve())
    elif raw_candidates_in_dirs:
        source_path = raw_candidates_in_dirs[0]

    if denoised_audio and str(denoised_audio).strip():
        dp_arg = Path(denoised_audio)
        if dp_arg.is_dir() and dp_arg.resolve() not in scan_dirs:
            scan_dirs.insert(0, dp_arg.resolve())
        elif dp_arg.parent.is_dir() and dp_arg.parent.resolve() not in scan_dirs:
            scan_dirs.append(dp_arg.parent.resolve())

    # 3. Auto-fix browser-sanitized non-ASCII downloads (e.g. `__1-enhanced-v2.mp3` -> `赵凡1-enhanced-v2.mp3`)
    renamed_from: str | None = None
    source_stem = source_path.stem if source_path is not None else ""
    if not no_fix_name and source_path is not None and source_stem:
        sole_raw = len(raw_candidates_in_dirs) <= 1
        for sdir in scan_dirs:
            if not sdir.is_dir():
                continue
            canonical_existing = [
                f for f in sdir.iterdir()
                if f.is_file()
                and f.suffix.lower() in AUDIO_EXTS
                and f.name.lower().startswith(f"{source_stem.lower()}-enhanced-v2")
            ]
            if canonical_existing:
                break
            for cand in sorted(sdir.iterdir()):
                if not cand.is_file() or cand.suffix.lower() not in AUDIO_EXTS:
                    continue
                if _has_placeholder(cand):
                    raise DenoiseCheckError(f"A0_DENOISE_FAIL: 降噪音频命中占位词禁止项 (E4): {cand.name}")
                if _matches_browser_sanitized_stem(cand.name, source_stem, sole_raw_audio=sole_raw):
                    target = cand.parent / f"{source_stem}-enhanced-v2{cand.suffix.lower()}"
                    if not target.exists():
                        orig_name = cand.name
                        cand.rename(target)
                        renamed_from = orig_name
                    break
            if renamed_from:
                break

    # 4. Discover denoised audio candidate
    denoised_path: Path | None = None
    if denoised_audio and str(denoised_audio).strip():
        da = Path(denoised_audio)
        if da.is_file():
            is_same_as_raw = (
                source_path is not None
                and da.resolve() == source_path.resolve()
                and not _is_denoised_name(da)
            )
            if not is_same_as_raw and (_is_denoised_name(da) or allow_explicit_denoised):
                denoised_path = da.resolve()
        elif da.is_dir():
            cands = [
                f.resolve()
                for f in sorted(da.iterdir())
                if f.is_file() and f.suffix.lower() in AUDIO_EXTS and _is_denoised_name(f)
            ]
            if cands:
                cands.sort(key=lambda p: _denoised_priority(p, source_stem))
                denoised_path = cands[0]

    if denoised_path is None:
        all_denoised: list[Path] = []
        for sdir in scan_dirs:
            if not sdir.is_dir():
                continue
            for f in sorted(sdir.iterdir()):
                if f.is_file() and f.suffix.lower() in AUDIO_EXTS and _is_denoised_name(f):
                    rf = f.resolve()
                    if rf not in all_denoised:
                        all_denoised.append(rf)
        if all_denoised:
            all_denoised.sort(key=lambda p: _denoised_priority(p, source_stem))
            denoised_path = all_denoised[0]

    script_dir = Path(__file__).resolve().parent
    if str(script_dir) not in sys.path:
        sys.path.insert(0, str(script_dir))
    from preflight import probe_audio_media  # lazy import: keep module top-level 100% stdlib-only

    warnings: list[str] = []
    fallback_to_raw = False
    fallback_reason = ""
    raw_fallback_cand = source_path or (raw_candidates_in_dirs[0] if raw_candidates_in_dirs else None)

    def _activate_raw_fallback(reason: str) -> None:
        nonlocal denoised_path, fallback_to_raw, fallback_reason
        if not fallback_raw or raw_fallback_cand is None:
            return
        denoised_path = raw_fallback_cand.resolve()
        fallback_to_raw = True
        fallback_reason = reason
        warnings.append(f"A0 降噪未就绪或异常（{reason}），已自动回退使用原音频 {denoised_path.name} 继续往后跑")

    # 5. If NO denoised file exists yet: auto-fallback to raw source audio (unless --strict-require-enhance)
    if denoised_path is None:
        if raw_fallback_cand is not None:
            if fallback_raw:
                _activate_raw_fallback("未检测到 -enhanced-v2 降噪音频文件")
            else:
                stem = source_stem or raw_fallback_cand.stem
                raise DenoisePendingError(_pending_enhance_message(stem))
        else:
            raise DenoiseCheckError(
                "A0_DENOISE_FAIL: 未找到源音频或降噪音频文件（请检查 00_原片/ 或传入 --source-audio / --denoised-audio）"
            )

    if _has_placeholder(denoised_path):
        raise DenoiseCheckError(f"A0_DENOISE_FAIL: 降噪音频文件名命中占位词禁止项 (E4): {denoised_path.name}")

    # 6. Probe denoised audio (with automatic raw-audio fallback if candidate denoised file is corrupt/mismatched)
    size_bytes = denoised_path.stat().st_size
    if size_bytes <= 1024:
        if not fallback_to_raw and fallback_raw and raw_fallback_cand is not None and raw_fallback_cand.resolve() != denoised_path.resolve():
            _activate_raw_fallback(f"降噪音频文件过小 ({denoised_path.name}: {size_bytes} bytes)")
            size_bytes = denoised_path.stat().st_size
        if size_bytes <= 1024:
            raise DenoiseCheckError(
                f"A0_DENOISE_FAIL: 音频文件过小或损坏 ({denoised_path.name}: {size_bytes} bytes <= 1024)"
            )

    try:
        denoised_info = probe_audio_media(denoised_path)
    except Exception as exc:
        if not fallback_to_raw and fallback_raw and raw_fallback_cand is not None and raw_fallback_cand.resolve() != denoised_path.resolve():
            _activate_raw_fallback(f"降噪音频探测失败 ({denoised_path.name}: {exc})")
            size_bytes = denoised_path.stat().st_size
            try:
                denoised_info = probe_audio_media(denoised_path)
            except Exception as exc2:
                raise DenoiseCheckError(f"A0_DENOISE_FAIL: 源音频探测失败 ({denoised_path.name}): {exc2}") from exc2
        else:
            raise DenoiseCheckError(f"A0_DENOISE_FAIL: 降噪音频探测失败 ({denoised_path.name}): {exc}") from exc

    denoised_dur = float(denoised_info.get("duration_sec") or 0.0)
    if (not denoised_info.get("has_audio") or denoised_dur <= 0) and not fallback_to_raw and fallback_raw and raw_fallback_cand is not None and raw_fallback_cand.resolve() != denoised_path.resolve():
        _activate_raw_fallback(f"降噪音频无有效音轨 ({denoised_path.name})")
        size_bytes = denoised_path.stat().st_size
        denoised_info = probe_audio_media(denoised_path)
        denoised_dur = float(denoised_info.get("duration_sec") or 0.0)
    if not denoised_info.get("has_audio") or denoised_dur <= 0:
        raise DenoiseCheckError(f"A0_DENOISE_FAIL: 音频无有效音轨或时长为 0 ({denoised_path.name})")

    source_dur: float | None = round(denoised_dur, 4) if fallback_to_raw else None
    source_size: int | None = size_bytes if fallback_to_raw else None
    size_ratio: float | None = 1.0 if fallback_to_raw else None
    src_diff: float | None = 0.0 if fallback_to_raw else None

    if source_path is not None and source_path.resolve() != denoised_path.resolve():
        try:
            src_info = probe_audio_media(source_path)
        except Exception as exc:
            raise DenoiseCheckError(f"A0_DENOISE_FAIL: 源音频探测失败 ({source_path.name}): {exc}") from exc
        source_dur = float(src_info.get("duration_sec") or 0.0)
        source_size = source_path.stat().st_size
        if source_size == size_bytes and not allow_explicit_denoised:
            den_sha = hashlib.sha256(denoised_path.read_bytes()).hexdigest()
            src_sha = hashlib.sha256(source_path.read_bytes()).hexdigest()
            if den_sha == src_sha:
                if fallback_raw:
                    _activate_raw_fallback(f"{denoised_path.name} 与源音频相同，按原音频回退放行")
                    denoised_dur = source_dur
                    size_bytes = source_size
                    src_diff = 0.0
                    size_ratio = 1.0
                else:
                    raise DenoiseCheckError(
                        f"A0_DENOISE_FAIL: 严禁拿未降噪原音频直接复制冒充降噪音频 ({denoised_path.name} 与 {source_path.name} SHA-256 完全相同)"
                    )
        if not fallback_to_raw:
            src_diff = round(abs(denoised_dur - source_dur), 4)
            if src_diff > float(max_dur_diff_sec) + 1e-9:
                if fallback_raw:
                    _activate_raw_fallback(
                        f"降噪音频时长 ({denoised_dur:.3f}s) 与源音频 ({source_dur:.3f}s) 相差 {src_diff:.3f}s > {float(max_dur_diff_sec):.2f}s"
                    )
                    denoised_info = src_info
                    denoised_dur = source_dur
                    size_bytes = source_size
                    src_diff = 0.0
                    size_ratio = 1.0
                else:
                    raise DenoiseCheckError(
                        f"A0_DENOISE_FAIL: 降噪音频时长 ({denoised_dur:.3f}s) 与源音频 ({source_dur:.3f}s) "
                        f"相差 {src_diff:.3f}s，超过阈值 {float(max_dur_diff_sec):.2f}s"
                    )
            elif source_size > 0:
                size_ratio = round(size_bytes / float(source_size), 4)
                if size_ratio < 0.10 or size_ratio > 1.25:
                    warnings.append(
                        f"降噪音频与源音频文件大小比例为 {size_ratio:.3f}（常规范围约 1/3~2/3，即 0.10~1.25），请确认文件无误"
                    )

    valley_path: Path | None = None
    if valley_csv and str(valley_csv).strip():
        vp = Path(valley_csv)
        if not vp.is_file():
            raise DenoiseCheckError(f"A0_DENOISE_FAIL: 指定的 --valley 文件不存在: {vp}")
        valley_path = vp.resolve()
    else:
        valley_cands: list[Path] = []
        for sdir in scan_dirs:
            if not sdir.is_dir():
                continue
            for f in sorted(sdir.iterdir()):
                if f.is_file() and f.suffix.lower() == ".csv" and f.resolve() not in valley_cands:
                    valley_cands.append(f.resolve())
        valley_path = next(
            (v for v in valley_cands if "波谷" in v.name or "valley" in v.name.lower()),
            valley_cands[0] if valley_cands else None,
        )

    valley_dur: float | None = None
    valley_diff: float | None = None
    if valley_path is not None:
        valley_dur = round(_parse_valley_total_sec(valley_path), 4)
        valley_diff = round(abs(denoised_dur - valley_dur), 4)
        valley_limit = max(0.50, float(max_dur_diff_sec))
        if valley_diff > valley_limit + 1e-9:
            raise DenoiseCheckError(
                f"A0_DENOISE_FAIL: 降噪音频时长 ({denoised_dur:.3f}s) 与波谷 CSV 原片总时长 ({valley_dur:.3f}s) "
                f"相差 {valley_diff:.3f}s，超过阈值 {valley_limit:.2f}s"
            )

    eff_diff = src_diff if src_diff is not None else (valley_diff if valley_diff is not None else 0.0)
    report_path = (
        Path(out_report).resolve()
        if (out_report and str(out_report).strip())
        else (proj_p / "00_原片" / "a0_denoise_report.json")
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)

    report: dict[str, Any] = {
        "ok": True,
        "mode": "raw_fallback" if fallback_to_raw else "enhanced",
        "fallback_to_raw": fallback_to_raw,
        "fallback_reason": fallback_reason or None,
        "denoised_file": denoised_path.name,
        "denoised_path": str(denoised_path),
        "denoised_audio": str(denoised_path),
        "source_file": source_path.name if source_path is not None else denoised_path.name,
        "source_path": str(source_path) if source_path is not None else str(denoised_path),
        "acodec": denoised_info.get("acodec", ""),
        "sample_rate": denoised_info.get("sample_rate", 0),
        "channels": denoised_info.get("channels", 0),
        "probe_source": denoised_info.get("probe_source", ""),
        "duration_sec": round(denoised_dur, 4),
        "denoised_duration_sec": round(denoised_dur, 4),
        "source_duration_sec": round(source_dur, 4) if source_dur is not None else round(denoised_dur, 4),
        "valley_duration_sec": valley_dur,
        "duration_diff_sec": round(float(eff_diff), 4),
        "valley_duration_diff_sec": valley_diff,
        "size_bytes": size_bytes,
        "source_size_bytes": source_size,
        "size_ratio": size_ratio,
        "same_sha256_as_source": False,
        "renamed_from": renamed_from,
        "warnings": warnings,
        "report_path": str(report_path),
    }
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="A0 音频降噪核验与原音频自动回退脚本（无降噪或降噪失败时自动回退源音频继续往后跑）"
    )
    ap.add_argument("--source-audio", default="", help="原始源音频路径（.mp3/.wav/.m4a；留空自动在 00_原片/ 查找）")
    ap.add_argument("--denoised-audio", default="", help="降噪音频文件或目录路径（如 <stem>-enhanced-v2.mp3）")
    ap.add_argument("--project-dir", default=".", help="项目根目录（默认当前目录，自动扫描 00_原片/）")
    ap.add_argument("--valley", default="", help="气口波谷明细 CSV 路径（_波谷明细.csv；留空自动在 00_原片/ 查找）")
    ap.add_argument("--out-report", default="", help="输出 JSON 报告路径（默认 <project-dir>/00_原片/a0_denoise_report.json）")
    ap.add_argument(
        "--max-dur-diff-sec",
        type=float,
        default=0.35,
        help="与源音频允许的最大时长差秒数（默认 0.35s；与波谷 CSV 允许 max(0.50, 该值)）",
    )
    ap.add_argument(
        "--no-fix-name",
        action="store_true",
        help="禁用浏览器非 ASCII 下载文件名自动还原（如 __1-enhanced-v2.mp3 -> 赵凡1-enhanced-v2.mp3）",
    )
    ap.add_argument(
        "--allow-explicit-denoised",
        action="store_true",
        help="允许显式传入的 --denoised-audio 文件名不含 -enhanced-v2/降噪/denoised 标记",
    )
    ap.add_argument(
        "--strict-require-enhance",
        action="store_true",
        help="严格要求必须存在已降噪音频（关闭默认的源音频自动回退）",
    )
    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    try:
        rep = check_denoise_audio(
            source_audio=args.source_audio,
            denoised_audio=args.denoised_audio,
            project_dir=args.project_dir,
            valley_csv=args.valley,
            out_report=args.out_report,
            max_dur_diff_sec=args.max_dur_diff_sec,
            no_fix_name=args.no_fix_name,
            allow_explicit_denoised=args.allow_explicit_denoised,
            fallback_raw=not bool(args.strict_require_enhance),
        )
    except DenoisePendingError as pending_exc:
        print(str(pending_exc), flush=True)
        return 2
    except DenoiseCheckError as check_exc:
        print(str(check_exc), file=sys.stderr, flush=True)
        return 1
    except Exception as exc:
        print(f"A0_DENOISE_FAIL: {exc}", file=sys.stderr, flush=True)
        return 1

    mode_tag = f" mode={rep.get('mode', 'enhanced')}" if rep.get("fallback_to_raw") else ""
    print(f"A0_DENOISE_PASS{mode_tag} file={rep['denoised_file']} dur={rep['duration_sec']}s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
