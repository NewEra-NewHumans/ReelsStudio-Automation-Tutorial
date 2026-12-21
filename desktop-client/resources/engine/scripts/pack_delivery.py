#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Package final deliverables with <原视频名>_<标准名> prefix, flat DaVinci .zip, README.md, and delivery_annotation.json."""
import argparse
import json
import shutil
import sys
import zipfile
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from delivery_checker import run_delivery_check, verify_flat_zip


def _discover_denoised_audio(project_dir: Path) -> Path | None:
    orig_dir = project_dir / "00_原片"
    rep_path = orig_dir / "a0_denoise_report.json"
    if rep_path.is_file():
        try:
            rep = json.loads(rep_path.read_text(encoding="utf-8-sig"))
            for k in ("denoised_audio", "denoised_audio_path", "output_audio"):
                raw = str(rep.get(k) or "").strip()
                if not raw:
                    continue
                cand = Path(raw)
                if not cand.is_absolute():
                    for base in (orig_dir, project_dir):
                        if (base / cand).is_file():
                            return base / cand
                elif cand.is_file():
                    return cand
                if (orig_dir / cand.name).is_file():
                    return orig_dir / cand.name
        except Exception:
            pass
    if orig_dir.is_dir():
        for ext in (".mp3", ".wav", ".m4a"):
            matches = sorted(
                p for p in orig_dir.iterdir()
                if p.is_file() and p.suffix.lower() == ext and "-enhanced-v2" in p.name.lower()
            )
            if matches:
                return matches[0]
    return None


def _discover_intake_json(project_dir: Path) -> Path | None:
    for rel in (
        project_dir / "00_原片" / "intake_manifest.json",
        project_dir / "00_原片" / "intake.json",
        project_dir / "intake_manifest.json",
        project_dir / "intake.json",
    ):
        if rel.is_file():
            return rel
    orig_dir = project_dir / "00_原片"
    if orig_dir.is_dir():
        cands = sorted(orig_dir.glob("*_intake.json"))
        if cands:
            return cands[0]
    return None


def collect_and_pack(
    project_dir: Path,
    prefix: str,
    out_dir: Path,
    *,
    with_zip: bool = True,
    intake_json: Path | None = None,
) -> tuple[Path | None, list[Path]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    copied: list[Path] = []
    zip_items: list[tuple[Path, str]] = []

    def stage_first(candidates: list[Path], std_name: str):
        for src in candidates:
            if src.exists() and src.is_file():
                dst = out_dir / f"{prefix}_{std_name}"
                shutil.copy2(src, dst)
                copied.append(dst)
                zip_items.append((dst, dst.name))
                return dst
        return None

    stage_first([project_dir / "01_A粗剪" / "粗剪.xml"], "粗剪.xml")
    stage_first([project_dir / "03_人工核对" / "SRT_LOCKED.srt"], "SRT_LOCKED.srt")
    stage_first([project_dir / "04_B语义" / "语义总表.csv"], "语义总表.csv")
    staged_multitrack_xml = stage_first([
        project_dir / "06_合成" / "成片_多轨.xml",
        project_dir / "06_合成" / f"{prefix}_成片_多轨.xml",
        project_dir / "06_合成" / f"{prefix}_多轨.xml",
    ], "成片_多轨.xml")
    stage_first([
        project_dir / "06_合成" / "成片_多轨_裸名备用.xml",
        project_dir / "06_合成" / f"{prefix}_成片_多轨_裸名备用.xml",
        project_dir / "06_合成" / f"{prefix}_多轨_裸名备用.xml",
    ], "成片_多轨_裸名备用.xml")
    stage_first([
        project_dir / "06_合成" / "质检单.md",
        project_dir / "06_合成" / f"{prefix}_质检单.md",
    ], "质检单.md")
    stage_first([
        project_dir / "06_合成" / f"{prefix}_编辑分镜表.md",
        project_dir / "06_合成" / "编辑分镜表.md",
    ], "编辑分镜表.md")
    stage_first([
        project_dir / "06_合成" / f"{prefix}_编辑分镜表.csv",
        project_dir / "06_合成" / "编辑分镜表.csv",
    ], "编辑分镜表.csv")

    clean_prefix = str(prefix or "").strip().rstrip("_")

    fx_dir = project_dir / "05_C素材" / "特效"
    if fx_dir.exists():
        for fp in sorted(fx_dir.glob("*.setting")):
            if fp.is_file():
                dst_name = (
                    fp.name
                    if (not clean_prefix or fp.name.startswith(f"{clean_prefix}_") or fp.name.startswith(prefix))
                    else f"{clean_prefix}_{fp.name}"
                )
                dst = out_dir / dst_name
                shutil.copy2(fp, dst)
                copied.append(dst)
                zip_items.append((dst, dst.name))

    seen_arcnames: set[str] = {arc for _, arc in zip_items}

    denoised_audio = _discover_denoised_audio(project_dir)
    if denoised_audio is not None and denoised_audio.name not in seen_arcnames:
        dst = out_dir / denoised_audio.name
        shutil.copy2(denoised_audio, dst)
        copied.append(dst)
        zip_items.append((dst, dst.name))
        seen_arcnames.add(denoised_audio.name)

    for pat_dir, pat in (
        (project_dir / "05_C素材" / "绿背字幕", "*.mp4"),
        (project_dir / "05_C素材" / "经文卡", "*.mp4"),
    ):
        if pat_dir.exists():
            candidates = sorted(
                (fp for fp in pat_dir.glob(pat) if fp.is_file()),
                key=lambda p: (0 if (clean_prefix and p.name.startswith(f"{clean_prefix}_")) else 1, p.name),
            )
            for fp in candidates:
                dst_name = (
                    fp.name
                    if (not clean_prefix or fp.name.startswith(f"{clean_prefix}_"))
                    else f"{clean_prefix}_{fp.name}"
                )
                if dst_name in seen_arcnames:
                    continue
                dst = out_dir / dst_name
                shutil.copy2(fp, dst)
                copied.append(dst)
                zip_items.append((dst, dst.name))
                seen_arcnames.add(dst_name)

    for pat_dir, pat in (
        (project_dir / "05_C素材" / "标题", "*.png"),
        (project_dir / "05_C素材" / "水印", "*.png"),
        (project_dir / "05_C素材" / "BGM", "*"),
        (project_dir / "05_C素材" / "音效", "*"),
    ):
        if pat_dir.exists():
            for fp in sorted(pat_dir.glob(pat)):
                if fp.is_file():
                    if fp.name in seen_arcnames:
                        continue
                    dst = out_dir / fp.name
                    shutil.copy2(fp, dst)
                    copied.append(dst)
                    zip_items.append((dst, fp.name))
                    seen_arcnames.add(fp.name)

    # Run 8-item pre-delivery check + README.md + delivery_annotation.json whenever full multitrack XML is present
    eff_intake = intake_json or _discover_intake_json(project_dir)
    ann_path = out_dir / "delivery_annotation.json"
    readme_path = out_dir / "README.md"
    if staged_multitrack_xml is not None and staged_multitrack_xml.is_file():
        try:
            ET_probe = staged_multitrack_xml.read_text(encoding="utf-8", errors="ignore")
            has_seq = "<sequence" in ET_probe
        except Exception:
            has_seq = False
        if has_seq:
            run_delivery_check(
                staged_multitrack_xml,
                intake_path=eff_intake,
                delivery_dir=out_dir,
                prefix=clean_prefix or prefix,
                auto_fix=True,
                write_readme=True,
                out_annotation=ann_path,
            )
            for extra_p in (readme_path, ann_path):
                if extra_p.is_file() and extra_p.name not in seen_arcnames:
                    copied.append(extra_p)
                    zip_items.append((extra_p, extra_p.name))
                    seen_arcnames.add(extra_p.name)

    zip_path = out_dir / f"{prefix}_达芬奇素材包.zip"
    if not with_zip:
        if zip_path.exists():
            try:
                zip_path.unlink()
            except OSError:
                pass
        return None, copied

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fp, arc in zip_items:
            clean_arc = Path(arc).name  # Hard guarantee: flat root-level archive entry, zero subfolders
            zf.write(fp, arcname=clean_arc)

    zip_ok, zip_issues, _ = verify_flat_zip(zip_path)
    if not zip_ok:
        raise RuntimeError(f"打包后 ZIP 平铺/完整性校验未通过: {'; '.join(zip_issues)}")

    if ann_path.is_file():
        try:
            ann_obj = json.loads(ann_path.read_text(encoding="utf-8"))
            ann_obj["zip_filename"] = zip_path.name
            ann_obj["zip_flat_verified"] = True
            ann_path.write_text(json.dumps(ann_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            # Re-sync updated delivery_annotation.json inside the flat zip
            with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for fp, arc in zip_items:
                    zf.write(fp, arcname=Path(arc).name)
        except Exception:
            pass

    return zip_path, copied


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Package <原视频名>_<标准名> deliverables with flat _达芬奇素材包.zip + README + annotation")
    ap.add_argument("--project-dir", required=True)
    ap.add_argument("--prefix", required=True, help="Original video base name prefix")
    ap.add_argument("--out-dir", default="", help="Defaults to <project_dir>/07_成品交付")
    ap.add_argument("--intake-json", default="", help="Optional intake.json / intake_manifest.json")
    ap.add_argument("--with-zip", dest="with_zip", action="store_true", default=True, help="Create flat <prefix>_达芬奇素材包.zip (default: True)")
    ap.add_argument("--no-zip", dest="with_zip", action="store_false", help="Skip creating .zip archive")
    args = ap.parse_args(argv)

    pdir = Path(args.project_dir)
    odir = Path(args.out_dir) if args.out_dir else (pdir / "07_成品交付")
    zp, files = collect_and_pack(
        pdir,
        args.prefix,
        odir,
        with_zip=bool(args.with_zip),
        intake_json=Path(args.intake_json) if args.intake_json else None,
    )
    if zp is not None:
        print(f"DELIVERY_PASS: files={len(files)}, zip={zp.name}")
    else:
        print(f"DELIVERY_PASS: files={len(files)}, dir={odir.name} (flat folder, no zip)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
