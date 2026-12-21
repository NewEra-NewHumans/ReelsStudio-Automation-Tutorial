#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage C parallel orchestrator: runs C1, C2, C3 concurrently then C4 sequentially.

Exports:
- execute_stage_c_plan(...): thread-safe scheduling helper with stage_timer logging.
- run_stage_c(...): end-to-end project orchestrator for 05_C素材 -> 06_合成 -> 07_成品交付.
"""
from __future__ import annotations

import argparse
import concurrent.futures
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
import os
if (os.environ.get("REELS_OFFLINE") or "") in ("1","true","yes"):
    os.environ.pop("VN_SUB_BASE_URL", None); os.environ.pop("STUDIO_WORKER_URL", None)  # v0.2.0 离线守卫：字幕云服务停用，用随包样式/字体
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
from typing import Any, Callable

_SCRIPT_DIR = Path(__file__).resolve().parent
_WF_ROOT = _SCRIPT_DIR.parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from build_sfx_catalog import probe_audio_info  # noqa: E402
from stage_timer import append_timing_row  # noqa: E402
from verify_lock import verify_against_lock  # noqa: E402

DEFAULT_TEMPLATE_DIR = _WF_ROOT / "templates" / "rhythm_fx"
DEFAULT_SFX_CATALOG = _WF_ROOT / "assets_catalog" / "sfx_catalog.json"
DEFAULT_AI_WATERMARK_PNG = _WF_ROOT / "assets_catalog" / "ai_watermark_my.png"
TL_BASE_URL = "https://tl-subtitle-cloud.wheeler2026.workers.dev"
PLACEHOLDER_TOKENS = ("placeholder", "standin", "synth_", "dummy")
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
AUDIO_EXTS = {".mp3", ".wav", ".aiff", ".aif", ".m4a", ".aac", ".flac", ".ogg"}


def _normalize_stage_c_lang(raw_lang: str | None = "") -> str:
    s = str(raw_lang or "").strip().lower()
    if s in ("tl", "fil", "tl-ph", "fil-ph", "tagalog", "filipino"):
        return "tl"
    return s or "my"


def _resolve_base_url_for_lang(base_url: str, lang: str) -> str:
    explicit = str(
        base_url
        or os.environ.get("STUDIO_WORKER_URL")
        or os.environ.get("VN_SUB_BASE_URL")
        or ""
    ).strip()
    if (os.environ.get("REELS_OFFLINE") or "") in ("1", "true", "yes"):
        return ""  # 离线守卫
    if explicit:
        return explicit
    return TL_BASE_URL if lang == "tl" else ""


def _assert_no_e_elements_for_lang(
    lang: str,
    *,
    b3_data: dict[str, Any],
    b4_data: dict[str, Any],
    master_data: dict[str, Any],
    code: str = "",
) -> None:
    if lang != "tl":
        return
    bad: list[str] = []
    if str(code or "").strip().upper().startswith("E-"):
        bad.append(f"code={code}")
    for key in ("main_s_code", "quote_s_code", "cta_s_code"):
        val = str(master_data.get(key) or "").strip()
        if val.upper().startswith("E-"):
            bad.append(f"master.{key}={val}")
    for card in (b4_data.get("cards") or []):
        if isinstance(card, dict):
            oc = str(card.get("o_code") or "").strip()
            if oc.upper().startswith("E-"):
                bad.append(f"card.o_code={oc}")
    for ev in (b3_data.get("fx_events") or master_data.get("fx_events") or []):
        if isinstance(ev, dict):
            for k in ("e_code", "effect_code", "s_code", "o_code"):
                v = str(ev.get(k) or "").strip()
                if v.upper().startswith("E-"):
                    bad.append(f"fx.{k}={v}")
    for cue in (master_data.get("cues") or []):
        if isinstance(cue, dict):
            sc = str(cue.get("s_code") or "").strip()
            if sc.upper().startswith("E-"):
                bad.append(f"cue.s_code={sc}")
    if bad:
        raise ValueError(
            "E-* element codes are disabled for tl subtitle library (single-library isolation, no mmreels fallback): "
            + ", ".join(bad[:5])
        )


def _now_ts_str() -> str:
    return datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")


def _is_placeholder_name(name_or_path: str | Path) -> bool:
    low = Path(name_or_path).name.lower()
    return any(tok in low for tok in PLACEHOLDER_TOKENS)


def _ensure_not_placeholder(name_or_path: str | Path, label: str, allow_placeholder: bool) -> None:
    if not allow_placeholder and _is_placeholder_name(name_or_path):
        raise ValueError(
            f"E4 PLACEHOLDER GUARDRAIL FAIL on {label}: {Path(name_or_path).name} "
            "(pass --allow-placeholder only for non-delivery dry runs)"
        )


def _safe_is_file(path: Path) -> bool:
    try:
        return path.is_file()
    except OSError:
        return False


def _safe_is_dir(path: Path) -> bool:
    try:
        return path.is_dir()
    except OSError:
        return False


def _run_subprocess(step_name: str, cmd: list[str], *, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd or _WF_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        tail_err = (proc.stderr or "").strip()[-2000:]
        tail_out = (proc.stdout or "").strip()[-1000:]
        raise RuntimeError(
            f"{step_name} failed (exit {proc.returncode}):\n"
            f"cmd: {' '.join(cmd)}\n"
            f"stderr:\n{tail_err}\n"
            f"stdout:\n{tail_out}"
        )
    return proc


def _stage_file_copy(src: Path, dst_dir: Path, *, target_name: str = "") -> Path:
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / (target_name or src.name)
    if src.resolve() != dst.resolve():
        shutil.copy2(src, dst)
    return dst


def _find_matching_file_in_dir(base_dir: Path, candidates: list[str]) -> Path | None:
    if not _safe_is_dir(base_dir):
        return None
    for rel in candidates:
        if not rel:
            continue
        p = base_dir / rel
        if _safe_is_file(p):
            return p
    names = [Path(c).name for c in candidates if c]
    for name in names:
        direct = base_dir / name
        if _safe_is_file(direct):
            return direct
    for name in names:
        for found in sorted(base_dir.rglob(name)):
            if _safe_is_file(found):
                return found
    return None


def execute_stage_c_plan(
    c1_fn: Callable[[], Any],
    c2_fn: Callable[[], Any],
    c3_fn: Callable[[], Any],
    c4_fn: Callable[[], Any],
    *,
    project_dir: str | Path | None = None,
    max_workers: int = 3,
    sequential: bool = False,
    status_filename: str = "交接状态.md",
) -> dict[str, Any]:
    """Execute C1/C2/C3 concurrently (or sequentially), gate C4 on all 3, and log timings."""
    mode = "sequential" if sequential else "parallel"
    eff_workers = 1 if sequential else max(1, int(max_workers or 1))
    proj_path = Path(project_dir) if project_dir is not None else None
    status_path = (proj_path / status_filename) if proj_path is not None else None
    io_lock = threading.Lock()

    def _run_tracked(stage_label: str, fn: Callable[[], Any]) -> tuple[Any, dict[str, Any]]:
        start_str = _now_ts_str()
        t0 = time.perf_counter()
        try:
            res = fn()
        except BaseException:
            t1 = time.perf_counter()
            end_str = _now_ts_str()
            elapsed = round(t1 - t0, 4)
            if status_path is not None and proj_path is not None:
                with io_lock:
                    append_timing_row(
                        status_path,
                        f"{stage_label} [FAILED]",
                        start_str,
                        end_str,
                        elapsed,
                        project_name=proj_path.name,
                    )
            raise
        t1 = time.perf_counter()
        end_str = _now_ts_str()
        elapsed = round(t1 - t0, 4)
        if status_path is not None and proj_path is not None:
            with io_lock:
                append_timing_row(
                    status_path,
                    stage_label,
                    start_str,
                    end_str,
                    elapsed,
                    project_name=proj_path.name,
                )
        timing = {
            "stage": stage_label,
            "start": start_str,
            "end": end_str,
            "elapsed_sec": elapsed,
            "start_mono": t0,
            "end_mono": t1,
        }
        return res, timing

    total_start_str = _now_ts_str()
    total_t0 = time.perf_counter()
    total_failed = False

    try:
        with ThreadPoolExecutor(max_workers=eff_workers) as executor:
            fut_c1 = executor.submit(_run_tracked, "C1_SCRIPTURE_CARDS", c1_fn)
            fut_c2 = executor.submit(_run_tracked, "C2_GREEN_SUBS", c2_fn)
            fut_c3 = executor.submit(_run_tracked, "C3_FX_ASSETS", c3_fn)
            concurrent.futures.wait([fut_c1, fut_c2, fut_c3])

        res_c1, t_c1 = fut_c1.result()
        res_c2, t_c2 = fut_c2.result()
        res_c3, t_c3 = fut_c3.result()

        # C4 starts strictly after C1, C2, and C3 have all succeeded
        res_c4, t_c4 = _run_tracked("C4_MULTITRACK_PACK", c4_fn)
    except BaseException:
        total_failed = True
        raise
    finally:
        total_t1 = time.perf_counter()
        total_end_str = _now_ts_str()
        wall_sec = round(total_t1 - total_t0, 4)
        if status_path is not None and proj_path is not None:
            total_label = f"STAGE_C_TOTAL ({mode}) [FAILED]" if total_failed else f"STAGE_C_TOTAL ({mode})"
            with io_lock:
                append_timing_row(
                    status_path,
                    total_label,
                    total_start_str,
                    total_end_str,
                    wall_sec,
                    project_name=proj_path.name,
                )

    t_total = {
        "stage": f"STAGE_C_TOTAL ({mode})",
        "start": total_start_str,
        "end": total_end_str,
        "elapsed_sec": wall_sec,
        "start_mono": total_t0,
        "end_mono": total_t1,
    }
    serial_sum_sec = round(
        t_c1["elapsed_sec"] + t_c2["elapsed_sec"] + t_c3["elapsed_sec"] + t_c4["elapsed_sec"],
        4,
    )
    speedup = round(serial_sum_sec / wall_sec, 4) if wall_sec > 0 else 1.0

    return {
        "mode": mode,
        "wall_sec": wall_sec,
        "serial_sum_sec": serial_sum_sec,
        "speedup": speedup,
        "timings": {
            "c1": t_c1,
            "c2": t_c2,
            "c3": t_c3,
            "c4": t_c4,
            "total": t_total,
        },
        "results": {
            "c1": res_c1,
            "c2": res_c2,
            "c3": res_c3,
            "c4": res_c4,
        },
    }


def _resolve_c1_bg_path(c_card_dir: Path, scripture_bg: str, allow_placeholder: bool) -> Path:
    if scripture_bg:
        bg_p = Path(scripture_bg)
        if not _safe_is_file(bg_p):
            raise FileNotFoundError(f"Scripture background image not found: {bg_p}")
        _ensure_not_placeholder(bg_p, "scripture_bg", allow_placeholder)
        return bg_p

    imgs = sorted(
        p for p in c_card_dir.iterdir()
        if _safe_is_file(p) and p.suffix.lower() in IMAGE_EXTS
    ) if _safe_is_dir(c_card_dir) else []

    if not imgs:
        raise FileNotFoundError(
            f"Missing --scripture-bg and no background image found inside {c_card_dir}"
        )

    valid_imgs = [p for p in imgs if allow_placeholder or not _is_placeholder_name(p)]
    if not valid_imgs:
        raise ValueError(
            f"E4 PLACEHOLDER GUARDRAIL FAIL: only placeholder image(s) found in {c_card_dir}: "
            f"{[p.name for p in imgs]}"
        )
    return valid_imgs[0]


def _stage_title_png(c_title_dir: Path, title_png: str, allow_placeholder: bool, proj: Path | None = None) -> str:
    if not title_png or not str(title_png).strip():
        return ""
    raw = str(title_png).strip()
    candidates = [Path(raw)]
    if proj is not None:
        base_name = Path(raw).name
        candidates.extend([
            proj / raw,
            proj / "00_原片" / base_name,
            c_title_dir / base_name,
            proj / "05_C素材" / base_name,
        ])
    src = next((p for p in candidates if _safe_is_file(p)), None)
    if src is None:
        raise FileNotFoundError(f"Title PNG not found: {raw}")
    _ensure_not_placeholder(src, "title_png", allow_placeholder)
    dst = _stage_file_copy(src, c_title_dir, target_name=src.name)
    return dst.name


def _discover_project_denoised_audio(proj: Path, existing: dict[str, Any]) -> str:
    orig_dir = proj / "00_原片"
    rep_path = orig_dir / "a0_denoise_report.json"
    if _safe_is_file(rep_path):
        try:
            rep = json.loads(rep_path.read_text(encoding="utf-8-sig"))
            for k in ("denoised_audio", "denoised_audio_path", "output_audio"):
                raw = str(rep.get(k) or "").strip()
                if raw:
                    return Path(raw).name
        except Exception:
            pass
    if _safe_is_dir(orig_dir):
        for ext in (".mp3", ".wav", ".m4a"):
            matches = sorted(
                p for p in orig_dir.iterdir()
                if _safe_is_file(p) and p.suffix.lower() == ext and "-enhanced-v2" in p.name.lower()
            )
            if matches:
                return matches[0].name
    for k in ("a1_audio_name", "denoised_audio_name"):
        val = str(existing.get(k) or "").strip()
        if val:
            return Path(val).name
    return ""


def _stage_ai_watermark_png(
    c_wm_dir: Path,
    ai_watermark_png: str = "",
    allow_placeholder: bool = False,
) -> str:
    if ai_watermark_png:
        src = Path(ai_watermark_png)
        if not _safe_is_file(src):
            raise FileNotFoundError(f"AI watermark PNG not found: {src}")
        _ensure_not_placeholder(src, "ai_watermark_png", allow_placeholder)
        dst = _stage_file_copy(src, c_wm_dir, target_name="ai_watermark_my.png")
        return dst.name

    if _safe_is_file(DEFAULT_AI_WATERMARK_PNG):
        dst = _stage_file_copy(DEFAULT_AI_WATERMARK_PNG, c_wm_dir, target_name="ai_watermark_my.png")
        return dst.name

    existing_wm = c_wm_dir / "ai_watermark_my.png"
    if _safe_is_file(existing_wm):
        return existing_wm.name
    return ""


def _stage_bgm_file(
    master_data: dict[str, Any],
    c_bgm_dir: Path,
    *,
    bgm_file: str = "",
    music_dir: str = "",
    allow_placeholder: bool = False,
) -> str:
    track_path = str((master_data.get("bgm") or {}).get("track_path") or "").strip()
    if track_path:
        _ensure_not_placeholder(track_path, "master bgm.track_path", allow_placeholder)

    if bgm_file:
        src = Path(bgm_file)
        if not _safe_is_file(src):
            raise FileNotFoundError(f"BGM file not found: {src}")
        _ensure_not_placeholder(src, "bgm_file", allow_placeholder)
        dst = _stage_file_copy(src, c_bgm_dir)
        return dst.name

    if music_dir and track_path:
        mdir = Path(music_dir)
        found = _find_matching_file_in_dir(
            mdir,
            [track_path, str(Path("audio") / track_path), Path(track_path).name],
        )
        if found is not None:
            _ensure_not_placeholder(found, "BGM from --music-dir", allow_placeholder)
            dst = _stage_file_copy(found, c_bgm_dir)
            return dst.name

    if track_path:
        direct_tp = Path(track_path)
        if _safe_is_file(direct_tp):
            _ensure_not_placeholder(direct_tp, "master bgm.track_path", allow_placeholder)
            dst = _stage_file_copy(direct_tp, c_bgm_dir)
            return dst.name

    existing = sorted(
        p for p in c_bgm_dir.iterdir()
        if _safe_is_file(p) and (p.suffix.lower() in AUDIO_EXTS or not p.name.startswith("."))
    ) if _safe_is_dir(c_bgm_dir) else []

    if existing:
        for p in existing:
            _ensure_not_placeholder(p, "existing BGM", allow_placeholder)
        target_name = Path(track_path).name if track_path else ""
        chosen = next((p for p in existing if target_name and p.name == target_name), existing[0])
        return chosen.name

    if track_path:
        raise FileNotFoundError(
            f"Missing BGM asset for track_path={track_path!r}: "
            f"supply --bgm-file, --music-dir, or place file in {c_bgm_dir}"
        )
    return ""


def _probe_sfx_frames(staged_path: Path | None, spec: dict[str, Any], fps: int) -> int:
    if staged_path is not None and _safe_is_file(staged_path):
        try:
            info = probe_audio_info(staged_path)
        except Exception:
            info = None
        if info and info.get("sec"):
            return max(2, round(float(info["sec"]) * fps))

    cat_info = spec.get("audio_info") or {}
    if cat_info.get("sec"):
        return max(2, round(float(cat_info["sec"]) * fps))
    if spec.get("len"):
        return max(2, int(spec["len"]))
    return 45


def _stage_sfx_files(
    master_data: dict[str, Any],
    c_sfx_dir: Path,
    catalog_data: dict[str, Any],
    *,
    sfx_dir: str = "",
    fps: int = 30,
    allow_placeholder: bool = False,
) -> tuple[dict[str, str], dict[str, int]]:
    catalog_roles = catalog_data.get("roles") or {}
    catalog_source_dir = str(catalog_data.get("source_dir") or "").strip()
    sdir = Path(sfx_dir) if sfx_dir else None

    if not allow_placeholder and _safe_is_dir(c_sfx_dir):
        for existing in sorted(c_sfx_dir.iterdir()):
            if _safe_is_file(existing):
                _ensure_not_placeholder(existing, "existing SFX", allow_placeholder)

    sfx_files: dict[str, str] = {}
    sfx_durs: dict[str, int] = {}

    for ev in master_data.get("fx_events", []):
        role = str(ev.get("sfx_role") or "").strip()
        if not role:
            continue
        _ensure_not_placeholder(role, "sfx_role", allow_placeholder)

        ev_sfx_file = str(ev.get("sfx_file") or "").strip()
        if ev_sfx_file:
            _ensure_not_placeholder(ev_sfx_file, f"fx_events sfx_file ({role})", allow_placeholder)

        if role in sfx_files:
            continue

        spec = catalog_roles.get(role) or {}
        src_path: Path | None = None

        # 1. Explicit existing file on ev["sfx_file"]
        if ev_sfx_file:
            cand = Path(ev_sfx_file)
            if _safe_is_file(cand):
                src_path = cand

        # 2. Search under --sfx-dir if provided
        if src_path is None and sdir is not None:
            cands = []
            if ev_sfx_file:
                cands.extend([ev_sfx_file, Path(ev_sfx_file).name])
            if spec.get("rel_path"):
                cands.append(str(spec["rel_path"]))
            if spec.get("filename"):
                cands.append(str(spec["filename"]))
            for ext in (".wav", ".mp3", ".aiff", ".aif"):
                cands.append(f"{role}{ext}")
            src_path = _find_matching_file_in_dir(sdir, cands)

        # 3. Check already-staged file inside 05_C素材/音效/
        if src_path is None:
            cands = []
            if ev_sfx_file:
                cands.append(Path(ev_sfx_file).name)
            if spec.get("filename"):
                cands.append(str(spec["filename"]))
            for ext in (".wav", ".mp3", ".aiff", ".aif"):
                cands.append(f"{role}{ext}")
            src_path = _find_matching_file_in_dir(c_sfx_dir, cands)

        # 4. Fallback to sfx_catalog.json["roles"][role]
        if src_path is None and spec:
            if spec.get("full_path"):
                cand = Path(str(spec["full_path"]))
                if _safe_is_file(cand):
                    src_path = cand
            if src_path is None and catalog_source_dir and spec.get("rel_path"):
                cand = Path(catalog_source_dir) / str(spec["rel_path"])
                if _safe_is_file(cand):
                    src_path = cand

        if src_path is None:
            raise FileNotFoundError(
                f"Missing SFX asset for role={role!r}: supply ev['sfx_file'], --sfx-dir, "
                f"valid sfx_catalog entry, or place file in {c_sfx_dir}"
            )

        _ensure_not_placeholder(src_path, f"SFX ({role})", allow_placeholder)
        dst = _stage_file_copy(src_path, c_sfx_dir)
        sfx_files[role] = dst.name
        sfx_durs[role] = _probe_sfx_frames(dst, spec, fps)

    return sfx_files, sfx_durs


def _infer_media_name(
    proj: Path,
    existing_manifest: dict[str, Any],
    keeps_data: dict[str, Any] | list[Any] | None,
    media_name: str,
    prefix: str,
    allow_placeholder: bool,
) -> str:
    if media_name:
        _ensure_not_placeholder(media_name, "media_name", allow_placeholder)
        return media_name

    existing_mn = str(existing_manifest.get("media_name") or "").strip()
    if existing_mn and (allow_placeholder or not _is_placeholder_name(existing_mn)):
        return existing_mn

    raw_dir = proj / "00_原片"
    if _safe_is_dir(raw_dir):
        raw_mp4s = sorted(p for p in raw_dir.glob("*.mp4") if _safe_is_file(p))
        for mp4 in raw_mp4s:
            if allow_placeholder or not _is_placeholder_name(mp4):
                return mp4.name

    roughcut_master = proj / "01_A粗剪" / "母版.mp4"
    if _safe_is_file(roughcut_master):
        return "母版.mp4"

    if isinstance(keeps_data, dict):
        km = str(keeps_data.get("media_name") or "").strip()
        if km and (allow_placeholder or not _is_placeholder_name(km)):
            return km

    return f"{prefix}_roughcut.mp4"


def _resolve_scripture_card_map(
    b4_data: dict[str, Any],
    c_card_dir: Path,
    existing_manifest: dict[str, Any],
    *,
    prefix: str = "",
    allow_placeholder: bool = False,
) -> dict[str, str]:
    cards_map: dict[str, str] = {}
    existing_cards = existing_manifest.get("scripture_cards") or {}
    eff_prefix = str(prefix or "").strip().rstrip("_")
    for card in b4_data.get("cards", []):
        cid = str(card.get("card_id") or "").strip()
        if not cid:
            continue
        pref_stem = cid if (not eff_prefix or cid.startswith(f"{eff_prefix}_")) else f"{eff_prefix}_{cid}"
        pref_exact = c_card_dir / f"{pref_stem}.mp4"
        bare_exact = c_card_dir / f"{cid}.mp4"
        if eff_prefix and _safe_is_file(pref_exact):
            chosen = pref_exact.name
        elif eff_prefix and _safe_is_file(bare_exact):
            _ensure_not_placeholder(bare_exact, f"scripture_cards[{cid}]", allow_placeholder)
            staged = _stage_file_copy(bare_exact, c_card_dir, target_name=pref_exact.name)
            chosen = staged.name
        elif not eff_prefix and _safe_is_file(bare_exact):
            chosen = bare_exact.name
        else:
            pref_matches = (
                sorted(p for p in c_card_dir.glob(f"{pref_stem}*.mp4") if _safe_is_file(p))
                if (eff_prefix and _safe_is_dir(c_card_dir))
                else []
            )
            bare_matches = (
                sorted(p for p in c_card_dir.glob(f"{cid}*.mp4") if _safe_is_file(p))
                if _safe_is_dir(c_card_dir)
                else []
            )
            if pref_matches:
                chosen = pref_matches[0].name
            elif bare_matches:
                leg = bare_matches[0]
                if eff_prefix and not leg.name.startswith(f"{eff_prefix}_"):
                    _ensure_not_placeholder(leg, f"scripture_cards[{cid}]", allow_placeholder)
                    staged = _stage_file_copy(leg, c_card_dir, target_name=f"{eff_prefix}_{leg.name}")
                    chosen = staged.name
                else:
                    chosen = leg.name
            elif isinstance(existing_cards, dict) and existing_cards.get(cid):
                raw_ex = Path(str(existing_cards[cid])).name
                chosen = f"{eff_prefix}_{raw_ex}" if (eff_prefix and not raw_ex.startswith(f"{eff_prefix}_")) else str(existing_cards[cid])
            else:
                chosen = f"{pref_stem}.mp4"
        _ensure_not_placeholder(chosen, f"scripture_cards[{cid}]", allow_placeholder)
        cards_map[cid] = chosen
    return cards_map


def _assemble_assets_manifest(
    proj: Path,
    *,
    prefix: str,
    media_name: str,
    media_dir: str,
    keeps_data: dict[str, Any] | list[Any] | None,
    b4_data: dict[str, Any],
    master_data: dict[str, Any],
    catalog_data: dict[str, Any],
    c3_state: dict[str, Any],
    c1_state: dict[str, Any] | None = None,
    fps: int,
    allow_placeholder: bool,
    lang: str = "my",
    ai_watermark: bool = False,
) -> tuple[Path, dict[str, Any]]:
    c_dir = proj / "05_C素材"
    manifest_path = c_dir / "assets_manifest.json"
    existing: dict[str, Any] = {}
    if _safe_is_file(manifest_path):
        existing = json.loads(manifest_path.read_text(encoding="utf-8"))

    eff_prefix = str(prefix or existing.get("prefix") or "").strip().rstrip("_")
    eff_media_name = _infer_media_name(proj, existing, keeps_data, media_name, eff_prefix or prefix, allow_placeholder)
    eff_media_dir = media_dir or str(existing.get("media_dir") or "").strip()
    seq_name = f"{eff_prefix}_7Track" if eff_prefix else str(existing.get("sequence_name") or f"{proj.name}_7Track")

    c_sub_dir = c_dir / "绿背字幕"
    sub_exact = c_sub_dir / f"{prefix}_subs_green.mp4"
    if _safe_is_file(sub_exact):
        subs_green_name = sub_exact.name
    else:
        sub_mp4s = sorted(p for p in c_sub_dir.glob("*.mp4") if _safe_is_file(p)) if _safe_is_dir(c_sub_dir) else []
        if sub_mp4s:
            subs_green_name = sub_mp4s[0].name
        else:
            subs_green_name = str(existing.get("subs_green_name") or f"{prefix}_subs_green.mp4")
    _ensure_not_placeholder(subs_green_name, "subs_green_name", allow_placeholder)

    # Optional V4 top title PNG (placed only when explicitly provided)
    title_png_name = str(c3_state.get("title_png_name") or "").strip()
    if not title_png_name and not c3_state.get("ran"):
        c_title_dir = c_dir / "标题"
        title_pngs = sorted(p for p in c_title_dir.glob("*.png") if _safe_is_file(p)) if _safe_is_dir(c_title_dir) else []
        if title_pngs:
            title_png_name = title_pngs[0].name
        elif existing.get("title_png_name"):
            title_png_name = str(existing["title_png_name"]).strip()
    if title_png_name:
        _ensure_not_placeholder(title_png_name, "title_png_name", allow_placeholder)

    # Denoised A1 audio (Muse A0 output)
    a1_audio_name = _discover_project_denoised_audio(proj, existing)
    if a1_audio_name:
        _ensure_not_placeholder(a1_audio_name, "a1_audio_name", allow_placeholder)

    # Bottom-right Burmese AI watermark PNG is permanently cancelled
    ai_watermark_name = ""

    eff_width = int(
        master_data.get("width")
        or (keeps_data.get("width") if isinstance(keeps_data, dict) else 0)
        or existing.get("width")
        or 1080
    )
    eff_height = int(
        master_data.get("height")
        or (keeps_data.get("height") if isinstance(keeps_data, dict) else 0)
        or existing.get("height")
        or 1920
    )

    # BGM
    bgm_name = str(c3_state.get("bgm_name") or "").strip()
    if not bgm_name:
        c_bgm_dir = c_dir / "BGM"
        bgms = sorted(p for p in c_bgm_dir.iterdir() if _safe_is_file(p)) if _safe_is_dir(c_bgm_dir) else []
        if bgms:
            _ensure_not_placeholder(bgms[0], "BGM", allow_placeholder)
            bgm_name = bgms[0].name
        elif existing.get("bgm_name"):
            bgm_name = str(existing["bgm_name"]).strip()
            _ensure_not_placeholder(bgm_name, "existing manifest bgm_name", allow_placeholder)
        else:
            tp = str((master_data.get("bgm") or {}).get("track_path") or "").strip()
            if tp:
                _ensure_not_placeholder(tp, "master bgm.track_path", allow_placeholder)
                bgm_name = Path(tp).name

    # Scripture cards
    cards_map = _resolve_scripture_card_map(
        b4_data,
        c_dir / "经文卡",
        existing,
        prefix=eff_prefix,
        allow_placeholder=allow_placeholder,
    )

    # SFX
    if c3_state.get("ran"):
        sfx_files = dict(c3_state.get("sfx_files") or {})
        sfx_durs = dict(c3_state.get("sfx_durations_frames") or {})
    else:
        c_sfx_dir = c_dir / "音效"
        existing_sfx = dict(existing.get("sfx_files") or {})
        existing_durs = dict(existing.get("sfx_durations_frames") or {})
        if existing_sfx:
            for k, v in existing_sfx.items():
                _ensure_not_placeholder(v, f"existing manifest sfx_files[{k}]", allow_placeholder)
            sfx_files = existing_sfx
            sfx_durs = existing_durs
        else:
            catalog_roles = catalog_data.get("roles") or {}
            sfx_files = {}
            sfx_durs = {}
            for ev in master_data.get("fx_events", []):
                role = str(ev.get("sfx_role") or "").strip()
                if not role or role in sfx_files:
                    continue
                _ensure_not_placeholder(role, "sfx_role", allow_placeholder)
                spec = catalog_roles.get(role) or {}
                ev_sfx = str(ev.get("sfx_file") or "").strip()
                cands = [Path(ev_sfx).name] if ev_sfx else []
                if spec.get("filename"):
                    cands.append(str(spec["filename"]))
                cands.extend(f"{role}{ext}" for ext in (".wav", ".mp3", ".aiff", ".aif"))
                found = _find_matching_file_in_dir(c_sfx_dir, cands)
                chosen_name = found.name if found is not None else (cands[0] if cands else f"{role}.mp3")
                _ensure_not_placeholder(chosen_name, f"SFX ({role})", allow_placeholder)
                sfx_files[role] = chosen_name
                sfx_durs[role] = _probe_sfx_frames(found, spec, fps)

    manifest: dict[str, Any] = {
        "prefix": eff_prefix,
        "lang": lang,
        "sequence_name": seq_name,
        "media_name": eff_media_name,
        "width": eff_width,
        "height": eff_height,
    }
    if a1_audio_name:
        manifest["a1_audio_name"] = a1_audio_name
        manifest["denoised_audio_name"] = a1_audio_name
    if eff_media_dir:
        manifest["media_dir"] = eff_media_dir
    manifest["subs_green_name"] = subs_green_name
    manifest["title_png_name"] = title_png_name
    if ai_watermark_name:
        manifest["ai_watermark_name"] = ai_watermark_name
    if bgm_name:
        manifest["bgm_name"] = bgm_name
    manifest["scripture_cards"] = cards_map

    c1_report: dict[str, Any] | None = None
    if isinstance(c1_state, dict) and isinstance(c1_state.get("render_report"), dict):
        c1_report = c1_state["render_report"]
    else:
        c1_report_path = c_dir / "经文卡" / "c1_render_report.json"
        if _safe_is_file(c1_report_path):
            try:
                parsed_c1 = json.loads(c1_report_path.read_text(encoding="utf-8"))
                if isinstance(parsed_c1, dict):
                    c1_report = parsed_c1
            except Exception:
                c1_report = None
        elif isinstance(existing.get("c1_render"), dict):
            c1_report = existing["c1_render"]

    if c1_report is not None:
        manifest["c1_render"] = {
            "prefix": str(c1_report.get("prefix") or eff_prefix),
            "engine": str(c1_report.get("engine") or ""),
            "official": bool(c1_report.get("official")),
            "offline": bool(c1_report.get("offline", False)),
            "o_codes": list(c1_report.get("o_codes") or []),
            "cards": [
                {
                    "card_id": c.get("card_id"),
                    "file_name": c.get("file_name"),
                    "prefix": c.get("prefix"),
                    "o_code": c.get("o_code"),
                    "engine": c.get("engine"),
                    "official": bool(c.get("official")),
                    "frames": c.get("frames"),
                    "actual_frames": c.get("actual_frames"),
                }
                for c in (c1_report.get("cards") or [])
                if isinstance(c, dict)
            ],
        }
    manifest["sfx_files"] = sfx_files
    manifest["sfx_durations_frames"] = sfx_durs

    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest_path, manifest


def run_stage_c(
    project_dir: str | Path,
    *,
    prefix: str = "",
    media_name: str = "",
    media_dir: str = "",
    scripture_bg: str = "",
    title_png: str = "",
    bgm_file: str = "",
    music_dir: str = "",
    sfx_dir: str = "",
    sfx_catalog: str = "",
    templates_dir: str = "",
    code: str = "",
    source_size: str = "",
    pivot_space: str = "",
    template_id: str = "",
    offline: bool = False,
    base_url: str = "",
    fps: int = 0,
    allow_placeholder: bool = False,
    skip_c1: bool = False,
    skip_c2: bool = False,
    skip_c3: bool = False,
    skip_c4: bool = False,
    max_workers: int = 3,
    sequential: bool = False,
    ai_watermark: bool | None = None,
    ai_watermark_png: str = "",
    lang: str = "",
) -> dict[str, Any]:
    """Run full Stage C (C1/C2/C3 parallel -> manifest assembly -> C4 sequential)."""
    proj = Path(project_dir).resolve()
    eff_prefix = (prefix or "").strip().rstrip("_") or proj.name.rstrip("_") or proj.name

    a1_dir = proj / "01_A粗剪"
    keeps_path = a1_dir / "keeps.json"
    locked_dir = proj / "03_人工核对"
    locked_sha = locked_dir / "SRT_LOCKED.sha256"
    b_dir = proj / "04_B语义"
    b1_path = b_dir / "b1_structure.json"
    b3_path = b_dir / "b3_fx.json"
    b4_path = b_dir / "b4_scripture.json"
    master_path = b_dir / "srt_master.json"

    c_dir = proj / "05_C素材"
    c_card_dir = c_dir / "经文卡"
    c_sub_dir = c_dir / "绿背字幕"
    c_fx_dir = c_dir / "特效"
    c_wm_dir = c_dir / "水印"
    c_bgm_dir = c_dir / "BGM"
    c_sfx_dir = c_dir / "音效"
    comp_dir = proj / "06_合成"
    deliv_dir = proj / "07_成品交付"

    # Pre-check lock on master + b1/b3/b4 before spawning any worker threads
    for req_json in (master_path, b3_path, b4_path, b1_path):
        ok_lock, lock_errs = verify_against_lock(locked_dir, req_json)
        if not ok_lock:
            raise RuntimeError(f"Lock pre-check failed for {req_json}: {'; '.join(lock_errs)}")

    if not _safe_is_file(keeps_path):
        raise FileNotFoundError(f"Missing required keeps.json: {keeps_path}")

    b3_data = json.loads(b3_path.read_text(encoding="utf-8"))
    b4_data = json.loads(b4_path.read_text(encoding="utf-8"))
    master_data = json.loads(master_path.read_text(encoding="utf-8"))
    keeps_data = json.loads(keeps_path.read_text(encoding="utf-8"))

    eff_lang = _normalize_stage_c_lang(lang or master_data.get("lang") or b4_data.get("lang") or os.environ.get("REELS_LANG") or "my")
    _assert_no_e_elements_for_lang(eff_lang, b3_data=b3_data, b4_data=b4_data, master_data=master_data, code=code)
    eff_ai_watermark = False
    eff_base_url = _resolve_base_url_for_lang(base_url, eff_lang)

    eff_fps = int(
        fps
        or master_data.get("fps")
        or (keeps_data.get("fps") if isinstance(keeps_data, dict) else 0)
        or 30
    )
    eff_width = int(
        master_data.get("width")
        or (keeps_data.get("width") if isinstance(keeps_data, dict) else 0)
        or 1080
    )
    eff_height = int(
        master_data.get("height")
        or (keeps_data.get("height") if isinstance(keeps_data, dict) else 0)
        or 1920
    )

    sfx_cat_path = Path(sfx_catalog).resolve() if sfx_catalog else DEFAULT_SFX_CATALOG
    if sfx_catalog and not _safe_is_file(sfx_cat_path):
        raise FileNotFoundError(f"SFX catalog not found: {sfx_cat_path}")
    catalog_data = json.loads(sfx_cat_path.read_text(encoding="utf-8")) if _safe_is_file(sfx_cat_path) else {}

    eff_templates_dir = Path(templates_dir).resolve() if templates_dir else DEFAULT_TEMPLATE_DIR
    if templates_dir and not _safe_is_dir(eff_templates_dir):
        raise FileNotFoundError(f"Templates dir not found: {eff_templates_dir}")

    # Create all output directories upfront on main thread (zero mkdir races; never creates 05_C素材/标题)
    for d in (c_dir, c_card_dir, c_sub_dir, c_fx_dir, c_wm_dir, c_bgm_dir, c_sfx_dir, comp_dir, deliv_dir):
        d.mkdir(parents=True, exist_ok=True)

    c1_state: dict[str, Any] = {"ran": False}
    c3_state: dict[str, Any] = {"ran": False}
    manifest_holder: dict[str, Any] = {}

    def _do_c1() -> dict[str, Any]:
        cards = b4_data.get("cards") or []
        if skip_c1 or len(cards) == 0:
            return {"status": "skipped", "cards": 0}

        bg_p = _resolve_c1_bg_path(c_card_dir, scripture_bg, allow_placeholder)
        c1_fps = eff_fps
        locked_srt_p = locked_dir / "SRT_LOCKED.srt"
        cmd = [
            sys.executable,
            "-X",
            "utf8",
            str(_SCRIPT_DIR / "render_c1_card.py"),
            "--b4",
            str(b4_path),
            "--bg",
            str(bg_p),
            "--out-dir",
            str(c_card_dir),
            "--prefix",
            eff_prefix,
            "--engine",
            "official",
            "--preset",
            "veryfast",
            "--crf",
            "18",
            "--fps",
            str(c1_fps),
            "--width",
            str(eff_width),
            "--height",
            str(eff_height),
        ]
        if _safe_is_file(locked_srt_p):
            cmd.extend(["--locked-srt", str(locked_srt_p)])
        cmd.extend(["--lang", eff_lang])
        if eff_base_url:
            cmd.extend(["--base-url", str(eff_base_url)])
        if offline:
            cmd.append("--offline")

        proc = _run_subprocess("C1_SCRIPTURE_CARDS", cmd)
        outputs = []
        for card in cards:
            cid = str(card["card_id"])
            file_stem = cid if (not eff_prefix or cid.startswith(f"{eff_prefix}_")) else f"{eff_prefix}_{cid}"
            out_mp4 = c_card_dir / f"{file_stem}.mp4"
            if not _safe_is_file(out_mp4):
                raise RuntimeError(f"C1_SCRIPTURE_CARDS missing expected output MP4: {out_mp4}")
            outputs.append(str(out_mp4))
        c1_report_path = c_card_dir / "c1_render_report.json"
        c1_report: dict[str, Any] | None = None
        if _safe_is_file(c1_report_path):
            c1_report = json.loads(c1_report_path.read_text(encoding="utf-8"))
        if not isinstance(c1_report, dict) or not c1_report.get("official") or c1_report.get("engine") != "vn_sub_cli":
            raise RuntimeError(
                f"C1_SCRIPTURE_CARDS must use official vn_sub_cli renderer (got report={c1_report!r})"
            )
        c1_state.update({"ran": True, "render_report": c1_report})
        return {
            "status": "done",
            "cards": len(cards),
            "engine": c1_report.get("engine"),
            "o_codes": c1_report.get("o_codes") or [],
            "bg": str(bg_p),
            "outputs": outputs,
            "stdout": proc.stdout.strip(),
        }

    def _do_c2() -> dict[str, Any]:
        if skip_c2:
            return {"status": "skipped"}

        out_mp4 = c_sub_dir / f"{eff_prefix}_subs_green.mp4"
        cmd = [
            sys.executable,
            "-X",
            "utf8",
            str(_SCRIPT_DIR / "render_c2_green_subs.py"),
            "--locked-sha",
            str(locked_sha),
            "--master",
            str(master_path),
            "--keeps",
            str(keeps_path),
            "--out",
            str(out_mp4),
            "--width",
            str(eff_width),
            "--height",
            str(eff_height),
        ]
        if code:
            cmd.extend(["--code", str(code)])
        cmd.extend(["--lang", eff_lang])
        if eff_base_url:
            cmd.extend(["--base-url", str(eff_base_url)])
        if offline:
            cmd.append("--offline")
        if fps and int(fps) > 0:
            cmd.extend(["--fps", str(int(fps))])

        proc = _run_subprocess("C2_GREEN_SUBS", cmd)
        return {"status": "done", "out": str(out_mp4), "stdout": proc.stdout.strip()}

    def _do_c3() -> dict[str, Any]:
        if skip_c3:
            return {"status": "skipped"}

        eff_sz = str(source_size or b3_data.get("source_size") or "").strip()
        eff_ps = str(pivot_space or master_data.get("pivot_space") or b3_data.get("pivot_space") or "").strip()
        eff_tpl = str(template_id or master_data.get("template_id") or b3_data.get("template_id") or "").strip()

        cmd = [
            sys.executable,
            "-X",
            "utf8",
            str(_SCRIPT_DIR / "compile_setting_from_b3.py"),
            "--b3",
            str(b3_path),
            "--master",
            str(master_path),
            "--name",
            eff_prefix,
            "--out-dir",
            str(c_fx_dir),
            "--template-dir",
            str(eff_templates_dir),
        ]
        if eff_sz:
            cmd.extend(["--source-size", eff_sz])
        if eff_ps:
            cmd.extend(["--pivot-space", eff_ps])
        if eff_tpl:
            cmd.extend(["--template-id", eff_tpl])

        proc = _run_subprocess("C3_FX_SETTING", cmd)

        c_title_dir = c_dir / "标题"
        staged_title = _stage_title_png(c_title_dir, title_png, allow_placeholder, proj=proj)
        staged_wm = (
            _stage_ai_watermark_png(c_wm_dir, ai_watermark_png, allow_placeholder)
            if eff_ai_watermark
            else ""
        )
        staged_bgm = _stage_bgm_file(
            master_data,
            c_bgm_dir,
            bgm_file=bgm_file,
            music_dir=music_dir,
            allow_placeholder=allow_placeholder,
        )
        sfx_files, sfx_durs = _stage_sfx_files(
            master_data,
            c_sfx_dir,
            catalog_data,
            sfx_dir=sfx_dir,
            fps=eff_fps,
            allow_placeholder=allow_placeholder,
        )

        c3_state.update({
            "ran": True,
            "title_png_name": staged_title,
            "ai_watermark_name": staged_wm,
            "bgm_name": staged_bgm,
            "sfx_files": sfx_files,
            "sfx_durations_frames": sfx_durs,
        })
        return {
            "status": "done",
            "setting": str(c_fx_dir / f"{eff_prefix}_一键运镜特效.setting"),
            "title_png_name": staged_title,
            "ai_watermark_name": staged_wm,
            "bgm_name": staged_bgm,
            "sfx_count": len(sfx_files),
            "stdout": proc.stdout.strip(),
        }

    def _do_c4() -> dict[str, Any]:
        # Single-thread barrier after C1, C2, C3 complete: assemble assets_manifest.json first
        manifest_path, manifest_data = _assemble_assets_manifest(
            proj,
            prefix=eff_prefix,
            media_name=media_name,
            media_dir=media_dir,
            keeps_data=keeps_data,
            b4_data=b4_data,
            master_data=master_data,
            catalog_data=catalog_data,
            c3_state=c3_state,
            c1_state=c1_state,
            fps=eff_fps,
            allow_placeholder=allow_placeholder,
            lang=eff_lang,
            ai_watermark=eff_ai_watermark,
        )
        manifest_holder["path"] = str(manifest_path)
        manifest_holder["data"] = manifest_data

        if skip_c4:
            return {"status": "skipped", "manifest": str(manifest_path)}

        xml_out = comp_dir / "成片_多轨.xml"
        qc_out = comp_dir / "质检单.md"

        # 1. Build 7-track XML
        cmd_xml = [
            sys.executable,
            "-X",
            "utf8",
            str(_SCRIPT_DIR / "build_multitrack_xml.py"),
            "--keeps",
            str(keeps_path),
            "--master",
            str(master_path),
            "--assets",
            str(manifest_path),
            "--out",
            str(xml_out),
        ]
        eff_mdir = media_dir or str(manifest_data.get("media_dir") or "").strip()
        if eff_mdir:
            cmd_xml.extend(["--media-dir", eff_mdir])
        if _safe_is_file(sfx_cat_path):
            cmd_xml.extend(["--sfx-catalog", str(sfx_cat_path)])
        p_xml = _run_subprocess("C4_BUILD_XML", cmd_xml)

        # 2. Verify multitrack XML
        cmd_verify = [
            sys.executable,
            "-X",
            "utf8",
            str(_SCRIPT_DIR / "verify_multitrack.py"),
            str(xml_out),
            "--master",
            str(master_path),
            "--locked-dir",
            str(locked_dir),
            "--assets",
            str(manifest_path),
            "--out",
            str(qc_out),
        ]
        if allow_placeholder:
            cmd_verify.append("--allow-placeholder")
        p_verify = _run_subprocess("C4_VERIFY_XML", cmd_verify)

        # 3. Generate 5-column storyboard
        cmd_sb = [
            sys.executable,
            "-X",
            "utf8",
            str(_SCRIPT_DIR / "make_storyboard.py"),
            "--master",
            str(master_path),
            "--b1",
            str(b1_path),
            "--b3",
            str(b3_path),
            "--out-dir",
            str(comp_dir),
            "--prefix",
            eff_prefix,
        ]
        p_sb = _run_subprocess("C4_STORYBOARD", cmd_sb)

        # 4. Pack final deliverables
        cmd_pack = [
            sys.executable,
            "-X",
            "utf8",
            str(_SCRIPT_DIR / "pack_delivery.py"),
            "--project-dir",
            str(proj),
            "--prefix",
            eff_prefix,
            "--out-dir",
            str(deliv_dir),
        ]
        p_pack = _run_subprocess("C4_PACK_DELIVERY", cmd_pack)

        return {
            "status": "done",
            "manifest": str(manifest_path),
            "xml": str(xml_out),
            "qc": str(qc_out),
            "delivery_dir": str(deliv_dir),
            "zip": str(deliv_dir / f"{eff_prefix}_达芬奇素材包.zip"),
            "logs": [
                p_xml.stdout.strip(),
                p_verify.stdout.strip(),
                p_sb.stdout.strip(),
                p_pack.stdout.strip(),
            ],
        }

    plan_res = execute_stage_c_plan(
        _do_c1,
        _do_c2,
        _do_c3,
        _do_c4,
        project_dir=proj,
        max_workers=max_workers,
        sequential=sequential,
    )
    plan_res["project_dir"] = str(proj)
    plan_res["prefix"] = eff_prefix
    plan_res["manifest_path"] = manifest_holder.get("path", str(c_dir / "assets_manifest.json"))
    plan_res["manifest"] = manifest_holder.get("data", {})
    return plan_res


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="Stage C orchestrator: parallel C1 (scripture cards) / C2 (green subs) / C3 (FX & assets) -> sequential C4 (XML, QC, storyboard, delivery pack)"
    )
    ap.add_argument("--project-dir", required=True, help="Project root directory (contains 01_A粗剪, 03_人工核对, 04_B语义)")
    ap.add_argument("--prefix", default="", help="Output filename prefix (default: project directory name)")
    ap.add_argument("--media-name", default="", help="Main rough-cut video filename override")
    ap.add_argument("--media-dir", default="", help="Local media directory for FCP7 XML absolute pathurls")
    ap.add_argument("--scripture-bg", default="", help="Background image path for C1 scripture cards")
    ap.add_argument("--title-png", default="", help="Optional top title PNG (staged for V4 overlay when provided in demand)")
    ap.add_argument("--ai-watermark", dest="ai_watermark", action="store_true", default=None, help="Force staging bottom-right AI watermark PNG")
    ap.add_argument("--no-ai-watermark", dest="ai_watermark", action="store_false", help="Disable staging bottom-right Burmese AI watermark PNG")
    ap.add_argument("--ai-watermark-png", default="", help="Optional custom AI watermark PNG path")
    ap.add_argument("--lang", default=os.environ.get("REELS_LANG", ""), help="Language code (my / tl)")
    ap.add_argument("--bgm-file", default="", help="Explicit BGM audio file path")
    ap.add_argument("--music-dir", default="", help="Music library directory to locate BGM track_path")
    ap.add_argument("--sfx-dir", default="", help="SFX directory override")
    ap.add_argument("--sfx-catalog", default="", help="Optional sfx_catalog.json override")
    ap.add_argument("--templates-dir", default="", help="Optional rhythm_fx templates directory override")
    ap.add_argument("--code", default="", help="Subtitle style S-code override for C2")
    ap.add_argument("--source-size", default="", help="Source video WxH for C3 .setting base_scale")
    ap.add_argument("--pivot-space", choices=("", "fusion", "image"), default="", help="Coordinate space of face_pivot")
    ap.add_argument("--template-id", default="", help="Rhythm template ID override (e.g. R-001)")
    ap.add_argument("--offline", action="store_true", help="Force offline bundled render_engine styles & fonts for C2")
    ap.add_argument("--base-url", default="", help="Optional studio cloud base URL for C2")
    ap.add_argument("--fps", type=int, default=0, help="Frame rate override (default: 30 / master fps)")
    ap.add_argument("--allow-placeholder", action="store_true", help="Allow placeholder/synthetic asset filenames (non-delivery tests)")
    ap.add_argument("--skip-c1", action="store_true", help="Skip C1 scripture card rendering")
    ap.add_argument("--skip-c2", action="store_true", help="Skip C2 green subtitle rendering")
    ap.add_argument("--skip-c3", action="store_true", help="Skip C3 .setting compile and asset staging")
    ap.add_argument("--skip-c4", action="store_true", help="Skip C4 multitrack XML, QC, storyboard, and delivery pack")
    ap.add_argument("--max-workers", type=int, default=3, help="Max worker threads for C1/C2/C3 (default: 3)")
    ap.add_argument("--sequential", action="store_true", help="Run C1/C2/C3 sequentially (max_workers=1) for benchmarking")
    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    try:
        res = run_stage_c(
            args.project_dir,
            prefix=args.prefix,
            media_name=args.media_name,
            media_dir=args.media_dir,
            scripture_bg=args.scripture_bg,
            title_png=args.title_png,
            bgm_file=args.bgm_file,
            music_dir=args.music_dir,
            sfx_dir=args.sfx_dir,
            sfx_catalog=args.sfx_catalog,
            templates_dir=args.templates_dir,
            code=args.code,
            source_size=args.source_size,
            pivot_space=args.pivot_space,
            template_id=args.template_id,
            offline=args.offline,
            base_url=args.base_url,
            fps=args.fps,
            allow_placeholder=args.allow_placeholder,
            skip_c1=args.skip_c1,
            skip_c2=args.skip_c2,
            skip_c3=args.skip_c3,
            skip_c4=args.skip_c4,
            max_workers=args.max_workers,
            sequential=args.sequential,
            ai_watermark=args.ai_watermark,
            ai_watermark_png=args.ai_watermark_png,
            lang=args.lang,
        )
    except Exception as ex:
        print(f"STAGE_C_FAIL: {ex}", file=sys.stderr)
        return 1

    print(
        f"STAGE_C_PASS: mode={res['mode']} wall={res['wall_sec']:.2f}s "
        f"serial_sum={res['serial_sum_sec']:.2f}s speedup={res['speedup']:.2f}x -> {res['project_dir']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
