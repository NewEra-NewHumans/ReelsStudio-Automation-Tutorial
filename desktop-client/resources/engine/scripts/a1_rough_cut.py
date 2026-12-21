#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A1 rough cut from a valley-detail CSV (stdlib only).

Rules:
- Pause >= 0.5s is a cut candidate (never old 0.8s).
- Leave-behind by pause length: 0.5-0.8s -> 0.28s, 0.8-1.2s -> 0.45s,
  1.2-1.5s -> 0.50s, >=1.5s -> 0.60s.
- D-class emotional pauses (情绪/祷告/庄严/哽咽/劝勉/D类) are never cut, even >2s.
- Rolling 60s window <= 10 cuts (drop shortest pause first).
- Speed note: empty = 1.0; >1.0 (e.g. 1.1) scales cuts measured on sped audio back to source time.
"""
import argparse
import array
import csv
import json
import math
import shutil
import subprocess
import sys
import wave
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from rhythm_template import (
    DEFAULT_TEMPLATES_DIR,
    leave_for_from_table,
    load_template,
    resolve_rhythm_config,
)

EMOTIONAL_KEYS = ("情绪", "祷告", "庄严", "哽咽", "劝勉", "D类", "D 类")


def leave_for(duration: float) -> float:
    if duration < 0.8:
        return 0.28
    if duration < 1.2:
        return 0.45
    if duration < 1.5:
        return 0.5
    return 0.6


def _decode_audio_mono_16k_f32(audio_path: Path) -> array.array | None:
    """Decode audio file to 16kHz mono float32 samples via ffmpeg (or stdlib wave for PCM WAV)."""
    if not audio_path.is_file():
        return None
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        win_cand = Path(r"C:\Users\Clara\ffmpeg\bin\ffmpeg.exe")
        if win_cand.is_file():
            ffmpeg = str(win_cand)
    if ffmpeg:
        try:
            proc = subprocess.run(
                [
                    ffmpeg, "-nostdin", "-v", "error", "-i", str(audio_path),
                    "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "pipe:1",
                ],
                capture_output=True,
                timeout=90,
            )
            if proc.returncode == 0 and proc.stdout:
                samples = array.array("f")
                raw = proc.stdout[: (len(proc.stdout) // 4) * 4]
                samples.frombytes(raw)
                if sys.byteorder != "little":
                    samples.byteswap()
                if len(samples) > 0:
                    return samples
        except Exception:
            pass

    if audio_path.suffix.lower() == ".wav":
        try:
            with wave.open(str(audio_path), "rb") as wf:
                ch = wf.getnchannels()
                sw = wf.getsampwidth()
                sr = wf.getframerate()
                n = wf.getnframes()
                if sw == 2 and sr > 0 and n > 0:
                    raw = wf.readframes(n)
                    arr = array.array("h")
                    arr.frombytes(raw)
                    if sys.byteorder != "little":
                        arr.byteswap()
                    mono = [
                        (sum(arr[i : i + ch]) / (ch * 32768.0))
                        for i in range(0, len(arr), ch)
                    ]
                    if sr == 16000:
                        return array.array("f", mono)
                    ratio = sr / 16000.0
                    out_len = max(1, int(len(mono) / ratio))
                    return array.array("f", (mono[min(len(mono) - 1, int(j * ratio))] for j in range(out_len)))
        except Exception:
            return None
    return None


def _build_voice_activity_profile(audio_path: Path) -> dict | None:
    """Compute 20ms RMS profile + optional offline Silero VAD speech intervals for valley voice protection."""
    samples = _decode_audio_mono_16k_f32(audio_path)
    if not samples or len(samples) < 320:
        return None
    # Auto-normalize extremely quiet recordings (mean < -40 dBFS, e.g. incident 119 -52dB) before voice check
    total_sq = sum(float(s) * float(s) for s in samples)
    overall_rms = math.sqrt(total_sq / max(1, len(samples)))
    mean_db = 20.0 * math.log10(max(1e-9, overall_rms))
    low_level_normalized = False
    if mean_db < -40.0:
        peak = max((abs(float(s)) for s in samples), default=0.0)
        if peak > 1e-7:
            gain = min(100.0, 0.5 / peak)
            samples = array.array("f", (max(-1.0, min(1.0, float(s) * gain)) for s in samples))
            low_level_normalized = True
    win = 320  # 20ms at 16kHz
    n_frames = len(samples) // win
    rms_vals: list[float] = []
    for i in range(n_frames):
        off = i * win
        acc = 0.0
        for s in samples[off : off + win]:
            acc += s * s
        rms_vals.append(math.sqrt(acc / win))
    if not rms_vals:
        return None
    sorted_rms = sorted(rms_vals)
    p15 = sorted_rms[max(0, int(len(sorted_rms) * 0.15) - 1)]
    p90 = sorted_rms[max(0, int(len(sorted_rms) * 0.90) - 1)]
    noise_floor = max(0.0015, p15)
    # Soft prayer threshold: catches quiet voice well below loud speech while ignoring room noise
    soft_thresh = max(noise_floor * 2.4, min(0.018, p90 * 0.16), 0.008)

    vad_spans: list[tuple[float, float]] = []
    try:
        import kb_assemble as _kba  # noqa: WPS433

        vad_fn = getattr(_kba, "_run_offline_silero_vad_spans", None)
        if callable(vad_fn):
            raw_spans = vad_fn(samples.tobytes(), len(samples) / 16000.0)
            for s, e in raw_spans or []:
                if float(e) > float(s):
                    vad_spans.append((float(s), float(e)))
    except Exception:
        vad_spans = []

    return {
        "rms_vals": rms_vals,
        "frame_sec": 0.02,
        "noise_floor": round(noise_floor, 6),
        "soft_thresh": round(soft_thresh, 6),
        "vad_spans": vad_spans,
        "mean_db": round(mean_db, 2),
        "low_level_normalized": low_level_normalized,
    }


def _check_valley_has_voice(profile: dict | None, start_s: float, end_s: float) -> tuple[bool, dict]:
    """Return (has_voice, metrics) for a candidate cut interval [start_s, end_s]."""
    if not profile or end_s <= start_s:
        return False, {}
    rms_vals = profile["rms_vals"]
    fsec = profile["frame_sec"]
    thresh = profile["soft_thresh"]
    i0 = max(0, int(math.floor(start_s / fsec)))
    i1 = min(len(rms_vals), int(math.ceil(end_s / fsec)))
    if i1 <= i0:
        return False, {}
    seg = rms_vals[i0:i1]
    active_frames = sum(1 for v in seg if v >= thresh)
    voice_sec = active_frames * fsec
    peak_rms = max(seg, default=0.0)
    span_sec = max(1e-6, end_s - start_s)

    vad_overlap = 0.0
    for vs, ve in profile.get("vad_spans") or []:
        ov = min(end_s, ve) - max(start_s, vs)
        if ov > 0:
            vad_overlap += ov

    has_voice = (
        voice_sec >= 0.16
        or (voice_sec / span_sec) >= 0.22
        or vad_overlap >= 0.16
        or (peak_rms >= thresh * 2.2 and voice_sec >= 0.10)
    )
    return has_voice, {
        "voice_sec": round(voice_sec, 3),
        "vad_overlap_sec": round(vad_overlap, 3),
        "peak_rms": round(peak_rms, 5),
        "soft_thresh": round(thresh, 5),
    }


def load_valleys(csv_path: Path):
    text = csv_path.read_text(encoding="utf-8-sig")
    rows = list(csv.DictReader(text.splitlines()))
    if not rows:
        raise ValueError(f"Empty valley CSV: {csv_path}")
    valleys = []
    meta = {}
    for r in rows:
        valleys.append({
            "start": float(r["起点秒数(s)"]),
            "end": float(r["终点秒数(s)"]),
            "center": float(r["谷底中心秒数(s)"]),
            "duration": float(r["持续时长(s)"]),
            "class": (r.get("气口分类") or "").strip(),
        })
        if not meta:
            meta = {
                "media_name": (r.get("原视频文件名") or "").strip().strip('"'),
                "total_sec": float(r["原片总时长(s)"]),
                "total_frames": int(float(r["原片总帧数"])),
                "fps": float(r["检测帧率(fps)"]),
            }
    return valleys, meta


def load_valleys_from_intake(intake_path: Path) -> tuple[list[dict], dict]:
    data = json.loads(intake_path.read_text(encoding="utf-8-sig"))
    if isinstance(data, list):
        segs = data
    elif isinstance(data, dict) and isinstance(data.get("segments"), list):
        segs = data["segments"]
    elif isinstance(data, dict) and isinstance(data.get("intake_records"), list):
        segs = data["intake_records"]
    elif isinstance(data, dict):
        segs = [data]
    else:
        raise ValueError(f"Invalid intake JSON: {intake_path}")

    segs = sorted(
        [s for s in segs if isinstance(s, dict)],
        key=lambda x: int(x.get("segment_index") or 1),
    )
    if not segs:
        raise ValueError(f"Empty intake segments: {intake_path}")

    valleys: list[dict] = []
    offset_sec = 0.0
    total_frames = 0
    seg_metas: list[dict] = []
    low_level_flag = False
    for idx, seg in enumerate(segs, 1):
        dur_s = float(seg.get("duration_seconds") or seg.get("duration_s") or 0.0)
        fps_f = float(seg.get("fps_float") or 30.0)
        tf = int(seg.get("total_frames") or (round(dur_s * fps_f) if dur_s > 0 else 0))
        if dur_s <= 0 and tf > 0 and fps_f > 0:
            dur_s = tf / fps_f
        aud = seg.get("audio") if isinstance(seg.get("audio"), dict) else {}
        if aud.get("level_mean_db") is not None and float(aud["level_mean_db"]) < -40.0:
            low_level_flag = True
        v_obj = seg.get("valley") or seg.get("valley_data") or {}
        if v_obj.get("normalized_before_detect"):
            low_level_flag = True
        for iv in (v_obj.get("intervals") or []):
            if not isinstance(iv, dict):
                continue
            s = float(iv.get("start") if iv.get("start") is not None else iv.get("start_s", 0.0)) + offset_sec
            e = float(iv.get("end") if iv.get("end") is not None else iv.get("end_s", s)) + offset_sec
            if e > s:
                valleys.append({
                    "start": round(s, 3),
                    "end": round(e, 3),
                    "center": round((s + e) / 2.0, 3),
                    "duration": round(e - s, 3),
                    "class": str(iv.get("category") or iv.get("class") or "气口").strip(),
                })
        seg_metas.append({
            "segment_index": int(seg.get("segment_index") or idx),
            "original_filename": str(seg.get("original_filename") or seg.get("source_filename") or ""),
            "local_dir": str(seg.get("local_dir") or ""),
            "offset_sec": round(offset_sec, 3),
            "duration_seconds": round(dur_s, 3),
            "total_frames": tf,
            "start_timecode": seg.get("start_timecode") or {"string": "00:00:00:00", "frame": 0},
            "width": int(seg.get("width") or 1080),
            "height": int(seg.get("height") or 1920),
            "display_height": int(seg.get("display_height") or seg.get("height") or 1920),
            "v1_scale_percent": float(seg.get("v1_scale_percent") or 100.0),
            "audio": aud,
        })
        offset_sec += dur_s
        total_frames += tf

    first = seg_metas[0]
    fps_first = float(segs[0].get("fps_float") or 30.0)
    meta = {
        "media_name": first["original_filename"] or intake_path.stem,
        "total_sec": round(offset_sec, 3),
        "total_frames": total_frames,
        "fps": fps_first if fps_first > 0 else 30.0,
        "segments": seg_metas,
        "valley_source": "intake_json",
        "low_level_normalized": low_level_flag,
    }
    return valleys, meta


def self_check_valleys_from_audio(audio_path: Path, target_fps: int = 30) -> tuple[list[dict], dict]:
    from intake_probe import analyze_audio_and_valleys, probe_media_intake

    probe_rec = probe_media_intake(audio_path, analyze_valleys=True)
    dur_s = float(probe_rec.get("duration_seconds") or 0.0)
    v_obj = probe_rec.get("valley") or {}
    if not v_obj.get("intervals") and audio_path.is_file():
        a_res = analyze_audio_and_valleys(audio_path, duration_hint=dur_s)
        v_obj = a_res.get("valley") or v_obj
        if dur_s <= 0 and a_res.get("measured_duration"):
            dur_s = float(a_res["measured_duration"])

    valleys = []
    for iv in (v_obj.get("intervals") or []):
        s = float(iv.get("start") if iv.get("start") is not None else iv.get("start_s", 0.0))
        e = float(iv.get("end") if iv.get("end") is not None else iv.get("end_s", s))
        if e > s:
            valleys.append({
                "start": round(s, 3),
                "end": round(e, 3),
                "center": round((s + e) / 2.0, 3),
                "duration": round(e - s, 3),
                "class": str(iv.get("category") or iv.get("class") or "气口").strip(),
            })
    meta = {
        "media_name": audio_path.name,
        "total_sec": round(dur_s, 3),
        "total_frames": max(1, int(round(dur_s * target_fps))),
        "fps": float(target_fps),
        "valley_source": "audio_rms_self_check",
        "low_level_normalized": bool(v_obj.get("normalized_before_detect")),
    }
    return valleys, meta


def analyse(
    csv_path: Path | None = None,
    speed: float = 1.0,
    *,
    target_fps: int = 30,
    template_id: str = "",
    templates_dir: Path | None = None,
    audio_path: Path | None = None,
    intake_json_path: Path | None = None,
) -> dict:
    raw_tpl_id = str(template_id or "").strip()
    tpl = load_template(raw_tpl_id, templates_dir, required=True) if raw_tpl_id else None
    resolved_tpl = resolve_rhythm_config(tpl)
    rcfg = resolved_tpl["a1_rough_cut"]
    pause_min_sec = float(rcfg["pause_min_sec"])
    leave_table = rcfg["leave_behind_table"]
    max_cuts_per_60s = int(rcfg["max_cuts_per_60s"])
    keep_emotional_pauses = bool(rcfg["keep_emotional_pauses"])
    eff_tpl_id = resolved_tpl["template_id"] if tpl else (raw_tpl_id or "R-001")

    if intake_json_path is not None and Path(intake_json_path).is_file():
        valleys, meta = load_valleys_from_intake(Path(intake_json_path))
    elif csv_path is not None and Path(csv_path).is_file() and Path(csv_path).suffix.lower() == ".json":
        valleys, meta = load_valleys_from_intake(Path(csv_path))
    elif csv_path is not None and Path(csv_path).is_file():
        valleys, meta = load_valleys(Path(csv_path))
    elif audio_path is not None and Path(audio_path).is_file():
        valleys, meta = self_check_valleys_from_audio(Path(audio_path), target_fps=target_fps)
    else:
        raise ValueError("Must provide --intake-json, existing --valley CSV/JSON, or --audio for RMS self-check")
    # Output timeline FPS defaults to 30 (rules/轨道规范.json, G_A1_KEEPS); CSV "检测帧率" may be
    # a non-integer sampling rate (e.g. 16.63fps), so never truncate it to int as output FPS
    # or divide total_frames by int(fps) (which inflates total_sec past actual media end).
    fps = int(target_fps)
    if fps <= 0:
        raise ValueError(f"target_fps must be > 0, got {target_fps}")
    source_fps = float(meta["fps"])
    total_frames = meta["total_frames"]
    total_sec = float(meta["total_sec"]) if meta["total_sec"] > 0 else (
        total_frames / source_fps if source_fps > 0 else 0.0
    )

    candidates, protected, below = [], [], []
    for v in valleys:
        if keep_emotional_pauses and any(k in v["class"] for k in EMOTIONAL_KEYS):
            protected.append(v)
        elif v["duration"] >= pause_min_sec:
            candidates.append(v)
        else:
            below.append(v)

    dropped = []
    kept_candidates = list(candidates)
    changed = True
    while changed:
        changed = False
        kept_candidates.sort(key=lambda x: x["start"])
        for c in kept_candidates:
            window = [x for x in kept_candidates if c["start"] <= x["start"] < c["start"] + 60.0]
            if len(window) > max_cuts_per_60s:
                victim = min(window, key=lambda x: x["duration"])
                kept_candidates.remove(victim)
                dropped.append(victim)
                changed = True
                break

    audio_info = None
    voice_profile = None
    if audio_path is not None and str(audio_path).strip():
        from preflight import probe_audio_media

        ap_obj = Path(audio_path)
        audio_info = probe_audio_media(ap_obj)
        voice_profile = _build_voice_activity_profile(ap_obj)

    cuts = []
    voice_protected = []
    for v in kept_candidates:
        leave = leave_for_from_table(v["duration"], leave_table)
        cut_start = v["start"] + leave / 2.0
        cut_end = v["end"] - leave / 2.0
        if speed != 1.0:
            cut_start *= speed
            cut_end *= speed
        if cut_end > cut_start:
            has_voice, v_metrics = _check_valley_has_voice(voice_profile, cut_start, cut_end)
            if has_voice:
                voice_protected.append({
                    **v,
                    "candidate_cut": [round(cut_start, 3), round(cut_end, 3)],
                    "voice_check": v_metrics,
                })
                continue
            cuts.append((cut_start, cut_end))
    cuts.sort()

    keeps = []
    cur = 0.0
    for cs, ce in cuts:
        if cs > cur:
            keeps.append([round(cur, 3), round(cs, 3)])
        cur = max(cur, ce)
    if cur < total_sec:
        keeps.append([round(cur, 3), round(total_sec, 3)])
    if not keeps:
        keeps = [[0.0, round(total_sec, 3)]]

    max_window = 0
    for cs, _ in cuts:
        max_window = max(max_window, sum(1 for x, _ in cuts if cs <= x < cs + 60.0))

    total_out_frames = sum(
        int(math.floor(e * fps + 0.5)) - int(math.floor(s * fps + 0.5))
        for s, e in keeps
    )
    stats = {
        "template_id": eff_tpl_id,
        "valleys_total": len(valleys),
        "candidates_ge_0_5s": len(candidates),
        "below_threshold": below,
        "emotional_protected": protected,
        "voice_protected": voice_protected,
        "voice_protection_enabled": voice_profile is not None,
        "dropped_by_60s_window": dropped,
        "actual_cuts": len(cuts),
        "cut_intervals": cuts,
        "max_cuts_in_60s_window": max_window,
        "source_total_sec": meta["total_sec"],
        "source_fps": source_fps,
        "source_total_frames": total_frames,
        "output_total_frames": total_out_frames,
        "output_total_sec": round(total_out_frames / fps, 3),
        "speed": speed,
        "valley_source": meta.get("valley_source", "csv"),
        "low_level_normalized": bool(meta.get("low_level_normalized") or (voice_profile and voice_profile.get("low_level_normalized"))),
    }
    if voice_profile is not None and "mean_db" in voice_profile:
        stats["audio_mean_db"] = voice_profile["mean_db"]
    if audio_info is not None:
        stats["audio_file"] = audio_info["filename"]
        stats["audio_duration_sec"] = audio_info["duration_sec"]
        stats["audio_valley_diff_sec"] = round(abs(audio_info["duration_sec"] - meta["total_sec"]), 3)
    out_obj = {
        "fps": fps,
        "media_name": meta["media_name"],
        "keeps": keeps,
        "stats": stats,
    }
    if meta.get("segments"):
        out_obj["segments"] = meta["segments"]
    return out_obj


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="A1 rough cut from intake JSON / audio RMS self-check / legacy valley CSV")
    ap.add_argument("--valley", default="", help="Optional valley CSV (or intake JSON) path")
    ap.add_argument("--intake-json", default="", help="Optional intake.json or intake_manifest.json path (replaces valley CSV)")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--audio", default="", help="Source/denoised audio file (.wav/.mp3/.m4a) for RMS self-check & voice protection")
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--fps", type=int, default=30, help="输出时间线帧率（默认 30，与 rules/轨道规范.json 一致）")
    ap.add_argument("--template", default="", help="Rhythm template ID (e.g. R-001) or JSON path")
    ap.add_argument("--templates-dir", default=str(DEFAULT_TEMPLATES_DIR), help="Rhythm FX templates directory")
    args = ap.parse_args(argv)

    result = analyse(
        Path(args.valley) if args.valley else None,
        args.speed,
        target_fps=args.fps,
        template_id=args.template,
        templates_dir=Path(args.templates_dir) if args.templates_dir else None,
        audio_path=Path(args.audio) if args.audio else None,
        intake_json_path=Path(args.intake_json) if args.intake_json else None,
    )
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    keeps_payload = {"fps": result["fps"], "media_name": result["media_name"], "keeps": result["keeps"]}
    if result.get("segments"):
        keeps_payload["segments"] = result["segments"]
    (out / "keeps.json").write_text(
        json.dumps(
            keeps_payload,
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (out / "a1_stats.json").write_text(
        json.dumps(result["stats"], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(
        f"A1_ANALYSE_PASS keeps={len(result['keeps'])} cuts={result['stats']['actual_cuts']} "
        f"out_frames={result['stats']['output_total_frames']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
