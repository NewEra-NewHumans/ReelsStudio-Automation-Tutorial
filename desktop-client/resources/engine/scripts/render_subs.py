#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Official locked-cue subtitle renderer wrapper (`render_engine/vn_sub_cli.py render`).

Supports:
- green mode (自媒体线): builds an exact-frame #00FF00 1080x1920@fps base video via ffmpeg,
  renders locked subtitles via Node Skia + VideoKit kernel (`vn_sub_cli.py render`).
- burn mode (口播线): burns locked subtitles directly onto the assembled master MP4.
- Mandatory verification gate: compares `render_cues.json` cue-by-cue (count, verbatim text,
  start/end timestamps) against `SRT_LOCKED.sha256` and fails immediately on any mismatch.
"""
import argparse
import json
import math
import os
if (os.environ.get("REELS_OFFLINE") or "") in ("1","true","yes"):
    os.environ.pop("VN_SUB_BASE_URL", None); os.environ.pop("STUDIO_WORKER_URL", None)  # v0.2.0 离线守卫：字幕云服务停用，用随包样式/字体
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from verify_lock import verify_against_lock

WF_ROOT = Path(__file__).resolve().parent.parent


def qframe(seconds: float, fps: int = 30) -> int:
    return int(math.floor(seconds * fps + 0.5))


def compute_keeps_total_frames(kdata: dict, fps: int = 30) -> int:
    """Compute total frames from keeps.json using per-segment qframe bounds matching make_fcp7_xml.py."""
    eff_fps = max(1, int(fps))
    keeps = kdata.get("keeps") or []
    return sum(
        max(1, qframe(float(e), eff_fps) - qframe(float(s), eff_fps))
        for s, e in keeps
    )


def _find_bin(name: str) -> str:
    found = shutil.which(name)
    return found if found else name


def _probe_video_frame_count(mp4_path: Path) -> int | None:
    ffprobe = _find_bin("ffprobe")
    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v", "error",
                "-select_streams", "v:0",
                "-show_entries", "stream=nb_frames,r_frame_rate,duration",
                "-of", "json",
                str(mp4_path),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        info = json.loads(proc.stdout or "{}")
        st = (info.get("streams") or [{}])[0]
        if st.get("nb_frames") and str(st["nb_frames"]).isdigit():
            return int(st["nb_frames"])
        dur = float(st.get("duration") or 0)
        rate = str(st.get("r_frame_rate") or "30/1")
        if "/" in rate:
            num, den = rate.split("/", 1)
            fps = float(num) / max(1.0, float(den))
        else:
            fps = float(rate)
        if dur > 0 and fps > 0:
            return round(dur * fps)
    except Exception:
        return None
    return None


def verify_render_cues(render_cues_path: Path, locked_sha_path: Path, tol_sec: float = 0.002) -> tuple[bool, list[str], dict]:
    """Compare render_cues.json strictly against SRT_LOCKED.sha256 (count, exact text, start/end times)."""
    errors: list[str] = []
    if not render_cues_path.is_file():
        return False, [f"Missing render_cues.json: {render_cues_path}"], {}
    if not locked_sha_path.is_file():
        return False, [f"Missing SRT_LOCKED.sha256: {locked_sha_path}"], {}

    rc_data = json.loads(render_cues_path.read_text(encoding="utf-8"))
    lock_data = json.loads(locked_sha_path.read_text(encoding="utf-8"))

    if rc_data.get("mode") != "locked":
        errors.append(f"render_cues mode is {rc_data.get('mode')!r}, expected 'locked'")

    rc_cues = rc_data.get("cues") or []
    lock_cues = lock_data.get("cues") or []
    if len(rc_cues) != len(lock_cues):
        errors.append(f"Cue count mismatch: render_cues={len(rc_cues)} != SRT_LOCKED={len(lock_cues)}")

    for i in range(min(len(rc_cues), len(lock_cues))):
        rc = rc_cues[i]
        lc = lock_cues[i]
        idx = lc.get("index", i + 1)
        if rc.get("text") != lc.get("text"):
            errors.append(f"Cue #{idx} text mismatch: render={rc.get('text')!r} != locked={lc.get('text')!r}")
        rs = float(rc.get("start", -1))
        ls = float(lc.get("start_sec", -999))
        re_t = float(rc.get("end", -1))
        le_t = float(lc.get("end_sec", -999))
        if abs(rs - ls) > tol_sec:
            errors.append(f"Cue #{idx} start mismatch: render={rs:.3f}s != locked={ls:.3f}s")
        if abs(re_t - le_t) > tol_sec:
            errors.append(f"Cue #{idx} end mismatch: render={re_t:.3f}s != locked={le_t:.3f}s")

    base_or_code = str(rc_data.get("base_code") or rc_data.get("code") or "").strip().upper()
    is_default_s889 = (not base_or_code) or (base_or_code == "S-889")
    has_explicit_dy = bool(rc_data.get("has_explicit_dy"))

    if "pos_y" in rc_data:
        try:
            pos_y_val = float(rc_data["pos_y"])
        except (TypeError, ValueError):
            errors.append(f"Invalid pos_y in render_cues.json: {rc_data.get('pos_y')!r}")
        else:
            if has_explicit_dy:
                if not (0.10 <= pos_y_val <= 0.90):
                    errors.append(f"pos_y out of explicit-dy range [0.10, 0.90]: {pos_y_val}")
            elif not is_default_s889:
                if not (0.12 <= pos_y_val <= 0.88) or abs(pos_y_val - 0.5) < 1e-6:
                    errors.append(
                        f"pos_y out of custom-style safe range [0.12, 0.88] (excluding unpositioned 0.5): {pos_y_val}"
                    )
            else:
                if not (0.68 <= pos_y_val <= 0.85):
                    errors.append(f"pos_y out of chest-safe range [0.68, 0.85]: {pos_y_val}")

    if (
        "use_box" in rc_data
        and bool(rc_data["use_box"]) is True
        and is_default_s889
        and not bool(rc_data.get("style_has_box"))
    ):
        errors.append("use_box must be false for default S-889 in locked mode to prevent face occlusion")

    if "visual_tofu_count" in rc_data:
        try:
            tofu_cnt = int(rc_data["visual_tofu_count"])
        except (TypeError, ValueError):
            errors.append(f"Invalid visual_tofu_count in render_cues.json: {rc_data.get('visual_tofu_count')!r}")
        else:
            if tofu_cnt > 0:
                errors.append(f"visual_tofu_count must be 0, got {tofu_cnt}")

    summary = {
        "code": rc_data.get("code"),
        "mode": rc_data.get("mode"),
        "count": len(rc_cues),
        "scaled_count": int(rc_data.get("scaled_count") or 0),
        "pos_y": rc_data.get("pos_y"),
        "use_box": rc_data.get("use_box"),
        "visual_tofu_count": rc_data.get("visual_tofu_count"),
        "verified": len(errors) == 0,
    }
    return len(errors) == 0, errors, summary


def resolve_lock_paths(
    srt_path: str | Path | None = None,
    locked_dir: str | Path | None = None,
    locked_sha: str | Path | None = None,
) -> tuple[Path, Path, Path]:
    if locked_sha:
        sha_p = Path(locked_sha).resolve()
        ldir = sha_p.parent
        srt_p = Path(srt_path).resolve() if srt_path else (ldir / "SRT_LOCKED.srt")
        return ldir, srt_p, sha_p
    if locked_dir:
        ldir = Path(locked_dir).resolve()
        srt_p = Path(srt_path).resolve() if srt_path else (ldir / "SRT_LOCKED.srt")
        sha_p = ldir / "SRT_LOCKED.sha256"
        return ldir, srt_p, sha_p
    if srt_path:
        srt_p = Path(srt_path).resolve()
        ldir = srt_p.parent
        sha_p = ldir / "SRT_LOCKED.sha256"
        return ldir, srt_p, sha_p
    raise ValueError("One of --srt, --locked-dir, or --locked-sha must be provided")


def render_subtitles(
    *,
    code: str,
    out_mp4: str | Path,
    srt_path: str | Path | None = None,
    locked_dir: str | Path | None = None,
    locked_sha: str | Path | None = None,
    video_path: str | Path | None = None,
    mode: str | None = None,
    keeps_path: str | Path | None = None,
    frames: int | None = None,
    duration_sec: float | None = None,
    fps: int | None = None,
    width: int = 1080,
    height: int = 1920,
    base_url: str | None = None,
    offline: bool = False,
    scale: str = "",
    dy: str = "",
    lh: str = "",
    ls: str = "",
    font: str = "",
    anim: str = "",
    lang: str = "",
    cues_json: str | Path | None = None,
    green_clean: bool | None = None,
    wf_root: Path | None = None,
) -> dict:
    root = (wf_root or WF_ROOT).resolve()
    cli_py = root / "render_engine" / "vn_sub_cli.py"
    if not cli_py.is_file():
        raise FileNotFoundError(f"Missing official render engine CLI: {cli_py}")

    ldir, srt_p, sha_p = resolve_lock_paths(srt_path, locked_dir, locked_sha)
    ok_lock, lock_errs = verify_against_lock(ldir, srt_p, lang=lang or None)
    if not ok_lock:
        raise RuntimeError("Lock pre-check failed: " + "; ".join(lock_errs))
    manifest = json.loads(sha_p.read_text(encoding="utf-8"))
    eff_lang = str(lang or manifest.get("lang") or os.environ.get("REELS_LANG") or "my").strip().lower() or "my"
    eff_base_url = "" if (os.environ.get("REELS_OFFLINE") or "") in ("1","true","yes") else str(base_url or os.environ.get("STUDIO_WORKER_URL") or os.environ.get("VN_SUB_BASE_URL") or "").strip()
    if not eff_base_url and eff_lang in ("tl", "fil", "tl-ph", "fil-ph") and (os.environ.get("REELS_OFFLINE") or "") not in ("1","true","yes"):
        eff_base_url = "https://tl-subtitle-cloud.wheeler2026.workers.dev"

    eff_mode = mode or ("burn" if video_path else "green")
    if eff_mode not in ("green", "burn"):
        raise ValueError(f"Unsupported mode {eff_mode!r}; expected 'green' or 'burn'")
    if eff_mode == "burn" and not video_path:
        raise ValueError("--video is required in burn mode")

    eff_fps = int(fps or 0)
    eff_frames = int(frames or 0)
    if keeps_path:
        kdata = json.loads(Path(keeps_path).read_text(encoding="utf-8"))
        if not eff_fps:
            eff_fps = int(round(float(kdata.get("fps") or manifest.get("fps") or 30)))
        if eff_frames <= 0:
            eff_frames = compute_keeps_total_frames(kdata, eff_fps)
    if not eff_fps:
        eff_fps = int(manifest.get("fps") or 30)
    if eff_frames <= 0 and duration_sec is not None and float(duration_sec) > 0:
        eff_frames = max(1, round(float(duration_sec) * eff_fps))
    if eff_frames <= 0:
        eff_frames = max(1, int(manifest.get("total_frames_hint") or round(float(manifest["total_duration_sec"]) * eff_fps)))

    out_p = Path(out_mp4).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        if eff_mode == "green":
            src_video = td / "green_base.mp4"
            ff_bin = _find_bin("ffmpeg")
            gen_cmd = [
                ff_bin,
                "-y",
                "-v", "error",
                "-f", "lavfi",
                "-i", f"color=c=0x00FF00:s={width}x{height}:r={eff_fps}",
                "-frames:v", str(eff_frames),
                "-c:v", "libx264",
                "-preset", "veryfast",
                "-crf", "18",
                "-pix_fmt", "yuv420p",
                str(src_video),
            ]
            gproc = subprocess.run(gen_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
            if gproc.returncode != 0 or not src_video.is_file():
                raise RuntimeError(f"Failed generating #00FF00 base video (exit {gproc.returncode}):\n{gproc.stderr}")
        else:
            src_video = Path(video_path).resolve()
            if not src_video.is_file():
                raise FileNotFoundError(f"Input video not found: {src_video}")

        cmd = [
            sys.executable,
            str(cli_py),
            "render",
            "--lang", eff_lang,
            "--code", code.strip(),
            "--video", str(src_video),
            "--srt", str(srt_p),
            "--out", str(out_p),
        ]
        if offline:
            cmd.append("--offline")
        elif eff_base_url:
            cmd.extend(["--base-url", eff_base_url])
        if cues_json and Path(cues_json).is_file():
            cmd.extend(["--cues-json", str(Path(cues_json).resolve())])
        if green_clean if green_clean is not None else (eff_mode == "green"):
            cmd.append("--green-clean")
        for flag, val in [
            ("--scale", scale),
            ("--dy", dy),
            ("--lh", lh),
            ("--ls", ls),
            ("--font", font),
            ("--anim", anim),
        ]:
            if val is not None and str(val) != "":
                cmd.extend([flag, str(val)])

        rproc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if rproc.returncode != 0:
            req_clean = code.strip()
            if req_clean.upper() != "S-889":
                fb_cmd = [
                    sys.executable,
                    str(cli_py),
                    "render",
                    "--lang", "my",
                    "--code", "S-889",
                    "--video", str(src_video),
                    "--srt", str(srt_p),
                    "--out", str(out_p),
                    "--offline",
                ]
                if green_clean if green_clean is not None else (eff_mode == "green"):
                    fb_cmd.append("--green-clean")
                fb_proc = subprocess.run(fb_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
                if fb_proc.returncode == 0 and out_p.is_file() and out_p.stat().st_size > 0:
                    rc_fb_path = out_p.parent / "render_cues.json"
                    if rc_fb_path.is_file():
                        try:
                            rc_fb_obj = json.loads(rc_fb_path.read_text(encoding="utf-8"))
                            if isinstance(rc_fb_obj, dict):
                                rc_fb_obj["requested_code"] = req_clean
                                rc_fb_obj["fallback_used"] = True
                                rc_fb_obj["fallback_reason"] = (rproc.stderr or rproc.stdout or f"exit {rproc.returncode}").strip()[:500]
                                rc_fb_path.write_text(json.dumps(rc_fb_obj, ensure_ascii=False, indent=2), encoding="utf-8")
                        except Exception:
                            pass
                    print(
                        f"RENDER_SUBS_WARN: style {req_clean} crashed, auto-fell back to safe S-889 so video is not blocked",
                        file=sys.stderr,
                    )
                    rproc = fb_proc
            if rproc.returncode != 0:
                raise RuntimeError(
                    f"vn_sub_cli.py render failed (exit {rproc.returncode}):\n{rproc.stderr}\n{rproc.stdout}"
                )

    if not out_p.is_file() or out_p.stat().st_size == 0:
        raise RuntimeError(f"Renderer produced empty or missing output MP4: {out_p}")

    render_cues_path = out_p.parent / "render_cues.json"
    ok_rc, rc_errs, rc_summary = verify_render_cues(render_cues_path, sha_p)
    if not ok_rc:
        raise RuntimeError("render_cues.json verification FAILED: " + "; ".join(rc_errs))

    actual_frames = _probe_video_frame_count(out_p)
    if eff_mode == "green" and actual_frames is not None and abs(actual_frames - eff_frames) > 1:
        raise RuntimeError(
            f"Green subtitle frame count mismatch: got {actual_frames}, expected {eff_frames}"
        )

    return {
        "ok": True,
        "code": code.strip(),
        "mode": eff_mode,
        "cues": rc_summary["count"],
        "scaled_count": rc_summary["scaled_count"],
        "expected_frames": eff_frames if eff_mode == "green" else actual_frames,
        "actual_frames": actual_frames,
        "fps": eff_fps,
        "render_cues_json": str(render_cues_path),
        "out": str(out_p),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Render locked-cue subtitles via official render_engine/vn_sub_cli.py and verify render_cues.json"
    )
    ap.add_argument("--code", required=True, help="Subtitle style code (e.g. S-801, S-898, C-xxx)")
    ap.add_argument("--srt", default="", help="Path to SRT_LOCKED.srt (default: <locked-dir>/SRT_LOCKED.srt)")
    ap.add_argument("--locked-dir", default="", help="Directory containing SRT_LOCKED.srt and SRT_LOCKED.sha256")
    ap.add_argument("--locked-sha", default="", help="Path to SRT_LOCKED.sha256")
    ap.add_argument("--out", required=True, help="Output MP4 path")
    ap.add_argument("--mode", choices=("green", "burn"), default=None, help="Render mode (auto: burn if --video, else green)")
    ap.add_argument("--video", default="", help="Source master MP4 (for burn mode)")
    ap.add_argument("--keeps", default="", help="Optional keeps.json for exact total frame count in green mode")
    ap.add_argument("--frames", type=int, default=0, help="Explicit total frames in green mode")
    ap.add_argument("--duration", type=float, default=None, help="Explicit duration in seconds for green mode")
    ap.add_argument("--fps", type=int, default=0, help="Frame rate (default: from keeps.json or manifest 30)")
    ap.add_argument("--width", type=int, default=1080)
    ap.add_argument("--height", type=int, default=1920)
    ap.add_argument("--base-url", default="", help="Override studio cloud base URL")
    ap.add_argument("--lang", default="", help="Language code (my / tl)")
    ap.add_argument("--offline", action="store_true", help="Force bundled offline render_engine/r2 styles & fonts")
    ap.add_argument("--cues-json", default="", help="Optional srt_master.json or b2_style.json for per-cue s_code switching")
    ap.add_argument("--green-clean", action="store_true", default=None, help="Skip dark full-canvas background dim on chroma green")
    ap.add_argument("--scale", default="")
    ap.add_argument("--dy", default="")
    ap.add_argument("--lh", default="")
    ap.add_argument("--ls", default="")
    ap.add_argument("--font", default="")
    ap.add_argument("--anim", default="")
    args = ap.parse_args(argv)

    res = render_subtitles(
        code=args.code,
        out_mp4=args.out,
        srt_path=args.srt or None,
        locked_dir=args.locked_dir or None,
        locked_sha=args.locked_sha or None,
        video_path=args.video or None,
        mode=args.mode,
        keeps_path=args.keeps or None,
        frames=args.frames or None,
        duration_sec=args.duration,
        fps=args.fps or None,
        width=args.width,
        height=args.height,
        base_url=args.base_url or None,
        offline=args.offline,
        scale=args.scale,
        dy=args.dy,
        lh=args.lh,
        ls=args.ls,
        font=args.font,
        anim=args.anim,
        lang=args.lang,
        cues_json=args.cues_json or None,
        green_clean=args.green_clean,
    )
    print(
        f"RENDER_SUBS_PASS: code={res['code']} mode={res['mode']} cues={res['cues']} "
        f"scaled={res['scaled_count']} frames={res['actual_frames']} render_cues_verified=PASS -> {res['out']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
