#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate and verify WF/VERSION.json with SHA-256 digests of tracked workflow files."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_VERSION = "2.7.0"
TRACKED_PATTERNS = (
    "scripts/*.py",
    "render_engine/**/*",
    "rules/*.json",
    "templates/**/*.json",
)


# 文本文件哈希前做换行归一化（CRLF/CR -> LF）：Windows 打包/解压可能把脚本转成 CRLF，
# 内容未变不应误报篡改（v0.2.0 真机体检全脚本不一致即此因）。二进制仍原始哈希。
TEXT_SUFFIXES = {".py", ".json", ".md", ".txt", ".tsv", ".csv", ".html", ".css", ".js",
                 ".xml", ".yml", ".yaml", ".toml", ".ini", ".cfg", ".srt", ".ass", ".setting"}


def normalize_text_bytes(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def sha256_file(path: Path) -> str:
    """SHA-256 of file; text files are line-ending-normalized first, binaries raw."""
    data = path.read_bytes()
    if path.suffix.lower() in TEXT_SUFFIXES:
        data = normalize_text_bytes(data)
    return hashlib.sha256(data).hexdigest()


def collect_tracked_files(root: Path) -> dict[str, str]:
    """Collect sorted {posix_rel_path: sha256} for scripts/*.py, render_engine/**/*, rules/*.json, templates/**/*.json."""
    root = root.resolve()
    candidates: list[Path] = []

    scripts_dir = root / "scripts"
    if scripts_dir.is_dir():
        candidates.extend(p for p in scripts_dir.glob("*.py") if p.is_file())

    render_dir = root / "render_engine"
    if render_dir.is_dir():
        for p in render_dir.rglob("*"):
            if p.is_file() and "__pycache__" not in p.parts and p.suffix.lower() != ".pyc":
                candidates.append(p)

    rules_dir = root / "rules"
    if rules_dir.is_dir():
        candidates.extend(p for p in rules_dir.glob("*.json") if p.is_file())

    tpl_dir = root / "templates"
    if tpl_dir.is_dir():
        candidates.extend(p for p in tpl_dir.rglob("*.json") if p.is_file())

    out: dict[str, str] = {}
    for fp in sorted(candidates, key=lambda x: x.relative_to(root).as_posix()):
        rel = fp.relative_to(root).as_posix()
        out[rel] = sha256_file(fp)
    return out


def _bump_version_str(ver: str) -> str:
    m = re.match(r"^(.*?)(\d+)$", ver.strip())
    if not m:
        return f"{ver.strip()}.1"
    prefix, num = m.group(1), int(m.group(2))
    return f"{prefix}{num + 1}"


def write_version_manifest(root: Path, version: str | None = None, bump: bool = False) -> dict:
    """Write WF/VERSION.json from tracked file SHA-256 digests."""
    root = root.resolve()
    manifest_path = root / "VERSION.json"
    prev_ver = DEFAULT_VERSION
    if manifest_path.is_file():
        try:
            old = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(old, dict) and old.get("version"):
                prev_ver = str(old["version"]).strip()
        except Exception:
            pass

    if version:
        out_ver = str(version).strip()
    elif bump:
        out_ver = _bump_version_str(prev_ver)
    else:
        out_ver = prev_ver

    files_map = collect_tracked_files(root)
    manifest = {
        "package": "自动剪辑工作流",
        "version": out_ver,
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "patterns": list(TRACKED_PATTERNS),
        "file_count": len(files_map),
        "files": files_map,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest


def verify_version_manifest(root: Path) -> tuple[bool, str, list[str]]:
    """Verify every tracked file against WF/VERSION.json; return (ok, version, drift_messages)."""
    root = root.resolve()
    manifest_path = root / "VERSION.json"
    if not manifest_path.is_file():
        return False, "MISSING", ["SELFTEST FAIL: version drift VERSION.json (missing)"]

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return False, "INVALID", [f"SELFTEST FAIL: version drift VERSION.json ({exc})"]

    version = str(manifest.get("version") or "unknown").strip()
    recorded = manifest.get("files")
    if not isinstance(recorded, dict) or not recorded:
        return False, version, ["SELFTEST FAIL: version drift VERSION.json (empty files map)"]

    actual = collect_tracked_files(root)
    drifts: list[str] = []

    for rel in sorted(recorded.keys()):
        if rel not in actual:
            drifts.append(f"SELFTEST FAIL: version drift {rel} (missing)")
        elif actual[rel] != recorded[rel]:
            drifts.append(f"SELFTEST FAIL: version drift {rel}")

    for rel in sorted(actual.keys()):
        if rel not in recorded:
            drifts.append(f"SELFTEST FAIL: version drift {rel} (untracked)")

    return len(drifts) == 0, version, drifts


def main() -> int:
    ap = argparse.ArgumentParser(description="生成或校验工作流包 VERSION.json 与文件 SHA-256 基线")
    ap.add_argument("--root", default=str(DEFAULT_ROOT), help="工作流根目录 (默认自动探测)")
    ap.add_argument("--version", default=None, help="显式指定包版本号 (如 2.1.0)")
    ap.add_argument("--bump", action="store_true", help="将当前末位版本号加 1")
    ap.add_argument("--check", action="store_true", help="仅校验 VERSION.json 是否存在漂移，不重写文件")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    if args.check:
        ok, ver, drifts = verify_version_manifest(root)
        print(f"WORKFLOW_VERSION: {ver}")
        if not ok:
            for d in drifts:
                print(d)
            return 1
        print(f"VERSION_OK: v{ver} ({len(collect_tracked_files(root))} files verified)")
        return 0

    manifest = write_version_manifest(root, version=args.version, bump=args.bump)
    print(f"VERSION_GENERATED: v{manifest['version']} ({manifest['file_count']} files) -> {root / 'VERSION.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
