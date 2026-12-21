#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Verify 7-track FCP7 XML structure, frame bounds, V2/V3 cutout, V4 no-title (optional AI watermark), SRT lock, E4 no-placeholder, and Zapsplat attribution."""
import argparse
import json
import re
import sys
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from rhythm_template import DEFAULT_TEMPLATES_DIR, load_template
from verify_lock import verify_against_lock
from delivery_checker import run_delivery_check

PLACEHOLDER_TOKENS = ("placeholder", "standin", "synth_", "dummy")
_BARE_SC_CARD_RE = re.compile(r"^SC-\d+\.(?:mp4|mov|png)$", re.IGNORECASE)


def _extract_media_basename(raw: str) -> str:
    s = urllib.parse.unquote(str(raw or "").strip())
    if not s:
        return ""
    s = s.replace("\\", "/").rstrip("/")
    return s.rsplit("/", 1)[-1].strip()


def _is_title_clip(cid: str, cname: str, fname: str = "", pathurl: str = "") -> bool:
    cid_l = cid.lower()
    if "v4-title" in cid_l:
        return True
    for raw in (cname, fname, pathurl):
        low = str(raw or "").lower()
        if not low:
            continue
        if ("title" in low and ".png" in low) or ("标题" in low and ".png" in low):
            return True
    return False


def _is_allowed_watermark_clip(cid: str, cname: str, fname: str = "", pathurl: str = "") -> bool:
    if _is_title_clip(cid, cname, fname, pathurl):
        return False
    cid_l = cid.lower()
    joined = " ".join(str(x or "").lower() for x in (cname, fname, pathurl))
    return cid_l.startswith(("v4-ai-watermark", "v5-ai-watermark")) or ("ai_watermark" in joined)


def check_track_no_overlap(track_el: ET.Element, label: str) -> tuple[list[tuple[int, int, str]], list[str]]:
    errs = []
    spans = []
    prev_end = -1
    for ci in track_el.findall("clipitem"):
        s = int(ci.findtext("start"))
        e = int(ci.findtext("end"))
        inf = int(ci.findtext("in"))
        outf = int(ci.findtext("out"))
        name = ci.findtext("name", default="")
        if e <= s:
            errs.append(f"{label} clip {name}: end({e}) <= start({s})")
        if outf - inf != e - s:
            errs.append(f"{label} clip {name}: in/out duration({outf - inf}) != timeline duration({e - s})")
        if s < prev_end:
            errs.append(f"{label} overlap: start({s}) < prev_end({prev_end})")
        prev_end = e
        spans.append((s, e, name))
    return spans, errs


def verify_xml(xml_path: Path, master_path: Path, locked_dir: Path, report_out: Path | None = None,
               allow_placeholder: bool = False, template_id: str = "",
               templates_dir: Path | None = None,
               assets_path: Path | None = None,
               expect_a1_audio: str = "",
               intake_json: Path | None = None,
               delivery_dir: Path | None = None,
               auto_fix: bool = True,
               annotation_out: Path | None = None) -> tuple[bool, list[str], list[str]]:
    errors: list[str] = []
    notes: list[str] = []
    delivery_ann: dict | None = None

    if intake_json is not None or annotation_out is not None or delivery_dir is not None:
        delivery_ann = run_delivery_check(
            xml_path,
            intake_path=intake_json,
            delivery_dir=delivery_dir or xml_path.parent,
            auto_fix=auto_fix,
            write_readme=bool(delivery_dir),
            out_annotation=annotation_out,
        )

    ok_lock, lock_errs = verify_against_lock(locked_dir, master_path)
    if not ok_lock:
        errors.extend(lock_errs)

    root = ET.parse(xml_path).getroot()
    if root.tag != "xmeml":
        errors.append(f"Root tag is {root.tag}, expected xmeml")

    seq = root.find("./sequence")
    if seq is None:
        return False, ["Missing <sequence>"], []

    master = json.loads(master_path.read_text(encoding="utf-8"))
    explicit_tpl_id = str(template_id or "").strip()
    eff_tpl_id = str(explicit_tpl_id or master.get("template_id") or "").strip()
    if eff_tpl_id:
        load_template(eff_tpl_id, templates_dir, required=bool(explicit_tpl_id))

    total_f = int(seq.findtext("duration", default="0"))
    fps = int(seq.findtext("./rate/timebase", default="0"))
    tc_str = seq.findtext("./timecode/string", default="")
    width = int(seq.findtext("./media/video/format/samplecharacteristics/width", default="0"))
    height = int(seq.findtext("./media/video/format/samplecharacteristics/height", default="0"))

    if not (12 <= fps <= 120):
        errors.append(f"Sequence fps={fps}, expected valid timebase in [12, 120]")
    if width < 360 or height < 360:
        errors.append(f"Resolution={width}x{height}, expected width>=360 and height>=360")
    if tc_str != "00:00:00:00":
        errors.append(f"Start timecode={tc_str}, expected 00:00:00:00")

    v_tracks = root.findall("./sequence/media/video/track")
    a_tracks = root.findall("./sequence/media/audio/track")
    if len(v_tracks) not in (4, 5):
        errors.append(f"Video track count={len(v_tracks)}, expected 4 or 5 (V1..V4, optional V5 for AI watermark when V4 has title PNG)")
    if len(a_tracks) != 3:
        errors.append(f"Audio track count={len(a_tracks)}, expected 3 (A1..A3)")

    eff_expect_a1 = str(expect_a1_audio or "").strip()
    if not eff_expect_a1 and assets_path is not None and assets_path.is_file():
        try:
            adata = json.loads(assets_path.read_text(encoding="utf-8"))
            eff_expect_a1 = str(adata.get("a1_audio_name") or adata.get("denoised_audio_name") or "").strip()
        except Exception:
            eff_expect_a1 = ""
    eff_expect_a1_base = _extract_media_basename(eff_expect_a1) if eff_expect_a1 else ""

    track_spans = {}
    for idx, vt in enumerate(v_tracks, 1):
        spans, t_errs = check_track_no_overlap(vt, f"V{idx}")
        errors.extend(t_errs)
        track_spans[f"V{idx}"] = spans
    for idx, at in enumerate(a_tracks, 1):
        spans, t_errs = check_track_no_overlap(at, f"A{idx}")
        errors.extend(t_errs)
        track_spans[f"A{idx}"] = spans

    if not allow_placeholder:
        for k, spans in track_spans.items():
            for _, _, cname in spans:
                low = cname.lower()
                if any(tok in low for tok in PLACEHOLDER_TOKENS):
                    errors.append(f"E4 PLACEHOLDER GUARDRAIL FAIL on {k}: {cname} (use official library asset)")

    if len(v_tracks) in (4, 5) and len(a_tracks) == 3:
        v1_spans = [(s, e) for s, e, _ in track_spans["V1"]]
        a1_spans = [(s, e) for s, e, _ in track_spans["A1"]]
        is_single_continuous_a1 = len(a1_spans) == 1 and a1_spans[0] == (0, total_f)
        if v1_spans != a1_spans and not is_single_continuous_a1:
            errors.append("V1 and A1 clip intervals do not match")
        if not v1_spans or v1_spans[-1][1] != total_f:
            errors.append("V1 does not cover full sequence duration")

        for s2, e2, _ in track_spans["V2"]:
            for s3, e3, n3 in track_spans["V3"]:
                if max(s2, s3) < min(e2, e3):
                    errors.append(f"V2 green subtitle overlaps V3 scripture card {n3}: [{s2},{e2}] vs [{s3},{e3}]")

        file_defs: dict[str, ET.Element] = {}
        for f_def in seq.findall(".//file"):
            fid = str(f_def.get("id") or "").strip()
            if fid and (f_def.find("name") is not None or f_def.find("pathurl") is not None):
                file_defs[fid] = f_def

        # Verify A1 audio identity when denoised audio is expected
        if eff_expect_a1_base:
            for ci in a_tracks[0].findall("clipitem"):
                cid = str(ci.get("id") or "")
                cname = _extract_media_basename(str(ci.findtext("name", default="") or ""))
                f_el = ci.find("file")
                eff_f_el = f_el
                if (
                    f_el is not None
                    and f_el.find("name") is None
                    and f_el.find("pathurl") is None
                    and str(f_el.get("id") or "") in file_defs
                ):
                    eff_f_el = file_defs[str(f_el.get("id") or "")]
                fname = _extract_media_basename(str(eff_f_el.findtext("name", default="") or "")) if eff_f_el is not None else ""
                purl_base = _extract_media_basename(str(eff_f_el.findtext("pathurl", default="") or "")) if eff_f_el is not None else ""
                actual_base = fname or purl_base or cname
                if actual_base.lower() != eff_expect_a1_base.lower():
                    errors.append(
                        f"A1_AUDIO_MISMATCH: A1 clip {cid!r} references {actual_base!r}, expected denoised audio {eff_expect_a1_base!r}"
                    )
                    break

        for v_idx, vt in enumerate(v_tracks, 1):
            for ci in vt.findall("clipitem"):
                cid = str(ci.get("id") or "")
                cname = str(ci.findtext("name", default="") or "")
                f_el = ci.find("file")
                eff_f_el = f_el
                if (
                    f_el is not None
                    and f_el.find("name") is None
                    and f_el.find("pathurl") is None
                    and str(f_el.get("id") or "") in file_defs
                ):
                    eff_f_el = file_defs[str(f_el.get("id") or "")]
                fname = str(eff_f_el.findtext("name", default="") or "") if eff_f_el is not None else ""
                purl = str(eff_f_el.findtext("pathurl", default="") or "") if eff_f_el is not None else ""
                if v_idx in (1, 2, 3) and _is_title_clip(cid, cname, fname, purl):
                    errors.append(
                        f"TITLE_TRACK_INVALID: title PNG must be on V4 (found on V{v_idx}, id={cid!r}, name={cname!r})"
                    )
                elif v_idx == 4 and not (_is_title_clip(cid, cname, fname, purl) or _is_allowed_watermark_clip(cid, cname, fname, purl)):
                    errors.append(
                        f"V4_TRACK_INVALID: V4 allows only optional title PNG or AI watermark clip (found id={cid!r}, name={cname!r})"
                    )
                elif v_idx == 5 and not _is_allowed_watermark_clip(cid, cname, fname, purl):
                    errors.append(
                        f"V5_TRACK_INVALID: V5 allows only AI watermark clip (found id={cid!r}, name={cname!r})"
                    )
                if v_idx == 3:
                    raw_candidates = [cname]
                    for sub_f in ci.findall("file"):
                        eff_sub = sub_f
                        if (
                            sub_f.find("name") is None
                            and sub_f.find("pathurl") is None
                            and str(sub_f.get("id") or "") in file_defs
                        ):
                            eff_sub = file_defs[str(sub_f.get("id") or "")]
                        raw_candidates.append(str(eff_sub.findtext("name", default="") or ""))
                        raw_candidates.append(str(eff_sub.findtext("pathurl", default="") or ""))
                    for raw_val in raw_candidates:
                        bname = _extract_media_basename(raw_val)
                        if bname and _BARE_SC_CARD_RE.match(bname):
                            errors.append(
                                f"SC_PREFIX_REQUIRED: V3 经文卡命名缺少任务前缀 (id={cid!r}, file={bname!r}): "
                                "scripture cards must carry <任务名>_SC-01.mp4 prefix to prevent DaVinci Resolve relink collisions"
                            )
                            break

    zaps = [
        e for e in master.get("fx_events", [])
        if e.get("sfx_role") and (e.get("requires_zapsplat_attribution") or "需署名" in str(e.get("sfx_file", "")))
    ]
    if zaps:
        notes.append("⚠ 本片使用了需署名 Zapsplat 音效，发布简介务必附上：`Sound effects obtained from https://www.zapsplat.com`")
    else:
        notes.append("本片未使用需署名 Zapsplat 音效。")

    passed = len(errors) == 0
    if report_out is not None:
        report_out.parent.mkdir(parents=True, exist_ok=True)
        lines = [
            "# 多轨 XML 合成质检单",
            "",
            f"- 结论：**{'PASS' if passed else 'FAIL'}**",
            f"- 文件：`{xml_path.name}`",
            f"- 规格：`{width}×{height}` | `{fps}fps` | 起始 `{tc_str}` | 总帧数 `{total_f}` (`{total_f/max(1,fps):.2f}s`)",
            f"- 轨道数：视频 `{len(v_tracks)}` 轨 (V1–V4) + 音频 `{len(a_tracks)}` 轨 (A1–A3)",
            f"- 锁定字幕 SHA256：`{master['srt_sha256']}`",
            "",
            "## 轨道明细",
        ]
        track_keys = [f"V{i}" for i in range(1, len(v_tracks) + 1)] + ["A1", "A2", "A3"]
        for k in track_keys:
            lines.append(f"- **{k}**：{len(track_spans.get(k, []))} 个片段")
        lines.extend(["", "## 署名与人工操作提醒", *notes])
        lines.extend([
            "- 导入达芬奇后请手工执行两步：",
            "  1. 给 **V2** 绿背字幕轨加一次 `3D Keyer` 抠掉 `#00FF00` 背景；",
            "  2. 将 `05_C素材/特效/*.setting` 拖到 **V1** 主画面上。",
        ])
        if delivery_ann is not None:
            lines.extend(["", "## 8 项交付标注检查结果"])
            for item in delivery_ann.get("checklist") or []:
                lines.append(f"- **#{item['id']} {item['title']}**：`{item['status']}` — {item['detail']}")
        if errors:
            lines.extend(["", "## 失败项", *[f"- ❌ {e}" for e in errors]])
        report_out.write_text("\n".join(lines), encoding="utf-8")

    return passed, errors, notes


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Verify 7-track FCP7 XML against master and lock")
    ap.add_argument("xml_path")
    ap.add_argument("--master", required=True)
    ap.add_argument("--locked-dir", required=True)
    ap.add_argument("--out", default="")
    ap.add_argument("--allow-placeholder", action="store_true")
    ap.add_argument("--assets", default="", help="Optional assets_manifest.json for A1 denoised audio verification")
    ap.add_argument("--expect-a1-audio", default="", help="Expected denoised audio filename on A1 track")
    ap.add_argument("--intake-json", default="", help="Optional intake.json / intake_manifest.json for 8-item check & auto-fix")
    ap.add_argument("--delivery-dir", default="", help="Optional delivery dir for file probe & annotation")
    ap.add_argument("--out-annotation", default="", help="Optional delivery_annotation.json output path")
    ap.add_argument("--no-auto-fix", action="store_true", help="Disable automatic XML parameter/timecode/scale repair")
    ap.add_argument("--template", default="", help="Rhythm template ID (e.g. R-001) or JSON path")
    ap.add_argument("--templates-dir", default=str(DEFAULT_TEMPLATES_DIR), help="Rhythm FX templates directory")
    args = ap.parse_args(argv)

    ok, errs, _ = verify_xml(
        Path(args.xml_path),
        Path(args.master),
        Path(args.locked_dir),
        Path(args.out) if args.out else None,
        allow_placeholder=args.allow_placeholder,
        template_id=args.template,
        templates_dir=Path(args.templates_dir) if args.templates_dir else None,
        assets_path=Path(args.assets) if args.assets else None,
        expect_a1_audio=args.expect_a1_audio,
        intake_json=Path(args.intake_json) if args.intake_json else None,
        delivery_dir=Path(args.delivery_dir) if args.delivery_dir else None,
        auto_fix=not args.no_auto_fix,
        annotation_out=Path(args.out_annotation) if args.out_annotation else None,
    )
    if ok:
        print(f"VERIFY_MULTITRACK PASS: {args.xml_path}")
        return 0
    for e in errs:
        print(f"FAIL: {e}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
