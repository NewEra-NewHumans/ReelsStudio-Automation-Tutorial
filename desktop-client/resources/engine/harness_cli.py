#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ReelsStudio · Muse Harness Edge CLI Executor (100% Python 3 stdlib).

Zero third-party dependencies. Communicates with the Muse Harness Worker API
for agent authentication, workflow diagnostics, task claiming, BOM/CRLF-safe
artifact fetching, lease heartbeats, local command execution, gate-enforced
submission, and patch-backed blocking.
"""
from __future__ import annotations

import argparse
import base64
import concurrent.futures
import csv
import gzip
import hashlib
import http.client
import importlib
import importlib.util
import io
import json
import mimetypes
import os
import platform
import py_compile
import re
import shlex
import shutil
import socket
import ssl
import stat
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

CLI_VERSION = "2.5.2"
SELF_UPDATE_CHECK_TTL_SECONDS = 6 * 3600
SELF_UPDATE_SUBCOMMANDS = frozenset({"whoami", "status", "claim", "doctor"})
COMPACT_TRUTHY_ENV_VALUES = frozenset({"1", "true", "yes"})


def _is_compact(args: argparse.Namespace | None) -> bool:
    """Return True when --compact is set or MUSE_COMPACT in ('1', 'true', 'yes'); never alters --json."""
    if args is not None and bool(getattr(args, "json", False)):
        return False
    if args is not None and bool(getattr(args, "compact", False)):
        return True
    env_val = str(os.environ.get("MUSE_COMPACT") or "").strip().lower()
    return env_val in COMPACT_TRUTHY_ENV_VALUES

BURMASUB_MODEL_MANIFEST: tuple[dict[str, Any], ...] = (
    {
        "key": "mms_model",
        "rel_path": ("mms-fa", "model_int8.onnx"),
        "size_bytes": 317_341_664,
        "sha256": "2eb5c3d2f6db2ef476aa7a7e1e5800145973e9064eb5292b1b9b8ada1207712a",
        "hf_url": "https://huggingface.co/onnx-community/mms-300m-1130-forced-aligner-ONNX/resolve/main/onnx/model_int8.onnx",
        "mirror_url": "https://hf-mirror.com/onnx-community/mms-300m-1130-forced-aligner-ONNX/resolve/main/onnx/model_int8.onnx",
    },
    {
        "key": "mms_vocab",
        "rel_path": ("mms-fa", "vocab.json"),
        "size_bytes": 351,
        "sha256": "0ff83fc9d044537f7c72d92db15b04917f1e50cada799957963bca61e4305971",
        "hf_url": "https://huggingface.co/onnx-community/mms-300m-1130-forced-aligner-ONNX/resolve/main/vocab.json",
        "mirror_url": "https://hf-mirror.com/onnx-community/mms-300m-1130-forced-aligner-ONNX/resolve/main/vocab.json",
    },
    {
        "key": "silero_vad",
        "rel_path": ("silero-vad", "model.onnx"),
        "size_bytes": 2_243_022,
        "sha256": "a4a068cd6cf1ea8355b84327595838ca748ec29a25bc91fc82e6c299ccdc5808",
        "hf_url": "https://huggingface.co/onnx-community/silero-vad/resolve/main/onnx/model.onnx",
        "mirror_url": "https://hf-mirror.com/onnx-community/silero-vad/resolve/main/onnx/model.onnx",
    },
)
DOCTOR_MIN_FREE_FAIL_GB = 5.0
DOCTOR_MIN_FREE_WARN_GB = 15.0
DOCTOR_CLOCK_SKEW_WARN_SECONDS = 120.0
DOCTOR_NET_LATENCY_WARN_MS = 1500.0
DOCTOR_MY_CORE_FONT_FAMILIES = (
    ("Noto Sans Myanmar UI", ("notosansmyanmarui", "notosansmyanmar")),
    ("Noto Serif Myanmar", ("notoserifmyanmar",)),
    ("Padauk Book", ("padaukbook", "padauk")),
    ("Masterpiece Uni Round", ("masterpieceuniround",)),
    ("Myanmar Black", ("myanmarblack",)),
    ("Pyidaungsu", ("pyidaungsu",)),
)
DOCTOR_CJK_SERIF_HINTS = (
    "sourcehanserif",
    "notoserifcjk",
    "notosanscjk",
    "simsun",
    "songti",
    "msyh",
    "microsoftyahei",
)
DEFAULT_LEASE_SECONDS = 600
MIN_HEARTBEAT_INTERVAL_SECONDS = 30
MAX_HEARTBEAT_INTERVAL_SECONDS = 300
DEFAULT_HTTP_TIMEOUT = 90  # >= 60s for proxy/TLS resilience
MAX_SUBMIT_PAYLOAD_BYTES = 8 * 1024 * 1024  # 8 MB guard (server limit 10 MB)
TRANSIENT_HTTP_ERRORS = (
    http.client.RemoteDisconnected,
    http.client.IncompleteRead,
    http.client.BadStatusLine,
    ConnectionResetError,
    ConnectionAbortedError,
    BrokenPipeError,
    TimeoutError,
    socket.timeout,
    ssl.SSLError,
)
SRT_TC_RE = re.compile(
    r"^(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})"
)
SRT_HTML_TAG_RE = re.compile(r"</?(?:b|i|u|font(?:\s+[^>]*)?)>", re.IGNORECASE)
MAX_REVIEW_AUDIO_BYTES = 25 * 1024 * 1024
MAX_AGENT_AVATAR_BYTES = 2 * 1024 * 1024
AUDIO_FALLBACK_EXTS = (".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".aiff", ".aif")
VIDEO_FALLBACK_EXTS = (".mp4", ".mov", ".mkv", ".avi", ".m4v", ".webm")
AUTO_UPLOAD_AUDIO_NODES = frozenset({
    "A0_DENOISE",
    "A1_ROUGH_CUT",
    "A2_BUILD",
    "KB_ASSEMBLE",
    "KB_A2",
    "PRAYER_INTAKE",
    "PRAYER_TTS",
    "PRAYER_LINE_SRT",
})
REVIEW_AUDIO_SCAN_EXTS = (".mp3", ".m4a", ".ogg", ".wav")
AUDIO_MIME_BY_EXT = {
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".ogg": "audio/ogg",
    ".flac": "audio/flac",
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
}
TEMPLATE_VAR_RE = re.compile(r"\{\{\s*([A-Za-z0-9_.-]+)\s*\}\}")
AGENT_TOKEN_RE = re.compile(r"mh_agent_[A-Za-z0-9_-]{4,}")
SELFTEST_VERSION_RE = re.compile(r"^WORKFLOW_VERSION:\s*(.+?)\s*$", re.MULTILINE)

IMAGE_MIME_BY_EXT = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
}

ARTIFACT_ALIAS_MAP: dict[str, str] = {
    "preflight_report": "00_预检报告.md",
    "preflight_report.md": "00_预检报告.md",
    "00_预检报告": "00_预检报告.md",
    "keeps": "keeps.json",
    "keeps_json": "keeps.json",
    "a1_stats": "a1_stats.json",
    "a1_stats_json": "a1_stats.json",
    "rough_cut": "粗剪.xml",
    "rough_cut.xml": "粗剪.xml",
    "粗剪": "粗剪.xml",
    "draft_srt": "字幕_待核对.srt",
    "pending_srt": "字幕_待核对.srt",
    "字幕_待核对": "字幕_待核对.srt",
    "script": "文案.txt",
    "script.txt": "文案.txt",
    "文案": "文案.txt",
    "valleys": "波谷明细.csv",
    "valley_csv": "波谷明细.csv",
    "valleys.csv": "波谷明细.csv",
    "波谷明细": "波谷明细.csv",
    "reviewed": "reviewed.srt",
    "reviewed_srt": "reviewed.srt",
    "核对版": "reviewed.srt",
    "srt_locked": "SRT_LOCKED.srt",
    "locked_srt": "SRT_LOCKED.srt",
    "SRT_LOCKED": "SRT_LOCKED.srt",
    "srt_locked_sha": "SRT_LOCKED.sha256",
    "srt_locked.sha256": "SRT_LOCKED.sha256",
    "locked_sha": "SRT_LOCKED.sha256",
    "b_table": "b_table.tsv",
    "b_table_tsv": "b_table.tsv",
    "b_meta": "b_meta.json",
    "b_meta_json": "b_meta.json",
    "b1": "b1_structure.json",
    "b1_structure": "b1_structure.json",
    "b2": "b2_style.json",
    "b2_style": "b2_style.json",
    "b3": "b3_fx.json",
    "b3_fx": "b3_fx.json",
    "b4": "b4_scripture.json",
    "b4_scripture": "b4_scripture.json",
    "b5": "b5_title_bgm.json",
    "b5_title_bgm": "b5_title_bgm.json",
    "srt_master": "srt_master.json",
    "master_json": "srt_master.json",
    "semantic_csv": "语义总表.csv",
    "语义总表": "语义总表.csv",
    "c1_manifest": "c1_manifest_snapshot.json",
    "c1_manifest_snapshot": "c1_manifest_snapshot.json",
    "render_cues": "render_cues.json",
    "render_cues_json": "render_cues.json",
    "subs_green": "subs_green.mp4",
    "subs_green_probe": "subs_green.mp4",
    "assets_manifest": "assets_manifest.json",
    "fx_setting": "fx.setting",
    "fx": "fx.setting",
    "multitrack_xml": "成片_多轨.xml",
    "成片_多轨": "成片_多轨.xml",
    "qc_report": "质检单.md",
    "质检单": "质检单.md",
    "storyboard": "编辑分镜表.csv",
    "编辑分镜表": "编辑分镜表.csv",
    "delivery_manifest": "delivery_manifest.json",
    "order_report": "排序依据报告.md",
    "排序依据报告": "排序依据报告.md",
    "order": "order.txt",
    "order_txt": "order.txt",
    "clips": "clips.json",
    "clips_json": "clips.json",
    "a0_denoise_report": "a0_denoise_report.json",
    "a0_denoise_report_json": "a0_denoise_report.json",
    "denoise_report": "a0_denoise_report.json",
    "a2_meta": "a2_meta.json",
    "a2_meta_json": "a2_meta.json",
    "script_audio_report": "文案音频核对报告.md",
    "script_audio_report.md": "文案音频核对报告.md",
    "文案音频核对报告": "文案音频核对报告.md",
    "master": "master_video",
    "母版.mp4": "master_video",
    "timeline_xml": "成片_多轨时间线.xml",
    "成片_多轨时间线": "成片_多轨时间线.xml",
    "final_video": "成片.mp4",
    "intake_manifest": "intake_manifest.json",
    "official_assets": "official_assets.json",
    "bg_diff_metrics": "bg_diff_metrics.json",
    "prayer_lines": "prayer_lines.srt",
    "prayer_lines_srt": "prayer_lines.srt",
    "layout_preview": "layout_preview.png",
    "layout_confirmed": "layout_confirmed.json",
    "prayer_render_meta": "prayer_render_meta.json",
    "qc_head": "qc_head.png",
    "qc_mid": "qc_mid.png",
    "qc_tail": "qc_tail.png",
    "raw_audio.probe.json": "raw_audio",
    "denoised_audio.probe.json": "denoised_audio",
    "raw_video.probe.json": "raw_video",
}
ARTIFACT_ALIAS_MAP_LOWER: dict[str, str] = {k.lower(): v for k, v in ARTIFACT_ALIAS_MAP.items()}


def _configure_stdio_utf8() -> None:
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def normalize_base_url(url: str) -> str:
    """Normalize a Harness base URL by stripping trailing `/` and `/api`."""
    s = (url or "").strip()
    if not s:
        return ""
    s = s.rstrip("/")
    while s.endswith("/api"):
        s = s[:-4].rstrip("/")
    return s


def build_api_url(base_url: str, endpoint: str) -> str:
    root = normalize_base_url(base_url)
    ep = endpoint.lstrip("/")
    if ep.startswith("api/"):
        ep = ep[4:]
    return f"{root}/api/{ep}"


def mask_token(token: str) -> str:
    """Mask mh_agent_... tokens so plaintext secrets never reach logs or stdout."""
    t = (token or "").strip()
    if not t:
        return ""
    if t.startswith("mh_agent_"):
        suffix = t[len("mh_agent_"):]
        if len(suffix) > 4:
            return f"mh_agent_...{suffix[-4:]}"
        return "mh_agent_***"
    if len(t) > 10:
        return f"{t[:4]}...{t[-4:]}"
    return "***"


def redact_secrets(text: str, extra_secrets: list[str] | tuple[str, ...] = ()) -> str:
    if not text:
        return text
    out = AGENT_TOKEN_RE.sub(lambda m: mask_token(m.group(0)), text)
    for secret in extra_secrets:
        s = (secret or "").strip()
        if s:
            out = out.replace(s, mask_token(s))
    return out


def _unlock_readonly_file(path: Path) -> bool:
    """Clear read-only permission bit on an existing file (Windows & POSIX safe)."""
    try:
        if path.is_file():
            was_ro = not bool(path.stat().st_mode & stat.S_IWRITE)
            os.chmod(path, 0o666)
            return was_ro
    except OSError:
        pass
    return False


def _force_write_bytes(path: Path, data: bytes) -> None:
    """Write bytes to path, clearing any read-only bit first so overwrites never fail."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        try:
            os.chmod(path, 0o666)
        except OSError:
            pass
    path.write_bytes(data)


def _unlock_a2_lock_outputs(target_dir: Path | None) -> list[str]:
    """Unlock any pre-existing read-only SRT_LOCKED.srt / SRT_LOCKED.sha256 in target_dir."""
    unlocked: list[str] = []
    if target_dir is None or not target_dir.is_dir():
        return unlocked
    for fname in ("SRT_LOCKED.srt", "SRT_LOCKED.sha256"):
        fp = target_dir / fname
        if fp.is_file():
            if _unlock_readonly_file(fp):
                unlocked.append(str(fp))
    return unlocked


def read_utf8_bytes(path: Path) -> tuple[bytes, str]:
    raw = path.read_bytes()
    return raw, raw.decode("utf-8")


def write_utf8_bytes(path: Path, text: str) -> None:
    _force_write_bytes(path, text.encode("utf-8"))


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    """Stream-compute hex SHA-256 of a file in 1 MiB chunks."""
    hasher = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


def parse_json_text(text: str) -> Any:
    if text.startswith("\ufeff"):
        text = text[1:]
    return json.loads(text)


def safe_load_json_file(path: Path) -> Any:
    _, txt = read_utf8_bytes(path)
    return parse_json_text(txt)


def write_json_file(path: Path, obj: Any) -> None:
    write_utf8_bytes(path, json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def default_config_path() -> Path:
    return Path.home() / ".muse_harness" / "config.json"


def load_config_file(config_path: Path) -> dict[str, Any]:
    if not config_path.is_file():
        return {}
    try:
        data = safe_load_json_file(config_path)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


CANONICAL_WORKFLOW_DIR_NAME = "reelsstudio_wf"
LEGACY_WORKFLOW_DIR_NAMES = frozenset({"auto_edit_wf"})


def canonical_workflow_dir() -> Path:
    return Path.home() / CANONICAL_WORKFLOW_DIR_NAME


def _is_legacy_workflow_dir(p: Path | None) -> bool:
    if p is None:
        return False
    return p.name.strip().lower() in LEGACY_WORKFLOW_DIR_NAMES


def _migrate_legacy_workflow_dir(legacy_dir: Path, target_dir: Path) -> bool:
    """Converge legacy ~/auto_edit_wf into ~/reelsstudio_wf while preserving 项目/ data."""
    try:
        if not legacy_dir.exists() and not legacy_dir.is_symlink():
            return False
        if legacy_dir.is_symlink():
            return False
        leg_res = legacy_dir.resolve()
        tgt_res = target_dir.resolve()
        if leg_res == tgt_res:
            return False
    except OSError:
        return False

    migrated = False
    leg_proj = legacy_dir / "项目"
    if leg_proj.is_dir():
        tgt_proj = target_dir / "项目"
        tgt_proj.mkdir(parents=True, exist_ok=True)
        for item in leg_proj.iterdir():
            dest_item = tgt_proj / item.name
            if not dest_item.exists():
                try:
                    if item.is_dir():
                        shutil.copytree(item, dest_item)
                    else:
                        shutil.copy2(item, dest_item)
                    migrated = True
                except OSError:
                    pass

    # Remove stale duplicate engine files in legacy_dir so old VERSION.json/scripts never conflict
    for stale_rel in ("VERSION.json", "scripts", "render_engine", "rules", "templates", "schemas", "muse_bundle"):
        sp = legacy_dir / stale_rel
        try:
            if sp.is_symlink() or sp.is_file():
                sp.unlink(missing_ok=True)
                migrated = True
            elif sp.is_dir():
                shutil.rmtree(sp, ignore_errors=True)
                migrated = True
        except OSError:
            pass

    # If legacy_dir is now empty (or only had engine files), replace with symlink to target_dir on POSIX
    try:
        remaining = list(legacy_dir.iterdir())
        if not remaining:
            legacy_dir.rmdir()
            try:
                os.symlink(str(target_dir.resolve()), str(legacy_dir), target_is_directory=True)
            except OSError:
                pass
            migrated = True
    except OSError:
        pass
    return migrated


def auto_detect_workflow_dir() -> Path | None:
    script_dir = Path(__file__).resolve().parent
    candidates = [
        Path.cwd(),
        canonical_workflow_dir(),
        Path.cwd() / CANONICAL_WORKFLOW_DIR_NAME,
        Path.cwd() / "自动剪辑工作流",
        Path.cwd().parent / CANONICAL_WORKFLOW_DIR_NAME,
        Path.cwd().parent / "自动剪辑工作流",
        script_dir.parent.parent.parent / "自动剪辑工作流",
        script_dir.parent.parent / "自动剪辑工作流",
        script_dir / "自动剪辑工作流",
        Path.home() / "auto_edit_wf",
    ]
    seen: set[Path] = set()
    for cand in candidates:
        try:
            resolved = cand.resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        if (resolved / "scripts" / "selftest.py").is_file():
            return resolved
    return None


def _load_fallback_muse_config() -> dict[str, Any]:
    """Load non-placeholder muse_config.json alongside harness_cli.py or cwd."""
    candidates = [
        Path(__file__).resolve().parent / "muse_config.json",
        Path.cwd() / "muse_config.json",
    ]
    for p in candidates:
        if p.is_file():
            data = load_config_file(p)
            tok = str(data.get("token") or "").strip()
            if tok and not tok.startswith("<"):
                return data
            url = str(data.get("url") or "").strip()
            if url:
                return {k: v for k, v in data.items() if k != "token"}
    return {}


class RuntimeConfig:
    """Resolved CLI configuration honoring CLI > ENV > config.json > muse_config.json priority."""

    def __init__(self, args: argparse.Namespace) -> None:
        cli_config = getattr(args, "config", None)
        env_config = os.environ.get("MUSE_HARNESS_CONFIG")
        cfg_raw = cli_config or env_config
        self.config_path = Path(cfg_raw).expanduser() if cfg_raw else default_config_path()
        self.file_cfg = load_config_file(self.config_path)
        fallback_cfg = _load_fallback_muse_config() if not cfg_raw else {}

        raw_url = (
            getattr(args, "url", None)
            or os.environ.get("MUSE_HARNESS_URL")
            or self.file_cfg.get("url")
            or fallback_cfg.get("url")
            or ""
        )
        self.url = normalize_base_url(str(raw_url))

        raw_token = (
            getattr(args, "token", None)
            or os.environ.get("MUSE_HARNESS_TOKEN")
            or self.file_cfg.get("token")
            or fallback_cfg.get("token")
            or ""
        )
        self.token = str(raw_token).strip()

        explicit_wf_override = (
            getattr(args, "workflow_root", None)
            or getattr(args, "workflow_dir", None)
            or os.environ.get("MUSE_WORKFLOW_DIR")
            or ""
        )
        stored_wf = self.file_cfg.get("workflow_dir") or fallback_cfg.get("workflow_dir") or ""
        raw_wf = explicit_wf_override or stored_wf
        self.workflow_dir_explicit = bool(explicit_wf_override)
        if explicit_wf_override:
            self.workflow_dir: Path | None = Path(str(explicit_wf_override)).expanduser()
        elif stored_wf:
            cand_wf = Path(str(stored_wf)).expanduser()
            canon_wf = canonical_workflow_dir()
            if _is_legacy_workflow_dir(cand_wf) and (canon_wf / "scripts" / "selftest.py").is_file():
                _migrate_legacy_workflow_dir(cand_wf, canon_wf)
                self.workflow_dir = canon_wf
                try:
                    self.file_cfg["workflow_dir"] = str(canon_wf.resolve())
                    if self.config_path.is_file():
                        write_json_file(self.config_path, self.file_cfg)
                except Exception:
                    pass
            else:
                self.workflow_dir = cand_wf
        else:
            self.workflow_dir = auto_detect_workflow_dir()

        raw_state = (
            getattr(args, "state_dir", None)
            or os.environ.get("MUSE_HARNESS_STATE_DIR")
            or self.file_cfg.get("state_dir")
            or ""
        )
        if raw_state:
            self.state_dir = Path(str(raw_state)).expanduser()
        else:
            self.state_dir = self.config_path.parent / "state"

        self.alerts_path = self.state_dir / "alerts.json"
        self.watch_pid_path = self.state_dir / "watch.pid"
        self.watch_log_path = self.state_dir / "watch.log"

        self.json_mode = bool(getattr(args, "json", False))
        self.compact_mode = _is_compact(args)
        self.gemini_key_path = self.config_path.parent / "gemini_api_key"
        self.gemini_key_managed_marker = self.config_path.parent / "gemini_api_key.managed"
        self.extra_secrets: list[str] = []

    def resolve_local_gemini_key(self) -> tuple[str, str]:
        """Return (api_key, source_label) prioritizing synced account key > env > default key files."""
        if self.gemini_key_path.is_file():
            try:
                val = self.gemini_key_path.read_text(encoding="utf-8", errors="ignore").strip()
                if len(val) >= 16:
                    return val, f"synced_file:{self.gemini_key_path}"
            except OSError:
                pass
        for env_name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
            val = str(os.environ.get(env_name) or "").strip()
            if len(val) >= 16:
                return val, f"env:{env_name}"
        home_key = Path.home() / ".muse_harness" / "gemini_api_key"
        if home_key != self.gemini_key_path and home_key.is_file():
            try:
                val = home_key.read_text(encoding="utf-8", errors="ignore").strip()
                if len(val) >= 16:
                    return val, f"home_file:{home_key}"
            except OSError:
                pass
        return "", ""

    def secrets(self) -> list[str]:
        items: list[str] = []
        if self.token:
            items.append(self.token)
        for s in self.extra_secrets:
            if s and s not in items:
                items.append(s)
        gem_key, _ = self.resolve_local_gemini_key()
        if gem_key and gem_key not in items:
            items.append(gem_key)
        return items

    def task_cache_path(self, task_id: int) -> Path:
        return self.state_dir / f"task_{task_id}.json"

    def run_cache_path(self, task_id: int) -> Path:
        return self.state_dir / f"run_{task_id}.json"


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, body: Any = None) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.body = body


class PreSubmitBlockedError(Exception):
    """Raised when a local pre-submit guard blocks an invalid/stale submission before hitting the API."""

    def __init__(self, message: str, *, code: str = "PRE_SUBMIT_BLOCKED", exit_code: int = 2) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.exit_code = exit_code


def _parse_http_error_payload(
    status_code: int,
    raw_err: bytes,
    cfg: RuntimeConfig,
    *,
    fallback_reason: str = "",
) -> ApiError:
    err_text = redact_secrets(raw_err.decode("utf-8", errors="replace"), cfg.secrets())
    err_json: Any = None
    try:
        err_json = parse_json_text(err_text) if err_text.strip() else None
    except Exception:
        err_json = None
    err_obj = err_json.get("error") if isinstance(err_json, dict) else None
    code = (
        str(err_obj.get("code"))
        if isinstance(err_obj, dict) and err_obj.get("code")
        else f"HTTP_{status_code}"
    )
    msg = (
        str(err_obj.get("message"))
        if isinstance(err_obj, dict) and err_obj.get("message")
        else (err_text.strip() or fallback_reason or f"HTTP {status_code}")
    )
    return ApiError(status_code, code, redact_secrets(msg, cfg.secrets()), err_json)


def _find_curl_bin() -> str | None:
    return shutil.which("curl") or shutil.which("curl.exe")


def _escape_curl_cfg_val(val: str) -> str:
    return val.replace("\\", "\\\\").replace('"', '\\"')


def _build_curl_config_text(headers: dict[str, str], *, user_agent: str = "") -> str:
    lines: list[str] = []
    if user_agent:
        lines.append(f'user-agent = "{_escape_curl_cfg_val(user_agent)}"')
    for k, v in headers.items():
        if v is None:
            continue
        lines.append(f'header = "{_escape_curl_cfg_val(f"{k}: {v}")}"')
    return "\n".join(lines) + "\n"


def _is_loopback_url(url: str) -> bool:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return host in ("127.0.0.1", "localhost", "::1") or host.startswith("127.")


def _decode_http_body(raw: bytes, content_encoding: str = "") -> bytes:
    if not raw:
        return b""
    enc = str(content_encoding or "").lower()
    if "gzip" in enc or (len(raw) >= 2 and raw[0] == 0x1F and raw[1] == 0x8B):
        try:
            return gzip.decompress(raw)
        except Exception:
            return raw
    return raw


def _should_prefer_curl(url: str) -> bool:
    """Prefer curl on remote hosts (preserving system https_proxy) unless MUSE_HTTP_TRANSPORT=urllib."""
    transport = str(os.environ.get("MUSE_HTTP_TRANSPORT") or "").strip().lower()
    if transport == "urllib":
        return False
    if not _find_curl_bin():
        return False
    if transport == "curl":
        return True
    return not _is_loopback_url(url)


CURL_TRANSIENT_EXIT_CODES = frozenset({18, 28, 35, 52, 56})


def _curl_request_json(
    cfg: RuntimeConfig,
    method: str,
    url: str,
    headers: dict[str, str],
    data_bytes: bytes | None = None,
    *,
    timeout: int = DEFAULT_HTTP_TIMEOUT,
) -> dict[str, Any]:
    curl_bin = _find_curl_bin()
    if not curl_bin:
        raise RuntimeError("系统未安装 curl，无法执行 curl 抗断流兜底")
    method_upper = method.upper()
    is_idempotent = method_upper in ("GET", "HEAD")
    max_attempts = 3 if is_idempotent else 1

    last_err: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        with tempfile.TemporaryDirectory(prefix="mh_curl_req_") as tmpdir:
            td = Path(tmpdir)
            resp_file = td / "resp.json"
            cfg_file = td / "curl.cfg"
            cfg_file.write_text(
                _build_curl_config_text(headers, user_agent=f"muse-harness-cli/{CLI_VERSION}"),
                encoding="utf-8",
            )
            try:
                os.chmod(cfg_file, 0o600)
            except OSError:
                pass
            cmd = [
                curl_bin,
                "-sS",
                "--http1.1",
                "--compressed",
                "--max-time",
                str(max(10, int(timeout))),
                "-X",
                method_upper,
                "-K",
                str(cfg_file),
                "-o",
                str(resp_file),
                "-w",
                "%{http_code}",
            ]
            if data_bytes is not None:
                body_file = td / "req.json"
                body_file.write_bytes(data_bytes)
                cmd.extend(["--data-binary", f"@{body_file}"])
            if _is_loopback_url(url):
                cmd.extend(["--noproxy", "*"])
            cmd.append(url)
            proc = subprocess.run(cmd, capture_output=True, text=False, timeout=max(15, int(timeout) + 10))
            stdout_txt = proc.stdout.decode("utf-8", errors="replace").strip() if proc.stdout else ""
            stderr_txt = redact_secrets(
                proc.stderr.decode("utf-8", errors="replace").strip() if proc.stderr else "",
                cfg.secrets(),
            )
            if proc.returncode != 0:
                last_err = RuntimeError(f"curl {method_upper} {url} 失败 (exit={proc.returncode}): {stderr_txt or stdout_txt}")
                if is_idempotent and proc.returncode in CURL_TRANSIENT_EXIT_CODES and attempt < max_attempts:
                    time.sleep(0.35 * attempt)
                    continue
                raise last_err
            try:
                status_code = int(stdout_txt[-3:]) if len(stdout_txt) >= 3 else int(stdout_txt)
            except ValueError as exc:
                raise RuntimeError(f"curl 返回无效 HTTP 状态码 {stdout_txt!r}: {stderr_txt}") from exc
            raw_resp = resp_file.read_bytes() if resp_file.is_file() else b""
            if status_code >= 400:
                raise _parse_http_error_payload(status_code, raw_resp, cfg, fallback_reason=stderr_txt)
            text = raw_resp.decode("utf-8", errors="replace") if raw_resp else "{}"
            parsed = parse_json_text(text) if text.strip() else {}
            return parsed if isinstance(parsed, dict) else {"data": parsed}
    raise last_err or RuntimeError(f"curl {method_upper} {url} 失败")


def api_request(
    cfg: RuntimeConfig,
    method: str,
    endpoint: str,
    *,
    payload: Any = None,
    query: dict[str, str] | None = None,
    extra_headers: dict[str, str] | None = None,
    require_auth: bool = True,
    timeout: int = DEFAULT_HTTP_TIMEOUT,
) -> dict[str, Any]:
    if not cfg.url:
        raise RuntimeError("未配置服务端地址，请传入 --url、设置 MUSE_HARNESS_URL 或先执行 login")
    if require_auth and not cfg.token:
        raise RuntimeError("未配置 Agent Token，请传入 --token、设置 MUSE_HARNESS_TOKEN 或先执行 login")

    url = build_api_url(cfg.url, endpoint)
    if query:
        clean_q = {k: v for k, v in query.items() if v is not None and v != ""}
        if clean_q:
            url = f"{url}?{urllib.parse.urlencode(clean_q)}"

    method_upper = method.upper()
    headers: dict[str, str] = {
        "Accept": "application/json",
        "Accept-Encoding": "gzip",
        "Connection": "close",
        "User-Agent": f"muse-harness-cli/{CLI_VERSION}",
        "X-Harness-CLI": CLI_VERSION,
    }
    if cfg.token:
        headers["Authorization"] = f"Bearer {cfg.token}"
    if extra_headers:
        headers.update(extra_headers)

    data_bytes: bytes | None = None
    if method_upper in ("POST", "PUT", "PATCH"):
        body_obj = {} if payload is None else payload
        data_bytes = json.dumps(body_obj, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"

    is_loopback = _is_loopback_url(url)
    is_idempotent = method_upper in ("GET", "HEAD")

    # Prefer curl (--http1.1 --compressed, inheriting system https_proxy) for all remote requests,
    # eliminating Python urllib IncompleteRead / RemoteDisconnected behind outbound HTTP proxies.
    if _should_prefer_curl(url):
        curl_headers = {k: v for k, v in headers.items() if k.lower() != "accept-encoding"}
        if method_upper == "POST" and not query:
            return _curl_post_json(
                cfg,
                endpoint,
                data_bytes or b"{}",
                extra_headers=extra_headers,
                timeout=timeout,
            )
        return _curl_request_json(cfg, method_upper, url, curl_headers, data_bytes, timeout=timeout)

    max_attempts = 3 if is_idempotent else 1

    for attempt in range(1, max_attempts + 1):
        req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method_upper)
        opener = (
            urllib.request.build_opener(urllib.request.ProxyHandler({}))
            if is_loopback
            else urllib.request.build_opener()
        )
        try:
            with opener.open(req, timeout=timeout) as resp:
                raw = _decode_http_body(resp.read(), resp.headers.get("Content-Encoding", ""))
                text = raw.decode("utf-8") if raw else "{}"
                parsed = parse_json_text(text) if text.strip() else {}
                if not isinstance(parsed, dict):
                    return {"data": parsed}
                return parsed
        except urllib.error.HTTPError as exc:
            raw_err = b""
            try:
                raw_err = _decode_http_body(exc.read(), exc.headers.get("Content-Encoding", "") if exc.headers else "")
            except Exception:
                pass
            raise _parse_http_error_payload(
                exc.code, raw_err, cfg, fallback_reason=str(exc.reason or "")
            ) from exc
        except (urllib.error.URLError, *TRANSIENT_HTTP_ERRORS) as exc:
            if isinstance(exc, urllib.error.URLError):
                reason = redact_secrets(str(exc.reason), cfg.secrets())
            else:
                reason = redact_secrets(f"{type(exc).__name__}: {exc}", cfg.secrets())
            if is_idempotent and not is_loopback and _find_curl_bin():
                try:
                    return _curl_request_json(cfg, method_upper, url, headers, data_bytes, timeout=timeout)
                except ApiError:
                    raise
                except Exception:
                    pass
            if is_idempotent and attempt < max_attempts:
                time.sleep(0.35 * attempt)
                continue
            if method_upper == "POST":
                raise RuntimeError(
                    f"POST {url} 连接中断或超时 ({reason})：请求可能已送达服务端并完成处理，"
                    "请先运行 `harness_cli.py status` 确认任务状态，切勿盲目重复提交！"
                ) from exc
            raise RuntimeError(f"请求 {url} 失败: {reason}") from exc

    raise RuntimeError(f"请求 {url} 失败: 达到最大重试次数")


def _curl_post_json(
    cfg: RuntimeConfig,
    endpoint: str,
    data_bytes: bytes,
    *,
    extra_headers: dict[str, str] | None = None,
    timeout: int = DEFAULT_HTTP_TIMEOUT,
) -> dict[str, Any]:
    curl_bin = _find_curl_bin()
    if not curl_bin:
        raise RuntimeError("系统未安装 curl，无法执行 curl 兜底请求")
    url = build_api_url(cfg.url, endpoint)
    headers: dict[str, str] = {
        "Accept": "application/json",
        "Connection": "close",
        "Content-Type": "application/json; charset=utf-8",
        "X-Harness-CLI": CLI_VERSION,
    }
    if cfg.token:
        headers["Authorization"] = f"Bearer {cfg.token}"
    if extra_headers:
        headers.update(extra_headers)

    with tempfile.TemporaryDirectory(prefix="mh_curl_post_") as tmpdir:
        td = Path(tmpdir)
        body_file = td / "req.json"
        resp_file = td / "resp.json"
        cfg_file = td / "curl.cfg"
        body_file.write_bytes(data_bytes)
        cfg_file.write_text(
            _build_curl_config_text(headers, user_agent=f"muse-harness-cli/{CLI_VERSION}"),
            encoding="utf-8",
        )
        try:
            os.chmod(cfg_file, 0o600)
        except OSError:
            pass

        cmd = [
            curl_bin,
            "-sS",
            "--http1.1",
            "--compressed",
            "--max-time",
            str(max(10, int(timeout))),
            "-X",
            "POST",
            "-K",
            str(cfg_file),
            "--data-binary",
            f"@{body_file}",
            "-o",
            str(resp_file),
            "-w",
            "%{http_code}",
        ]
        if _is_loopback_url(url):
            cmd.extend(["--noproxy", "*"])
        cmd.append(url)

        proc = subprocess.run(cmd, capture_output=True, text=False, timeout=max(15, int(timeout) + 10))
        stdout_txt = proc.stdout.decode("utf-8", errors="replace").strip() if proc.stdout else ""
        stderr_txt = redact_secrets(
            proc.stderr.decode("utf-8", errors="replace").strip() if proc.stderr else "",
            cfg.secrets(),
        )
        if proc.returncode != 0:
            raise RuntimeError(f"curl POST {url} 失败 (exit={proc.returncode}): {stderr_txt or stdout_txt}")
        try:
            status_code = int(stdout_txt[-3:]) if len(stdout_txt) >= 3 else int(stdout_txt)
        except ValueError as exc:
            raise RuntimeError(f"curl 返回无效 HTTP 状态码 {stdout_txt!r}: {stderr_txt}") from exc

        raw_resp = resp_file.read_bytes() if resp_file.is_file() else b""
        if status_code >= 400:
            raise _parse_http_error_payload(status_code, raw_resp, cfg, fallback_reason=stderr_txt)

        text = raw_resp.decode("utf-8", errors="replace") if raw_resp else "{}"
        parsed = parse_json_text(text) if text.strip() else {}
        return parsed if isinstance(parsed, dict) else {"data": parsed}


def api_upload_binary(
    cfg: RuntimeConfig,
    method: str,
    endpoint: str,
    data_bytes: bytes,
    *,
    content_type: str = "application/octet-stream",
    extra_headers: dict[str, str] | None = None,
    require_auth: bool = True,
    timeout: int = DEFAULT_HTTP_TIMEOUT,
) -> dict[str, Any]:
    if not cfg.url:
        raise RuntimeError("未配置服务端地址，请传入 --url、设置 MUSE_HARNESS_URL 或先执行 login")
    if require_auth and not cfg.token:
        raise RuntimeError("未配置 Agent Token，请传入 --token、设置 MUSE_HARNESS_TOKEN 或先执行 login")

    url = build_api_url(cfg.url, endpoint)
    headers: dict[str, str] = {
        "Accept": "application/json",
        "Connection": "close",
        "Content-Type": content_type,
        "User-Agent": f"muse-harness-cli/{CLI_VERSION}",
        "X-Harness-CLI": CLI_VERSION,
    }
    if cfg.token:
        headers["Authorization"] = f"Bearer {cfg.token}"
    if extra_headers:
        headers.update(extra_headers)

    req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method.upper())
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    is_loopback = host in ("127.0.0.1", "localhost", "::1") or host.startswith("127.")
    opener = (
        urllib.request.build_opener(urllib.request.ProxyHandler({}))
        if is_loopback
        else urllib.request.build_opener()
    )
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read()
            text = raw.decode("utf-8", errors="replace") if raw else "{}"
            parsed = parse_json_text(text) if text.strip() else {}
            return parsed if isinstance(parsed, dict) else {"data": parsed}
    except urllib.error.HTTPError as exc:
        raw_err = b""
        try:
            raw_err = exc.read()
        except Exception:
            pass
        err_text = redact_secrets(raw_err.decode("utf-8", errors="replace"), cfg.secrets())
        raise ApiError(exc.code, f"HTTP_{exc.code}", err_text or str(exc.reason)) from exc
    except (urllib.error.URLError, *TRANSIENT_HTTP_ERRORS) as exc:
        if isinstance(exc, urllib.error.URLError):
            reason = redact_secrets(str(exc.reason), cfg.secrets())
        else:
            reason = redact_secrets(f"{type(exc).__name__}: {exc}", cfg.secrets())
        raise RuntimeError(f"上传至 {url} 失败: {reason}") from exc


STITCHED_KOUBO_AUDIO_NAMES = (
    "母版_音频.mp3",
    "母版_音频.m4a",
    "master_audio.mp3",
    "master_audio.m4a",
)


def _is_nonempty_file(path: Path) -> bool:
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def _is_valid_review_audio_file(path: Path) -> bool:
    try:
        if not path.is_file():
            return False
        size = path.stat().st_size
        return 0 < size <= MAX_REVIEW_AUDIO_BYTES
    except OSError:
        return False


def _extract_temp_review_audio_from_video(video_path: Path) -> Path | None:
    """Extract mono 64kbps MP3 (fallback AAC 64k M4A) next to an oversized master MP4."""
    if not video_path or not _is_nonempty_file(video_path):
        return None
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return None

    attempts = (
        (
            video_path.parent / "母版_音频.mp3",
            ["-c:a", "libmp3lame", "-b:a", "64k"],
        ),
        (
            video_path.parent / "母版_音频.m4a",
            ["-c:a", "aac", "-b:a", "64k"],
        ),
    )
    for out_path, codec_args in attempts:
        cmd = [
            ffmpeg_bin,
            "-y",
            "-v",
            "error",
            "-i",
            str(video_path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "44100",
            *codec_args,
            str(out_path),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=False, timeout=180)
        except (OSError, subprocess.SubprocessError):
            try:
                if out_path.exists():
                    out_path.unlink()
            except OSError:
                pass
            continue
        if proc.returncode == 0 and _is_valid_review_audio_file(out_path):
            return out_path
        try:
            if out_path.exists():
                out_path.unlink()
        except OSError:
            pass
    return None


PLACEHOLDER_MEDIA_TOKENS = ("placeholder", "standin", "synth_", "dummy")
A2_TRANSCRIPT_REL_CANDIDATES = (
    ("02_A字幕", "audio_transcript.json"),
    ("02_A字幕", "audio_transcript.srt"),
    ("02_A字幕", "audio_transcript.txt"),
    ("03_人工核对", "audio_transcript.json"),
    ("03_人工核对", "audio_transcript.srt"),
    ("03_人工核对", "audio_transcript.txt"),
)


def _is_placeholder_media_name(name: str) -> bool:
    low = str(name or "").strip().lower()
    return bool(low and any(tok in low for tok in PLACEHOLDER_MEDIA_TOKENS))


def _is_enhanced_audio_name(name: str) -> bool:
    low = str(name or "").strip().lower()
    if not low or low.endswith(".probe.json") or _is_placeholder_media_name(low):
        return False
    return (
        "-enhanced-v2" in low
        or "-enhanced" in low
        or "降噪" in low
        or "denoised" in low
    )


def discover_denoised_audio_file(
    project_dir: Path | None,
    demand: dict[str, Any] | None = None,
    vars_dict: dict[str, Any] | None = None,
) -> Path | None:
    """Discover a local denoised audio file (preferring 00_原片/*-enhanced-v2.mp3 or a0_denoise_report.json)."""
    if project_dir is None or not project_dir.is_dir():
        return None

    dem = demand if isinstance(demand, dict) else {}
    vdict = vars_dict if isinstance(vars_dict, dict) else {}

    # 1. Check a0_denoise_report.json (00_原片/ or project root)
    for rep_cand in (
        project_dir / "00_原片" / "a0_denoise_report.json",
        project_dir / "a0_denoise_report.json",
    ):
        if not _is_nonempty_file(rep_cand):
            continue
        try:
            rep = safe_load_json_file(rep_cand)
        except Exception:
            rep = None
        if not isinstance(rep, dict):
            continue
        for rk in ("denoised_path", "denoised_audio", "denoised_file"):
            raw_val = str(rep.get(rk) or "").strip()
            if not raw_val or re.match(r"^https?://", raw_val, re.IGNORECASE):
                continue
            p_val = Path(raw_val)
            probe_paths = (
                [p_val]
                if p_val.is_absolute()
                else [
                    project_dir / p_val,
                    project_dir / "00_原片" / p_val.name,
                    project_dir / "01_A粗剪" / p_val.name,
                    rep_cand.parent / p_val.name,
                ]
            )
            for cand in probe_paths:
                if _is_nonempty_file(cand) and not _is_placeholder_media_name(cand.name):
                    return cand

    # 2. Check demand.denoised_audio_name (non-URL)
    raw_denoised = str(dem.get("denoised_audio_name") or "").strip()
    if raw_denoised and not re.match(r"^https?://", raw_denoised, re.IGNORECASE):
        dn_path = Path(raw_denoised)
        dn_name = dn_path.name
        direct_cands: list[Path] = []
        if dn_path.is_absolute():
            direct_cands.append(dn_path)
        else:
            direct_cands.extend([
                project_dir / dn_path,
                project_dir / "00_原片" / dn_name,
                project_dir / "01_A粗剪" / dn_name,
                project_dir / "01_原始素材" / dn_name,
                project_dir / dn_name,
            ])
        for cand in direct_cands:
            if _is_nonempty_file(cand) and not _is_placeholder_media_name(cand.name):
                return cand
        if dn_name:
            try:
                for cand in sorted(project_dir.rglob(dn_name)):
                    if _is_nonempty_file(cand) and not _is_placeholder_media_name(cand.name):
                        return cand
            except OSError:
                pass

    # 3. Scan 00_原片/, 01_A粗剪/, 01_原始素材/, and project_dir for *-enhanced-v2.mp3 then other denoised audio
    scan_dirs = (
        project_dir / "00_原片",
        project_dir / "01_A粗剪",
        project_dir / "01_原始素材",
        project_dir,
    )
    for d in scan_dirs:
        if not d.is_dir():
            continue
        try:
            v2_matches = sorted(
                (
                    p for p in d.iterdir()
                    if p.is_file()
                    and p.name.lower().endswith("-enhanced-v2.mp3")
                    and not _is_placeholder_media_name(p.name)
                    and _is_nonempty_file(p)
                ),
                key=lambda p: (0 if not p.name.startswith("__") else 1, p.name.lower()),
            )
            if v2_matches:
                return v2_matches[0]
        except OSError:
            continue

    ext_rank = {ext: idx for idx, ext in enumerate((".mp3", ".m4a", ".wav", ".aac", ".flac", ".ogg"))}
    for d in scan_dirs:
        if not d.is_dir():
            continue
        try:
            enh_matches = sorted(
                (
                    p for p in d.iterdir()
                    if p.is_file()
                    and p.suffix.lower() in ext_rank
                    and _is_enhanced_audio_name(p.name)
                    and _is_nonempty_file(p)
                ),
                key=lambda p: (
                    0 if "-enhanced-v2" in p.name.lower() else 1,
                    0 if not p.name.startswith("__") else 1,
                    ext_rank.get(p.suffix.lower(), 99),
                    p.name.lower(),
                ),
            )
            if enh_matches:
                return enh_matches[0]
        except OSError:
            continue

    # 4. Explicit vars_dict['denoised_audio'] if it exists on disk and is distinct from raw_audio / enhanced
    dn_var = str(vdict.get("denoised_audio") or "").strip()
    raw_var = str(vdict.get("raw_audio") or "").strip()
    if dn_var and not re.match(r"^https?://", dn_var, re.IGNORECASE):
        cand = Path(dn_var)
        if not cand.is_absolute():
            cand = project_dir / cand
        raw_cand = Path(raw_var) if raw_var and not re.match(r"^https?://", raw_var, re.IGNORECASE) else None
        if raw_cand is not None and not raw_cand.is_absolute():
            raw_cand = project_dir / raw_cand
        same_as_raw = False
        if raw_cand is not None:
            try:
                same_as_raw = cand.resolve() == raw_cand.resolve()
            except OSError:
                same_as_raw = str(cand) == str(raw_cand)
        if (
            cand.suffix.lower() in AUDIO_FALLBACK_EXTS
            and _is_nonempty_file(cand)
            and not _is_placeholder_media_name(cand.name)
            and (not same_as_raw or _is_enhanced_audio_name(cand.name))
        ):
            return cand

    return None


def discover_source_audio_file(
    project_dir: Path | None,
    vars_dict: dict[str, Any] | None = None,
) -> Path | None:
    """Discover local raw/source audio file in 00_原片/ (preferring non-enhanced source audio)."""
    if project_dir is None or not project_dir.is_dir():
        return None
    vdict = vars_dict if isinstance(vars_dict, dict) else {}
    raw_var = str(vdict.get("raw_audio") or "").strip()
    if raw_var and not re.match(r"^https?://", raw_var, re.IGNORECASE):
        cand = Path(raw_var)
        if not cand.is_absolute():
            cand = project_dir / cand
        if _is_nonempty_file(cand) and not _is_enhanced_audio_name(cand.name):
            return cand

    ext_rank = {ext: idx for idx, ext in enumerate((".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".aiff", ".aif"))}
    for sub in ("00_原片", "01_原始素材"):
        d = project_dir / sub
        if not d.is_dir():
            continue
        try:
            audio_files = [
                p for p in d.iterdir()
                if p.is_file()
                and p.suffix.lower() in ext_rank
                and not p.name.lower().endswith(".probe.json")
                and not _is_placeholder_media_name(p.name)
                and _is_nonempty_file(p)
            ]
        except OSError:
            continue
        if not audio_files:
            continue
        non_enhanced = [p for p in audio_files if not _is_enhanced_audio_name(p.name)]
        pool = non_enhanced if non_enhanced else audio_files
        pool.sort(key=lambda p: (ext_rank.get(p.suffix.lower(), 99), p.name.lower()))
        return pool[0]
    return None


def discover_a2_transcript_file(
    project_dir: Path | None,
    vars_dict: dict[str, Any] | None = None,
) -> Path | None:
    """Discover optional Gemini/Muse Burmese transcript file in 02_A字幕/audio_transcript.{json,srt,txt}."""
    if project_dir is None or not project_dir.is_dir():
        return None
    vdict = vars_dict if isinstance(vars_dict, dict) else {}
    explicit = str(vdict.get("audio_transcript") or "").strip()
    if explicit and "{{" not in explicit and not re.match(r"^https?://", explicit, re.IGNORECASE):
        cand = Path(explicit)
        if not cand.is_absolute():
            cand = project_dir / cand
        if _is_nonempty_file(cand):
            return cand
    for rel_parts in A2_TRANSCRIPT_REL_CANDIDATES:
        cand = project_dir.joinpath(*rel_parts)
        if _is_nonempty_file(cand):
            return cand
    return None


def discover_review_audio_file(
    project_dir: Path,
    demand: dict[str, Any] | None = None,
    vars_dict: dict[str, Any] | None = None,
    *,
    stitched_only: bool = False,
) -> Path | None:
    """Best-effort discover a local review audio/master file (<= 25MB) inside project_dir.

    When `stitched_only=True` (used on koubo KB_ASSEMBLE / KB_A2), only stitched master audio
    files (`STITCHED_KOUBO_AUDIO_NAMES`) or `母版.mp4` are considered so loose clip files in
    `01_原始素材/` can never overwrite stitched review audio.
    """
    if not project_dir or not project_dir.is_dir():
        return None

    stitched_dirs = (project_dir / "01_A粗剪", project_dir)
    if stitched_only:
        for fname in (*STITCHED_KOUBO_AUDIO_NAMES, "母版.mp4"):
            for base in stitched_dirs:
                cand = base / fname
                if _is_valid_review_audio_file(cand):
                    return cand
        for fname in (*STITCHED_KOUBO_AUDIO_NAMES, "母版.mp4"):
            try:
                for cand in sorted(project_dir.rglob(fname)):
                    if _is_valid_review_audio_file(cand):
                        return cand
            except OSError:
                pass
        return None

    dem = demand if isinstance(demand, dict) else {}
    vdict = vars_dict if isinstance(vars_dict, dict) else {}

    # 1. Exact match for demand.denoised_audio_name (non-URL)
    raw_denoised = str(dem.get("denoised_audio_name") or "").strip()
    if raw_denoised and not re.match(r"^https?://", raw_denoised, re.IGNORECASE):
        dn_path = Path(raw_denoised)
        dn_name = dn_path.name
        direct_cands: list[Path] = []
        if dn_path.is_absolute():
            direct_cands.append(dn_path)
        else:
            direct_cands.extend([
                project_dir / dn_path,
                project_dir / "00_原片" / dn_name,
                project_dir / "01_A粗剪" / dn_name,
                project_dir / "01_原始素材" / dn_name,
                project_dir / dn_name,
            ])
        for cand in direct_cands:
            if _is_valid_review_audio_file(cand):
                return cand
        # Prevent cross-video audio collision: NEVER rglob generic filenames (e.g. audio.mp3)
        generic_names = {"audio.mp3", "audio.wav", "audio.m4a", "source_audio.mp3", "source_audio.wav", "narration.mp3", "narration.wav"}
        if dn_name and dn_name.lower() not in generic_names:
            try:
                for cand in sorted(project_dir.rglob(dn_name)):
                    if _is_valid_review_audio_file(cand):
                        return cand
            except OSError:
                pass

    # 1a. Prioritize denoised audio (*-enhanced-v2.mp3 / a0_denoise_report.json / denoised_audio) in 00_原片/ & 01_A粗剪/
    dn_discovered = discover_denoised_audio_file(project_dir, demand=dem, vars_dict=vdict)
    if dn_discovered is not None and _is_valid_review_audio_file(dn_discovered):
        return dn_discovered

    # 1b. Prioritize stitched koubo review audio in 01_A粗剪/ and project_dir BEFORE 母版.mp4
    for fname in STITCHED_KOUBO_AUDIO_NAMES:
        for base in stitched_dirs:
            cand = base / fname
            if _is_valid_review_audio_file(cand):
                return cand

    # 2. 01_原始素材/*.{mp3,wav,m4a,ogg}
    raw_assets_dir = project_dir / "01_原始素材"
    if raw_assets_dir.is_dir():
        try:
            ext_rank = {ext: idx for idx, ext in enumerate(REVIEW_AUDIO_SCAN_EXTS)}
            matches = [
                p for p in raw_assets_dir.iterdir()
                if p.suffix.lower() in ext_rank and _is_valid_review_audio_file(p)
            ]
            matches.sort(key=lambda p: (ext_rank.get(p.suffix.lower(), 99), p.name.lower()))
            if matches:
                return matches[0]
        except OSError:
            pass

    # 3. Common stitched koubo audio / narration / tts_voice / 母版.mp4 files in project_dir and standard subdirs
    search_dirs = [
        project_dir / "01_A粗剪",
        project_dir / "00_素材",
        project_dir,
        project_dir / "01_原始素材",
        project_dir / "01_音频",
        project_dir / "00_原片",
        project_dir / "02_A字幕",
        project_dir / "02_配音",
        project_dir / "audio",
        project_dir / "tts",
    ]
    preferred_names = (
        *STITCHED_KOUBO_AUDIO_NAMES,
        "narration.wav",
        "narration.mp3",
        "narration.m4a",
        "tts_voice.wav",
        "tts_voice.mp3",
        "tts_voice.m4a",
        "母版.mp4",
    )
    for fname in preferred_names:
        for base in search_dirs:
            cand = base / fname
            if _is_valid_review_audio_file(cand):
                return cand

    for fname in (*STITCHED_KOUBO_AUDIO_NAMES, "narration.wav", "tts_voice.wav", "母版.mp4"):
        try:
            for cand in sorted(project_dir.rglob(fname)):
                if _is_valid_review_audio_file(cand):
                    return cand
        except OSError:
            pass

    # 3b. Scan 00_原片 and 00_素材 *.{mp3,m4a,ogg,wav} (fallback when only source/existing audio exists)
    for media_sub in ("00_原片", "00_素材"):
        orig_media_dir = project_dir / media_sub
        if orig_media_dir.is_dir():
            try:
                ext_rank = {ext: idx for idx, ext in enumerate(REVIEW_AUDIO_SCAN_EXTS)}
                orig_matches = [
                    p for p in orig_media_dir.iterdir()
                    if p.is_file()
                    and p.suffix.lower() in ext_rank
                    and not _is_placeholder_media_name(p.name)
                    and _is_valid_review_audio_file(p)
                ]
                orig_matches.sort(key=lambda p: (ext_rank.get(p.suffix.lower(), 99), p.name.lower()))
                if orig_matches:
                    return orig_matches[0]
            except OSError:
                pass

    # 4. Fallback to explicit audio path vars if present
    for key in ("denoised_audio", "raw_audio", "tts_voice", "audio_path"):
        val = str(vdict.get(key) or "").strip()
        if not val or re.match(r"^https?://", val, re.IGNORECASE):
            continue
        cand = Path(val)
        if not cand.is_absolute():
            cand = project_dir / cand
        if cand.suffix.lower() in AUDIO_MIME_BY_EXT and _is_valid_review_audio_file(cand):
            return cand

    return None


_find_review_audio_candidate = discover_review_audio_file


def _best_effort_upload_review_audio(
    cfg: RuntimeConfig,
    cache: dict[str, Any] | None,
    submit_resp: dict[str, Any],
    vars_dict: dict[str, Any],
    project_dir: str | None = None,
    *,
    quiet: bool = False,
) -> dict[str, Any] | None:
    task_obj = submit_resp.get("task") if isinstance(submit_resp.get("task"), dict) else {}
    cached_task = (cache or {}).get("task") if isinstance((cache or {}).get("task"), dict) else {}
    cached_card = (cache or {}).get("task_card") if isinstance((cache or {}).get("task_card"), dict) else {}
    cached_video = (cache or {}).get("video") if isinstance((cache or {}).get("video"), dict) else {}

    node_key = str(
        task_obj.get("node_key")
        or cached_task.get("node_key")
        or cached_card.get("node_key")
        or ""
    ).strip()
    if node_key not in AUTO_UPLOAD_AUDIO_NODES:
        return None

    raw_vid = task_obj.get("video_id") or cached_task.get("video_id") or cached_video.get("id")
    if raw_vid is None or str(raw_vid).strip() == "":
        return None
    try:
        video_id = int(raw_vid)
    except (TypeError, ValueError):
        return None
    if video_id <= 0:
        return None

    proj_str = str(vars_dict.get("project_dir") or project_dir or "").strip()
    if not proj_str:
        return None
    proj_path = Path(proj_str)
    if not proj_path.is_dir():
        return None

    demand = cached_video.get("demand") if isinstance(cached_video.get("demand"), dict) else {}
    is_koubo_node = node_key in ("KB_ASSEMBLE", "KB_A2")
    audio_file = discover_review_audio_file(
        proj_path,
        demand=demand,
        vars_dict=vars_dict,
        stitched_only=is_koubo_node,
    )
    extracted_from_video = False
    if audio_file is None:
        master_candidates = (
            proj_path / "01_A粗剪" / "母版.mp4",
            proj_path / "母版.mp4",
        )
        master_mp4 = next((p for p in master_candidates if _is_nonempty_file(p)), None)
        if master_mp4 is not None:
            audio_file = _extract_temp_review_audio_from_video(master_mp4)
            if audio_file is not None:
                extracted_from_video = True
    if audio_file is None:
        return None

    # 统一将较大或未压缩审片音频压为 64kbps 单声道 MP3（体积降 85%~90%，听审无损清晰度）
    temp_64k_path: Path | None = None
    try:
        orig_size = audio_file.stat().st_size
        orig_ext = audio_file.suffix.lower()
        ffmpeg_bin = shutil.which("ffmpeg")
        if ffmpeg_bin and (orig_ext in {".wav", ".flac", ".aiff", ".aif", ".mp4", ".mov"} or orig_size > 1_200_000):
            fd, tmp_str = tempfile.mkstemp(prefix="mh_rev64k_", suffix=".mp3")
            os.close(fd)
            cand_64k = Path(tmp_str)
            proc = subprocess.run(
                [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error", "-i", str(audio_file), "-vn", "-ac", "1", "-ar", "24000", "-b:a", "64k", str(cand_64k)],
                capture_output=True,
                timeout=90,
            )
            if proc.returncode == 0 and _is_valid_review_audio_file(cand_64k) and cand_64k.stat().st_size < orig_size:
                temp_64k_path = cand_64k
            else:
                cand_64k.unlink(missing_ok=True)
    except Exception:
        if temp_64k_path is not None:
            temp_64k_path.unlink(missing_ok=True)
            temp_64k_path = None

    effective_audio = temp_64k_path if temp_64k_path is not None else audio_file
    try:
        data = effective_audio.read_bytes()
    finally:
        if temp_64k_path is not None:
            temp_64k_path.unlink(missing_ok=True)

    if not data or len(data) > MAX_REVIEW_AUDIO_BYTES:
        return None

    ext = ".mp3" if temp_64k_path is not None else audio_file.suffix.lower()
    mime = AUDIO_MIME_BY_EXT.get(ext) or mimetypes.guess_type(str(audio_file))[0] or "application/octet-stream"
    name_ref = audio_file.with_suffix(".mp3") if temp_64k_path is not None else audio_file
    upload_name, audio_headers = _build_isolated_review_audio_headers(
        video_id, name_ref, project_dir=None if (extracted_from_video or temp_64k_path is not None) else proj_path
    )
    upload_resp = api_upload_binary(
        cfg,
        "PUT",
        f"review/{video_id}/audio",
        data,
        content_type=mime,
        extra_headers=audio_headers,
        require_auth=True,
        timeout=120,
    )
    size_mb = len(data) / (1024 * 1024)
    status_line = f"[review-audio] 已自动上传审查音轨: {upload_name} ({size_mb:.2f} MB)"
    if cfg.json_mode:
        print(status_line, file=sys.stderr)
    elif not (cfg.compact_mode or quiet):
        print(f"  {status_line}")
    return {
        "ok": True,
        "video_id": video_id,
        "filename": upload_name,
        "size": len(data),
        "content_type": mime,
        "duration_sec": float(audio_headers["X-Audio-Duration-Sec"]) if "X-Audio-Duration-Sec" in audio_headers else None,
        "extracted_from_video": extracted_from_video,
        "response": upload_resp,
    }


def parse_var_overrides(
    var_list: list[str] | None,
    *,
    project_dir: str | None = None,
    out_dir: str | None = None,
) -> dict[str, str]:
    overrides: dict[str, str] = {}
    for item in var_list or []:
        if "=" not in item:
            raise ValueError(f"--var 参数格式必须为 key=value，收到: {item!r}")
        k, v = item.split("=", 1)
        key = k.strip()
        if not key:
            raise ValueError(f"--var 键名不能为空: {item!r}")
        overrides[key] = v
    if out_dir is not None:
        overrides["out_dir"] = out_dir
    if project_dir is not None:
        overrides["project_dir"] = project_dir
    return overrides


def build_effective_vars(
    base_vars: dict[str, Any] | None,
    overrides: dict[str, str] | None = None,
) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    if isinstance(base_vars, dict):
        for k, v in base_vars.items():
            if isinstance(v, dict):
                merged[k] = dict(v)
            else:
                merged[k] = v

    ov = overrides or {}
    orig_proj = str(merged.get("project_dir") or "")
    new_proj = ov.get("project_dir")
    if new_proj is not None and new_proj != orig_proj:
        for derived_key in (
            "raw_video",
            "raw_audio",
            "denoised_audio",
            "audio_transcript",
            "valley_csv",
            "script_txt",
            "initial_srt",
            "keeps_json",
        ):
            if derived_key in ov:
                continue
            cur_val = str(merged.get(derived_key) or "")
            if not cur_val:
                continue
            if orig_proj and cur_val.startswith(f"{orig_proj}/"):
                rel = cur_val[len(orig_proj) + 1:]
                merged[derived_key] = f"{new_proj}/{rel}" if new_proj else rel
            elif orig_proj and cur_val.startswith(f"{orig_proj}\\"):
                rel = cur_val[len(orig_proj) + 1:]
                merged[derived_key] = f"{new_proj}/{rel}" if new_proj else rel
            elif not orig_proj and not Path(cur_val).is_absolute():
                merged[derived_key] = f"{new_proj}/{cur_val}" if new_proj else cur_val

    for k, v in ov.items():
        merged[k] = v
        if "." in k:
            parts = k.split(".")
            cur: Any = merged
            for idx, part in enumerate(parts[:-1]):
                nxt = cur.get(part)
                if not isinstance(nxt, dict):
                    nxt = {}
                    cur[part] = nxt
                cur = nxt
            cur[parts[-1]] = v

    return merged


def resolve_local_project_vars(
    vars_dict: dict[str, Any],
    *,
    cache: dict[str, Any] | None = None,
    node_key: str = "",
    overrides: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Resolve local denoised_audio, raw_audio, optional initial_srt, and audio_transcript cleanly."""
    out: dict[str, Any] = dict(vars_dict or {})
    ov = overrides or {}
    c_obj = cache if isinstance(cache, dict) else {}
    video = c_obj.get("video") if isinstance(c_obj.get("video"), dict) else {}
    batch = c_obj.get("batch") if isinstance(c_obj.get("batch"), dict) else {}
    demand = video.get("demand") if isinstance(video.get("demand"), dict) else {}
    task_obj = c_obj.get("task") if isinstance(c_obj.get("task"), dict) else {}
    card_obj = c_obj.get("task_card") if isinstance(c_obj.get("task_card"), dict) else {}

    eff_node = str(node_key or task_obj.get("node_key") or card_obj.get("node_key") or "").strip()
    line_key = str(video.get("line") or batch.get("line") or "").strip()
    proj_str = str(out.get("project_dir") or "").strip()
    proj_path = Path(proj_str) if (proj_str and "{{" not in proj_str) else None
    proj_exists = bool(proj_path is not None and proj_path.is_dir())

    # 1. initial_srt is 100% optional for zimeiti — never warn/fail when initial_srt_url is empty
    if "initial_srt" not in ov:
        init_srt_url = str(demand.get("initial_srt_url") or "").strip()
        cur_init = str(out.get("initial_srt") or "").strip()
        if proj_exists and proj_path is not None:
            local_init = proj_path / "00_原片" / "初始.srt"
            if _is_nonempty_file(local_init):
                out["initial_srt"] = str(local_init)
            elif not init_srt_url:
                if not cur_init or not _is_nonempty_file(_resolve_input_path(cur_init, proj_path)):
                    out["initial_srt"] = ""
        elif (line_key == "zimeiti" or not line_key) and not init_srt_url and not cur_init:
            out.setdefault("initial_srt", "")

    # 2. Resolve raw_audio locally when missing or pointing to an unresolvable path
    if "raw_audio" not in ov and proj_exists and proj_path is not None:
        cur_raw = str(out.get("raw_audio") or "").strip()
        cur_raw_ok = bool(
            cur_raw
            and "{{" not in cur_raw
            and not re.match(r"^https?://", cur_raw, re.IGNORECASE)
            and _is_nonempty_file(_resolve_input_path(cur_raw, proj_path))
        )
        if not cur_raw_ok:
            src_cand = discover_source_audio_file(proj_path, vars_dict=out)
            if src_cand is not None:
                out["raw_audio"] = str(src_cand)

    # 3. Resolve denoised_audio cleanly (A1_ROUGH_CUT / A2_BUILD prefer *-enhanced-v2.mp3; A0_DENOISE never substitutes raw_audio)
    if "denoised_audio" not in ov:
        dn_cand = (
            discover_denoised_audio_file(proj_path, demand=demand, vars_dict=out)
            if (proj_exists and proj_path is not None)
            else None
        )
        if dn_cand is not None:
            out["denoised_audio"] = str(dn_cand)
        else:
            cur_dn = str(out.get("denoised_audio") or "").strip()
            cur_dn_ok = bool(
                cur_dn
                and "{{" not in cur_dn
                and proj_path is not None
                and not re.match(r"^https?://", cur_dn, re.IGNORECASE)
                and _is_nonempty_file(_resolve_input_path(cur_dn, proj_path))
            )
            raw_ref = str(out.get("raw_audio") or "").strip()
            if eff_node == "A0_DENOISE":
                raw_base = _win_basename(raw_ref)
                stem = Path(raw_base).stem if raw_base else ""
                dn_demand_name = str(demand.get("denoised_audio_name") or "").strip()
                cand_dn_path: Path | None = None
                if proj_path is not None and dn_demand_name and not re.match(r"^https?://", dn_demand_name, re.IGNORECASE):
                    p1 = proj_path / "00_原片" / Path(dn_demand_name).name
                    if _is_nonempty_file(p1):
                        cand_dn_path = p1
                if cand_dn_path is None and proj_path is not None and stem:
                    for ext in (".mp3", ".wav", ".m4a"):
                        p2 = proj_path / "00_原片" / f"{stem}-enhanced-v2{ext}"
                        if _is_nonempty_file(p2):
                            cand_dn_path = p2
                            break
                if cand_dn_path is not None:
                    out["denoised_audio"] = str(cand_dn_path)
                elif cur_dn_ok:
                    out["denoised_audio"] = cur_dn
                elif raw_ref:
                    out["denoised_audio"] = raw_ref
                else:
                    out.setdefault("denoised_audio", cur_dn)
            else:
                if not cur_dn_ok:
                    if raw_ref:
                        out["denoised_audio"] = raw_ref
                    elif cur_dn:
                        out["denoised_audio"] = cur_dn
                    else:
                        out.setdefault("denoised_audio", "")

    # 4. Discover local 02_A字幕/audio_transcript.{json,srt,txt} if present
    if "audio_transcript" not in ov and proj_exists and proj_path is not None:
        tr_cand = discover_a2_transcript_file(proj_path, vars_dict=out)
        if tr_cand is not None:
            out["audio_transcript"] = str(tr_cand)

    # 5. Ensure main_s_code & template_id are always resolved from demand/video/batch so B_TABLE never drops custom styles
    if "main_s_code" not in ov:
        raw_s = out.get("main_s_code")
        if raw_s is None or str(raw_s).strip() == "":
            raw_s = demand.get("main_s_code") or video.get("main_s_code") or ""
        out["main_s_code"] = str(raw_s).strip()

    if "template_id" not in ov:
        raw_tpl = out.get("template_id")
        if raw_tpl is None or str(raw_tpl).strip() == "":
            batch_settings = batch.get("settings") if isinstance(batch.get("settings"), dict) else {}
            raw_tpl = (
                demand.get("template_id")
                or demand.get("template")
                or video.get("template_id")
                or batch_settings.get("template_id")
                or "R-001"
            )
        out["template_id"] = str(raw_tpl).strip() or "R-001"

    return out


def _apply_lang_env_vars(
    child_env: dict[str, str],
    vars_dict: dict[str, Any] | None = None,
    cache: dict[str, Any] | None = None,
) -> None:
    """Propagate language profile & isolated subtitle-studio settings to child workflow scripts."""
    v = vars_dict or {}
    c = cache or {}
    lang_obj = v.get("lang") if isinstance(v.get("lang"), dict) else {}
    cache_lang = c.get("language") if isinstance(c.get("language"), dict) else {}
    cache_prof = cache_lang.get("profile") if isinstance(cache_lang.get("profile"), dict) else {}

    eff_lang = str(
        lang_obj.get("code")
        or cache_lang.get("code")
        or (c.get("batch") or {}).get("lang")
        or "my"
    ).strip().lower() or "my"
    child_env["REELS_LANG"] = eff_lang

    studio_url = str(
        v.get("subtitle_studio_url")
        or lang_obj.get("subtitle_studio_url")
        or cache_prof.get("subtitle_studio_url")
        or (
            "https://tl-subtitle-cloud.wheeler2026.workers.dev"
            if eff_lang in ("tl", "fil", "tl-ph", "fil-ph")
            else ("https://mmreels-studio.mmreels-studio.workers.dev" if eff_lang == "my" else "")
        )
    ).strip().rstrip("/")
    if studio_url:
        child_env["STUDIO_WORKER_URL"] = studio_url
        child_env["VN_SUB_BASE_URL"] = studio_url

    def_s = str(
        v.get("default_main_s_code")
        or lang_obj.get("default_main_s_code")
        or cache_prof.get("default_main_s_code")
        or ("S-100" if eff_lang in ("tl", "fil", "tl-ph", "fil-ph") else "S-889")
    ).strip()
    if def_s:
        child_env["REELS_DEFAULT_S_CODE"] = def_s

    ai_wm = v.get("ai_watermark_required")
    if ai_wm is None:
        ai_wm = lang_obj.get("ai_watermark_required")
    if ai_wm is None:
        ai_wm = cache_prof.get("ai_watermark_required")
    if ai_wm is not None:
        child_env["REELS_AI_WATERMARK"] = "1" if bool(ai_wm) else "0"
    else:
        child_env["REELS_AI_WATERMARK"] = "0"

    allow_e = v.get("allow_e_elements")
    if allow_e is None:
        allow_e = lang_obj.get("allow_e_elements")
    if allow_e is None:
        allow_e = cache_prof.get("allow_e_elements")
    if allow_e is not None:
        child_env["REELS_ALLOW_E_ELEMENTS"] = "1" if bool(allow_e) else "0"
    elif eff_lang in ("tl", "fil", "tl-ph", "fil-ph"):
        child_env["REELS_ALLOW_E_ELEMENTS"] = "0"


def _maybe_inject_a2_transcript_arg(
    cmd: str,
    vars_dict: dict[str, Any],
    *,
    node_key: str = "",
) -> str:
    """Append --transcript "<path>" to a2_build_srt.py / kb_a2.py during A2_BUILD / KB_A2 if local transcript exists and flag is absent."""
    if not cmd or ("a2_build_srt.py" not in cmd and "kb_a2.py" not in cmd):
        return cmd
    if node_key and node_key not in ("A2_BUILD", "KB_A2"):
        return cmd
    if re.search(r"(?:^|\s)--transcript(?:\s|=|$)", cmd):
        return cmd

    proj_str = str(vars_dict.get("project_dir") or "").strip()
    proj_path = Path(proj_str) if (proj_str and "{{" not in proj_str) else None
    tr_file = discover_a2_transcript_file(proj_path, vars_dict=vars_dict)
    if tr_file is None:
        return cmd

    target_script = "a2_build_srt.py" if "a2_build_srt.py" in cmd else "kb_a2.py"
    quoted_tr = f'"{tr_file}"' if os.name == "nt" or " " in str(tr_file) else shlex.quote(str(tr_file))
    # Support && chained commands cleanly if present
    if "&&" in cmd:
        parts = cmd.split("&&")
        updated_parts = []
        injected = False
        for part in parts:
            if not injected and target_script in part and not re.search(r"(?:^|\s)--transcript(?:\s|=|$)", part):
                updated_parts.append(f"{part.rstrip()} --transcript {quoted_tr} ")
                injected = True
            else:
                updated_parts.append(part)
        return "&&".join(updated_parts).strip()
    return f"{cmd.rstrip()} --transcript {quoted_tr}"


def lookup_template_var(vars_dict: dict[str, Any], key: str) -> tuple[bool, Any]:
    if key in vars_dict:
        return True, vars_dict[key]
    if "." in key:
        cur: Any = vars_dict
        for part in key.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                return False, None
        return True, cur
    return False, None


def render_template(text: str, vars_dict: dict[str, Any]) -> str:
    if not text or "{{" not in text:
        return text

    def _repl(match: re.Match[str]) -> str:
        key = match.group(1)
        found, val = lookup_template_var(vars_dict, key)
        if not found:
            return match.group(0)
        if val is None:
            return ""
        return str(val)

    return TEMPLATE_VAR_RE.sub(_repl, text)


_CMD_VAR_UNSAFE_RE = re.compile(r'[\r\n\x00"\'`]|(\$\()|(\$\{)|&&|\|\||[;|<>]')


def sanitize_command_template_var(key: str, val: Any) -> str:
    """Reject shell-breakout metacharacters when substituting demand variables into commands."""
    if val is None:
        return ""
    s = str(val)
    if _CMD_VAR_UNSAFE_RE.search(s):
        raise ValueError(
            f"检测到任务变量 {key!r} 含有危险命令元字符（引号/换行/管道/变量展开），已拦截执行"
        )
    return s


def render_command_template(text: str, vars_dict: dict[str, Any]) -> str:
    if not text or "{{" not in text:
        return text

    def _repl(match: re.Match[str]) -> str:
        key = match.group(1)
        found, val = lookup_template_var(vars_dict, key)
        if not found:
            return match.group(0)
        return sanitize_command_template_var(key, val)

    return TEMPLATE_VAR_RE.sub(_repl, text)


def _quoted_python_exec() -> str:
    if os.name == "nt":
        return f'"{sys.executable}" -X utf8'
    return f"{shlex.quote(sys.executable)} -X utf8"


def rewrite_python_command(cmd: str) -> str:
    """Safely rewrite unquoted leading/command-position python3/python to current sys.executable -X utf8."""
    if not cmd or not cmd.strip():
        return cmd

    py_exec = _quoted_python_exec()
    out: list[str] = []
    n = len(cmd)
    i = 0
    in_single = False
    in_double = False
    token_idx = 0
    prev_token: str | None = None
    cmd_start_tokens = {"--", "&&", "||", ";", "|", "("}

    while i < n:
        ch = cmd[i]
        if in_single:
            out.append(ch)
            if ch == "'":
                in_single = False
            i += 1
            continue
        if in_double:
            out.append(ch)
            if ch == "\\" and i + 1 < n and cmd[i + 1] in ('"', "\\"):
                out.append(cmd[i + 1])
                i += 2
                continue
            if ch == '"':
                in_double = False
            i += 1
            continue

        if ch.isspace():
            out.append(ch)
            i += 1
            continue

        if ch == "'":
            in_single = True
            out.append(ch)
            i += 1
            continue
        if ch == '"':
            in_double = True
            out.append(ch)
            i += 1
            continue

        start = i
        while i < n and not cmd[i].isspace() and cmd[i] not in ("'", '"'):
            i += 1
        tok = cmd[start:i]

        should_rewrite = (
            (token_idx == 0 and tok in ("python3", "python"))
            or (tok == "python3")
            or (tok == "python" and prev_token in cmd_start_tokens)
        )
        if should_rewrite:
            out.append(py_exec)
        else:
            out.append(tok)

        prev_token = tok
        token_idx += 1

    return "".join(out)


def read_version_manifest_meta(workflow_dir: Path | None) -> tuple[str, dict[str, str]]:
    if not workflow_dir:
        return "", {}
    vp = workflow_dir / "VERSION.json"
    if not vp.is_file():
        return "", {}
    try:
        data = safe_load_json_file(vp)
        if not isinstance(data, dict):
            return "", {}
        ver = str(data.get("version") or "").strip()
        files = data.get("files") if isinstance(data.get("files"), dict) else {}
        return ver, {str(k): str(v) for k, v in files.items()}
    except Exception:
        return "", {}


def compute_script_hashes(workflow_dir: Path | None) -> dict[str, str]:
    if not workflow_dir:
        return {}
    scripts_dir = workflow_dir / "scripts"
    if not scripts_dir.is_dir():
        return {}
    hashes: dict[str, str] = {}
    for fp in sorted(scripts_dir.glob("*.py"), key=lambda p: p.name):
        if fp.is_file():
            hashes[f"scripts/{fp.name}"] = sha256_bytes(fp.read_bytes())
    return hashes


def run_workflow_selftest(workflow_dir: Path | None) -> dict[str, Any]:
    if not workflow_dir or not workflow_dir.is_dir():
        return {
            "selftest_ok": False,
            "workflow_version": "",
            "exit_code": None,
            "output": "",
            "error": f"workflow_dir 不存在或未找到: {workflow_dir}",
        }
    selftest_py = workflow_dir / "scripts" / "selftest.py"
    if not selftest_py.is_file():
        return {
            "selftest_ok": False,
            "workflow_version": "",
            "exit_code": None,
            "output": "",
            "error": f"缺少 selftest.py: {selftest_py}",
        }

    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"

    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(selftest_py)],
        cwd=str(workflow_dir),
        env=env,
        capture_output=True,
        text=False,
    )
    stdout_txt = proc.stdout.decode("utf-8", errors="replace") if proc.stdout else ""
    stderr_txt = proc.stderr.decode("utf-8", errors="replace") if proc.stderr else ""
    combined = (stdout_txt + ("\n" + stderr_txt if stderr_txt else "")).strip()

    ver_match = SELFTEST_VERSION_RE.search(combined)
    workflow_version = ver_match.group(1).strip() if ver_match else ""
    if not workflow_version:
        workflow_version, _ = read_version_manifest_meta(workflow_dir)

    passed = proc.returncode == 0 and ("SELFTEST PASS" in combined)
    err_msg = ""
    if not passed:
        err_msg = f"selftest.py 未通过 (exit={proc.returncode})"
        if not workflow_version:
            err_msg += "，且未解析到 WORKFLOW_VERSION"

    return {
        "selftest_ok": passed,
        "workflow_version": workflow_version,
        "exit_code": proc.returncode,
        "output": combined,
        "error": err_msg,
    }


def run_ffprobe(media_path: Path) -> dict[str, Any]:
    ffprobe_bin = shutil.which("ffprobe")
    if not ffprobe_bin:
        raise RuntimeError(
            f"未找到 ffprobe，无法探测媒体文件 {media_path}；请安装 ffprobe 或提供同名 .probe.json"
        )
    if not media_path.is_file():
        raise FileNotFoundError(f"媒体文件不存在: {media_path}")
    proc = subprocess.run(
        [
            ffprobe_bin,
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(media_path),
        ],
        capture_output=True,
        text=False,
    )
    out_txt = proc.stdout.decode("utf-8", errors="replace") if proc.stdout else ""
    err_txt = proc.stderr.decode("utf-8", errors="replace") if proc.stderr else ""
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe 执行失败 (exit={proc.returncode}): {err_txt or out_txt}")
    parsed = parse_json_text(out_txt)
    if not isinstance(parsed, dict):
        raise ValueError(f"ffprobe 返回非 JSON 对象: {media_path}")
    return parsed


def load_text_artifact(name: str, path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"产物文件不存在 ({name}): {path}")
    raw, content = read_utf8_bytes(path)
    return {
        "name": name,
        "kind": "text",
        "content": content,
        "sha256": sha256_bytes(raw),
        "size": len(raw),
    }


def load_image_artifact(name: str, path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"图片文件不存在 ({name}): {path}")
    raw = path.read_bytes()
    ext = path.suffix.lower()
    mime = IMAGE_MIME_BY_EXT.get(ext) or mimetypes.guess_type(str(path))[0] or "image/png"
    if not mime.startswith("image/"):
        mime = f"image/{ext.lstrip('.') or 'png'}"
    b64 = base64.b64encode(raw).decode("ascii")
    return {
        "name": name,
        "kind": "image",
        "url": f"data:{mime};base64,{b64}",
        "sha256": sha256_bytes(raw),
        "size": len(raw),
    }


def _is_windows_abs_path(raw_path: str) -> bool:
    s = (raw_path or "").strip()
    return bool(re.match(r"^[A-Za-z]:[\\/]", s) or s.startswith("\\\\"))


def _win_basename(raw_path: str) -> str:
    s = (raw_path or "").strip().replace("\\", "/")
    if not s:
        return ""
    return s.rstrip("/").rsplit("/", 1)[-1]


def _resolve_input_path(
    raw_path: str | Path,
    project_dir: Path | None = None,
    *,
    extra_bases: tuple[Path, ...] | list[Path] = (),
) -> Path:
    """Resolve a path relative to project_dir (then extra_bases) BEFORE Path.cwd()."""
    raw_str = str(raw_path).strip()
    p = Path(raw_str)
    if p.is_absolute() or _is_windows_abs_path(raw_str):
        return p

    candidates: list[Path] = []
    if project_dir is not None:
        candidates.append(project_dir / p)
    for base in extra_bases:
        candidates.append(base / p)
    candidates.append(p)

    for cand in candidates:
        if cand.exists():
            return cand
    if project_dir is not None:
        return project_dir / p
    return p


def normalize_artifact_name(
    name: str,
    expected_names: set[str] | None = None,
) -> str:
    """Normalize shorthand/legacy artifact names to canonical harness artifact names."""
    raw = str(name or "").strip()
    if not raw:
        return ""
    if expected_names:
        if raw in expected_names:
            return raw
        if raw in ("成片.mp4", "final_video") and "prayer_final_video" in expected_names and "成片.mp4" not in expected_names:
            return "prayer_final_video"
        if raw in ("预览版.mp4", "prayer_preview") and "prayer_preview_video" in expected_names:
            return "prayer_preview_video"

    canon = ARTIFACT_ALIAS_MAP.get(raw) or ARTIFACT_ALIAS_MAP_LOWER.get(raw.lower())
    if canon:
        if expected_names and raw in expected_names:
            return raw
        if expected_names and canon == "raw_audio" and "raw_video" in expected_names and "raw_audio" not in expected_names:
            if raw.lower() in ("raw_video", "raw_video.probe.json"):
                return "raw_video"
        return canon
    return raw


def _scan_original_media_dir_for_probe(
    orig_dir: Path,
    out_name: str,
    *,
    target_basename: str = "",
) -> Path | None:
    """Scan <project_dir>/00_原片/ for a matching .probe.json or media file."""
    if not orig_dir.is_dir():
        return None

    if out_name == "denoised_audio":
        dn_cand = discover_denoised_audio_file(orig_dir.parent)
        if dn_cand is not None:
            for cand in find_probe_json_candidates(dn_cand, out_name):
                if cand.is_file():
                    return cand
            return dn_cand

    if target_basename:
        direct_target = orig_dir / target_basename
        for cand in find_probe_json_candidates(direct_target, out_name):
            if cand.is_file():
                return cand
        if direct_target.is_file():
            return direct_target

    try:
        entries = sorted((p for p in orig_dir.iterdir() if p.is_file()), key=lambda p: p.name.lower())
    except OSError:
        return None

    probe_files = [p for p in entries if p.name.lower().endswith(".probe.json")]
    if probe_files:
        def _probe_rank(p: Path) -> tuple[int, str]:
            low = p.name.lower()
            if low == f"{out_name.lower()}.probe.json":
                return (0, low)
            if out_name == "denoised_audio":
                if "-enhanced-v2" in low or "-enhanced" in low or "降噪" in low or "denoised" in low:
                    return (1, low)
                if any(low.endswith(f"{ext}.probe.json") for ext in AUDIO_FALLBACK_EXTS):
                    return (2, low)
            elif out_name in ("raw_audio", "source_audio"):
                is_enh = "-enhanced-v2" in low or "-enhanced" in low or "降噪" in low or "denoised" in low
                if any(low.endswith(f"{ext}.probe.json") for ext in AUDIO_FALLBACK_EXTS):
                    return (2 if is_enh else 1, low)
            elif out_name == "raw_video":
                if any(low.endswith(f"{ext}.probe.json") for ext in VIDEO_FALLBACK_EXTS):
                    return (1, low)
            return (3, low)

        probe_files.sort(key=_probe_rank)
        return probe_files[0]

    preferred_exts = (
        AUDIO_FALLBACK_EXTS
        if out_name in ("raw_audio", "source_audio", "denoised_audio")
        else (VIDEO_FALLBACK_EXTS + AUDIO_FALLBACK_EXTS)
    )
    ext_rank = {ext: idx for idx, ext in enumerate(preferred_exts)}
    media_files = [p for p in entries if p.suffix.lower() in ext_rank and not _is_placeholder_media_name(p.name)]
    if out_name == "denoised_audio":
        media_files = [p for p in media_files if _is_enhanced_audio_name(p.name)]
    if media_files:
        def _media_rank(p: Path) -> tuple[int, int, str]:
            enh = _is_enhanced_audio_name(p.name)
            if out_name in ("raw_audio", "source_audio"):
                enh_pen = 1 if enh else 0
            elif out_name == "denoised_audio":
                enh_pen = 0 if "-enhanced-v2" in p.name.lower() else 1
            else:
                enh_pen = 0
            return (enh_pen, ext_rank.get(p.suffix.lower(), 99), p.name.lower())

        media_files.sort(key=_media_rank)
        chosen = media_files[0]
        for cand in find_probe_json_candidates(chosen, out_name):
            if cand.is_file():
                return cand
        return chosen
    return None


def load_probe_artifact(
    name: str,
    spec: str,
    *,
    project_dir: Path | None = None,
) -> dict[str, Any]:
    stripped = spec.strip()
    if stripped.startswith("{"):
        parsed = parse_json_text(stripped)
        if not isinstance(parsed, dict):
            raise ValueError(f"probe JSON 必须是对象 ({name})")
        raw_bytes = stripped.encode("utf-8")
        return {
            "name": name,
            "kind": "probe",
            "content": stripped,
            "sha256": sha256_bytes(raw_bytes),
            "size": len(raw_bytes),
        }

    p = _resolve_input_path(stripped, project_dir)
    if not p.is_file() and p.suffix.lower() != ".json":
        for cand in find_probe_json_candidates(p, name):
            if cand.is_file():
                p = cand
                break

    if (
        not p.is_file()
        and project_dir is not None
        and name in ("raw_audio", "source_audio", "denoised_audio", "raw_video")
        and (_is_windows_abs_path(stripped) or p.is_absolute())
    ):
        scanned = _scan_original_media_dir_for_probe(
            project_dir / "00_原片",
            name,
            target_basename=_win_basename(stripped),
        )
        if scanned is not None:
            p = scanned

    if not p.is_file():
        raise FileNotFoundError(f"probe 文件不存在 ({name}): {p}")
    if p.suffix.lower() == ".json":
        raw, txt = read_utf8_bytes(p)
        parsed = parse_json_text(txt)
        if not isinstance(parsed, dict):
            raise ValueError(f"probe JSON 文件必须是对象 ({name}): {p}")
        return {
            "name": name,
            "kind": "probe",
            "content": txt,
            "sha256": sha256_bytes(raw),
            "size": len(raw),
        }

    probe_obj = run_ffprobe(p)
    txt = json.dumps(probe_obj, ensure_ascii=False)
    raw = txt.encode("utf-8")
    return {
        "name": name,
        "kind": "probe",
        "content": txt,
        "sha256": sha256_bytes(raw),
        "size": len(raw),
    }


def find_probe_json_candidates(media_path: Path, out_name: str) -> list[Path]:
    cands = [
        media_path.with_suffix(".probe.json"),
        Path(f"{media_path}.probe.json"),
        media_path.parent / f"{out_name}.probe.json",
    ]
    unique: list[Path] = []
    seen: set[Path] = set()
    for c in cands:
        if c not in seen:
            seen.add(c)
            unique.append(c)
    return unique


def sanitize_artifact_dict(raw_art: dict[str, Any], fallback_name: str = "") -> dict[str, Any]:
    art = {k: v for k, v in raw_art.items() if k != "status"}
    if not art.get("name"):
        p = str(art.get("path") or art.get("filename") or "")
        art["name"] = fallback_name or (Path(p).name if p else "")
    return art


def resolve_manifest_path(
    raw_path: str,
    base_dir: Path,
    project_dir: Path | None = None,
) -> Path:
    return _resolve_input_path(raw_path, project_dir, extra_bases=(base_dir,))


def load_manifest_item(
    name: str,
    item: Any,
    manifest_dir: Path,
    expected_kind_by_name: dict[str, str],
    *,
    project_dir: Path | None = None,
    expected_names: set[str] | None = None,
) -> dict[str, Any]:
    norm_name = normalize_artifact_name(name, expected_names)
    if isinstance(item, str):
        s = item.strip()
        if s.startswith("http://") or s.startswith("https://"):
            return {"name": norm_name, "kind": "link", "url": s}
        p = resolve_manifest_path(s, manifest_dir, project_dir=project_dir)
        exp_kind = expected_kind_by_name.get(norm_name) or expected_kind_by_name.get(name, "")
        if exp_kind == "probe" or p.name.lower().endswith(".probe.json"):
            return load_probe_artifact(norm_name, str(p), project_dir=project_dir)
        if exp_kind == "image" or p.suffix.lower() in IMAGE_MIME_BY_EXT:
            return load_image_artifact(norm_name, p)
        return load_text_artifact(norm_name, p)

    if not isinstance(item, dict):
        raise ValueError(f"manifest 产物 {name!r} 必须是字符串路径或对象")

    art = sanitize_artifact_dict(item, fallback_name=name)
    raw_art_name = str(art.get("name") or name).strip()
    if not raw_art_name:
        raise ValueError("manifest 中存在缺少 name 的产物条目")
    art_name = normalize_artifact_name(raw_art_name, expected_names)
    art["name"] = art_name

    kind = str(
        art.get("kind")
        or expected_kind_by_name.get(art_name)
        or expected_kind_by_name.get(raw_art_name)
        or ""
    ).strip()
    if not kind:
        if art.get("probe") is not None:
            kind = "probe"
        elif art.get("url") and art.get("content") is None:
            kind = "link"
        else:
            kind = "text"

    if art.get("content") is not None or art.get("url") is not None or art.get("probe") is not None:
        if art.get("probe") is not None and art.get("content") is None:
            probe_val = art.pop("probe")
            probe_txt = probe_val if isinstance(probe_val, str) else json.dumps(probe_val, ensure_ascii=False)
            art["content"] = probe_txt
        elif art.get("content") is not None and not isinstance(art["content"], str):
            art["content"] = json.dumps(art["content"], ensure_ascii=False)

        art["kind"] = kind
        if isinstance(art.get("content"), str):
            b = art["content"].encode("utf-8")
            art.setdefault("sha256", sha256_bytes(b))
            art.setdefault("size", len(b))
        art.pop("path", None)
        return art

    path_field = art.get("path") or art.get("filename")
    if path_field:
        p = resolve_manifest_path(str(path_field), manifest_dir, project_dir=project_dir)
        if kind == "probe":
            return load_probe_artifact(art_name, str(p), project_dir=project_dir)
        if kind == "image":
            return load_image_artifact(art_name, p)
        loaded = load_text_artifact(art_name, p)
        if kind == "peaks":
            loaded["kind"] = "peaks"
        return loaded

    raise ValueError(f"manifest 产物 {art_name!r} 缺少 content / url / probe / path")


def parse_artifacts_manifest(
    manifest_path: Path,
    expected_kind_by_name: dict[str, str],
    *,
    project_dir: Path | None = None,
    expected_names: set[str] | None = None,
) -> list[dict[str, Any]]:
    if not manifest_path.is_file():
        raise FileNotFoundError(f"manifest 文件不存在: {manifest_path}")
    data = safe_load_json_file(manifest_path)
    base_dir = manifest_path.parent
    out: list[dict[str, Any]] = []

    if isinstance(data, list):
        for entry in data:
            if isinstance(entry, str):
                if "=" in entry:
                    nm, p_str = entry.split("=", 1)
                    out.append(load_manifest_item(
                        nm.strip(), p_str.strip(), base_dir, expected_kind_by_name,
                        project_dir=project_dir, expected_names=expected_names,
                    ))
                else:
                    p = resolve_manifest_path(entry.strip(), base_dir, project_dir=project_dir)
                    out.append(load_manifest_item(
                        p.name, str(p), base_dir, expected_kind_by_name,
                        project_dir=project_dir, expected_names=expected_names,
                    ))
            elif isinstance(entry, dict):
                nm = str(entry.get("name") or Path(str(entry.get("path") or entry.get("filename") or "")).name).strip()
                out.append(load_manifest_item(
                    nm, entry, base_dir, expected_kind_by_name,
                    project_dir=project_dir, expected_names=expected_names,
                ))
            else:
                raise ValueError(f"不支持的 manifest 数组元素: {entry!r}")
        return out

    if isinstance(data, dict):
        if (
            isinstance(data.get("artifacts"), list)
            and "kind" not in data
            and "content" not in data
            and "url" not in data
            and set(data.keys()).issubset({"artifacts", "note", "version"})
        ):
            for entry in data["artifacts"]:
                if isinstance(entry, dict):
                    nm = str(entry.get("name") or "").strip()
                    out.append(load_manifest_item(
                        nm, entry, base_dir, expected_kind_by_name,
                        project_dir=project_dir, expected_names=expected_names,
                    ))
                else:
                    raise ValueError(f"artifacts 数组元素必须是对象: {entry!r}")
            return out

        for name, val in data.items():
            out.append(load_manifest_item(
                str(name), val, base_dir, expected_kind_by_name,
                project_dir=project_dir, expected_names=expected_names,
            ))
        return out

    raise ValueError(f"manifest 必须是 JSON 数组或对象: {manifest_path}")


def print_json(obj: Any) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def load_task_cache(cfg: RuntimeConfig, task_id: int) -> dict[str, Any] | None:
    p = cfg.task_cache_path(task_id)
    if not p.is_file():
        return None
    data = safe_load_json_file(p)
    return data if isinstance(data, dict) else None


def load_run_cache(cfg: RuntimeConfig, task_id: int) -> dict[str, Any] | None:
    p = cfg.run_cache_path(task_id)
    if not p.is_file():
        return None
    data = safe_load_json_file(p)
    return data if isinstance(data, dict) else None


def _style_stream(text: str, ansi_code: str, stream: Any = None) -> str:
    target = sys.stdout if stream is None else stream
    try:
        if hasattr(target, "isatty") and target.isatty():
            return f"\033[{ansi_code}m{text}\033[0m"
    except Exception:
        pass
    return text


def _style_red(text: str) -> str:
    return _style_stream(text, "1;31", sys.stdout)


def _style_yellow(text: str) -> str:
    return _style_stream(text, "1;33", sys.stdout)


def _style_green(text: str) -> str:
    return _style_stream(text, "1;32", sys.stdout)


def _format_xm_ys(seconds: Any) -> str:
    """Format seconds as 'Xm Ys' (or 'Xh Ym Zs' if >= 1 hour)."""
    try:
        total = max(0, int(round(float(seconds))))
    except (TypeError, ValueError):
        return "-"
    mins, secs = divmod(total, 60)
    if mins >= 60:
        hrs, rem_m = divmod(mins, 60)
        return f"{hrs}h {rem_m}m {secs}s"
    return f"{mins}m {secs}s"


def _format_short_duration(seconds: Any) -> str:
    """Compact duration for status/summary tags (e.g., 3m, 12m, 45s, 1h5m)."""
    try:
        total = max(0, int(round(float(seconds))))
    except (TypeError, ValueError):
        return "-"
    if total >= 3600:
        hrs, rem = divmod(total, 3600)
        mins = rem // 60
        return f"{hrs}h{mins}m" if mins else f"{hrs}h"
    if total >= 60:
        return f"{total // 60}m"
    return f"{total}s"


def _format_on_time_rate(rate: Any) -> str:
    if rate is None:
        return "-"
    try:
        val = float(rate)
    except (TypeError, ValueError):
        return "-"
    pct = val * 100.0 if 0.0 <= val <= 1.0 else val
    return f"{round(pct)}%"


def _extract_error_field(body: Any, key: str) -> Any:
    """Extract a field from top-level error body or nested error.details."""
    if not isinstance(body, dict):
        return None
    candidates: list[Any] = [body.get(key)]
    err_obj = body.get("error")
    if isinstance(err_obj, dict):
        details = err_obj.get("details")
        if isinstance(details, dict):
            candidates.append(details.get(key))
        candidates.append(err_obj.get(key))
    details_top = body.get("details")
    if isinstance(details_top, dict):
        candidates.append(details_top.get(key))
    for val in candidates:
        if isinstance(val, list) and len(val) > 0:
            return val
        if isinstance(val, dict) and len(val) > 0:
            return val
    for val in candidates:
        if val is not None:
            return val
    return None


def _print_notices(notices: list[dict[str, Any]] | None, *, file: Any = None) -> None:
    """Prominently render server-pushed supervision notices in non-JSON mode."""
    items = [n for n in (notices or []) if isinstance(n, dict)]
    if not items:
        return

    disp_entries = [
        (idx, n)
        for idx, n in enumerate(items)
        if str(n.get("kind") or "").strip().lower() == "dispatcher"
    ]
    kept_disp_indices: set[int] = {idx for idx, _ in disp_entries}
    omitted_disp_count = 0
    if len(disp_entries) > 3:
        has_recency_key = any(
            n.get("id") is not None or str(n.get("created_at") or "").strip()
            for _, n in disp_entries
        )
        if has_recency_key:
            def _disp_recency_key(entry: tuple[int, dict[str, Any]]) -> tuple[int, int, str, int]:
                idx, n = entry
                raw_id = n.get("id")
                has_id = 0
                id_val = 0
                if raw_id is not None and str(raw_id).strip() != "":
                    try:
                        id_val = int(raw_id)
                        has_id = 1
                    except (TypeError, ValueError):
                        pass
                ts_val = str(n.get("created_at") or "").strip()
                return (has_id, id_val, ts_val, -idx)

            ranked = sorted(disp_entries, key=_disp_recency_key, reverse=True)
            kept_disp_indices = {idx for idx, _ in ranked[:3]}
        else:
            kept_disp_indices = {idx for idx, _ in disp_entries[:3]}
        omitted_disp_count = len(disp_entries) - len(kept_disp_indices)

    display_items = [
        n
        for idx, n in enumerate(items)
        if (str(n.get("kind") or "").strip().lower() != "dispatcher") or (idx in kept_disp_indices)
    ]

    target = sys.stdout if file is None else file
    has_urgent = any(str(n.get("severity") or "").strip().lower() == "urgent" for n in display_items)
    border_color = "1;31" if has_urgent else "1;33"

    print("", file=target)
    print(
        _style_stream("================ ⚠ 平台督办 / 催办通知 ================", border_color, target),
        file=target,
    )
    for n in display_items:
        sev = str(n.get("severity") or "info").strip().lower()
        kind = str(n.get("kind") or "").strip()
        if sev == "urgent":
            sev_badge = _style_stream("[URGENT]", "1;31", target)
            bang = _style_stream("!", "1;31", target)
        elif sev == "warn":
            sev_badge = _style_stream("[WARN]", "1;33", target)
            bang = _style_stream("!", "1;33", target)
        else:
            sev_badge = "[INFO]"
            bang = "!"

        ctx_parts: list[str] = []
        if n.get("task_id") is not None:
            ctx_parts.append(f"#{n['task_id']}")
        vno = str(n.get("video_no") or "").strip()
        nkey = str(n.get("node_key") or "").strip()
        if vno and nkey:
            ctx_parts.append(f"{vno} · {nkey}")
        elif vno:
            ctx_parts.append(vno)
        elif nkey:
            ctx_parts.append(nkey)
        ctx_str = f" ({' | '.join(ctx_parts)})" if ctx_parts else ""

        timing_str = ""
        overdue_s = n.get("overdue_s")
        remaining_s = n.get("remaining_s")
        if overdue_s is not None:
            try:
                if float(overdue_s) > 0:
                    timing_str = f" [已超时 {_format_xm_ys(overdue_s)}]"
            except (TypeError, ValueError):
                pass
        if not timing_str and remaining_s is not None:
            try:
                if float(remaining_s) >= 0:
                    timing_str = f" [剩余 {_format_xm_ys(remaining_s)}]"
            except (TypeError, ValueError):
                pass

        msg = redact_secrets(str(n.get("message") or "").strip())
        created_by = str(n.get("created_by") or "").strip()
        if kind.lower() == "dispatcher":
            disp_prefix = _style_stream("📣 调度员:", "1;31" if sev == "urgent" else "1;36", target)
            by_str = (
                f" (来自 {created_by})"
                if created_by and created_by not in ("dispatcher", "AI调度员") and created_by not in msg
                else ""
            )
            print(f"  {bang} {sev_badge} {disp_prefix}{ctx_str} {msg}{timing_str}{by_str}", file=target)
        else:
            kind_part = f" [{kind}]" if kind else ""
            by_str = f" (来自 {created_by})" if created_by and created_by not in msg else ""
            print(f"  {bang} {sev_badge}{kind_part}{ctx_str} {msg}{timing_str}{by_str}", file=target)

    if omitted_disp_count > 0:
        print(
            f"  ... 另有 {omitted_disp_count} 条更早调度通知，请执行 harness_cli.py inbox 查看",
            file=target,
        )

    print(
        _style_stream("=======================================================", border_color, target),
        file=target,
    )


def _print_overdue_tasks(overdue_tasks: list[dict[str, Any]] | None, *, file: Any = None) -> None:
    """Prominently render overdue task debt list when claim is blocked with 409."""
    items = [t for t in (overdue_tasks or []) if isinstance(t, dict)]
    if not items:
        return

    target = sys.stderr if file is None else file
    print("", file=target)
    print(
        _style_stream("================ 🚨 逾期未交任务清单 ================", "1;31", target),
        file=target,
    )
    summary_tags: list[str] = []
    for t in items:
        tid = t.get("task_id", t.get("id", "-"))
        vno = str(t.get("video_no") or "-").strip()
        nkey = str(t.get("node_key") or "-").strip()
        summary_tags.append(f"#{tid} ({vno} · {nkey})")
        overdue_str = _format_xm_ys(t.get("overdue_s")) if t.get("overdue_s") is not None else "-"
        reclaim_part = ""
        if t.get("reclaim_in_s") is not None:
            try:
                rec_val = max(0, int(round(float(t["reclaim_in_s"]))))
                reclaim_part = f" | 距2×收回 {_format_xm_ys(rec_val)}"
            except (TypeError, ValueError):
                pass
        bang = _style_stream("!", "1;31", target)
        print(f"  {bang} #{tid} | {vno} · {nkey} | 已超时 {overdue_str}{reclaim_part}", file=target)
    if summary_tags:
        print(
            _style_stream(f"  逾期单号: {', '.join(summary_tags)}", "1;31", target),
            file=target,
        )
    print(
        _style_stream("  提示: 请先处理上述逾期任务（提交或续约）后再领取新单！", "1;33", target),
        file=target,
    )
    print(
        _style_stream("=====================================================", "1;31", target),
        file=target,
    )


def _format_claimed_node_sla_tag(node: dict[str, Any]) -> str:
    """Format compact SLA countdown / overdue badge for status claimed_nodes."""
    sla = node.get("sla") if isinstance(node.get("sla"), dict) else {}
    stage = str(node.get("stage") or sla.get("stage") or "").strip().lower()
    raw_overdue = node.get("overdue_s") if node.get("overdue_s") is not None else sla.get("overdue_s")
    raw_rem = node.get("remaining_s") if node.get("remaining_s") is not None else sla.get("remaining_s")
    raw_nudge = node.get("nudge_count") if node.get("nudge_count") is not None else sla.get("nudge_count")

    overdue_val: float | None = None
    if raw_overdue is not None:
        try:
            overdue_val = float(raw_overdue)
        except (TypeError, ValueError):
            overdue_val = None

    rem_val: float | None = None
    if raw_rem is not None:
        try:
            rem_val = float(raw_rem)
        except (TypeError, ValueError):
            rem_val = None

    if overdue_val is None and rem_val is None:
        soft_dl = node.get("soft_deadline") or sla.get("soft_deadline")
        if isinstance(soft_dl, str) and soft_dl.strip():
            try:
                dl_dt = datetime.fromisoformat(soft_dl.replace("Z", "+00:00"))
                diff = (dl_dt - datetime.now(timezone.utc)).total_seconds()
                if diff < 0:
                    overdue_val = -diff
                else:
                    rem_val = diff
            except Exception:
                pass

    tag = ""
    if stage == "overdue" or (overdue_val is not None and overdue_val > 0):
        ov = overdue_val if overdue_val is not None and overdue_val > 0 else 0.0
        tag = _style_red(f"🚨超时+{_format_short_duration(ov)}")
    elif stage == "warning":
        rem = rem_val if rem_val is not None and rem_val >= 0 else 0.0
        tag = _style_yellow(f"⚠剩{_format_short_duration(rem)}")
    elif rem_val is not None:
        if not stage and rem_val <= 300:
            tag = _style_yellow(f"⚠剩{_format_short_duration(rem_val)}")
        else:
            tag = f"⏱剩{_format_short_duration(rem_val)}"

    try:
        nc = int(raw_nudge or 0)
    except (TypeError, ValueError):
        nc = 0
    if nc > 0:
        nudge_tag = _style_red(f"🔔催办×{nc}")
        tag = f"{tag} {nudge_tag}".strip()
    return tag


# ---------------------------------------------------------------------------
# Subcommand handlers
# ---------------------------------------------------------------------------


def _sync_agent_runtime_keys(
    cfg: RuntimeConfig,
    whoami_data: dict[str, Any] | None = None,
    *,
    fetch_if_missing: bool = False,
) -> dict[str, Any]:
    """Sync web-bound free Gemini API Key from GET /api/agent/whoami into local 0600 key file."""
    data = whoami_data
    if data is None and fetch_if_missing and cfg.url and cfg.token:
        try:
            data = api_request(cfg, "GET", "agent/whoami", require_auth=True)
        except Exception:
            data = None

    rk = data.get("runtime_keys") if isinstance(data, dict) else None
    synced = False
    cleared = False
    if isinstance(rk, dict):
        raw_key = str(rk.get("gemini_api_key") or "").strip()
        if raw_key and len(raw_key) >= 16:
            if raw_key not in cfg.extra_secrets:
                cfg.extra_secrets.append(raw_key)
            try:
                cfg.gemini_key_path.parent.mkdir(parents=True, exist_ok=True)
                write_utf8_bytes(cfg.gemini_key_path, raw_key + "\n")
                write_utf8_bytes(cfg.gemini_key_managed_marker, utc_now_iso() + "\n")
                try:
                    os.chmod(cfg.gemini_key_path, 0o600)
                except OSError:
                    pass
                synced = True
            except OSError:
                pass
        elif rk.get("has_gemini_api_key") is False and cfg.gemini_key_managed_marker.is_file():
            for fp in (cfg.gemini_key_path, cfg.gemini_key_managed_marker):
                try:
                    if fp.exists():
                        fp.unlink()
                except OSError:
                    pass
            cleared = True

    active_key, key_source = cfg.resolve_local_gemini_key()
    if active_key and active_key not in cfg.extra_secrets:
        cfg.extra_secrets.append(active_key)
    return {
        "has_key": bool(active_key),
        "key": active_key,
        "masked": mask_token(active_key) if active_key else "",
        "source": key_source,
        "synced_from_web": synced,
        "cleared_from_web": cleared,
    }


def _sanitize_whoami_for_output(data: dict[str, Any]) -> dict[str, Any]:
    """Never emit plaintext runtime_keys.gemini_api_key to terminal JSON stdout."""
    out = dict(data)
    rk = out.get("runtime_keys")
    if isinstance(rk, dict):
        safe_rk = dict(rk)
        raw_k = str(safe_rk.pop("gemini_api_key", "") or "").strip()
        if raw_k and not safe_rk.get("gemini_api_key_masked"):
            safe_rk["gemini_api_key_masked"] = mask_token(raw_k)
        out["runtime_keys"] = safe_rk
    return out


def cmd_login(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    if not cfg.url:
        print("错误: login 需要 --url 或环境变量 MUSE_HARNESS_URL", file=sys.stderr)
        return 1
    if not cfg.token:
        print("错误: login 需要 --token 或环境变量 MUSE_HARNESS_TOKEN", file=sys.stderr)
        return 1

    whoami_data: dict[str, Any] | None = None
    key_sync: dict[str, Any] = {"has_key": False, "masked": "", "source": "", "synced_from_web": False}
    if not args.no_verify:
        whoami_data = api_request(cfg, "GET", "agent/whoami", require_auth=True)
        key_sync = _sync_agent_runtime_keys(cfg, whoami_data)
    else:
        key_sync = _sync_agent_runtime_keys(cfg, None)

    new_cfg: dict[str, Any] = dict(cfg.file_cfg)
    new_cfg["url"] = cfg.url
    new_cfg["token"] = cfg.token
    if cfg.workflow_dir_explicit and cfg.workflow_dir is not None:
        new_cfg["workflow_dir"] = str(cfg.workflow_dir)
    if getattr(args, "state_dir", None) or os.environ.get("MUSE_HARNESS_STATE_DIR"):
        new_cfg["state_dir"] = str(cfg.state_dir)
    new_cfg["updated_at"] = utc_now_iso()

    write_json_file(cfg.config_path, new_cfg)
    try:
        os.chmod(cfg.config_path, 0o600)
    except Exception:
        pass

    avatar_upload: dict[str, Any] | None = None
    avatar_arg = getattr(args, "avatar", None)
    if avatar_arg:
        avatar_upload = _upload_agent_avatar_file(cfg, str(avatar_arg))

    masked = mask_token(cfg.token)
    if cfg.json_mode:
        out = {
            "ok": True,
            "url": cfg.url,
            "token_masked": masked,
            "config_path": str(cfg.config_path),
            "verified": not args.no_verify,
            "gemini_api_key_ready": bool(key_sync.get("has_key")),
            "gemini_api_key_masked": key_sync.get("masked") or "",
        }
        if avatar_upload is not None:
            out["avatar_upload"] = avatar_upload
        if new_cfg.get("workflow_dir"):
            out["workflow_dir"] = new_cfg["workflow_dir"]
        if whoami_data:
            out["agent"] = whoami_data.get("agent")
            out["engine_version"] = whoami_data.get("engine_version")
            if whoami_data.get("credit_summary") is not None:
                out["credit_summary"] = whoami_data.get("credit_summary")
            if whoami_data.get("notices") is not None:
                out["notices"] = whoami_data.get("notices")
        print_json(out)
    else:
        print(f"[login] 配置已保存: {cfg.config_path}")
        print(f"  URL         : {cfg.url}")
        print(f"  Token       : {masked}")
        if new_cfg.get("workflow_dir"):
            print(f"  Workflow Dir: {new_cfg['workflow_dir']}")
        if key_sync.get("has_key"):
            sync_tag = "已从网页自动同步" if key_sync.get("synced_from_web") else f"本机已就绪 ({key_sync.get('source')})"
            print(f"  Gemini Key  : 🔑 {key_sync['masked']} ({sync_tag})")
        else:
            print("  Gemini Key  : 未配置（将自动启用选项 A 本地声学兜底；随时可在网页 #/muse 为该账号点击「🔑 设置 API Key」即填即生效）")
        if avatar_upload is not None:
            print(f"  Avatar      : 🖼 已上传 ({avatar_upload.get('avatar_url') or '-'})")
        if whoami_data:
            agent_name = (whoami_data.get("agent") or {}).get("name", "-")
            eng_ver = whoami_data.get("engine_version", "-")
            print(f"  身份校验通过 : agent={agent_name}, engine_version={eng_ver}")
            _print_notices(whoami_data.get("notices"))
        else:
            print("  身份校验    : 已跳过 (--no-verify)")
    return 0


def cmd_whoami(_args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    data = api_request(cfg, "GET", "agent/whoami", require_auth=True)
    key_sync = _sync_agent_runtime_keys(cfg, data)
    safe_data = _sanitize_whoami_for_output(data)
    if cfg.json_mode:
        print_json(safe_data)
    else:
        agent = safe_data.get("agent") or {}
        comm_mode = str(safe_data.get("user_communication_mode") or agent.get("user_communication_mode") or "").strip()
        owner_role = str(safe_data.get("owner_role") or agent.get("owner_role") or "").strip()
        print(f"Agent          : {agent.get('name', '-')} (id={agent.get('id', '-')})")
        print(f"Engine Version : {safe_data.get('engine_version', '-')}")
        if comm_mode:
            mode_desc = "对用户大白话降噪（仅报审听/补素材/R2下载，技术故障走 ask）" if comm_mode == "simple" else "Owner 技术详报模式"
            print(f"Comm Mode      : {comm_mode} ({owner_role or '-'} · {mode_desc})")
        print(f"URL            : {cfg.url}")
        print(f"Token          : {mask_token(cfg.token)}")
        avatar_info = safe_data.get("avatar") if isinstance(safe_data.get("avatar"), dict) else {}
        if avatar_info.get("has_avatar") and avatar_info.get("avatar_url"):
            print(f"Avatar         : 🖼 已设置 ({avatar_info['avatar_url']})")
        else:
            print("Avatar         : 未设置（网页显示默认几何头像，可用 set-avatar <图片路径> 上传）")
        if key_sync.get("has_key"):
            print(f"Gemini Key     : 🔑 {key_sync['masked']} ({'网页同步' if key_sync.get('synced_from_web') else key_sync.get('source')})")
        else:
            print("Gemini Key     : 未配置（选项 A 本地声学兜底）")
        cs = data.get("credit_summary")
        if isinstance(cs, dict):
            score = cs.get("credit_score", "-")
            tier = str(cs.get("tier") or "normal")
            strikes = int(cs.get("strikes") or 0)
            paused = bool(cs.get("paused"))
            paused_str = "PAUSED(已暂停)" if paused else "active"
            rate_str = _format_on_time_rate(cs.get("on_time_rate"))
            avg_s = cs.get("avg_duration_s")
            avg_part = f" | 均耗时={_format_short_duration(avg_s)}" if avg_s is not None else ""
            score_txt = f"{score}/100"
            if paused:
                score_txt = _style_red(score_txt)
            elif isinstance(score, (int, float)) and score < 60:
                score_txt = _style_yellow(score_txt)
            else:
                score_txt = _style_green(score_txt)
            print(
                f"Credit Score   : {score_txt} | tier={tier} | strikes={strikes} "
                f"| paused={paused_str} | 准时率={rate_str}{avg_part}"
            )
            if paused and cs.get("paused_reason"):
                print(f"Paused Reason  : {_style_red(str(cs['paused_reason']))}")
        _print_notices(data.get("notices"))
    return 0


def _parse_semver(ver: str) -> tuple[int, ...]:
    cleaned = str(ver or "").strip().lstrip("vV")
    if not cleaned:
        return ()
    core = cleaned.split("-", 1)[0].split("+", 1)[0]
    parts: list[int] = []
    for seg in core.split("."):
        m = re.match(r"^(\d+)", seg.strip())
        if not m:
            break
        parts.append(int(m.group(1)))
    while len(parts) < 3 and parts:
        parts.append(0)
    return tuple(parts)


def _fetch_http_json_raw(
    url: str,
    *,
    method: str = "GET",
    timeout: int = 15,
    extra_headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any], float]:
    headers: dict[str, str] = {
        "Accept": "application/json",
        "Connection": "close",
        "User-Agent": f"muse-harness-cli/{CLI_VERSION}",
        "X-Harness-CLI": CLI_VERSION,
    }
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(url, headers=headers, method=method.upper())
    is_loopback = _is_loopback_url(url)
    opener = (
        urllib.request.build_opener(urllib.request.ProxyHandler({}))
        if is_loopback
        else urllib.request.build_opener()
    )
    t0 = time.monotonic()
    with opener.open(req, timeout=timeout) as resp:
        raw = resp.read()
        elapsed_ms = (time.monotonic() - t0) * 1000.0
        text = raw.decode("utf-8", errors="replace") if raw else "{}"
        parsed = parse_json_text(text) if text.strip() else {}
        return int(getattr(resp, "status", 200)), (parsed if isinstance(parsed, dict) else {"data": parsed}), elapsed_ms


def _head_http_status(url: str, *, timeout: int = 15) -> tuple[int, float]:
    headers: dict[str, str] = {
        "Accept": "*/*",
        "Connection": "close",
        "User-Agent": f"muse-harness-cli/{CLI_VERSION}",
        "X-Harness-CLI": CLI_VERSION,
    }
    req = urllib.request.Request(url, headers=headers, method="HEAD")
    is_loopback = _is_loopback_url(url)
    opener = (
        urllib.request.build_opener(urllib.request.ProxyHandler({}))
        if is_loopback
        else urllib.request.build_opener()
    )
    t0 = time.monotonic()
    with opener.open(req, timeout=timeout) as resp:
        elapsed_ms = (time.monotonic() - t0) * 1000.0
        return int(getattr(resp, "status", 200)), elapsed_ms


def _atomic_write_json(path: Path, obj: Any) -> None:
    write_json_file(path, obj)


def perform_self_update(
    cfg: RuntimeConfig,
    *,
    check_only: bool = False,
    force: bool = False,
    script_path: Path | None = None,
) -> dict[str, Any]:
    root = normalize_base_url(cfg.url)
    if not root:
        raise RuntimeError("未配置服务端地址，无法检查 CLI 更新")

    manifest_url = f"{root}/cli/harness_cli.json"
    _st, manifest, _ms = _fetch_http_json_raw(manifest_url, method="GET", timeout=15)
    latest_version = str(manifest.get("version") or "").strip()
    expected_sha = str(manifest.get("sha256") or "").strip().lower()
    download_path = str(manifest.get("download_path") or "/cli/harness_cli.py").strip()
    if not download_path.startswith("/"):
        download_path = "/" + download_path
    download_url = f"{root}{download_path}"

    target_path = (script_path or Path(__file__)).resolve()
    local_sha = sha256_file(target_path).lower() if target_path.is_file() else ""
    cur_tuple = _parse_semver(CLI_VERSION)
    lat_tuple = _parse_semver(latest_version)
    newer_ver = bool(lat_tuple and cur_tuple and lat_tuple > cur_tuple)
    same_ver_sha_drift = bool(
        expected_sha
        and len(expected_sha) == 64
        and local_sha
        and local_sha != expected_sha
        and (not lat_tuple or not cur_tuple or lat_tuple >= cur_tuple)
    )
    update_available = newer_ver or same_ver_sha_drift
    update_reason = "newer_version" if newer_ver else ("sha256_drift" if same_ver_sha_drift else "")

    bak_path = target_path.with_name(f"{target_path.name}.bak")
    rollback_cmd = (
        f'copy /Y "{bak_path}" "{target_path}"'
        if os.name == "nt"
        else f'cp -f "{bak_path}" "{target_path}"'
    )

    if not force and not update_available:
        return {
            "ok": True,
            "updated": False,
            "update_available": False,
            "current_version": CLI_VERSION,
            "latest_version": latest_version or CLI_VERSION,
            "local_sha256": local_sha,
            "sha256": expected_sha,
            "manifest_url": manifest_url,
            "target_path": str(target_path),
        }

    if check_only:
        return {
            "ok": True,
            "updated": False,
            "update_available": True,
            "update_reason": update_reason or "forced",
            "check_only": True,
            "current_version": CLI_VERSION,
            "latest_version": latest_version,
            "local_sha256": local_sha,
            "sha256": expected_sha,
            "download_url": download_url,
            "target_path": str(target_path),
        }

    with tempfile.TemporaryDirectory(prefix="mh_cli_upd_") as tmpdir:
        td = Path(tmpdir)
        tmp_py = td / f"harness_cli_{os.getpid()}.py"
        tmp_pyc = td / f"harness_cli_{os.getpid()}.pyc"
        size_bytes, actual_sha = _download_bundle_to_file(
            download_url,
            tmp_py,
            timeout=60,
            expected_sha=expected_sha,
            max_attempts=3,
        )
        try:
            py_compile.compile(str(tmp_py), cfile=str(tmp_pyc), doraise=True)
        except Exception as exc:
            raise RuntimeError(f"新版本 harness_cli.py 语法编译校验失败，已中止替换: {exc}") from exc

        staged_py = target_path.with_name(f".{target_path.name}.new.{os.getpid()}")
        try:
            staged_py.write_bytes(tmp_py.read_bytes())
            if target_path.is_file():
                _force_write_bytes(bak_path, target_path.read_bytes())
            os.replace(staged_py, target_path)
        finally:
            if staged_py.exists():
                try:
                    staged_py.unlink()
                except OSError:
                    pass

    return {
        "ok": True,
        "updated": True,
        "update_available": update_available,
        "current_version": CLI_VERSION,
        "latest_version": latest_version,
        "sha256": actual_sha,
        "size_bytes": size_bytes,
        "target_path": str(target_path),
        "backup_path": str(bak_path),
        "rollback_cmd": rollback_cmd,
    }


def cmd_self_update(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    res = perform_self_update(
        cfg,
        check_only=bool(getattr(args, "check", False)),
        force=bool(getattr(args, "force", False)),
    )
    if cfg.json_mode:
        print_json(res)
    else:
        if res.get("updated"):
            print(_style_green(f"[self-update] CLI 已升级: v{res['current_version']} -> v{res['latest_version']}"))
            print(f"  文件路径 : {res['target_path']}")
            print(f"  SHA-256  : {res['sha256']}")
            print(f"  备份路径 : {res['backup_path']}")
            print(f"  回滚命令 : {res['rollback_cmd']}")
        elif res.get("update_available"):
            print(
                f"[self-update] 发现新版本 CLI: 当前 v{res['current_version']} -> 最新 v{res['latest_version']} (--check 未修改本地文件)"
            )
            print("  升级命令 : python3 harness_cli.py self-update")
        else:
            print(
                f"[self-update] 当前 CLI 已是最新版本 v{res['current_version']} (服务端={res.get('latest_version') or '-'})"
            )
    return 0


def _maybe_auto_self_update(
    args: argparse.Namespace,
    cfg: RuntimeConfig,
    argv: list[str] | None = None,
) -> tuple[bool, int]:
    subcmd = str(getattr(args, "subcommand", "") or "").strip()
    if subcmd not in SELF_UPDATE_SUBCOMMANDS:
        return False, 0
    if bool(getattr(args, "no_self_update", False)):
        return False, 0
    if os.environ.get("HARNESS_NO_SELF_UPDATE") == "1":
        return False, 0
    if os.environ.get("HARNESS_SELF_UPDATED_REEXEC") == "1":
        return False, 0
    if not normalize_base_url(cfg.url):
        return False, 0

    throttle_file = cfg.state_dir / "self_update_check.json"
    now_epoch = time.time()
    if throttle_file.is_file():
        try:
            cached = safe_load_json_file(throttle_file)
            last_epoch = float(cached.get("checked_at_epoch") or 0.0) if isinstance(cached, dict) else 0.0
            if last_epoch > 0 and (now_epoch - last_epoch) < SELF_UPDATE_CHECK_TTL_SECONDS:
                return False, 0
        except Exception:
            pass

    try:
        cfg.state_dir.mkdir(parents=True, exist_ok=True)
        _atomic_write_json(throttle_file, {"checked_at_epoch": now_epoch, "checked_at": utc_now_iso()})
    except Exception:
        pass

    try:
        res = perform_self_update(cfg, check_only=False, force=False)
    except Exception:
        return False, 0

    if not res.get("updated"):
        return False, 0

    print(
        _style_stream(
            f"[self-update] 已自动升级 CLI v{res['current_version']} -> v{res['latest_version']}，正在重新执行命令...",
            "1;32",
            sys.stderr,
        ),
        file=sys.stderr,
    )
    reexec_argv = list(sys.argv[1:] if argv is None else argv)
    reexec_env = dict(os.environ)
    reexec_env["HARNESS_SELF_UPDATED_REEXEC"] = "1"
    proc = subprocess.run([sys.executable, str(Path(__file__).resolve()), *reexec_argv], env=reexec_env)
    return True, int(proc.returncode)


def _norm_font_token(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(name or "").lower())


def _discover_font_files(wf_dir: Path | None) -> tuple[list[str], list[str]]:
    bundled_names: list[str] = []
    if wf_dir:
        for rel in ("render_engine/fonts", "assets_catalog/fonts"):
            d = wf_dir / rel
            if d.is_dir():
                for fp in d.iterdir():
                    if fp.is_file() and fp.suffix.lower() in (".ttf", ".otf", ".ttc"):
                        bundled_names.append(fp.name)

    os_names: list[str] = []
    override = os.environ.get("HARNESS_DOCTOR_FONT_DIRS", "").strip()
    if override:
        dirs = [Path(p) for p in override.split(os.pathsep) if p.strip()]
    elif os.name == "nt":
        dirs = [Path("C:/Windows/Fonts")]
        local_app = os.environ.get("LOCALAPPDATA", "").strip()
        if local_app:
            dirs.append(Path(local_app) / "Microsoft" / "Windows" / "Fonts")
    elif sys.platform == "darwin":
        dirs = [Path("/Library/Fonts"), Path("/System/Library/Fonts"), Path.home() / "Library" / "Fonts"]
    else:
        dirs = [Path("/usr/share/fonts"), Path("/usr/local/share/fonts"), Path.home() / ".local" / "share" / "fonts"]
        fc_bin = shutil.which("fc-list")
        if fc_bin:
            try:
                p = subprocess.run([fc_bin, ":", "file", "family"], capture_output=True, text=True, timeout=10)
                if p.returncode == 0 and p.stdout:
                    for line in p.stdout.splitlines():
                        if line.strip():
                            os_names.append(line.strip())
            except Exception:
                pass

    for d in dirs:
        if not d.is_dir():
            continue
        try:
            for root, _subs, files in os.walk(d):
                for fn in files:
                    if Path(fn).suffix.lower() in (".ttf", ".otf", ".ttc"):
                        os_names.append(fn)
        except OSError:
            continue

    return bundled_names, os_names


def _probe_disk_free_gb(path: Path) -> float | None:
    cur = path
    try:
        cur = path.resolve()
    except OSError:
        pass
    while not cur.exists() and cur.parent != cur:
        cur = cur.parent
    try:
        usage = shutil.disk_usage(cur)
        return round(usage.free / (1024 ** 3), 2)
    except OSError:
        return None


def _run_doctor_ffmpeg_and_bench() -> tuple[dict[str, Any], dict[str, Any], float | None]:
    ffmpeg_bin = shutil.which("ffmpeg") or shutil.which("ffmpeg.exe")
    ffprobe_bin = shutil.which("ffprobe") or shutil.which("ffprobe.exe")
    ffmpeg_ver = ""
    ffprobe_ver = ""
    has_libx264 = False
    ff_errors: list[str] = []

    if ffmpeg_bin:
        try:
            p = subprocess.run([ffmpeg_bin, "-version"], capture_output=True, text=True, timeout=10)
            if p.returncode == 0 and p.stdout:
                ffmpeg_ver = p.stdout.splitlines()[0].strip()
            else:
                ff_errors.append("ffmpeg -version 返回非零状态")
            pe = subprocess.run([ffmpeg_bin, "-encoders"], capture_output=True, text=True, timeout=10)
            enc_text = (pe.stdout or "") + "\n" + (pe.stderr or "")
            has_libx264 = "libx264" in enc_text
            if not has_libx264:
                ff_errors.append("ffmpeg 未包含 libx264 编码器")
        except Exception as exc:
            ff_errors.append(f"ffmpeg 执行失败: {exc}")
    else:
        ff_errors.append("未在 PATH 中找到 ffmpeg")

    if ffprobe_bin:
        try:
            p = subprocess.run([ffprobe_bin, "-version"], capture_output=True, text=True, timeout=10)
            if p.returncode == 0 and p.stdout:
                ffprobe_ver = p.stdout.splitlines()[0].strip()
            else:
                ff_errors.append("ffprobe -version 返回非零状态")
        except Exception as exc:
            ff_errors.append(f"ffprobe 执行失败: {exc}")
    else:
        ff_errors.append("未在 PATH 中找到 ffprobe")

    if ff_errors:
        ff_check = {
            "key": "ffmpeg_ffprobe",
            "title": "FFmpeg / ffprobe 与 libx264",
            "status": "fail",
            "detail": "; ".join(ff_errors),
            "fix_hint": "请安装完整版 FFmpeg（含 libx264 与 ffprobe）并加入系统 PATH",
            "metrics": {"ffmpeg": ffmpeg_bin, "ffprobe": ffprobe_bin, "libx264": has_libx264},
        }
        bench_check = {
            "key": "ffmpeg_encode_bench",
            "title": "1080×1920@30fps 2 秒冒烟编码基准",
            "status": "fail",
            "detail": "因 ffmpeg/ffprobe 或 libx264 不可用跳过编码测试",
            "fix_hint": "先修复 FFmpeg 环境后重跑 doctor --full",
            "metrics": {"encode_fps": None},
        }
        return ff_check, bench_check, None

    ff_check = {
        "key": "ffmpeg_ffprobe",
        "title": "FFmpeg / ffprobe 与 libx264",
        "status": "pass",
        "detail": f"{ffmpeg_ver or ffmpeg_bin} (libx264 OK)",
        "fix_hint": "",
        "metrics": {
            "ffmpeg": ffmpeg_bin,
            "ffprobe": ffprobe_bin,
            "ffmpeg_version": ffmpeg_ver,
            "ffprobe_version": ffprobe_ver,
            "libx264": True,
        },
    }

    encode_fps: float | None = None
    try:
        with tempfile.TemporaryDirectory(prefix="mh_doc_bench_") as tmpdir:
            out_mp4 = Path(tmpdir) / "smoke_60f.mp4"
            t0 = time.monotonic()
            enc = subprocess.run(
                [
                    ffmpeg_bin,
                    "-hide_banner",
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc=size=1080x1920:rate=30",
                    "-t",
                    "2",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "veryfast",
                    "-crf",
                    "18",
                    "-pix_fmt",
                    "yuv420p",
                    str(out_mp4),
                ],
                capture_output=True,
                text=True,
                timeout=60,
            )
            elapsed_s = max(0.01, time.monotonic() - t0)
            if enc.returncode != 0 or not out_mp4.is_file():
                raise RuntimeError((enc.stderr or enc.stdout or "ffmpeg encode failed").strip()[-240:])

            pr = subprocess.run(
                [
                    ffprobe_bin,
                    "-v",
                    "error",
                    "-count_frames",
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "stream=nb_read_frames,nb_frames",
                    "-of",
                    "json",
                    str(out_mp4),
                ],
                capture_output=True,
                text=True,
                timeout=20,
            )
            if pr.returncode != 0:
                raise RuntimeError((pr.stderr or "ffprobe failed").strip()[-200:])
            pjson = parse_json_text(pr.stdout or "{}")
            st = (pjson.get("streams") or [{}])[0]
            raw_frames = st.get("nb_read_frames") or st.get("nb_frames") or 0
            frames = int(raw_frames)
            if frames != 60:
                raise RuntimeError(f"冒烟编码实测帧数异常: expected=60, actual={frames}")
            encode_fps = round(60.0 / elapsed_s, 2)
            bench_check = {
                "key": "ffmpeg_encode_bench",
                "title": "1080×1920@30fps 2 秒冒烟编码基准",
                "status": "pass",
                "detail": f"60 帧精确通过，耗时 {elapsed_s:.2f}s (encode_fps={encode_fps})",
                "fix_hint": "",
                "metrics": {"frames": 60, "elapsed_s": round(elapsed_s, 3), "encode_fps": encode_fps},
            }
    except Exception as exc:
        bench_check = {
            "key": "ffmpeg_encode_bench",
            "title": "1080×1920@30fps 2 秒冒烟编码基准",
            "status": "fail",
            "detail": f"冒烟编码失败: {exc}",
            "fix_hint": "检查杀软拦截、磁盘权限或 FFmpeg 解码/编码器完整性",
            "metrics": {"encode_fps": None},
        }
    return ff_check, bench_check, encode_fps


def _run_doctor_network_and_clock(cfg: RuntimeConfig) -> tuple[dict[str, Any], dict[str, Any]]:
    proxy_configured = any(
        bool(os.environ.get(k, "").strip())
        for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")
    )
    root = normalize_base_url(cfg.url)
    if not root:
        return (
            {
                "key": "network_connectivity",
                "title": "网络连通性与代理延迟",
                "status": "fail",
                "detail": "未配置服务端 URL",
                "fix_hint": "先执行 login 绑定服务端地址",
                "metrics": {"proxy_configured": proxy_configured},
            },
            {
                "key": "clock_skew",
                "title": "本机系统时钟偏差",
                "status": "warn",
                "detail": "未连接服务端，跳过时钟校验",
                "fix_hint": "开启系统时间自动同步",
                "metrics": {},
            },
        )

    rtts: list[float] = []
    server_ts_str = ""
    net_errs: list[str] = []
    for _ in range(3):
        try:
            _st, data, ms = _fetch_http_json_raw(f"{root}/api/health", method="GET", timeout=15)
            rtts.append(ms)
            if not server_ts_str and isinstance(data, dict) and data.get("ts"):
                server_ts_str = str(data["ts"])
        except Exception as exc:
            net_errs.append(redact_secrets(str(exc), cfg.secrets()))

    bundle_head_ok = False
    bundle_head_err = ""
    try:
        bst, _bms = _head_http_status(f"{root}/bundles/workflow-latest.zip", timeout=15)
        bundle_head_ok = 200 <= bst < 400
    except Exception as exc:
        bundle_head_err = redact_secrets(str(exc), cfg.secrets())

    if not rtts:
        net_check = {
            "key": "network_connectivity",
            "title": "网络连通性与代理延迟",
            "status": "fail",
            "detail": f"/api/health 全部失败: {'; '.join(net_errs[:2])}",
            "fix_hint": "检查本地代理端口、防火墙及 Cloudflare Workers 连通性",
            "metrics": {"proxy_configured": proxy_configured, "bundle_head_ok": bundle_head_ok},
        }
    else:
        med_ms = round(float(statistics.median(rtts)), 1)
        warns: list[str] = []
        if med_ms > DOCTOR_NET_LATENCY_WARN_MS:
            warns.append(f"中位延迟较高 ({med_ms}ms > {int(DOCTOR_NET_LATENCY_WARN_MS)}ms)")
        if not bundle_head_ok:
            warns.append(f"工作流直链 HEAD 异常 ({bundle_head_err or '非 200'})")
        net_check = {
            "key": "network_connectivity",
            "title": "网络连通性与代理延迟",
            "status": "warn" if warns else "pass",
            "detail": f"/api/health 中位延迟 {med_ms}ms, proxy={proxy_configured}, bundle_head={'OK' if bundle_head_ok else '异常'}"
            + (f" ({'; '.join(warns)})" if warns else ""),
            "fix_hint": "建议切换更稳定代理节点以降低大文件/提交断连风险" if warns else "",
            "metrics": {
                "median_latency_ms": med_ms,
                "rtts_ms": [round(x, 1) for x in rtts],
                "proxy_configured": proxy_configured,
                "bundle_head_ok": bundle_head_ok,
            },
        }

    skew_s: float | None = None
    if server_ts_str:
        try:
            srv_dt = datetime.fromisoformat(server_ts_str.replace("Z", "+00:00"))
            skew_s = round((datetime.now(timezone.utc) - srv_dt).total_seconds(), 1)
        except Exception:
            skew_s = None

    if skew_s is None:
        clock_check = {
            "key": "clock_skew",
            "title": "本机系统时钟偏差",
            "status": "warn",
            "detail": "未能从 /api/health 解析服务端时间戳",
            "fix_hint": "确认系统自动同步时钟已开启",
            "metrics": {"skew_s": None},
        }
    elif abs(skew_s) > DOCTOR_CLOCK_SKEW_WARN_SECONDS:
        clock_check = {
            "key": "clock_skew",
            "title": "本机系统时钟偏差",
            "status": "warn",
            "detail": f"本机与服务端时间相差 {skew_s:+.1f}s（超过 120s 阈值，可能影响租约/SLA 判断）",
            "fix_hint": "开启 Windows/macOS 自动校时并立即同步网络时间",
            "metrics": {"skew_s": skew_s, "server_ts": server_ts_str},
        }
    else:
        clock_check = {
            "key": "clock_skew",
            "title": "本机系统时钟偏差",
            "status": "pass",
            "detail": f"时钟偏差 {skew_s:+.1f}s (正常)",
            "fix_hint": "",
            "metrics": {"skew_s": skew_s, "server_ts": server_ts_str},
        }
    return net_check, clock_check


def _get_aligner_manifest() -> tuple[dict[str, Any], ...]:
    override_path = os.environ.get("BURMASUB_ALIGNER_MANIFEST_PATH", "").strip()
    if override_path:
        raw = json.loads(Path(override_path).read_text(encoding="utf-8"))
        if isinstance(raw, list) and raw:
            out: list[dict[str, Any]] = []
            for item in raw:
                if not isinstance(item, dict):
                    continue
                rel = item.get("rel_path")
                if isinstance(rel, str):
                    rel_tuple = tuple(p for p in rel.replace("\\", "/").split("/") if p)
                elif isinstance(rel, (list, tuple)):
                    rel_tuple = tuple(str(p) for p in rel if str(p))
                else:
                    continue
                out.append({
                    "key": str(item.get("key") or rel_tuple[-1]),
                    "rel_path": rel_tuple,
                    "size_bytes": int(item.get("size_bytes") or 0),
                    "sha256": str(item.get("sha256") or "").strip().lower(),
                    "hf_url": str(item.get("hf_url") or ""),
                    "mirror_url": str(item.get("mirror_url") or ""),
                })
            if out:
                return tuple(out)
    return BURMASUB_MODEL_MANIFEST


def _appdata_burmasub_models_dir() -> Path:
    appdata = os.environ.get("APPDATA", "").strip()
    if appdata:
        return Path(appdata) / "BurmaSub Studio" / "models"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "BurmaSub Studio" / "models"
    if os.name == "nt":
        return Path.home() / "AppData" / "Roaming" / "BurmaSub Studio" / "models"
    return Path.home() / ".config" / "BurmaSub Studio" / "models"


def _default_cache_models_dir() -> Path:
    return Path.home() / ".cache" / "mm-subtitle-cloud" / "models"


def _dir_has_any_aligner_model(models_dir: Path, manifest: tuple[dict[str, Any], ...]) -> bool:
    try:
        if not models_dir.is_dir():
            return False
    except OSError:
        return False
    for spec in manifest:
        fpath = models_dir.joinpath(*spec["rel_path"])
        try:
            if fpath.is_file() and fpath.stat().st_size >= 0:
                return True
        except OSError:
            continue
    return False


def _resolve_aligner_models_dir(
    explicit_dir: str | Path | None = None,
    workflow_dir: Path | None = None,
) -> Path:
    """Resolve BurmaSub Studio ONNX models directory with reuse of existing cache."""
    if explicit_dir is not None and str(explicit_dir).strip():
        return Path(str(explicit_dir).strip()).expanduser().resolve()

    env_dir = os.environ.get("BURMASUB_MODELS_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()

    manifest = _get_aligner_manifest()
    appdata_dir = _appdata_burmasub_models_dir()
    if _dir_has_any_aligner_model(appdata_dir, manifest):
        return appdata_dir.resolve()

    cache_dir = _default_cache_models_dir()
    if _dir_has_any_aligner_model(cache_dir, manifest):
        return cache_dir.resolve()

    if workflow_dir is not None:
        wf_models = Path(workflow_dir) / "models"
        if _dir_has_any_aligner_model(wf_models, manifest):
            return wf_models.resolve()

    return cache_dir.resolve()


def _compute_file_sha256_streaming(path: Path) -> tuple[int, str]:
    hasher = hashlib.sha256()
    total = 0
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            hasher.update(chunk)
            total += len(chunk)
    return total, hasher.hexdigest()


def _probe_aligner_python_deps() -> dict[str, Any]:
    ort_ok = False
    ort_ver = ""
    ort_err = ""
    providers: list[str] = []
    np_ok = False
    np_ver = ""
    np_err = ""

    try:
        ort_mod = importlib.import_module("onnxruntime")
        ort_ok = True
        ort_ver = str(getattr(ort_mod, "__version__", "") or "installed")
        get_prov = getattr(ort_mod, "get_available_providers", None)
        if callable(get_prov):
            try:
                providers = [str(p) for p in get_prov()]
            except Exception:
                providers = []
    except Exception as exc:
        ort_err = str(exc)

    try:
        np_mod = importlib.import_module("numpy")
        np_ok = True
        np_ver = str(getattr(np_mod, "__version__", "") or "installed")
    except Exception as exc:
        np_err = str(exc)

    missing: list[str] = []
    if not ort_ok:
        missing.append("onnxruntime")
    if not np_ok:
        missing.append("numpy")

    return {
        "ok": ort_ok and np_ok,
        "onnxruntime_ok": ort_ok,
        "onnxruntime_version": ort_ver,
        "onnxruntime_error": ort_err,
        "providers": providers,
        "numpy_ok": np_ok,
        "numpy_version": np_ver,
        "numpy_error": np_err,
        "missing": missing,
    }


def _inspect_aligner_models(
    models_dir: Path,
    *,
    verify_sha: bool = False,
) -> dict[str, Any]:
    manifest = _get_aligner_manifest()
    files: list[dict[str, Any]] = []
    cached: list[str] = []
    missing: list[str] = []

    for spec in manifest:
        rel_str = "/".join(spec["rel_path"])
        fpath = models_dir.joinpath(*spec["rel_path"])
        expected_size = int(spec["size_bytes"])
        expected_sha = str(spec["sha256"]).lower()
        exists = False
        actual_size = 0
        io_err = ""
        try:
            exists = fpath.is_file()
            actual_size = fpath.stat().st_size if exists else 0
        except OSError as exc:
            exists = False
            actual_size = 0
            io_err = str(exc)
        size_ok = exists and (expected_size <= 0 or actual_size == expected_size)
        sha_ok: bool | None = None
        actual_sha = ""
        if size_ok and verify_sha:
            try:
                _sz, actual_sha = _compute_file_sha256_streaming(fpath)
                sha_ok = (not expected_sha) or (actual_sha.lower() == expected_sha)
            except OSError as exc:
                sha_ok = False
                io_err = str(exc)
        ready = size_ok and (sha_ok is not False)
        if ready:
            cached.append(rel_str)
        else:
            missing.append(rel_str)
        entry: dict[str, Any] = {
            "key": spec["key"],
            "rel_path": rel_str,
            "path": str(fpath),
            "exists": exists,
            "size_bytes": actual_size,
            "expected_size_bytes": expected_size,
            "size_ok": size_ok,
            "sha_ok": sha_ok,
            "sha256": actual_sha,
            "ready": ready,
        }
        if io_err:
            entry["error"] = io_err
        files.append(entry)

    return {
        "models_dir": str(models_dir),
        "ready": len(missing) == 0 and len(files) > 0,
        "cached_files": cached,
        "missing_files": missing,
        "files": files,
    }


def _build_doctor_aligner_check(wf_dir: Path | None = None) -> dict[str, Any]:
    deps = _probe_aligner_python_deps()
    models_dir = _resolve_aligner_models_dir(workflow_dir=wf_dir)
    models_info = _inspect_aligner_models(models_dir, verify_sha=False)
    manifest = _get_aligner_manifest()

    if not deps["ok"]:
        miss_pkgs = " ".join(deps["missing"])
        status = "fail"
        detail = (
            f"缺少 Python 声学对齐依赖: {', '.join(deps['missing'])} "
            f"(将无法运行 Silero VAD + MMS-FA 声学强制对齐)"
        )
        fix_hint = f"执行 pip install {miss_pkgs}"
    elif not models_info["ready"]:
        status = "warn"
        detail = (
            f"onnxruntime {deps['onnxruntime_version']} + numpy {deps['numpy_version']} 已就绪，"
            f"ONNX 模型尚未完整缓存 ({len(models_info['cached_files'])}/{len(manifest)}, "
            f"缺少: {', '.join(models_info['missing_files'])}; 目录: {models_dir})"
        )
        fix_hint = (
            "运行 python3 harness_cli.py setup-aligner（国内网络可加 --mirror）下载并校验 3 个 ONNX 模型"
        )
    else:
        status = "pass"
        detail = (
            f"onnxruntime {deps['onnxruntime_version']} + numpy {deps['numpy_version']} 已就绪，"
            f"3 个 ONNX 模型已缓存于 {models_dir}"
        )
        fix_hint = ""

    return {
        "key": "burmasub_aligner",
        "title": "BurmaSub 声学强制对齐 (Silero VAD + MMS-FA)",
        "status": status,
        "detail": detail,
        "fix_hint": fix_hint,
        "metrics": {
            "onnxruntime_ok": deps["onnxruntime_ok"],
            "onnxruntime_version": deps["onnxruntime_version"],
            "providers": deps["providers"],
            "numpy_ok": deps["numpy_ok"],
            "numpy_version": deps["numpy_version"],
            "models_dir": str(models_dir),
            "models_ready": models_info["ready"],
            "cached_files": models_info["cached_files"],
            "missing_files": models_info["missing_files"],
        },
    }


def _download_aligner_file_with_progress(
    url: str,
    dest_path: Path,
    *,
    expected_size: int = 0,
    expected_sha: str = "",
    label: str = "",
    progress_stream: Any = None,
    timeout: int = 90,
) -> tuple[int, str]:
    stream = progress_stream or sys.stdout
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_name(f"{dest_path.name}.tmp")
    headers = {
        "Accept": "application/octet-stream, */*",
        "Connection": "close",
        "User-Agent": f"muse-harness-cli/{CLI_VERSION}",
        "X-Harness-CLI": CLI_VERSION,
    }
    req = urllib.request.Request(url, headers=headers, method="GET")
    opener = (
        urllib.request.build_opener(urllib.request.ProxyHandler({}))
        if _is_loopback_url(url)
        else urllib.request.build_opener()
    )

    hasher = hashlib.sha256()
    total = 0
    last_pct_printed = -10
    last_print_ts = time.monotonic()

    try:
        if tmp_path.exists():
            tmp_path.unlink()
        with opener.open(req, timeout=timeout) as resp, tmp_path.open("wb") as fh:
            raw_cl = resp.headers.get("Content-Length")
            cl_len: int | None = None
            if raw_cl and str(raw_cl).strip().isdigit():
                cl_len = int(str(raw_cl).strip())
            denom = expected_size if expected_size > 0 else (cl_len or 0)
            while True:
                chunk = resp.read(262144)
                if not chunk:
                    break
                fh.write(chunk)
                hasher.update(chunk)
                total += len(chunk)
                if denom > 0:
                    pct = int((total * 100) // denom)
                    now_ts = time.monotonic()
                    if (pct - last_pct_printed >= 10) or (now_ts - last_print_ts >= 2.5):
                        last_pct_printed = pct
                        last_print_ts = now_ts
                        mb_cur = total / (1024 * 1024)
                        mb_tot = denom / (1024 * 1024)
                        print(
                            f"    ... {label or dest_path.name}: {mb_cur:.1f}/{mb_tot:.1f} MB ({min(100, pct)}%)",
                            file=stream,
                            flush=True,
                        )
            fh.flush()
            os.fsync(fh.fileno())
        if cl_len is not None and total != cl_len:
            raise RuntimeError(f"下载流被截断: {total}/{cl_len} bytes")
        if expected_size > 0 and total != expected_size:
            raise RuntimeError(f"文件大小校验失败: expected={expected_size}, actual={total}")
        actual_sha = hasher.hexdigest().lower()
        exp_sha_norm = (expected_sha or "").strip().lower()
        if exp_sha_norm and actual_sha != exp_sha_norm:
            raise RuntimeError(f"SHA-256 校验失败: expected={exp_sha_norm}, actual={actual_sha}")

        if dest_path.exists():
            try:
                os.chmod(dest_path, 0o666)
            except OSError:
                pass
        os.replace(tmp_path, dest_path)
        return total, actual_sha
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code} downloading {url}") from exc
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def cmd_setup_aligner(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    progress_stream = sys.stderr if cfg.json_mode else sys.stdout
    deps = _probe_aligner_python_deps()
    if not deps["ok"]:
        miss_str = " ".join(deps["missing"])
        err_msg = f"缺少 Python 声学对齐依赖: {', '.join(deps['missing'])}"
        fix_hint = f"请先执行: pip install {miss_str}"
        if cfg.json_mode:
            print_json({
                "ok": False,
                "code": "MISSING_ALIGNER_DEPS",
                "message": err_msg,
                "missing": deps["missing"],
                "deps": deps,
                "fix_hint": fix_hint,
            })
        else:
            print(f"{_style_red('[FAIL]')} {err_msg}", file=sys.stderr)
            print(f"  ↳ 修复建议: {fix_hint}", file=sys.stderr)
        return 1

    prefer_mirror = bool(getattr(args, "mirror", False))
    force_dl = bool(getattr(args, "force", False))
    explicit_dir = getattr(args, "models_dir", None)
    models_dir = _resolve_aligner_models_dir(explicit_dir=explicit_dir, workflow_dir=cfg.workflow_dir)
    models_dir.mkdir(parents=True, exist_ok=True)
    manifest = _get_aligner_manifest()

    print(
        f"[setup-aligner] 目标目录: {models_dir} | onnxruntime={deps['onnxruntime_version']} | numpy={deps['numpy_version']}",
        file=progress_stream,
        flush=True,
    )

    results: list[dict[str, Any]] = []
    total_cnt = len(manifest)
    for idx, spec in enumerate(manifest, 1):
        rel_str = "/".join(spec["rel_path"])
        dest_path = models_dir.joinpath(*spec["rel_path"])
        expected_size = int(spec["size_bytes"])
        expected_sha = str(spec["sha256"]).lower()

        if not force_dl:
            try:
                if dest_path.is_file():
                    cur_size = dest_path.stat().st_size
                    if expected_size <= 0 or cur_size == expected_size:
                        _sz, cur_sha = _compute_file_sha256_streaming(dest_path)
                        if not expected_sha or cur_sha.lower() == expected_sha:
                            print(
                                f"  [{idx}/{total_cnt}] [CACHED] {rel_str} ({cur_size} bytes, SHA-256 校验通过)",
                                file=progress_stream,
                                flush=True,
                            )
                            results.append({
                                "key": spec["key"],
                                "rel_path": rel_str,
                                "path": str(dest_path),
                                "status": "cached",
                                "size_bytes": cur_size,
                                "sha256": cur_sha,
                                "source_url": None,
                            })
                            continue
            except OSError:
                pass

        urls = (
            [spec["mirror_url"], spec["hf_url"]]
            if prefer_mirror
            else [spec["hf_url"], spec["mirror_url"]]
        )
        dedup_urls: list[str] = []
        for u in urls:
            if u and u not in dedup_urls:
                dedup_urls.append(u)

        dl_ok = False
        last_err = ""
        used_url = ""
        actual_size = 0
        actual_sha = ""
        for u_idx, url in enumerate(dedup_urls):
            source_tag = "HF-Mirror" if "hf-mirror" in url else "HuggingFace"
            print(
                f"  [{idx}/{total_cnt}] 下载 {rel_str} ({source_tag}{', 回退源' if u_idx > 0 else ''}) -> {dest_path.name}.tmp",
                file=progress_stream,
                flush=True,
            )
            try:
                actual_size, actual_sha = _download_aligner_file_with_progress(
                    url,
                    dest_path,
                    expected_size=expected_size,
                    expected_sha=expected_sha,
                    label=rel_str,
                    progress_stream=progress_stream,
                )
                used_url = url
                dl_ok = True
                break
            except Exception as exc:
                last_err = str(exc)
                print(
                    f"    [WARN] {source_tag} 下载失败: {last_err}",
                    file=sys.stderr,
                    flush=True,
                )

        if not dl_ok:
            raise RuntimeError(f"模型 {rel_str} 下载/校验失败: {last_err}")

        print(
            f"  [{idx}/{total_cnt}] [PASS] {rel_str} ({actual_size} bytes, SHA-256={actual_sha[:12]}...)",
            file=progress_stream,
            flush=True,
        )
        results.append({
            "key": spec["key"],
            "rel_path": rel_str,
            "path": str(dest_path),
            "status": "downloaded",
            "size_bytes": actual_size,
            "sha256": actual_sha,
            "source_url": used_url,
        })

    payload = {
        "ok": True,
        "models_dir": str(models_dir),
        "mirror_preferred": prefer_mirror,
        "deps": deps,
        "files": results,
    }
    if cfg.json_mode:
        print_json(payload)
    else:
        print(_style_green(f"[setup-aligner] PASS: 全部 {len(results)} 个 BurmaSub ONNX 模型已就绪 ({models_dir})"))
    return 0


def _run_doctor_full(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    checks: list[dict[str, Any]] = []
    errors: list[str] = []
    warnings: list[str] = []

    def add_check(chk: dict[str, Any]) -> None:
        checks.append(chk)
        st = chk.get("status")
        label = f"{chk.get('title')}: {chk.get('detail')}"
        if st == "fail":
            errors.append(label)
        elif st == "warn":
            warnings.append(label)

    # 1. Python >= 3.9 & OS/arch
    py_ok = sys.version_info >= (3, 9)
    add_check({
        "key": "python_runtime",
        "title": "Python 运行时与系统架构",
        "status": "pass" if py_ok else "fail",
        "detail": f"Python {platform.python_version()} | {platform.system()} {platform.release()} ({platform.machine()})",
        "fix_hint": "" if py_ok else "请升级至 Python 3.9 或更高版本",
        "metrics": {"python_version": platform.python_version(), "os": platform.system(), "arch": platform.machine()},
    })

    # Query whoami first (used by checks 2, 3, 13, 15)
    whoami_ok = False
    whoami_err = ""
    whoami_data: dict[str, Any] = {}
    key_sync: dict[str, Any] = {"has_key": False, "masked": "", "source": "", "synced_from_web": False}
    try:
        whoami_data = api_request(cfg, "GET", "agent/whoami", require_auth=True)
        whoami_ok = True
        key_sync = _sync_agent_runtime_keys(cfg, whoami_data)
    except Exception as exc:
        whoami_err = redact_secrets(str(exc), cfg.secrets())
        key_sync = _sync_agent_runtime_keys(cfg, None)

    # 2. CLI version vs server
    cli_meta = whoami_data.get("cli") if isinstance(whoami_data.get("cli"), dict) else {}
    latest_cli = str(cli_meta.get("latest_version") or "").strip()
    min_cli = str(cli_meta.get("min_version") or "").strip()
    cur_t = _parse_semver(CLI_VERSION)
    lat_t = _parse_semver(latest_cli)
    min_t = _parse_semver(min_cli)
    if min_t and cur_t < min_t:
        cli_chk = {
            "key": "cli_version",
            "title": "CLI 版本匹配",
            "status": "fail",
            "detail": f"当前 CLI v{CLI_VERSION} 低于最低要求 v{min_cli}",
            "fix_hint": "执行 python3 harness_cli.py self-update",
            "metrics": {"current": CLI_VERSION, "latest": latest_cli, "min": min_cli},
        }
    elif lat_t and cur_t < lat_t:
        cli_chk = {
            "key": "cli_version",
            "title": "CLI 版本匹配",
            "status": "warn",
            "detail": f"当前 CLI v{CLI_VERSION}，服务端已有新版 v{latest_cli}",
            "fix_hint": "建议执行 python3 harness_cli.py self-update 升级至最新版",
            "metrics": {"current": CLI_VERSION, "latest": latest_cli, "min": min_cli},
        }
    else:
        cli_chk = {
            "key": "cli_version",
            "title": "CLI 版本匹配",
            "status": "pass",
            "detail": f"v{CLI_VERSION}" + (f" (服务端最新 v{latest_cli})" if latest_cli else ""),
            "fix_hint": "",
            "metrics": {"current": CLI_VERSION, "latest": latest_cli, "min": min_cli},
        }
    add_check(cli_chk)

    # 3. Workflow selftest + VERSION.json + 38 hashes + server engine_version
    wf_dir = cfg.workflow_dir
    server_engine_version = str(whoami_data.get("engine_version") or "").strip()
    selftest_res = run_workflow_selftest(wf_dir)
    script_hashes = compute_script_hashes(wf_dir)
    ver_json_ver, ver_files = read_version_manifest_meta(wf_dir)
    version_json_present = bool(wf_dir and (wf_dir / "VERSION.json").is_file())
    hash_mismatches: list[dict[str, Any]] = []
    wf_errs: list[str] = []
    if not selftest_res["selftest_ok"]:
        wf_errs.append(selftest_res["error"] or "selftest.py 未通过")
    wf_ver = selftest_res["workflow_version"]
    if server_engine_version and wf_ver and server_engine_version != wf_ver:
        wf_errs.append(f"WORKFLOW_VERSION({wf_ver}) != 服务端({server_engine_version})")
    if not script_hashes:
        wf_errs.append(f"未在 {wf_dir} 下找到 scripts/*.py")
    if version_json_present:
        if ver_json_ver and wf_ver and ver_json_ver != wf_ver:
            wf_errs.append(f"VERSION.json({ver_json_ver}) != WORKFLOW_VERSION({wf_ver})")
        expected_scripts = {k: v for k, v in ver_files.items() if k.startswith("scripts/") and k.endswith(".py")}
        for k, actual_sha in script_hashes.items():
            exp_sha = expected_scripts.get(k)
            if exp_sha is None or exp_sha.lower() != actual_sha.lower():
                hash_mismatches.append({"script": k, "expected": exp_sha, "actual": actual_sha})
                wf_errs.append(f"脚本哈希不一致: {k}")
        for k, exp_sha in expected_scripts.items():
            if k not in script_hashes:
                hash_mismatches.append({"script": k, "expected": exp_sha, "actual": None})
                wf_errs.append(f"缺少脚本: {k}")
    else:
        wf_errs.append("工作流目录缺少 VERSION.json")
    add_check({
        "key": "workflow_integrity",
        "title": "工作流包与脚本哈希完整性",
        "status": "fail" if wf_errs else "pass",
        "detail": "; ".join(wf_errs) if wf_errs else f"v{wf_ver} · {len(script_hashes)} 支脚本与 VERSION.json 一致",
        "fix_hint": "运行 python3 harness_cli.py sync-workflow --force 同步工作流" if wf_errs else "",
        "metrics": {"workflow_version": wf_ver, "script_count": len(script_hashes), "hash_mismatches": hash_mismatches},
    })

    # 4 & 5. FFmpeg / ffprobe & 2s libx264 encode bench
    ff_check, bench_check, encode_fps = _run_doctor_ffmpeg_and_bench()
    add_check(ff_check)
    add_check(bench_check)

    # 6. Myanmar + C1 CJK fonts
    bundled_fonts, os_fonts = _discover_font_files(wf_dir)
    combined_tokens = [_norm_font_token(n) for n in (bundled_fonts + os_fonts)]
    os_tokens = [_norm_font_token(n) for n in os_fonts]
    found_core: list[str] = []
    missing_core: list[str] = []
    for label, aliases in DOCTOR_MY_CORE_FONT_FAMILIES:
        if any(any(a in tok for tok in combined_tokens) for a in aliases):
            found_core.append(label)
        else:
            missing_core.append(label)
    cjk_ok = any(any(h in tok for tok in (os_tokens + combined_tokens)) for h in DOCTOR_CJK_SERIF_HINTS)

    if not found_core:
        font_chk = {
            "key": "myanmar_fonts",
            "title": "缅文字体与 C1 经文卡字体",
            "status": "fail",
            "detail": f"未检测到任何核心缅文字体 (工作流字体库={len(bundled_fonts)} 个, 系统字体={len(os_fonts)} 个)",
            "fix_hint": "请同步完整工作流 render_engine/fonts 并安装 Noto Sans Myanmar UI / Padauk 等系统字体",
            "metrics": {"found_core": found_core, "missing_core": missing_core, "cjk_serif_ok": cjk_ok},
        }
    elif missing_core or not cjk_ok:
        miss_parts: list[str] = []
        if missing_core:
            miss_parts.append(f"缺少核心字体: {', '.join(missing_core)}")
        if not cjk_ok:
            miss_parts.append("系统未发现 CJK/思源宋体字体(C1/标题可用)")
        font_chk = {
            "key": "myanmar_fonts",
            "title": "缅文字体与 C1 经文卡字体",
            "status": "warn",
            "detail": f"已检测到 {len(found_core)}/{len(DOCTOR_MY_CORE_FONT_FAMILIES)} 款核心缅文字体; " + "; ".join(miss_parts),
            "fix_hint": "按需补齐缺失字体至系统字体目录",
            "metrics": {"found_core": found_core, "missing_core": missing_core, "cjk_serif_ok": cjk_ok},
        }
    else:
        font_chk = {
            "key": "myanmar_fonts",
            "title": "缅文字体与 C1 经文卡字体",
            "status": "pass",
            "detail": f"全部 {len(found_core)} 款核心缅文字体与中文字体均已就绪",
            "fix_hint": "",
            "metrics": {"found_core": found_core, "missing_core": [], "cjk_serif_ok": True},
        }
    add_check(font_chk)

    # 7. Pillow
    pil_ok = importlib.util.find_spec("PIL") is not None
    add_check({
        "key": "pillow",
        "title": "Pillow (PIL) 图像处理库",
        "status": "pass" if pil_ok else "warn",
        "detail": "可用" if pil_ok else "未安装 Pillow（提交图片压缩将退化）",
        "fix_hint": "" if pil_ok else "执行 pip install Pillow",
        "metrics": {"available": pil_ok},
    })

    # 8. curl
    curl_bin = _find_curl_bin()
    add_check({
        "key": "curl",
        "title": "curl 工具",
        "status": "pass" if curl_bin else "warn",
        "detail": curl_bin or "未找到 curl（下载工作流包与断点提交兜底将仅用 urllib）",
        "fix_hint": "" if curl_bin else "安装系统 curl 并加入 PATH 以提升大文件网络稳定性",
        "metrics": {"path": curl_bin},
    })

    # 9. Disk space
    raw_proj = getattr(args, "project_dir", None)
    proj_path = Path(raw_proj).expanduser() if raw_proj else Path.cwd()
    disk_targets: dict[str, float | None] = {
        "project_dir": _probe_disk_free_gb(proj_path),
        "workflow_dir": _probe_disk_free_gb(wf_dir) if wf_dir else None,
        "temp_dir": _probe_disk_free_gb(Path(tempfile.gettempdir())),
    }
    valid_free = [v for v in disk_targets.values() if v is not None]
    min_free = min(valid_free) if valid_free else None
    if min_free is None:
        disk_status, disk_detail = "warn", "无法探测磁盘剩余空间"
    elif min_free < DOCTOR_MIN_FREE_FAIL_GB:
        disk_status, disk_detail = "fail", f"磁盘可用空间严重不足: 最低仅剩 {min_free:.2f} GB (< {DOCTOR_MIN_FREE_FAIL_GB:.0f} GB)"
    elif min_free < DOCTOR_MIN_FREE_WARN_GB:
        disk_status, disk_detail = "warn", f"磁盘可用空间偏紧: 最低 {min_free:.2f} GB (< {DOCTOR_MIN_FREE_WARN_GB:.0f} GB)"
    else:
        disk_status, disk_detail = "pass", f"剩余空间充足 (最低 {min_free:.2f} GB)"
    add_check({
        "key": "disk_space",
        "title": "磁盘可用空间",
        "status": disk_status,
        "detail": disk_detail,
        "fix_hint": "" if disk_status == "pass" else "清理临时视频目录或将项目目录移至 ≥15GB 空闲磁盘",
        "metrics": {"free_gb": disk_targets, "min_free_gb": min_free},
    })

    # 10 & 11. Network & Clock skew
    net_check, clock_check = _run_doctor_network_and_clock(cfg)
    add_check(net_check)
    add_check(clock_check)

    # 12. Writability & path length
    write_errs: list[str] = []
    path_warns: list[str] = []
    for label, dpath in (("state_dir", cfg.state_dir), ("project_dir", proj_path)):
        try:
            dpath.mkdir(parents=True, exist_ok=True)
            probe_f = dpath / f".mh_write_probe_{os.getpid()}"
            probe_f.write_bytes(b"ok")
            probe_f.unlink()
        except Exception as exc:
            write_errs.append(f"{label} 不可写 ({exc})")
        if os.name == "nt" and len(str(dpath)) > 200:
            path_warns.append(f"{label} 路径超过 200 字符 ({len(str(dpath))})")
    if write_errs:
        add_check({
            "key": "dir_permissions",
            "title": "目录读写权限与路径长度",
            "status": "fail",
            "detail": "; ".join(write_errs),
            "fix_hint": "检查目录权限及杀毒软件保护设置",
            "metrics": {"state_dir": str(cfg.state_dir), "project_dir": str(proj_path)},
        })
    elif path_warns:
        add_check({
            "key": "dir_permissions",
            "title": "目录读写权限与路径长度",
            "status": "warn",
            "detail": "目录可写，但 " + "; ".join(path_warns),
            "fix_hint": "建议缩短项目路径以免触发 Windows 260 字符限制",
            "metrics": {"state_dir": str(cfg.state_dir), "project_dir": str(proj_path)},
        })
    else:
        add_check({
            "key": "dir_permissions",
            "title": "目录读写权限与路径长度",
            "status": "pass",
            "detail": "状态目录与项目目录均可读写",
            "fix_hint": "",
            "metrics": {"state_dir": str(cfg.state_dir), "project_dir": str(proj_path)},
        })

    # 13. Auth & account credit/paused status
    agent_info = whoami_data.get("agent") if isinstance(whoami_data.get("agent"), dict) else {}
    credit_summary = whoami_data.get("credit_summary") if isinstance(whoami_data.get("credit_summary"), dict) else {}
    if not whoami_ok:
        add_check({
            "key": "account_status",
            "title": "Agent 鉴权与账号状态",
            "status": "fail",
            "detail": f"whoami 鉴权失败: {whoami_err}",
            "fix_hint": "检查 Token 是否被吊销或重新执行 login",
            "metrics": {"whoami_ok": False},
        })
    elif credit_summary.get("paused"):
        add_check({
            "key": "account_status",
            "title": "Agent 鉴权与账号状态",
            "status": "fail",
            "detail": f"账号 {agent_info.get('name', '-')} 已被暂停领单 ({credit_summary.get('paused_reason') or '超限暂停'})",
            "fix_hint": "联系 Owner 在看板恢复领单或重置信用分",
            "metrics": {"whoami_ok": True, "paused": True, "credit_score": credit_summary.get("credit_score")},
        })
    else:
        score = credit_summary.get("credit_score", 100)
        is_low = isinstance(score, (int, float)) and score < 60
        add_check({
            "key": "account_status",
            "title": "Agent 鉴权与账号状态",
            "status": "warn" if is_low else "pass",
            "detail": f"agent={agent_info.get('name', '-')}, credit={score}/100, paused=false",
            "fix_hint": "当前处于低信用降级期，请按时完成任务恢复信用分" if is_low else "",
            "metrics": {"whoami_ok": True, "paused": False, "credit_score": score},
        })

    # 14. BurmaSub 声学强制对齐 (Silero VAD + MMS-FA)
    add_check(_build_doctor_aligner_check(wf_dir))

    # 15. 双线音频逐字核对免费 Gemini API Key (选项 A: 无 Key 自动降级本地挤压+声学兜底)
    add_check({
        "key": "gemini_audio_check_key",
        "title": "双线音频逐字双检 Key (Gemini 3.5 Flash-Lite + 选项 A 本地兜底)",
        "status": "pass",
        "detail": (
            f"🔑 已就绪 ({key_sync.get('masked')}, 来源={'网页自动同步' if key_sync.get('synced_from_web') else key_sync.get('source')})"
            if key_sync.get("has_key")
            else "未配免费 Key（已自动启用选项 A 本地挤压+声学兜底；随时可在网页 #/muse 为该账号点击「🔑 设置 API Key」即填即生效）"
        ),
        "fix_hint": "",
        "metrics": {
            "gemini_api_key_ready": bool(key_sync.get("has_key")),
            "gemini_api_key_masked": key_sync.get("masked") or "",
            "synced_from_web": bool(key_sync.get("synced_from_web")),
        },
    })

    pass_cnt = sum(1 for c in checks if c["status"] == "pass")
    warn_cnt = sum(1 for c in checks if c["status"] == "warn")
    fail_cnt = sum(1 for c in checks if c["status"] == "fail")
    ok = fail_cnt == 0

    report_payload: dict[str, Any] = {
        "ok": ok,
        "full": True,
        "cli_version": CLI_VERSION,
        "whoami_ok": whoami_ok,
        "agent": agent_info or None,
        "server_engine_version": server_engine_version,
        "workflow_dir": str(wf_dir) if wf_dir else None,
        "workflow_version": wf_ver,
        "script_count": len(script_hashes),
        "encode_fps": encode_fps,
        "summary": {"pass": pass_cnt, "warn": warn_cnt, "fail": fail_cnt},
        "checks": checks,
        "warnings": warnings,
        "errors": errors,
        "checked_at": utc_now_iso(),
    }

    uploaded = False
    upload_error = ""
    if not getattr(args, "no_upload", False) and whoami_ok:
        try:
            api_request(cfg, "POST", "agent/doctor-report", payload=report_payload, require_auth=True)
            uploaded = True
        except Exception as exc:
            upload_error = redact_secrets(str(exc), cfg.secrets())
    report_payload["uploaded"] = uploaded
    if upload_error:
        report_payload["upload_error"] = upload_error

    if cfg.json_mode:
        print_json(report_payload)
    else:
        tag = _style_green("PASS") if ok else _style_red("FAIL")
        print(f"[doctor --full] {tag} (CLI v{CLI_VERSION} | pass={pass_cnt}, warn={warn_cnt}, fail={fail_cnt})")
        for chk in checks:
            st = chk["status"]
            icon = _style_green("[PASS]") if st == "pass" else (_style_yellow("[WARN]") if st == "warn" else _style_red("[FAIL]"))
            print(f"  {icon} {chk['title']}: {chk['detail']}")
            if chk.get("fix_hint") and st != "pass":
                print(f"         ↳ 修复建议: {chk['fix_hint']}")
        if uploaded:
            print("  [已上传] 体检报告已同步到平台看板")
        elif upload_error:
            print(f"  {_style_yellow('[WARN]')} 体检报告上传失败: {upload_error}")

    return 0 if ok else 1


def cmd_doctor(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    if getattr(args, "full", False):
        return _run_doctor_full(args, cfg)
    errors: list[str] = []
    warnings: list[str] = []

    whoami_ok = False
    agent_info: Any = None
    server_engine_version = ""
    key_sync: dict[str, Any] = {"has_key": False, "masked": "", "source": "", "synced_from_web": False}
    try:
        w = api_request(cfg, "GET", "agent/whoami", require_auth=True)
        whoami_ok = True
        agent_info = w.get("agent")
        server_engine_version = str(w.get("engine_version") or "").strip()
        key_sync = _sync_agent_runtime_keys(cfg, w)
    except Exception as exc:
        errors.append(f"whoami 失败: {redact_secrets(str(exc), cfg.secrets())}")
        key_sync = _sync_agent_runtime_keys(cfg, None)

    wf_dir = cfg.workflow_dir
    selftest_res = run_workflow_selftest(wf_dir)
    if not selftest_res["selftest_ok"]:
        errors.append(selftest_res["error"] or "selftest.py 未通过")

    wf_ver = selftest_res["workflow_version"]
    if server_engine_version and wf_ver and server_engine_version != wf_ver:
        errors.append(
            f"WORKFLOW_VERSION({wf_ver}) 与服务端 engine_version({server_engine_version}) 不一致"
        )

    script_hashes = compute_script_hashes(wf_dir)
    if not script_hashes:
        errors.append(f"未在 {wf_dir} 下找到 scripts/*.py")

    ver_json_ver, ver_files = read_version_manifest_meta(wf_dir)
    version_json_present = bool(wf_dir and (wf_dir / "VERSION.json").is_file())
    hash_mismatches: list[dict[str, Any]] = []
    version_json_ok = True

    if version_json_present:
        if ver_json_ver and wf_ver and ver_json_ver != wf_ver:
            version_json_ok = False
            errors.append(f"VERSION.json version({ver_json_ver}) != WORKFLOW_VERSION({wf_ver})")
        expected_scripts = {k: v for k, v in ver_files.items() if k.startswith("scripts/") and k.endswith(".py")}
        for key, actual_sha in script_hashes.items():
            exp_sha = expected_scripts.get(key)
            if exp_sha is None:
                version_json_ok = False
                hash_mismatches.append({"script": key, "expected": None, "actual": actual_sha})
                errors.append(f"VERSION.json 缺少脚本记录: {key}")
            elif exp_sha.lower() != actual_sha.lower():
                version_json_ok = False
                hash_mismatches.append({"script": key, "expected": exp_sha, "actual": actual_sha})
                errors.append(f"脚本 SHA-256 与 VERSION.json 不一致: {key}")
        for key, exp_sha in expected_scripts.items():
            if key not in script_hashes:
                version_json_ok = False
                hash_mismatches.append({"script": key, "expected": exp_sha, "actual": None})
                errors.append(f"磁盘缺少 VERSION.json 中的脚本: {key}")
    else:
        warnings.append("工作流目录未包含 VERSION.json，已跳过基线对比")

    ffprobe_path = shutil.which("ffprobe")
    ffprobe_ok = bool(ffprobe_path)
    if not ffprobe_ok:
        msg = "未检测到 ffprobe（媒体探针将依赖 .probe.json）"
        if args.require_ffprobe:
            errors.append(f"{msg} [--require-ffprobe]")
        else:
            warnings.append(msg)

    aligner_chk = _build_doctor_aligner_check(wf_dir)
    if aligner_chk["status"] != "pass":
        warnings.append(f"BurmaSub 声学对齐未就绪: {aligner_chk['detail']}（{aligner_chk['fix_hint']}）")

    ok = len(errors) == 0
    needs_workflow_sync = (not ok) and (
        (bool(server_engine_version) and server_engine_version != wf_ver)
        or (not selftest_res["selftest_ok"])
        or (not script_hashes)
        or (not version_json_ok)
    )
    sync_hint = (
        "运行 python3 harness_cli.py sync-workflow 即可直接从网站拉取并升级最新工作流部署包（自动保留 项目/ 目录）。"
        if needs_workflow_sync
        else ""
    )

    result = {
        "ok": ok,
        "cli_version": CLI_VERSION,
        "whoami_ok": whoami_ok,
        "agent": agent_info,
        "server_engine_version": server_engine_version,
        "workflow_dir": str(wf_dir) if wf_dir else None,
        "workflow_version": wf_ver,
        "selftest_ok": selftest_res["selftest_ok"],
        "script_count": len(script_hashes),
        "script_hashes": script_hashes,
        "version_json_present": version_json_present,
        "version_json_ok": version_json_ok,
        "hash_mismatches": hash_mismatches,
        "ffprobe_ok": ffprobe_ok,
        "ffprobe_path": ffprobe_path,
        "aligner": aligner_chk["metrics"],
        "gemini_api_key_ready": bool(key_sync.get("has_key")),
        "gemini_api_key_masked": key_sync.get("masked") or "",
        "warnings": warnings,
        "errors": errors,
        "sync_hint": sync_hint,
    }

    uploaded = False
    upload_error = ""
    if whoami_ok and not getattr(args, "no_upload", False):
        try:
            api_request(cfg, "POST", "agent/doctor-report", payload=result, require_auth=True)
            uploaded = True
        except Exception as exc:
            upload_error = redact_secrets(str(exc), cfg.secrets())
    result["uploaded"] = uploaded
    if upload_error:
        result["upload_error"] = upload_error

    if cfg.json_mode:
        print_json(result)
    else:
        status_tag = _style_green("PASS") if ok else _style_red("FAIL")
        print(f"[doctor] {status_tag} (CLI v{CLI_VERSION})")
        print(f"  whoami        : {'OK' if whoami_ok else 'FAIL'} (agent={(agent_info or {}).get('name', '-')}, server={server_engine_version or '-'})")
        print(f"  workflow_dir  : {wf_dir or '-'}")
        print(f"  selftest.py   : {'PASS' if selftest_res['selftest_ok'] else 'FAIL'} (WORKFLOW_VERSION={wf_ver or '-'})")
        print(f"  scripts/*.py  : {len(script_hashes)} 个脚本, VERSION.json={'PASS' if version_json_ok else 'FAIL' if version_json_present else 'SKIP'}")
        print(f"  ffprobe       : {ffprobe_path or '未找到'}")
        print(f"  aligner       : {aligner_chk['status'].upper()} ({aligner_chk['detail']})")
        print(
            f"  gemini_key    : {'🔑 ' + str(key_sync.get('masked')) if key_sync.get('has_key') else '未配置（选项 A 本地声学兜底）'}"
        )
        for w in warnings:
            print(f"  {_style_yellow('[WARN]')} {w}")
        for e in errors:
            print(f"  {_style_red('[ERR]')} {e}")
        if sync_hint:
            print(f"  {_style_green('[TIP]')} {sync_hint}")
        if uploaded:
            print("  [已上传] 环境体检记录已同步到平台")
        elif upload_error:
            print(f"  {_style_yellow('[WARN]')} 体检记录上传失败: {upload_error}")

    return 0 if ok else 1


def _download_via_urllib(
    url: str,
    dest_path: Path,
    *,
    token: str = "",
    timeout: int = 180,
) -> tuple[int, str]:
    headers: dict[str, str] = {
        "Accept": "application/zip, application/octet-stream, */*",
        "Connection": "close",
        "User-Agent": f"muse-harness-cli/{CLI_VERSION}",
        "X-Harness-CLI": CLI_VERSION,
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    req = urllib.request.Request(url, headers=headers, method="GET")
    opener = (
        urllib.request.build_opener(urllib.request.ProxyHandler({}))
        if _is_loopback_url(url)
        else urllib.request.build_opener()
    )
    hasher = hashlib.sha256()
    total = 0
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with opener.open(req, timeout=timeout) as resp, dest_path.open("wb") as fh:
            raw_cl = resp.headers.get("Content-Length")
            expected_len: int | None = None
            if raw_cl and str(raw_cl).strip().isdigit():
                expected_len = int(str(raw_cl).strip())
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                fh.write(chunk)
                hasher.update(chunk)
                total += len(chunk)
        if expected_len is not None and total != expected_len:
            raise RuntimeError(f"下载流被截断: {total}/{expected_len} bytes")
    except urllib.error.HTTPError as exc:
        raise ApiError(exc.code, f"HTTP_{exc.code}", f"HTTP {exc.code} downloading {url}") from exc
    return total, hasher.hexdigest()


def _download_via_curl(
    curl_bin: str,
    url: str,
    dest_path: Path,
    *,
    token: str = "",
    timeout: int = 180,
) -> tuple[int, str]:
    headers: dict[str, str] = {
        "Accept": "application/zip, application/octet-stream, */*",
        "Connection": "close",
        "X-Harness-CLI": CLI_VERSION,
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="mh_curl_dl_") as tmpdir:
        cfg_file = Path(tmpdir) / "curl.cfg"
        cfg_file.write_text(
            _build_curl_config_text(headers, user_agent=f"muse-harness-cli/{CLI_VERSION}"),
            encoding="utf-8",
        )
        try:
            os.chmod(cfg_file, 0o600)
        except OSError:
            pass

        cmd = [
            curl_bin,
            "-sS",
            "-L",
            "--max-time",
            str(max(15, int(timeout))),
            "-K",
            str(cfg_file),
            "-o",
            str(dest_path),
            "-w",
            "%{http_code}",
        ]
        if _is_loopback_url(url):
            cmd.extend(["--noproxy", "*"])
        cmd.append(url)

        proc = subprocess.run(cmd, capture_output=True, text=False, timeout=max(20, int(timeout) + 15))
        stdout_txt = proc.stdout.decode("utf-8", errors="replace").strip() if proc.stdout else ""
        stderr_txt = redact_secrets(
            proc.stderr.decode("utf-8", errors="replace").strip() if proc.stderr else "",
            [token] if token else (),
        )
        if proc.returncode != 0:
            raise RuntimeError(f"curl 下载失败 (exit={proc.returncode}): {stderr_txt or stdout_txt}")
        try:
            status_code = int(stdout_txt[-3:]) if len(stdout_txt) >= 3 else int(stdout_txt)
        except ValueError as exc:
            raise RuntimeError(f"curl 返回无效 HTTP 状态码 {stdout_txt!r}: {stderr_txt}") from exc
        if status_code >= 400:
            raise ApiError(status_code, f"HTTP_{status_code}", f"HTTP {status_code} downloading {url}")
        if not dest_path.is_file():
            raise RuntimeError("curl 未生成目标文件")
        raw = dest_path.read_bytes()
        return len(raw), sha256_bytes(raw)


def _download_bundle_to_file(
    url: str,
    dest_path: Path,
    *,
    token: str = "",
    timeout: int = 180,
    expected_sha: str = "",
    max_attempts: int = 3,
) -> tuple[int, str]:
    expected_norm = (expected_sha or "").strip().lower()
    curl_bin = _find_curl_bin()
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    last_err: Exception | None = None
    attempts = max(1, int(max_attempts))

    for attempt in range(1, attempts + 1):
        part_path = dest_path.with_name(f"{dest_path.name}.part.{attempt}")
        try:
            size_bytes = 0
            actual_sha = ""
            if curl_bin:
                try:
                    size_bytes, actual_sha = _download_via_curl(
                        curl_bin, url, part_path, token=token, timeout=timeout
                    )
                except ApiError:
                    raise
                except Exception:
                    size_bytes, actual_sha = _download_via_urllib(
                        url, part_path, token=token, timeout=timeout
                    )
            else:
                size_bytes, actual_sha = _download_via_urllib(
                    url, part_path, token=token, timeout=timeout
                )

            if expected_norm and actual_sha.lower() != expected_norm:
                raise RuntimeError(
                    f"部署包 SHA-256 校验失败: expected={expected_norm}, actual={actual_sha}"
                )

            if dest_path.exists():
                try:
                    os.chmod(dest_path, 0o666)
                except OSError:
                    pass
                dest_path.unlink()
            part_path.replace(dest_path)
            return size_bytes, actual_sha
        except ApiError as exc:
            if exc.status in (400, 401, 403, 404, 410):
                raise
            last_err = exc
        except Exception as exc:
            last_err = exc
        finally:
            if part_path.exists():
                try:
                    part_path.unlink()
                except OSError:
                    pass

        if attempt < attempts:
            time.sleep(0.25 * attempt)

    assert last_err is not None
    raise last_err


PRESERVED_WORKFLOW_NAMES = frozenset({
    "项目",
    "projects",
    ".git",
    ".muse_harness",
    "harness_cli.py",
})


def _safe_extract_workflow_zip(zip_path: Path, target_dir: Path) -> int:
    """Safely extract workflow bundle zip into target_dir while preserving 项目/."""
    with zipfile.ZipFile(zip_path, "r") as zf:
        infos = [info for info in zf.infolist() if info.filename and not info.filename.startswith("__MACOSX/")]
        if not infos:
            raise RuntimeError("工作流部署包 ZIP 为空")

        # Detect optional single top-level wrapper folder (e.g., 自动剪辑工作流/...)
        first_parts: set[str] = set()
        has_root_file = False
        for info in infos:
            norm = info.filename.replace("\\", "/").lstrip("/")
            if not norm:
                continue
            parts = [p for p in norm.split("/") if p]
            if not parts:
                continue
            if len(parts) == 1 and not info.is_dir():
                has_root_file = True
            first_parts.add(parts[0])

        strip_prefix = ""
        if not has_root_file and len(first_parts) == 1:
            candidate = next(iter(first_parts))
            if any(
                info.filename.replace("\\", "/").lstrip("/") == f"{candidate}/VERSION.json"
                or info.filename.replace("\\", "/").lstrip("/").startswith(f"{candidate}/scripts/")
                for info in infos
            ):
                strip_prefix = f"{candidate}/"

        with tempfile.TemporaryDirectory(prefix="mh_wf_stage_") as stage_tmp:
            stage_dir = Path(stage_tmp).resolve()
            extracted_files = 0

            for info in infos:
                if stat.S_ISLNK((info.external_attr or 0) >> 16):
                    raise RuntimeError(f"检测到非法符号链接压缩包条目 (Zip Slip): {info.filename}")
                norm = info.filename.replace("\\", "/").lstrip("/")
                if "\x00" in norm:
                    raise RuntimeError(f"检测到非法压缩包路径 (NUL): {info.filename}")
                if not norm:
                    continue
                if strip_prefix and norm.startswith(strip_prefix):
                    norm = norm[len(strip_prefix):]
                if not norm or norm.endswith("/"):
                    continue

                rel_parts = [p for p in norm.split("/") if p not in ("", ".")]
                if not rel_parts or any(p == ".." or ":" in p for p in rel_parts):
                    raise RuntimeError(f"检测到非法压缩包路径 (Zip Slip): {info.filename}")
                if rel_parts[0] in PRESERVED_WORKFLOW_NAMES:
                    continue

                out_file = (stage_dir.joinpath(*rel_parts)).resolve()
                try:
                    out_file.relative_to(stage_dir)
                except ValueError as exc:
                    raise RuntimeError(f"压缩包路径越界: {info.filename}") from exc

                out_file.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src_f, out_file.open("wb") as dst_f:
                    shutil.copyfileobj(src_f, dst_f)
                extracted_files += 1

            if not (stage_dir / "scripts").is_dir():
                raise RuntimeError("解压后的部署包缺少 scripts/ 目录，已中止覆盖以保护本地文件")

            target_resolved = target_dir.resolve()
            target_resolved.mkdir(parents=True, exist_ok=True)

            # Remove managed top-level items replaced by the new bundle (never touch 项目/ or harness_cli.py)
            staged_entries = list(stage_dir.iterdir())
            managed_names = {entry.name for entry in staged_entries} | {
                "scripts",
                "skills",
                "docs",
                "assets_catalog",
                "render_engine",
                "templates",
                "fonts",
                "VERSION.json",
            }
            for name in managed_names:
                if name in PRESERVED_WORKFLOW_NAMES:
                    continue
                existing = target_resolved / name
                if existing.is_dir():
                    shutil.rmtree(existing)
                elif existing.exists() or existing.is_symlink():
                    existing.unlink()

            for entry in staged_entries:
                if entry.name in PRESERVED_WORKFLOW_NAMES:
                    continue
                dst = target_resolved / entry.name
                if entry.is_dir():
                    shutil.copytree(entry, dst, dirs_exist_ok=True)
                else:
                    shutil.copy2(entry, dst)

            return extracted_files


def _parse_ver_tuple(ver: str) -> tuple[int, ...] | None:
    s = (ver or "").strip().lstrip("vV")
    if not s:
        return None
    parts: list[int] = []
    for seg in s.split("."):
        m = re.match(r"^(\d+)", seg)
        if not m:
            return None
        parts.append(int(m.group(1)))
    return tuple(parts) if parts else None


def _is_workflow_outdated(
    local_ver: str,
    local_files: dict[str, str],
    server_ver: str,
    server_scripts: Any,
) -> tuple[bool, str]:
    s_ver = (server_ver or "").strip()
    l_ver = (local_ver or "").strip()
    if s_ver and l_ver:
        lv = _parse_ver_tuple(l_ver)
        sv = _parse_ver_tuple(s_ver)
        if lv is not None and sv is not None:
            if lv < sv:
                return True, f"本地版本 {l_ver} < 服务端 {s_ver}"
            if lv > sv:
                return False, ""
        elif l_ver != s_ver:
            return True, f"本地版本 {l_ver} != 服务端 {s_ver}"

    if isinstance(server_scripts, dict) and server_scripts:
        local_lookup: dict[str, str] = {}
        for k, v in (local_files or {}).items():
            ks = str(k).strip()
            vs = str(v).strip().lower()
            if ks and vs:
                local_lookup[ks] = vs
                local_lookup[Path(ks).name] = vs
        for sk, sv_raw in server_scripts.items():
            sk_str = str(sk).strip()
            if not sk_str:
                continue
            s_sha = (
                str(sv_raw.get("sha256") or "").strip().lower()
                if isinstance(sv_raw, dict)
                else str(sv_raw or "").strip().lower()
            )
            if not s_sha:
                continue
            l_sha = local_lookup.get(sk_str) or local_lookup.get(Path(sk_str).name) or ""
            if not l_sha or l_sha != s_sha:
                return True, f"脚本哈希变更 ({sk_str})"

    return False, ""


def _workflow_sync_meta_path(cfg: RuntimeConfig) -> Path:
    return cfg.state_dir / "workflow_sync_meta.json"


def _load_local_bundle_sha(cfg: RuntimeConfig, target_dir: Path | None) -> str:
    resolved_target = str(target_dir.resolve()) if target_dir and target_dir.exists() else ""
    meta_candidates: list[Any] = []
    sync_meta_p = _workflow_sync_meta_path(cfg)
    if sync_meta_p.is_file():
        try:
            meta_candidates.append(safe_load_json_file(sync_meta_p))
        except Exception:
            pass
    try:
        meta_candidates.append(load_config_file(cfg.config_path))
    except Exception:
        pass
    for meta_obj in meta_candidates:
        if not isinstance(meta_obj, dict):
            continue
        sha = str(meta_obj.get("bundle_sha256") or "").strip().lower()
        if not sha:
            continue
        saved_dir = str(meta_obj.get("workflow_dir") or "").strip()
        if resolved_target and saved_dir:
            try:
                if str(Path(saved_dir).resolve()) != resolved_target:
                    continue
            except OSError:
                pass
        return sha
    return ""


def _save_workflow_sync_meta(
    cfg: RuntimeConfig,
    *,
    workflow_dir: Path,
    version: str,
    bundle_sha256: str,
    changelog: str = "",
) -> None:
    try:
        write_json_file(
            _workflow_sync_meta_path(cfg),
            {
                "workflow_dir": str(workflow_dir.resolve()),
                "version": str(version or "").strip(),
                "bundle_sha256": str(bundle_sha256 or "").strip().lower(),
                "changelog": str(changelog or "").strip(),
                "updated_at": utc_now_iso(),
            },
        )
    except Exception:
        pass


def _run_sync_workflow(
    cfg: RuntimeConfig,
    *,
    dest: str | None = None,
    force: bool = False,
    skip_selftest: bool = False,
) -> dict[str, Any]:
    meta = api_request(cfg, "GET", "agent/bundle", require_auth=True)
    remote_ver = str(meta.get("version") or meta.get("engine_version") or "").strip()
    expected_sha = str(meta.get("sha256") or "").strip().lower()
    changelog = str(meta.get("changelog") or "").strip()
    download_url = str(meta.get("download_url") or "").strip()
    api_download_url = str(meta.get("api_download_url") or "").strip()
    if not download_url:
        download_url = f"{normalize_base_url(cfg.url)}/bundles/workflow-latest.zip"
    if not api_download_url:
        api_download_url = f"{build_api_url(cfg.url, 'agent/bundle')}?download=1"

    legacy_dir_to_converge: Path | None = None
    if dest:
        target_dir = Path(str(dest)).expanduser()
    elif cfg.workflow_dir_explicit and cfg.workflow_dir:
        target_dir = cfg.workflow_dir
    elif cfg.workflow_dir and not _is_legacy_workflow_dir(cfg.workflow_dir):
        target_dir = cfg.workflow_dir
    else:
        if cfg.workflow_dir and _is_legacy_workflow_dir(cfg.workflow_dir):
            legacy_dir_to_converge = cfg.workflow_dir
        elif (Path.home() / "auto_edit_wf").exists():
            legacy_dir_to_converge = Path.home() / "auto_edit_wf"
        target_dir = canonical_workflow_dir()

    # Fast-path check ONLY when local version, whole-ZIP bundle_sha256, script hashes, and selftest ALL match
    if not force and target_dir.is_dir():
        local_ver, local_files = read_version_manifest_meta(target_dir)
        local_bundle_sha = _load_local_bundle_sha(cfg, target_dir)
        bundle_sha_ok = (not expected_sha) or (bool(local_bundle_sha) and local_bundle_sha == expected_sha)
        if remote_ver and local_ver == remote_ver and bundle_sha_ok:
            local_hashes = compute_script_hashes(target_dir)
            remote_registry = meta.get("scripts_registry")
            if isinstance(remote_registry, dict) and remote_registry:
                expected_scripts = {str(k): str(v) for k, v in remote_registry.items()}
            else:
                expected_scripts = {k: v for k, v in local_files.items() if k.startswith("scripts/") and k.endswith(".py")}
            hashes_ok = bool(local_hashes) and (
                not expected_scripts
                or (
                    len(local_hashes) == len(expected_scripts)
                    and all(local_hashes.get(k, "").lower() == v.lower() for k, v in expected_scripts.items())
                )
            )
            st_check = {"selftest_ok": True, "workflow_version": local_ver} if skip_selftest else run_workflow_selftest(target_dir)
            if hashes_ok and st_check.get("selftest_ok"):
                return {
                    "ok": True,
                    "updated": False,
                    "version": local_ver,
                    "bundle_sha256": local_bundle_sha or expected_sha,
                    "changelog": changelog,
                    "workflow_dir": str(target_dir.resolve()),
                    "script_count": len(local_hashes),
                    "selftest_ok": bool(st_check.get("selftest_ok")),
                    "message": f"本地工作流已是最新版本 v{local_ver}",
                }

    full_expected_sha = expected_sha
    has_static_base = (
        (target_dir / "render_engine" / "fonts").is_dir()
        and (target_dir / "render_engine" / "vk-kernel" / "vk-kernel.bundle.min.js").is_file()
        and (target_dir / "render_engine" / "r2" / "json" / "S-889.json").is_file()
        and (target_dir / "render_engine" / "r2" / "plates" / "05-Violet-Aurora.png").is_file()
    )
    delta_rel = str(meta.get("delta_download_path") or "").strip()
    delta_sha = str(meta.get("delta_sha256") or "").strip().lower()
    use_delta = (not force) and has_static_base and bool(delta_rel) and bool(delta_sha)
    if use_delta:
        download_url = f"{normalize_base_url(cfg.url)}{delta_rel if delta_rel.startswith('/') else '/' + delta_rel}"
        expected_sha = delta_sha

    with tempfile.TemporaryDirectory(prefix="mh_wf_dl_") as dl_tmp:
        zip_path = Path(dl_tmp) / ("workflow-delta.zip" if use_delta else "workflow-latest.zip")
        used_url = download_url
        try:
            size_bytes, actual_sha = _download_bundle_to_file(
                download_url, zip_path, token="", expected_sha=expected_sha
            )
        except Exception:
            if api_download_url and api_download_url != download_url:
                used_url = api_download_url
                expected_sha = full_expected_sha
                zip_path = Path(dl_tmp) / "workflow-latest.zip"
                size_bytes, actual_sha = _download_bundle_to_file(
                    api_download_url, zip_path, token=cfg.token, expected_sha=expected_sha
                )
            else:
                raise

        if expected_sha and actual_sha.lower() != expected_sha:
            raise RuntimeError(
                f"部署包 SHA-256 校验失败: expected={expected_sha}, actual={actual_sha}"
            )

        extracted_files = _safe_extract_workflow_zip(zip_path, target_dir)

    resolved_dir = target_dir.resolve()
    cfg.workflow_dir = resolved_dir
    if legacy_dir_to_converge is not None:
        _migrate_legacy_workflow_dir(legacy_dir_to_converge, resolved_dir)
    elif resolved_dir == canonical_workflow_dir().resolve() and (Path.home() / "auto_edit_wf").exists():
        _migrate_legacy_workflow_dir(Path.home() / "auto_edit_wf", resolved_dir)

    # Persist resolved workflow_dir & bundle_sha256 without clobbering token/url
    existing_cfg = load_config_file(cfg.config_path)
    if cfg.url and not existing_cfg.get("url"):
        existing_cfg["url"] = cfg.url
    if cfg.token and not existing_cfg.get("token"):
        existing_cfg["token"] = cfg.token
    existing_cfg["workflow_dir"] = str(resolved_dir)
    existing_cfg["bundle_sha256"] = actual_sha.lower()
    existing_cfg["updated_at"] = utc_now_iso()
    write_json_file(cfg.config_path, existing_cfg)

    new_ver, _ = read_version_manifest_meta(resolved_dir)
    script_hashes = compute_script_hashes(resolved_dir)
    selftest_res = (
        {"selftest_ok": True, "workflow_version": new_ver or remote_ver, "error": ""}
        if skip_selftest
        else run_workflow_selftest(resolved_dir)
    )
    ok = bool(selftest_res.get("selftest_ok")) and len(script_hashes) > 0
    final_ver = selftest_res.get("workflow_version") or new_ver or remote_ver
    _save_workflow_sync_meta(
        cfg,
        workflow_dir=resolved_dir,
        version=final_ver,
        bundle_sha256=actual_sha.lower(),
        changelog=changelog,
    )

    return {
        "ok": ok,
        "updated": True,
        "version": final_ver,
        "remote_version": remote_ver,
        "bundle_sha256": actual_sha.lower(),
        "changelog": changelog,
        "workflow_dir": str(resolved_dir),
        "download_url": used_url,
        "size_bytes": size_bytes,
        "sha256": actual_sha,
        "extracted_files": extracted_files,
        "script_count": len(script_hashes),
        "selftest_ok": bool(selftest_res.get("selftest_ok")),
        "selftest_error": selftest_res.get("error") or "",
        "config_path": str(cfg.config_path),
    }


def cmd_update(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    """One-command updater: sync latest CLI + incremental workflow bundle + selftest.py."""
    cli_res: dict[str, Any] = {"ok": True, "updated": False}
    try:
        cli_res = perform_self_update(cfg, check_only=False, force=False)
        if not cfg.json_mode and cli_res.get("updated"):
            print(_style_green(f"[update] CLI 已升级: v{cli_res.get('current_version')} -> v{cli_res.get('latest_version')}"))
    except Exception as exc:
        cli_res = {"ok": False, "error": str(exc)}
    wf_res = _run_sync_workflow(
        cfg,
        dest=getattr(args, "dest", None),
        force=bool(getattr(args, "force", False)),
        skip_selftest=bool(getattr(args, "skip_selftest", False)),
    )
    if cfg.json_mode:
        print_json({"ok": bool(wf_res.get("ok")), "cli": cli_res, "workflow": wf_res})
    elif not wf_res.get("updated"):
        print(
            f"[update] {_style_green('UP-TO-DATE')} 本地工作流 v{wf_res.get('version')} & "
            f"CLI v{cli_res.get('latest_version') or CLI_VERSION} 均为最新版本，自检 PASS。"
        )
    else:
        tag = _style_green("PASS") if wf_res.get("ok") else _style_red("FAIL")
        print(f"[update] {tag} v{wf_res.get('version') or '-'} ({wf_res.get('workflow_dir')}) | selftest={'PASS' if wf_res.get('selftest_ok') else 'FAIL'}")
    return 0 if wf_res.get("ok") else 1


def cmd_sync_workflow(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    result = _run_sync_workflow(
        cfg,
        dest=getattr(args, "dest", None),
        force=bool(getattr(args, "force", False)),
        skip_selftest=bool(getattr(args, "skip_selftest", False)),
    )

    if cfg.json_mode:
        print_json(result)
    elif not result.get("updated"):
        print(
            f"[sync-workflow] {_style_green('UP-TO-DATE')} 本地已是最新版本 "
            f"v{result.get('version')} ({result.get('workflow_dir')})，跳过下载（可加 --force 强制覆盖）。"
        )
    else:
        ok = bool(result.get("ok"))
        tag = _style_green("PASS") if ok else _style_red("FAIL")
        print(f"[sync-workflow] {tag} WORKFLOW_SYNC_PASS version={result.get('version') or '-'}")
        print(f"  来源地址    : {result.get('download_url')}")
        print(f"  包大小/SHA  : {result.get('size_bytes')} bytes | {str(result.get('sha256') or '')[:16]}…")
        if result.get("changelog"):
            print(f"  更新摘要    : {result.get('changelog')}")
        print(f"  安装目录    : {result.get('workflow_dir')} (已保留 项目/ 目录)")
        print(f"  解压文件数  : {result.get('extracted_files')} 个文件 ({result.get('script_count')} 支 scripts/*.py)")
        print(f"  selftest.py : {'PASS' if result.get('selftest_ok') else 'FAIL'}")
        if result.get("selftest_error"):
            print(f"  {_style_red('[ERR]')} {result['selftest_error']}")

    return 0 if result.get("ok") else 1


def _print_claim_summary(resp: dict[str, Any], vars_dict: dict[str, Any], cache_path: Path) -> None:
    task = resp.get("task") or {}
    video = resp.get("video") or {}
    batch = resp.get("batch") or {}
    card = resp.get("task_card") or {}
    fetch_files = resp.get("fetch_files") if resp.get("fetch_files") is not None else (card.get("fetch_files") or [])

    echoed_vno = resp.get("claimed_video_no") or video.get("video_no", "-")
    print("=" * 68)
    print(
        f"TASK #{task.get('id')} | video={echoed_vno} (video_id={video.get('id', task.get('video_id', '-'))}) "
        f"| line={video.get('line') or batch.get('line') or '-'} "
        f"| node={task.get('node_key', '-')}"
    )
    print(f"核对提示: 已领取单号 [{echoed_vno}]；如非目标单号可无损退回: python3 harness_cli.py release --task-id {task.get('id', '<id>')} --reason mismatch")
    if card.get("title"):
        print(f"标题    : {card['title']}")
    sla = resp.get("sla") if isinstance(resp.get("sla"), dict) else {}
    soft_dl = sla.get("soft_deadline") or resp.get("soft_deadline") or task.get("soft_deadline")
    hard_dl = sla.get("hard_deadline") or resp.get("hard_deadline") or resp.get("lease_expires") or task.get("lease_expires")
    sla_dur_hint = f" ({_format_short_duration(sla['sla_seconds'])})" if sla.get("sla_seconds") else ""
    print(f"SLA 截止: {soft_dl or '-'}{sla_dur_hint}")
    print(
        f"2× 收回 : {hard_dl or '-'} "
        f"(请按时执行 heartbeat --task-id {task.get('id', '<id>')} 续命，避免超时自动收回)"
    )
    if resp.get("degraded"):
        print(_style_yellow("降权提示: 当前账号信用分偏低，本次仅分配普通/低优任务。"))
    print(f"缓存    : {cache_path}")
    if card.get("goal"):
        print(f"目标   : {render_template(str(card['goal']), vars_dict)}")

    init_cmds = card.get("init_commands") or []
    if init_cmds:
        print("\n[init_commands]")
        for i, c in enumerate(init_cmds, 1):
            print(f"  {i}. {render_template(str(c), vars_dict)}")

    cmds = card.get("commands") or []
    print("\n[commands]")
    if cmds:
        for i, c in enumerate(cmds, 1):
            print(f"  {i}. {render_template(str(c), vars_dict)}")
    else:
        print("  (无自动化命令)")

    forbidden = card.get("forbidden") or []
    if forbidden:
        print(f"\n{_style_red('[FORBIDDEN / 严禁事项]')}")
        for item in forbidden:
            print(f"  {_style_red('!')} {render_template(str(item), vars_dict)}")

    if fetch_files:
        print("\n[fetch_files]")
        for ff in fetch_files:
            opt = " (optional)" if ff.get("optional") else ""
            avail = "available" if ff.get("available") else "unavailable"
            dest = render_template(str(ff.get("dest") or ff.get("artifact") or ""), vars_dict)
            print(f"  - {ff.get('from_node', '*')}:{ff.get('artifact')} -> {dest}{opt} [{avail}]")

    outputs = card.get("outputs") or []
    if outputs:
        print("\n[outputs]")
        for out in outputs:
            req = "required" if out.get("required", True) is not False else "optional"
            path_str = render_template(str(out.get("path") or ""), vars_dict)
            print(f"  - {out.get('name')} ({out.get('kind', 'text')}, {req}): {path_str or '(no path)'}")

    gates = card.get("gates") or []
    print(f"\n[gates] {', '.join(gates) if gates else '(none)'}")
    print("=" * 68)


def _collect_compact_warnings_and_notices(resp: dict[str, Any] | None, *, max_lines: int = 2) -> list[str]:
    if not isinstance(resp, dict):
        return []
    lines: list[str] = []
    if resp.get("degraded"):
        lines.append("[WARN] 当前处于信用降权模式")
    for w in resp.get("warnings") or []:
        w_txt = str(w.get("message") if isinstance(w, dict) else w).strip()
        if w_txt:
            lines.append(f"[WARN] {redact_secrets(w_txt)[:140]}")
    disp_added = False
    for dn in resp.get("dispatcher_notices") or []:
        dn_txt = str(dn.get("message") or dn.get("body") if isinstance(dn, dict) else dn).strip()
        if dn_txt:
            lines.append(f"[NOTICE] 调度台: {redact_secrets(dn_txt)[:140]}")
            disp_added = True
    for n in resp.get("notices") or []:
        if not isinstance(n, dict):
            continue
        kind = str(n.get("kind") or "").strip()
        sev = str(n.get("severity") or "info").strip().upper()
        msg = redact_secrets(str(n.get("message") or "").strip())
        if not msg:
            continue
        if kind.lower() == "dispatcher":
            disp_added = True
            lines.append(f"[NOTICE] 调度员({sev}): {msg[:140]}")
        else:
            lines.append(f"[NOTICE] {kind or sev}: {msg[:140]}")
    try:
        unread_cnt = int(resp.get("unread_inbox_count") or resp.get("unread_count") or 0)
    except (TypeError, ValueError):
        unread_cnt = 0
    if unread_cnt > 0 and not disp_added:
        lines.append(f"[NOTICE] 未读调度消息={unread_cnt} (请运行 inbox 查看)")
    return lines[:max_lines]


def _print_claim_compact(resp: dict[str, Any], vars_dict: dict[str, Any], cache_path: Path) -> None:
    task = resp.get("task") or {}
    video = resp.get("video") or {}
    batch = resp.get("batch") or {}
    card = resp.get("task_card") or {}
    tid = task.get("id", "-")
    vno = video.get("video_no") or "-"
    nkey = task.get("node_key") or card.get("node_key") or "-"
    line = video.get("line") or batch.get("line") or "-"
    proj = vars_dict.get("project_dir") or "-"
    print(f"[CLAIM] #{tid} {vno} {nkey} ({line}) project_dir={proj}")
    sla = resp.get("sla") if isinstance(resp.get("sla"), dict) else {}
    soft_dl = sla.get("soft_deadline") or resp.get("soft_deadline") or task.get("soft_deadline") or "-"
    comm_mode = str(resp.get("user_communication_mode") or "").strip()
    comm_part = f" | comm={comm_mode}" if comm_mode else ""
    print(f"  sla={soft_dl} | cache={cache_path.name}{comm_part}")
    for extra in _collect_compact_warnings_and_notices(resp, max_lines=2):
        print(f"  {extra}")


def _print_status_compact(resp: dict[str, Any]) -> None:
    batches = resp.get("batches") or []
    tot_passed = tot_ready = tot_claimed = tot_wh = tot_blocked = tot_failed = 0
    claimed_ids: list[str] = []
    ready_ids: list[str] = []
    failed_ids: list[str] = []
    for b in batches:
        sm = b.get("summary") or {}
        tot_passed += int(sm.get("passed", 0)) + int(sm.get("waived", 0))
        tot_ready += int(sm.get("ready", 0))
        tot_claimed += int(sm.get("claimed", 0))
        tot_wh += int(sm.get("waiting_human", 0))
        tot_blocked += int(sm.get("blocked", 0))
        tot_failed += int(sm.get("failed", 0)) + int(sm.get("frozen", 0))
        for v in b.get("videos") or []:
            for n in v.get("claimed_nodes") or []:
                claimed_ids.append(f"#{n.get('task_id')}:{n.get('node_key')}")
            for n in v.get("ready_nodes") or []:
                ready_ids.append(f"#{n.get('task_id')}:{n.get('node_key')}")
            for n in v.get("failed_nodes") or []:
                failed_ids.append(f"#{n.get('task_id')}:{n.get('node_key')}")
    fail_part = f" failed={max(tot_failed, len(failed_ids))}" if (tot_failed or failed_ids) else ""
    print(
        f"[STATUS] batches={len(batches)} passed={tot_passed} ready={tot_ready} "
        f"claimed={tot_claimed} human={tot_wh} blocked={tot_blocked}{fail_part}"
    )
    active_line = (
        f"  active: claimed=[{', '.join(claimed_ids[:8]) or 'none'}] "
        f"ready=[{', '.join(ready_ids[:8]) or 'none'}]"
    )
    if failed_ids:
        active_line += f" failed=[{', '.join(failed_ids[:6])}]"
    print(active_line)
    for extra in _collect_compact_warnings_and_notices(resp, max_lines=2):
        print(f"  {extra}")


def cmd_status(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    q: dict[str, str] = {}
    if getattr(args, "batch_id", None) is not None:
        q["batch_id"] = str(args.batch_id)
    if getattr(args, "line", None):
        q["line"] = str(args.line)
    resp = api_request(cfg, "GET", "agent/status", query=q or None, require_auth=True)
    if cfg.json_mode:
        print_json(resp)
        return 0
    if _is_compact(args):
        _print_status_compact(resp)
        return 0

    batches = resp.get("batches") or []
    if not batches:
        print("[status] 当前无活跃批次。")
        _print_notices(resp.get("notices"))
        return 0

    for b in batches:
        sm = b.get("summary") or {}
        assigned_str = f" [负责:{b.get('assigned_agent')}]" if b.get("assigned_agent") else ""
        print(
            f"\n=== 批次 #{b.get('id')} {b.get('name')} ({b.get('line')} · {b.get('lang')}){assigned_str} "
            f"| 已过/豁免={int(sm.get('passed', 0)) + int(sm.get('waived', 0))} "
            f"就绪={sm.get('ready', 0)} 执行中={sm.get('claimed', 0)} "
            f"待人工={sm.get('waiting_human', 0)} 阻塞={sm.get('blocked', 0)} ==="
        )
        for v in b.get("videos") or []:
            mark = "★测试任务 " if v.get("is_test_task") else ""
            prog = f"{v.get('completed_count', 0)}/{v.get('total_count', 0)}"
            parts: list[str] = []
            ready_nodes = v.get("ready_nodes") or []
            claimed_nodes = v.get("claimed_nodes") or []
            wh_nodes = v.get("waiting_human_nodes") or []
            fail_nodes = v.get("failed_nodes") or []
            if ready_nodes:
                r_str = ", ".join(f"#{n.get('task_id')}:{n.get('node_key')}" for n in ready_nodes)
                parts.append(f"可执行=[{r_str}]")
            if claimed_nodes:
                c_items: list[str] = []
                for n in claimed_nodes:
                    base = f"#{n.get('task_id')}:{n.get('node_key')}({n.get('claimed_by') or '-'})"
                    sla_tag = _format_claimed_node_sla_tag(n)
                    c_items.append(f"{base} {sla_tag}" if sla_tag else base)
                parts.append(f"执行中=[{', '.join(c_items)}]")
            if wh_nodes:
                w_str = ", ".join(f"#{n.get('task_id')}:{n.get('node_key')}" for n in wh_nodes)
                parts.append(f"待人工=[{w_str}]")
            if fail_nodes:
                f_str = ", ".join(f"#{n.get('task_id')}:{n.get('node_key')}({n.get('status')})" for n in fail_nodes)
                parts.append(f"异常=[{f_str}]")
            if not parts:
                parts.append("已全部完成" if v.get("completed_count") == v.get("total_count") else "等待前置")
            print(f"  - {mark}{v.get('video_no')} ({prog}) | {' ; '.join(parts)}")
    _print_notices(resp.get("notices"))
    return 0


def _write_subtitle_experience_files(
    resp: dict[str, Any],
    vars_dict: dict[str, str],
) -> tuple[Path | None, Path | None]:
    exp = resp.get("subtitle_experience")
    if not isinstance(exp, dict):
        return (None, None)
    proj_raw = str(vars_dict.get("project_dir") or "").strip()
    if not proj_raw:
        return (None, None)
    try:
        out_dir = Path(proj_raw) / "02_A字幕"
        out_dir.mkdir(parents=True, exist_ok=True)
        json_path = out_dir / "人工校对经验.json"
        md_path = out_dir / "人工校对经验.md"
        write_json_file(json_path, exp)
        md_text = str(exp.get("prompt_playbook_md") or "").strip()
        if md_text:
            md_path.write_text(md_text + "\n", encoding="utf-8")
        return (json_path, md_path if md_text else None)
    except Exception:
        return (None, None)


def _print_subtitle_experience_banner(
    resp: dict[str, Any],
    md_path: Path | None,
) -> None:
    exp = resp.get("subtitle_experience")
    if not isinstance(exp, dict):
        return
    stats = exp.get("stats") if isinstance(exp.get("stats"), dict) else {}
    cal = exp.get("timing_calibration") if isinstance(exp.get("timing_calibration"), dict) else {}
    findings = exp.get("findings") if isinstance(exp.get("findings"), list) else []
    manual_rules = exp.get("manual_rules") if isinstance(exp.get("manual_rules"), list) else []
    print("\n[subtitle_experience — 人工校对累计经验]")
    print(
        f"  样本: {stats.get('video_count', 0)} 支视频 (置信度 {stats.get('confidence', 'low')}) · "
        f"起点建议偏移 {cal.get('recommended_start_offset_ms', 0):+d}ms / "
        f"终点 {cal.get('recommended_end_offset_ms', 0):+d}ms · 人工置顶规则 {len(manual_rules)} 条"
    )
    for item in findings[:3]:
        print(f"  - {item}")
    for rule in manual_rules[:3]:
        if isinstance(rule, dict):
            print(f"  * [置顶] {rule.get('title') or rule.get('category')}: {rule.get('rule_text')}")
    if md_path is not None:
        print(f"  已落盘: {md_path}")


def _maybe_auto_sync_workflow_on_claim(
    args: argparse.Namespace,
    cfg: RuntimeConfig,
    resp: dict[str, Any],
) -> None:
    server_ver = str(resp.get("engine_version") or "").strip()
    server_scripts = resp.get("scripts_registry")
    if not server_ver and not (isinstance(server_scripts, dict) and server_scripts):
        return
    if not cfg.workflow_dir:
        return

    ver_json_exists = (cfg.workflow_dir / "VERSION.json").is_file()
    wf_configured = bool(
        cfg.workflow_dir_explicit
        or cfg.file_cfg.get("workflow_dir")
        or os.environ.get("MUSE_WORKFLOW_DIR")
    )
    if not ver_json_exists and not wf_configured:
        return

    local_ver, local_files = read_version_manifest_meta(cfg.workflow_dir)
    if not ver_json_exists:
        outdated, reason = bool(server_ver), "本地缺少 VERSION.json"
    else:
        outdated, reason = _is_workflow_outdated(local_ver, local_files, server_ver, server_scripts)
    if not outdated:
        return

    log_target = sys.stderr if cfg.json_mode else sys.stdout
    if getattr(args, "no_auto_sync", False):
        print(
            _style_stream(
                f"[claim] 检测到本地工作流已过期 ({reason})，已按 --no-auto-sync 跳过自动同步，请尽快执行 sync-workflow。",
                "1;33",
                log_target,
            ),
            file=log_target,
        )
        return

    print(
        f"[claim auto-sync] 检测到本地工作流已过期 ({reason})，正在自动执行 sync-workflow...",
        file=log_target,
    )
    try:
        sync_res = _run_sync_workflow(
            cfg,
            dest=str(cfg.workflow_dir),
            force=True,
            skip_selftest=False,
        )
        if sync_res.get("ok"):
            print(
                _style_stream(
                    f"[claim auto-sync] 已自动更新本地工作流至 v{sync_res.get('version')} ({sync_res.get('workflow_dir')})",
                    "1;32",
                    log_target,
                ),
                file=log_target,
            )
        else:
            print(
                _style_stream(
                    f"[claim auto-sync warn] 自动同步后 selftest 未通过: {sync_res.get('selftest_error') or 'unknown'}",
                    "1;33",
                    sys.stderr,
                ),
                file=sys.stderr,
            )
    except Exception as exc:
        print(
            _style_stream(
                f"[claim auto-sync warn] 自动同步工作流失败: {redact_secrets(str(exc), cfg.secrets())}（请手动执行 sync-workflow）",
                "1;33",
                sys.stderr,
            ),
            file=sys.stderr,
        )


def _recover_claimed_task_after_disconnect(
    cfg: RuntimeConfig,
    claim_body: dict[str, Any],
) -> dict[str, Any] | None:
    """When POST agent/claim disconnects mid-response, query status to recover an already-claimed task_card."""
    try:
        st_resp = api_request(cfg, "GET", "agent/status", require_auth=True, timeout=20)
    except Exception:
        return None
    if not isinstance(st_resp, dict):
        return None
    me_name = str((st_resp.get("agent") or {}).get("name") or "").strip()
    want_tid = claim_body.get("task_id")
    want_vid = claim_body.get("video_id")
    want_bid = claim_body.get("batch_id")
    want_nk = str(claim_body.get("node_key") or "").strip()

    found_tid: int | None = None
    for b in st_resp.get("batches") or []:
        if not isinstance(b, dict):
            continue
        if want_bid is not None and str(b.get("id")) != str(want_bid):
            continue
        for v in b.get("videos") or []:
            if not isinstance(v, dict):
                continue
            if want_vid is not None and str(v.get("id")) != str(want_vid):
                continue
            for cn in v.get("claimed_nodes") or []:
                if not isinstance(cn, dict):
                    continue
                if me_name and str(cn.get("claimed_by") or "").strip() != me_name:
                    continue
                if want_tid is not None and str(cn.get("task_id")) != str(want_tid):
                    continue
                if want_nk and str(cn.get("node_key") or "").strip() != want_nk:
                    continue
                tid_raw = cn.get("task_id")
                if tid_raw is not None:
                    found_tid = int(tid_raw)
                    break
            if found_tid is not None:
                break
        if found_tid is not None:
            break

    if found_tid is None:
        return None
    try:
        ctx = api_request(cfg, "GET", f"agent/tasks/{found_tid}/context", require_auth=True, timeout=25)
        if isinstance(ctx, dict) and isinstance(ctx.get("task"), dict):
            ctx["recovered_after_disconnect"] = True
            return ctx
    except Exception:
        return None
    return None


def _format_claim_diagnostic_hint(resp: dict[str, Any]) -> str:
    diag = resp.get("claim_diagnostic") if isinstance(resp.get("claim_diagnostic"), dict) else None
    if not diag:
        return ""
    reason = str(diag.get("reason") or "").strip()
    parts: list[str] = []
    if reason:
        parts.append(f"reason={reason}")
    for key in ("ready_count", "claimed_count", "waiting_human_count", "failed_count", "frozen_count", "blocked_count"):
        val = int(diag.get(key) or 0)
        if val > 0:
            parts.append(f"{key.replace('_count', '')}={val}")
    return f" ({', '.join(parts)})" if parts else ""


def cmd_claim(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    body: dict[str, Any] = {}
    if args.lease_seconds is not None:
        body["lease_seconds"] = int(args.lease_seconds)
    if args.batch_id is not None:
        body["batch_id"] = int(args.batch_id) if str(args.batch_id).isdigit() else args.batch_id
    if getattr(args, "video_id", None) is not None:
        body["video_id"] = int(args.video_id)
    if getattr(args, "video_no", None):
        body["video_no"] = str(args.video_no).strip()
    if getattr(args, "task_id", None) is not None:
        body["task_id"] = int(args.task_id)
    if args.line:
        body["line"] = args.line
    if args.node_key:
        body["node_key"] = args.node_key

    try:
        resp = api_request(cfg, "POST", "agent/claim", payload=body, require_auth=True)
    except ApiError:
        raise
    except Exception as exc:
        recovered = _recover_claimed_task_after_disconnect(cfg, body)
        if recovered is None:
            raise exc
        resp = recovered
        if not cfg.json_mode:
            print(
                _style_yellow(
                    f"[claim 自动恢复] POST 响应中断但服务端已记录领取，已通过 context 自动回补任务 #{(resp.get('task') or {}).get('id')} 缓存！"
                ),
                file=sys.stderr,
            )

    task = resp.get("task")
    compact_mode = (not cfg.json_mode) and _is_compact(args)
    if task is None:
        diag_hint = _format_claim_diagnostic_hint(resp)
        if cfg.json_mode:
            print_json(resp)
        elif compact_mode:
            print(f"[CLAIM] IDLE 无可领任务 (task=null){diag_hint}")
            for extra in _collect_compact_warnings_and_notices(resp, max_lines=2):
                print(f"  {extra}")
        else:
            print(f"暂无可领任务 (task: null){diag_hint}。")
            if resp.get("degraded"):
                print("⚠ 当前处于信用降权状态 (degraded=true)。")
            _print_notices(resp.get("notices"))
        return 0

    task_id = int(task["id"])
    cache_path = cfg.task_cache_path(task_id)
    write_json_file(cache_path, resp)

    if args.out:
        write_json_file(Path(args.out), resp)

    _ensure_watch_running(cfg)
    _maybe_auto_sync_workflow_on_claim(args, cfg, resp)

    overrides = parse_var_overrides(args.var)
    claim_node_key = str(task.get("node_key") or (resp.get("task_card") or {}).get("node_key") or "").strip()
    vars_dict = resolve_local_project_vars(
        build_effective_vars(resp.get("resolved_vars"), overrides),
        cache=resp,
        node_key=claim_node_key,
        overrides=overrides,
    )
    _exp_json_path, exp_md_path = _write_subtitle_experience_files(resp, vars_dict)

    if cfg.json_mode:
        print_json(resp)
    elif compact_mode:
        _print_claim_compact(resp, vars_dict, cache_path)
    else:
        _print_claim_summary(resp, vars_dict, cache_path)
        _print_subtitle_experience_banner(resp, exp_md_path)
        _print_notices(resp.get("notices"))
    return 0


def _artifact_payload_to_bytes(art: dict[str, Any]) -> bytes:
    content = art.get("content")
    if content is not None:
        text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
        return text.encode("utf-8")

    url = art.get("url")
    if isinstance(url, str) and url:
        if url.startswith("data:") and ";base64," in url:
            _, b64 = url.split(";base64,", 1)
            return base64.b64decode(b64)
        return url.encode("utf-8")

    return b""


def _fetch_single_artifact(
    cfg: RuntimeConfig,
    task_id: int,
    name: str,
    from_node: str | None = None,
) -> dict[str, Any]:
    q: dict[str, str] = {"name": name}
    if from_node:
        q["from_node"] = from_node
    resp = api_request(cfg, "GET", f"agent/tasks/{task_id}/fetch", query=q, require_auth=True)
    art = resp.get("artifact")
    if not isinstance(art, dict):
        raise RuntimeError(f"服务端返回无效 artifact: {name}")
    return art


def _write_fetched_artifact(
    art: dict[str, Any],
    dest_path: Path,
    *,
    art_name: str,
    from_node: str | None = None,
    unlock_lock_outputs: bool = False,
) -> dict[str, Any]:
    raw_bytes = _artifact_payload_to_bytes(art)
    actual_sha = sha256_bytes(raw_bytes)
    expected_sha = str(art.get("sha256") or "").strip().lower()
    if expected_sha and actual_sha.lower() != expected_sha:
        raise RuntimeError(
            f"拉取 {art_name} 后 SHA-256 校验失败: expected={expected_sha}, actual={actual_sha}"
        )
    _force_write_bytes(dest_path, raw_bytes)
    unlocked_files: list[str] = []
    if unlock_lock_outputs or art_name == "reviewed.srt":
        unlocked_files = _unlock_a2_lock_outputs(dest_path.parent)
    return {
        "name": art_name,
        "from_node": from_node or art.get("node_key"),
        "dest": str(dest_path),
        "size": len(raw_bytes),
        "sha256": actual_sha,
        "expected_sha256": expected_sha or None,
        "sha256_verified": bool(expected_sha),
        "unlocked_files": unlocked_files,
        "status": "fetched",
    }


def _update_cached_fetch_file_meta(
    cache: dict[str, Any] | None,
    art_name: str,
    from_node: str | None,
    rec: dict[str, Any],
) -> bool:
    if not isinstance(cache, dict):
        return False
    ff_list = cache.get("fetch_files")
    if not isinstance(ff_list, list):
        return False
    changed = False
    for ff in ff_list:
        if not isinstance(ff, dict):
            continue
        ff_name = str(ff.get("artifact") or ff.get("name") or "").strip()
        if ff_name != art_name:
            continue
        ff_from = ff.get("from_node")
        if from_node and ff_from and ff_from != from_node:
            continue
        if ff.get("sha256") != rec["sha256"] or ff.get("size") != rec["size"] or not ff.get("available"):
            ff["sha256"] = rec["sha256"]
            ff["size"] = rec["size"]
            ff["available"] = True
            changed = True
    return changed


def _perform_fetch(
    cfg: RuntimeConfig,
    task_id: int,
    *,
    name: str | None = None,
    from_node: str | None = None,
    dest: str | None = None,
    out_dir: str | None = None,
    project_dir: str | None = None,
    var_list: list[str] | None = None,
) -> tuple[bool, list[dict[str, Any]], list[str]]:
    fetched_records: list[dict[str, Any]] = []
    errors: list[str] = []

    cache = load_task_cache(cfg, task_id)
    cached_node_key = str(
        ((cache or {}).get("task") or {}).get("node_key")
        or ((cache or {}).get("task_card") or {}).get("node_key")
        or ""
    ).strip()
    is_a2_lock = cached_node_key in ("A2_LOCK", "KB_A2_LOCK")
    cache_dirty = False

    if name:
        try:
            art = _fetch_single_artifact(cfg, task_id, name, from_node=from_node)
            if dest:
                dest_path = Path(dest)
            elif out_dir:
                dest_path = Path(out_dir) / Path(name).name
            else:
                dest_path = Path.cwd() / Path(name).name
            rec = _write_fetched_artifact(
                art,
                dest_path,
                art_name=name,
                from_node=from_node,
                unlock_lock_outputs=is_a2_lock,
            )
            fetched_records.append(rec)
            if _update_cached_fetch_file_meta(cache, name, from_node, rec):
                cache_dirty = True
        except Exception as exc:
            errors.append(f"拉取 {name} 失败: {exc}")
        if cache_dirty and cache is not None:
            write_json_file(cfg.task_cache_path(task_id), cache)
        return len(errors) == 0, fetched_records, errors

    overrides = parse_var_overrides(var_list, project_dir=project_dir, out_dir=out_dir)
    base_vars = (cache or {}).get("resolved_vars") or {}
    if out_dir and "project_dir" not in overrides:
        base_proj = str(base_vars.get("project_dir") or "")
        if not base_proj or not Path(base_proj).is_absolute():
            overrides["project_dir"] = out_dir
    vars_dict = resolve_local_project_vars(
        build_effective_vars(base_vars, overrides),
        cache=cache,
        node_key=cached_node_key,
        overrides=overrides,
    )

    fetch_files: list[dict[str, Any]] | None = None
    if cache is not None:
        if cache.get("fetch_files") is not None:
            fetch_files = list(cache.get("fetch_files") or [])
        elif isinstance(cache.get("task_card"), dict) and cache["task_card"].get("fetch_files") is not None:
            fetch_files = list(cache["task_card"]["fetch_files"] or [])

    if fetch_files is not None:
        for ff in fetch_files:
            art_name = str(ff.get("artifact") or ff.get("name") or "").strip()
            if not art_name:
                continue
            ff_from = ff.get("from_node")
            optional = bool(ff.get("optional", False))
            raw_dest = str(ff.get("dest") or art_name)
            resolved_dest = render_template(raw_dest, vars_dict).strip()
            dest_path = Path(resolved_dest) if resolved_dest else Path(art_name)
            if not dest_path.is_absolute() and out_dir:
                dest_path = Path(out_dir) / dest_path

            try:
                art = _fetch_single_artifact(cfg, task_id, art_name, from_node=ff_from)
            except ApiError as exc:
                if exc.status == 404 and optional:
                    fetched_records.append({
                        "name": art_name,
                        "from_node": ff_from,
                        "dest": str(dest_path),
                        "optional": True,
                        "status": "skipped_404",
                    })
                    continue
                errors.append(f"拉取必需文件 {art_name} 失败 ({exc.code}): {exc.message}")
                continue
            except Exception as exc:
                errors.append(f"拉取 {art_name} 失败: {exc}")
                continue

            try:
                rec = _write_fetched_artifact(
                    art,
                    dest_path,
                    art_name=art_name,
                    from_node=ff_from,
                    unlock_lock_outputs=is_a2_lock,
                )
            except Exception as exc:
                errors.append(f"写入 {art_name} 失败: {exc}")
                continue

            fetched_records.append(rec)
            if _update_cached_fetch_file_meta(cache, art_name, ff_from, rec):
                cache_dirty = True

        if cache_dirty and cache is not None:
            write_json_file(cfg.task_cache_path(task_id), cache)
        return len(errors) == 0, fetched_records, errors

    # No task_<id>.json cache: query list endpoint
    q: dict[str, str] = {}
    if from_node:
        q["from_node"] = from_node
    resp = api_request(cfg, "GET", f"agent/tasks/{task_id}/fetch", query=q or None, require_auth=True)
    artifacts = resp.get("artifacts") or []
    base_out = Path(out_dir) if out_dir else Path.cwd()
    for art in artifacts:
        art_name = str(art.get("name") or "").strip()
        if not art_name:
            continue
        dest_path = base_out / Path(art_name).name
        try:
            rec = _write_fetched_artifact(
                art,
                dest_path,
                art_name=art_name,
                from_node=art.get("node_key"),
                unlock_lock_outputs=is_a2_lock,
            )
            fetched_records.append(rec)
        except Exception as exc:
            errors.append(f"写入 {art_name} 失败: {exc}")
    return len(errors) == 0, fetched_records, errors


def cmd_fetch(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    ok, records, errors = _perform_fetch(
        cfg,
        args.task_id,
        name=args.name,
        from_node=args.from_node,
        dest=args.dest,
        out_dir=args.out_dir,
        project_dir=getattr(args, "project_dir", None),
        var_list=args.var,
    )
    if cfg.json_mode:
        print_json({"ok": ok, "task_id": args.task_id, "files": records, "errors": errors})
    elif ok and _is_compact(args):
        fetched_cnt = sum(1 for r in records if r.get("status") == "fetched")
        print(f"[FETCH OK] task=#{args.task_id} files={fetched_cnt}/{len(records)}")
    else:
        for rec in records:
            if rec["status"] == "skipped_404":
                print(f"[fetch] 跳过可选缺失文件: {rec['name']} (optional, 404)")
            else:
                ver_tag = " ✓ SHA-256 已校验" if rec.get("sha256_verified") else ""
                print(
                    f"[fetch] {rec['name']} -> {rec['dest']} "
                    f"({rec['size']} bytes, SHA-256={rec['sha256']}{ver_tag})"
                )
                if rec.get("unlocked_files"):
                    print(f"[fetch] 已解锁只读文件: {', '.join(rec['unlocked_files'])}")
        if not records and ok:
            print(f"[fetch] 任务 #{args.task_id} 无待拉取上游文件。")
        for err in errors:
            print(f"{_style_red('[ERR]')} {err}", file=sys.stderr)
    return 0 if ok else 1


def cmd_heartbeat(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    payload: dict[str, Any] = {"task_id": int(args.task_id)}
    if args.lease_seconds is not None:
        payload["lease_seconds"] = int(args.lease_seconds)
    resp = api_request(
        cfg,
        "POST",
        "agent/heartbeat",
        payload=payload,
        require_auth=True,
    )
    if cfg.json_mode:
        print_json(resp)
    else:
        sla = resp.get("sla") if isinstance(resp.get("sla"), dict) else {}
        soft_dl = sla.get("soft_deadline") or resp.get("soft_deadline")
        hard_dl = sla.get("hard_deadline") or resp.get("hard_deadline") or resp.get("lease_expires")
        if soft_dl or hard_dl:
            print(
                f"[heartbeat] 任务 #{resp.get('task_id', args.task_id)} 续约成功 -> "
                f"soft_deadline={soft_dl or '-'}, hard_deadline={hard_dl or '-'}"
            )
        else:
            print(
                f"[heartbeat] 任务 #{resp.get('task_id', args.task_id)} 续约成功 -> "
                f"lease_expires={resp.get('lease_expires', '-')}"
            )
        _print_notices(resp.get("notices"))
    return 0


def _compute_heartbeat_interval(
    task_cache: dict[str, Any] | None,
    lease_seconds: int | None,
) -> int:
    sla_seconds: int | None = None
    if isinstance(task_cache, dict):
        sla = task_cache.get("sla")
        if isinstance(sla, dict) and sla.get("sla_seconds") is not None:
            try:
                val = int(float(sla["sla_seconds"]))
                if val > 0:
                    sla_seconds = val
            except (TypeError, ValueError):
                sla_seconds = None

    explicit_lease: int | None = None
    if lease_seconds is not None:
        try:
            val = int(lease_seconds)
            if val > 0:
                explicit_lease = val
        except (TypeError, ValueError):
            explicit_lease = None

    if sla_seconds is not None:
        ref = min(sla_seconds, explicit_lease) if (explicit_lease is not None and explicit_lease < sla_seconds) else sla_seconds
    elif explicit_lease is not None:
        ref = explicit_lease
    else:
        ref = DEFAULT_LEASE_SECONDS

    return max(MIN_HEARTBEAT_INTERVAL_SECONDS, min(MAX_HEARTBEAT_INTERVAL_SECONDS, int(ref) // 3))


def _start_heartbeat_thread(
    cfg: RuntimeConfig,
    task_id: int,
    lease_seconds: int | None,
    stop_event: threading.Event,
    *,
    task_cache: dict[str, Any] | None = None,
) -> threading.Thread:
    cache_obj = task_cache
    if cache_obj is None:
        try:
            cache_obj = load_task_cache(cfg, task_id)
        except Exception:
            cache_obj = None
    interval = _compute_heartbeat_interval(cache_obj, lease_seconds)

    def _worker() -> None:
        while not stop_event.wait(interval):
            try:
                hb_payload: dict[str, Any] = {"task_id": task_id}
                if lease_seconds is not None:
                    hb_payload["lease_seconds"] = int(lease_seconds)
                api_request(
                    cfg,
                    "POST",
                    "agent/heartbeat",
                    payload=hb_payload,
                    require_auth=True,
                    timeout=20,
                )
            except Exception as exc:
                print(
                    f"[heartbeat warn] 任务 #{task_id} 后台续约失败: {redact_secrets(str(exc), cfg.secrets())}",
                    file=sys.stderr,
                )

    t = threading.Thread(target=_worker, name=f"hb-task-{task_id}", daemon=True)
    t.start()
    return t


def _parse_srt_cues_for_compare(raw_text: str) -> list[tuple[int, int, str]]:
    """Parse SRT cues (removing BOM, DaVinci +1h offset, and HTML style tags) for freshness checks."""
    text = raw_text[1:] if raw_text.startswith("\ufeff") else raw_text
    norm = re.sub(
        r"\A(?:\s*\n)+|(?:\n[ \t]*)+\Z",
        "",
        text.replace("\r\n", "\n").replace("\r", "\n"),
    ).strip("\n")
    if not norm:
        return []
    blocks = re.split(r"\n{2,}", norm)
    cues: list[tuple[int, int, str]] = []
    for blk in blocks:
        lines = blk.split("\n")
        if len(lines) < 3:
            raise ValueError(f"SRT 块格式无效: {blk[:40]!r}")
        m = SRT_TC_RE.match(lines[1].strip())
        if not m:
            raise ValueError(f"SRT 时间轴格式无效: {lines[1]!r}")
        start_ms = ((int(m.group(1)) * 3600) + (int(m.group(2)) * 60) + int(m.group(3))) * 1000 + int(m.group(4))
        end_ms = ((int(m.group(5)) * 3600) + (int(m.group(6)) * 60) + int(m.group(7))) * 1000 + int(m.group(8))
        body = SRT_HTML_TAG_RE.sub("", "\n".join(lines[2:]))
        cues.append((start_ms, end_ms, body))
    if cues and cues[0][0] >= 3600000:
        cues = [(s - 3600000, e - 3600000, t) for s, e, t in cues]
    return cues


def _validate_a2_lock_freshness(
    task_id: int,
    cache: dict[str, Any] | None,
    task_card: dict[str, Any],
    vars_dict: dict[str, Any],
    artifacts_by_name: dict[str, dict[str, Any]],
) -> None:
    """Refuse stale A2_LOCK local reviewed/locked files BEFORE hitting /api/agent/submit."""
    node_key = str(
        ((cache or {}).get("task") or {}).get("node_key")
        or task_card.get("node_key")
        or ""
    ).strip()
    if node_key not in ("A2_LOCK", "KB_A2_LOCK"):
        return

    fetch_files = (
        (cache or {}).get("fetch_files")
        if isinstance((cache or {}).get("fetch_files"), list)
        else (task_card.get("fetch_files") if isinstance(task_card.get("fetch_files"), list) else [])
    )
    rev_ff: dict[str, Any] | None = None
    for ff in fetch_files:
        if not isinstance(ff, dict):
            continue
        nm = str(ff.get("artifact") or ff.get("name") or "").strip()
        if nm == "reviewed.srt" or nm.endswith("/reviewed.srt"):
            rev_ff = ff
            break
    if rev_ff is None:
        return

    expected_rev_sha = str(rev_ff.get("sha256") or "").strip().lower()
    if not expected_rev_sha:
        return

    raw_dest = str(rev_ff.get("dest") or "").strip()
    resolved_dest = render_template(raw_dest, vars_dict).strip() if raw_dest else ""
    rev_local_path: Path | None = None
    if resolved_dest and "{{" not in resolved_dest:
        rev_local_path = Path(resolved_dest)
    elif vars_dict.get("project_dir"):
        rev_local_path = Path(str(vars_dict["project_dir"])) / "03_人工核对" / "核对版.srt"

    locked_art = artifacts_by_name.get("SRT_LOCKED.srt")
    locked_content = locked_art.get("content") if isinstance(locked_art, dict) and isinstance(locked_art.get("content"), str) else None
    locked_sha = (
        str(locked_art.get("sha256") or sha256_bytes(locked_content.encode("utf-8"))).strip().lower()
        if locked_art and locked_content is not None
        else ""
    )

    if rev_local_path is not None and rev_local_path.is_file():
        local_rev_bytes = rev_local_path.read_bytes()
        local_rev_sha = sha256_bytes(local_rev_bytes).lower()
        if local_rev_sha != expected_rev_sha:
            raise PreSubmitBlockedError(
                f"本地 核对版.srt 与服务端最新 reviewed.srt 不一致，"
                f"请先运行 harness_cli.py fetch --task-id {task_id} 再重跑 srt_lock.py，"
                f"已阻止无效提交以免触发熔断！(local={local_rev_sha[:12]}, server={expected_rev_sha[:12]})",
                code="STALE_REVIEWED_SRT",
                exit_code=2,
            )

        if locked_content is not None and locked_sha != expected_rev_sha:
            try:
                rev_cues = _parse_srt_cues_for_compare(local_rev_bytes.decode("utf-8"))
                locked_cues = _parse_srt_cues_for_compare(locked_content)
            except Exception as exc:
                raise PreSubmitBlockedError(
                    f"本地 SRT_LOCKED.srt 与最新 核对版.srt 校验失败 ({exc})，"
                    f"请先用最新 核对版.srt 重跑 srt_lock.py 再提交，已阻止无效提交以免触发熔断！",
                    code="STALE_SRT_LOCKED",
                    exit_code=2,
                ) from exc

            diff_reason = ""
            if len(rev_cues) != len(locked_cues):
                diff_reason = f"条数不一致 ({len(locked_cues)} vs reviewed={len(rev_cues)})"
            else:
                for idx, (rc, lc) in enumerate(zip(rev_cues, locked_cues), 1):
                    if rc[2] != lc[2]:
                        diff_reason = f"Cue #{idx} 文本不一致"
                        break
                    if abs(rc[0] - lc[0]) > 1:
                        diff_reason = f"Cue #{idx} start_ms 偏差 ({lc[0]} vs reviewed={rc[0]})"
                        break
                    if abs(rc[1] - lc[1]) > 1:
                        diff_reason = f"Cue #{idx} end_ms 偏差 ({lc[1]} vs reviewed={rc[1]})"
                        break
            if diff_reason:
                raise PreSubmitBlockedError(
                    f"本地 SRT_LOCKED.srt 与最新 核对版.srt 不一致 ({diff_reason})，"
                    f"疑似未重跑 srt_lock.py 或锁定了旧字幕；请先运行 harness_cli.py fetch --task-id {task_id} "
                    f"并用最新 核对版.srt 重跑 srt_lock.py，已阻止无效提交以免触发熔断！",
                    code="STALE_SRT_LOCKED",
                    exit_code=2,
                )
        return

    # Even if local 核对版.srt is absent, block obvious locking of unedited 字幕_待核对.srt when SHA mismatches
    if locked_content is not None and locked_sha and locked_sha != expected_rev_sha:
        sha_art = artifacts_by_name.get("SRT_LOCKED.sha256")
        sha_content = sha_art.get("content") if isinstance(sha_art, dict) and isinstance(sha_art.get("content"), str) else ""
        if sha_content:
            try:
                manifest = parse_json_text(sha_content)
                src_file = str((manifest or {}).get("source_file") or "")
                if "字幕_待核对" in src_file:
                    raise PreSubmitBlockedError(
                        f"检测到 SRT_LOCKED.sha256 锁定来源为 字幕_待核对.srt 而非服务端最新 reviewed.srt，"
                        f"请先运行 harness_cli.py fetch --task-id {task_id} 再重跑 srt_lock.py，"
                        f"已阻止无效提交以免触发熔断！",
                        code="STALE_SRT_LOCKED_SOURCE",
                        exit_code=2,
                    )
            except PreSubmitBlockedError:
                raise
            except Exception:
                pass


def _preview_demand_val(val: Any, limit: int = 80) -> str:
    if val is None or val == "":
        return "(空)"
    if isinstance(val, (dict, list)):
        s = json.dumps(val, ensure_ascii=False)
    else:
        s = str(val)
    if len(s) > limit:
        return f"{s[:limit]}…({len(s)} chars)"
    return s


def _refresh_live_task_context(
    cfg: RuntimeConfig,
    task_id: int,
    cache: dict[str, Any] | None,
) -> tuple[dict[str, Any] | None, list[tuple[str, Any, Any]]]:
    """Fetch live GET agent/tasks/<id>/context before run/submit; gracefully ignore 404 on older servers."""
    if not cfg.url or not cfg.token:
        return cache, []
    try:
        live = api_request(cfg, "GET", f"agent/tasks/{task_id}/context", require_auth=True, timeout=20)
    except ApiError as exc:
        if exc.status in (404, 405, 501):
            return cache, []
        print(
            f"{_style_yellow('[context warn]')} 刷新任务 #{task_id} 上下文失败 (HTTP {exc.status} {exc.code}): {exc.message}",
            file=sys.stderr,
        )
        return cache, []
    except Exception as exc:
        print(
            f"{_style_yellow('[context warn]')} 刷新任务 #{task_id} 上下文失败: {redact_secrets(str(exc), cfg.secrets())}",
            file=sys.stderr,
        )
        return cache, []

    if not isinstance(live, dict):
        return cache, []

    old_cache = cache if isinstance(cache, dict) else {}
    old_video = old_cache.get("video") if isinstance(old_cache.get("video"), dict) else {}
    new_video = live.get("video") if isinstance(live.get("video"), dict) else {}
    old_demand = old_video.get("demand") if isinstance(old_video.get("demand"), dict) else {}
    new_demand = new_video.get("demand") if isinstance(new_video.get("demand"), dict) else {}

    changes: list[tuple[str, Any, Any]] = []
    seen_keys: set[str] = set()
    if old_cache and new_demand:
        for k in sorted(set(old_demand.keys()) | set(new_demand.keys())):
            ov = old_demand.get(k)
            nv = new_demand.get(k)
            if ov != nv:
                changes.append((k, ov, nv))
                seen_keys.add(k)

    old_rv = old_cache.get("resolved_vars") if isinstance(old_cache.get("resolved_vars"), dict) else {}
    new_rv = live.get("resolved_vars") if isinstance(live.get("resolved_vars"), dict) else {}
    if old_rv and new_rv:
        for k in sorted(set(old_rv.keys()) | set(new_rv.keys())):
            if k in seen_keys:
                continue
            ov = old_rv.get(k)
            nv = new_rv.get(k)
            if ov != nv:
                changes.append((k, ov, nv))

    merged: dict[str, Any] = dict(old_cache)
    for key in (
        "task",
        "video",
        "batch",
        "language",
        "task_card",
        "resolved_vars",
        "fetch_files",
        "engine_version",
        "scripts_registry",
    ):
        if key in live and live[key] is not None:
            merged[key] = live[key]

    if merged and merged != old_cache:
        try:
            write_json_file(cfg.task_cache_path(task_id), merged)
        except Exception:
            pass

    if changes:
        out_stream = sys.stderr if cfg.json_mode else sys.stdout
        print(
            _style_stream(f"[context] 任务 #{task_id} 检测到服务端最新需求变更:", "1;36", out_stream),
            file=out_stream,
        )
        for k, ov, nv in changes:
            print(f"  - {k}: {_preview_demand_val(ov)} -> {_preview_demand_val(nv)}", file=out_stream)

    return merged if merged else cache, changes


def _compress_image_bytes_to_jpeg(raw_bytes: bytes, *, max_dim: int = 1920) -> bytes | None:
    """Best-effort compress image bytes to JPEG using Pillow (via importlib) or ffmpeg CLI."""
    if not raw_bytes:
        return None

    # 1. Try Pillow via importlib (zero top-level/AST third-party imports)
    try:
        if importlib.util.find_spec("PIL") is not None:
            pil_img_mod = importlib.import_module("PIL.Image")
            with pil_img_mod.open(io.BytesIO(raw_bytes)) as im:
                if im.mode in ("RGBA", "LA", "P"):
                    bg = pil_img_mod.new("RGB", im.size, (0, 0, 0))
                    conv = im.convert("RGBA") if im.mode == "P" else im
                    if conv.mode in ("RGBA", "LA"):
                        bg.paste(conv, mask=conv.split()[-1])
                    else:
                        bg.paste(conv)
                    rgb = bg
                elif im.mode != "RGB":
                    rgb = im.convert("RGB")
                else:
                    rgb = im.copy()
                if max(rgb.size) > max_dim:
                    rgb.thumbnail((max_dim, max_dim))
                for quality in (75, 55):
                    buf = io.BytesIO()
                    rgb.save(buf, format="JPEG", quality=quality, optimize=True)
                    jpg = buf.getvalue()
                    if jpg and len(jpg) < len(raw_bytes):
                        return jpg
    except Exception:
        pass

    # 2. Try ffmpeg CLI fallback
    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin:
        try:
            with tempfile.TemporaryDirectory(prefix="mh_img_cmp_") as tmpdir:
                td = Path(tmpdir)
                in_path = td / "in_img"
                out_path = td / "out.jpg"
                in_path.write_bytes(raw_bytes)
                proc = subprocess.run(
                    [
                        ffmpeg_bin,
                        "-y",
                        "-v",
                        "error",
                        "-i",
                        str(in_path),
                        "-vf",
                        f"scale='min({max_dim},iw)':-2",
                        "-q:v",
                        "6",
                        str(out_path),
                    ],
                    capture_output=True,
                    text=False,
                    timeout=30,
                )
                if proc.returncode == 0 and out_path.is_file():
                    jpg = out_path.read_bytes()
                    if jpg and len(jpg) < len(raw_bytes):
                        return jpg
        except Exception:
            pass

    return None


def _enforce_submit_payload_size_limit(
    payload: dict[str, Any],
    *,
    max_bytes: int = MAX_SUBMIT_PAYLOAD_BYTES,
) -> dict[str, Any]:
    """Ensure serialized submit JSON never exceeds 8 MB (avoiding Worker 10 MB HTTP 413)."""
    def _serialized_size() -> int:
        return len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))

    cur_size = _serialized_size()
    if cur_size <= max_bytes:
        return payload

    artifacts = payload.get("artifacts")
    if isinstance(artifacts, list):
        img_indices = [
            idx for idx, a in enumerate(artifacts)
            if isinstance(a, dict)
            and a.get("kind") == "image"
            and isinstance(a.get("url"), str)
            and a["url"].startswith("data:")
            and ";base64," in a["url"]
        ]
        img_indices.sort(key=lambda i: len(str(artifacts[i].get("url") or "")), reverse=True)

        # Pass 1: Compress oversized inline base64 image artifacts to JPEG while preserving sha256 & size
        for idx in img_indices:
            art = artifacts[idx]
            url_str = str(art.get("url") or "")
            try:
                _, b64_part = url_str.split(";base64,", 1)
                orig_raw = base64.b64decode(b64_part)
            except Exception:
                continue
            jpg_bytes = _compress_image_bytes_to_jpeg(orig_raw)
            if jpg_bytes and len(jpg_bytes) < len(orig_raw):
                new_b64 = base64.b64encode(jpg_bytes).decode("ascii")
                art["url"] = f"data:image/jpeg;base64,{new_b64}"
                print(
                    f"{_style_yellow('[WARN]')} 提交载荷超过 8MB，已压缩图片 {art.get('name')} 为 JPEG "
                    f"({len(orig_raw)} -> {len(jpg_bytes)} bytes，已保留原 sha256 与 size)",
                    file=sys.stderr,
                )
                cur_size = _serialized_size()
                if cur_size <= max_bytes:
                    return payload

        # Pass 2: Strip remaining oversized inline base64 image URLs while keeping sha256 & size
        img_indices.sort(key=lambda i: len(str(artifacts[i].get("url") or "")), reverse=True)
        for idx in img_indices:
            if cur_size <= max_bytes:
                break
            art = artifacts[idx]
            url_str = str(art.get("url") or "")
            if not url_str.startswith("data:"):
                continue
            art.pop("url", None)
            print(
                f"{_style_yellow('[WARN]')} 提交载荷仍超过 8MB ({cur_size} bytes)，"
                f"已剥离图片 {art.get('name')} 的内联 base64 内容（保留 sha256={str(art.get('sha256') or '')[:12]}... 与 size={art.get('size')}）以避免 HTTP 413",
                file=sys.stderr,
            )
            cur_size = _serialized_size()

    if cur_size > max_bytes and isinstance(payload.get("log_text"), str) and len(payload["log_text"]) > 16384:
        orig_log = payload["log_text"]
        excess = cur_size - max_bytes
        keep_budget = max(8192, len(orig_log) - excess - 2048)
        head_len = keep_budget // 2
        tail_len = keep_budget - head_len
        payload["log_text"] = (
            orig_log[:head_len]
            + "\n... [log truncated by CLI to keep payload <= 8MB] ...\n"
            + orig_log[-tail_len:]
        )
        print(
            f"{_style_yellow('[WARN]')} 提交载荷仍超过 8MB，已截断过长运行日志 ({len(orig_log)} -> {len(payload['log_text'])} chars)",
            file=sys.stderr,
        )

    return payload


def _submit_attempt_cache_path(cfg: RuntimeConfig, task_id: int) -> Path:
    return cfg.state_dir / f"submit_attempt_{task_id}.json"


def _compute_submit_payload_sig(
    task_id: int,
    attempt: int,
    payload: dict[str, Any],
) -> str:
    art_sigs = []
    for a in payload.get("artifacts") or []:
        if not isinstance(a, dict):
            continue
        url_val = str(a.get("url") or "")
        url_digest = sha256_bytes(url_val.encode("utf-8"))[:16] if url_val else ""
        art_sigs.append([
            str(a.get("name") or ""),
            str(a.get("kind") or ""),
            str(a.get("sha256") or ""),
            int(a.get("size") or 0),
            url_digest,
        ])
    art_sigs.sort()
    sig_obj = {
        "task_id": task_id,
        "attempt": attempt,
        "exit_code": int(payload.get("exit_code") or 0),
        "workflow_version": str(payload.get("workflow_version") or ""),
        "artifacts": art_sigs,
    }
    return sha256_bytes(json.dumps(sig_obj, ensure_ascii=False, sort_keys=True).encode("utf-8"))


def _get_or_create_submit_idempotency_key(
    cfg: RuntimeConfig,
    task_id: int,
    attempt: int,
    payload_sig: str,
) -> tuple[Path, str]:
    attempt_path = _submit_attempt_cache_path(cfg, task_id)
    if attempt_path.is_file():
        try:
            saved = safe_load_json_file(attempt_path)
            if (
                isinstance(saved, dict)
                and saved.get("status") == "pending"
                and saved.get("payload_sig") == payload_sig
                and isinstance(saved.get("idempotency_key"), str)
                and saved["idempotency_key"].strip()
            ):
                return attempt_path, saved["idempotency_key"].strip()
        except Exception:
            pass

    key = f"sub-{task_id}-{attempt}-{payload_sig[:12]}-{uuid.uuid4().hex[:10]}"
    try:
        write_json_file(
            attempt_path,
            {
                "task_id": task_id,
                "attempt": attempt,
                "payload_sig": payload_sig,
                "idempotency_key": key,
                "status": "pending",
                "updated_at": utc_now_iso(),
            },
        )
    except Exception:
        pass
    return attempt_path, key


def _mark_submit_attempt_state(attempt_path: Path, status_label: str) -> None:
    try:
        if attempt_path.is_file():
            data = safe_load_json_file(attempt_path)
            if isinstance(data, dict):
                data["status"] = status_label
                data["updated_at"] = utc_now_iso()
                write_json_file(attempt_path, data)
    except Exception:
        pass


def _query_ambiguous_submit_state(cfg: RuntimeConfig, task_id: int) -> str:
    """Query GET agent/tasks/<id>/feedback (or fallback GET agent/status) to clarify ambiguous POST outcome."""
    try:
        fb = api_request(cfg, "GET", f"agent/tasks/{task_id}/feedback", require_auth=True, timeout=20)
        if isinstance(fb, dict):
            st = fb.get("status", "-")
            att = fb.get("attempt", "-")
            runs = fb.get("recent_runs") if isinstance(fb.get("recent_runs"), list) else []
            run_info = f", recent_runs={len(runs)}" if runs else ""
            return f"tasks/{task_id}/feedback -> status={st}, attempt={att}{run_info}"
    except ApiError as exc:
        if exc.status not in (404, 405, 501):
            return f"tasks/{task_id}/feedback 返回 HTTP {exc.status} ({exc.code})"
    except Exception:
        pass

    try:
        st_resp = api_request(cfg, "GET", "agent/status", require_auth=True, timeout=20)
        if isinstance(st_resp, dict):
            for b in st_resp.get("batches") or []:
                for v in b.get("videos") or []:
                    for bucket in ("ready_nodes", "claimed_nodes", "waiting_human_nodes", "failed_nodes"):
                        for n in v.get(bucket) or []:
                            if n.get("task_id") == task_id:
                                return f"agent/status -> {bucket} status={n.get('status', bucket)} (video={v.get('video_no')}, node={n.get('node_key')})"
            return f"agent/status 已查询（任务 #{task_id} 未出现在未完成队列，可能已通过或已完成）"
    except Exception as exc:
        return f"状态查询失败: {redact_secrets(str(exc), cfg.secrets())}"
    return "未能确认任务状态"


def _post_submit_resilient(
    cfg: RuntimeConfig,
    task_id: int,
    payload: dict[str, Any],
    attempt_path: Path,
    idempotency_key: str,
) -> dict[str, Any]:
    url = build_api_url(cfg.url, "agent/submit")
    if not cfg.url:
        raise RuntimeError("未配置服务端地址，请传入 --url、设置 MUSE_HARNESS_URL 或先执行 login")
    if not cfg.token:
        raise RuntimeError("未配置 Agent Token，请传入 --token、设置 MUSE_HARNESS_TOKEN 或先执行 login")

    headers: dict[str, str] = {
        "Accept": "application/json",
        "Connection": "close",
        "Content-Type": "application/json; charset=utf-8",
        "Authorization": f"Bearer {cfg.token}",
        "Idempotency-Key": idempotency_key,
        "User-Agent": f"muse-harness-cli/{CLI_VERSION}",
    }
    data_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    is_loopback = _is_loopback_url(url)
    last_reason = ""

    # 0. On remote hosts with curl available, prefer curl --http1.1 directly with Idempotency-Key
    if _should_prefer_curl(url):
        for attempt in range(1, 3):
            try:
                parsed = _curl_post_json(
                    cfg,
                    "agent/submit",
                    data_bytes,
                    extra_headers={"Idempotency-Key": idempotency_key},
                    timeout=120,
                )
                _mark_submit_attempt_state(attempt_path, "completed")
                return parsed
            except ApiError as api_exc:
                if api_exc.status not in (502, 503, 504):
                    _mark_submit_attempt_state(attempt_path, "http_error")
                    raise
                last_reason = f"curl HTTP {api_exc.status}: {api_exc.message}"
                if attempt < 2:
                    time.sleep(0.4 * attempt)
            except Exception as exc:
                last_reason = redact_secrets(str(exc), cfg.secrets())
                if attempt < 2:
                    time.sleep(0.4 * attempt)

    # 1. Retry urllib up to 3 times with the SAME Idempotency-Key
    for attempt in range(1, 4):
        req = urllib.request.Request(url, data=data_bytes, headers=headers, method="POST")
        opener = (
            urllib.request.build_opener(urllib.request.ProxyHandler({}))
            if is_loopback
            else urllib.request.build_opener()
        )
        try:
            with opener.open(req, timeout=120) as resp:
                raw = resp.read()
                text = raw.decode("utf-8", errors="replace") if raw else "{}"
                parsed = parse_json_text(text) if text.strip() else {}
                _mark_submit_attempt_state(attempt_path, "completed")
                return parsed if isinstance(parsed, dict) else {"data": parsed}
        except urllib.error.HTTPError as exc:
            raw_err = b""
            try:
                raw_err = exc.read()
            except Exception:
                pass
            api_exc = _parse_http_error_payload(
                exc.code, raw_err, cfg, fallback_reason=str(exc.reason or "")
            )
            if exc.code in (502, 503, 504) and attempt < 3:
                last_reason = f"HTTP {exc.code}: {api_exc.message}"
                time.sleep(0.3 * attempt)
                continue
            _mark_submit_attempt_state(attempt_path, "http_error")
            raise api_exc from exc
        except (urllib.error.URLError, *TRANSIENT_HTTP_ERRORS) as exc:
            if isinstance(exc, urllib.error.URLError):
                last_reason = redact_secrets(str(exc.reason), cfg.secrets())
            else:
                last_reason = redact_secrets(f"{type(exc).__name__}: {exc}", cfg.secrets())
            if attempt < 3:
                time.sleep(0.25 * attempt)

    # 2. Fall back to curl with the SAME Idempotency-Key if urllib exhausted retries
    if _find_curl_bin():
        try:
            parsed = _curl_post_json(
                cfg,
                "agent/submit",
                data_bytes,
                extra_headers={"Idempotency-Key": idempotency_key},
                timeout=120,
            )
            _mark_submit_attempt_state(attempt_path, "completed")
            return parsed
        except ApiError as api_exc:
            if api_exc.status not in (502, 503, 504):
                _mark_submit_attempt_state(attempt_path, "http_error")
                raise
            last_reason = f"curl HTTP {api_exc.status}: {api_exc.message}"
        except Exception as exc:
            last_reason = redact_secrets(str(exc), cfg.secrets())

    # 3. Still ambiguous -> query GET agent/tasks/<id>/feedback or GET agent/status before raising
    state_diag = _query_ambiguous_submit_state(cfg, task_id)
    raise RuntimeError(
        f"POST {url} 经 3 次重试及 curl 兜底仍未确认送达 ({last_reason})；"
        f"服务端状态核查: [{state_diag}]；"
        f"本次 Idempotency-Key={idempotency_key} 已保留在 {attempt_path}，可安全重试 submit！"
    )


def _resolve_text_output_fallback(
    out_name: str,
    target_path: Path,
    proj_path: Path,
    vars_dict: dict[str, Any],
) -> Path | None:
    """Fallback artifact discovery for C4 storyboard/XML/report & A2_LOCK SRT naming variants."""
    prefix = str(vars_dict.get("prefix") or vars_dict.get("video_no") or "").strip().rstrip("_")
    cands: list[Path] = []
    out_clean = str(out_name or "").strip()

    if out_clean in ("编辑分镜表.csv", "编辑分镜表.md", "质检单.md", "成片_多轨.xml") or out_clean.endswith(("编辑分镜表.csv", "编辑分镜表.md")):
        for d in (proj_path / "06_合成", proj_path / "07_成品交付"):
            if not d.is_dir():
                continue
            if prefix:
                cands.append(d / f"{prefix}_{out_clean}")
            cands.append(d / out_clean)
            cands.extend(sorted(p for p in d.glob(f"*{out_clean}") if p.is_file()))
    elif out_clean == "delivery_manifest.json":
        for d in (proj_path / "07_成品交付", proj_path / "05_成品", proj_path / "06_合成"):
            cands.append(d / "delivery_manifest.json")
    elif out_clean in ("reviewed.srt", "核对版.srt"):
        cands.extend([
            proj_path / "03_人工核对" / "reviewed.srt",
            proj_path / "03_人工核对" / "核对版.srt",
            proj_path / "02_A字幕" / "字幕_待核对.srt",
        ])
    elif out_clean in ("SRT_LOCKED.srt", "SRT_LOCKED.sha256"):
        cands.extend([
            proj_path / "03_人工核对" / out_clean,
            proj_path / "07_成品交付" / (f"{prefix}_{out_clean}" if prefix else out_clean),
        ])

    for cand in cands:
        if cand.is_file():
            try:
                if target_path and not target_path.exists():
                    target_path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(cand, target_path)
                    return target_path
            except OSError:
                pass
            return cand
    return None


def _build_submit_payload(
    cfg: RuntimeConfig,
    task_id: int,
    *,
    project_dir: str | None = None,
    var_list: list[str] | None = None,
    manifest_path: str | None = None,
    artifact_specs: list[str] | None = None,
    link_specs: list[str] | None = None,
    probe_specs: list[str] | None = None,
    image_specs: list[str] | None = None,
    log_file: str | None = None,
    exit_code_override: int | None = None,
    skip_selftest: bool = False,
    dry_run: bool = False,
) -> tuple[dict[str, Any], dict[str, Any] | None, dict[str, Any]]:
    cache = load_task_cache(cfg, task_id)
    cache, _ = _refresh_live_task_context(cfg, task_id, cache)

    task_card = (cache or {}).get("task_card") or {}
    outputs_spec = task_card.get("outputs") if isinstance(task_card.get("outputs"), list) else []

    expected_kind_by_name: dict[str, str] = {}
    expected_names: set[str] = set()
    for out in outputs_spec:
        if isinstance(out, dict) and out.get("name"):
            oname = str(out["name"]).strip()
            expected_names.add(oname)
            expected_kind_by_name[oname] = str(
                out.get("kind") or ("probe" if out.get("probe") else "text")
            )
            for al in out.get("aliases") or []:
                al_str = str(al).strip()
                if al_str:
                    expected_names.add(al_str)

    overrides = parse_var_overrides(var_list, project_dir=project_dir)
    sub_node_key = str(
        ((cache or {}).get("task") or {}).get("node_key")
        or task_card.get("node_key")
        or ""
    ).strip()
    vars_dict = resolve_local_project_vars(
        build_effective_vars((cache or {}).get("resolved_vars"), overrides),
        cache=cache,
        node_key=sub_node_key,
        overrides=overrides,
    )
    proj_raw = str(vars_dict.get("project_dir") or "").strip()
    proj_path = Path(proj_raw) if proj_raw else None

    # 1. Explicit artifacts (preserving order; later specific flags override earlier ones)
    artifacts_by_name: dict[str, dict[str, Any]] = {}

    if manifest_path:
        resolved_manifest = _resolve_input_path(manifest_path, proj_path)
        for art in parse_artifacts_manifest(
            resolved_manifest,
            expected_kind_by_name,
            project_dir=proj_path,
            expected_names=expected_names or None,
        ):
            artifacts_by_name[art["name"]] = sanitize_artifact_dict(art)

    for spec in artifact_specs or []:
        if "=" not in spec:
            raise ValueError(f"--artifact 格式必须为 name=path，收到: {spec!r}")
        nm, p_str = spec.split("=", 1)
        norm_nm = normalize_artifact_name(nm.strip(), expected_names or None)
        art_path = _resolve_input_path(p_str.strip(), proj_path)
        art = load_text_artifact(norm_nm, art_path)
        artifacts_by_name[norm_nm] = art

    for spec in link_specs or []:
        if "=" not in spec:
            raise ValueError(f"--link 格式必须为 name=url，收到: {spec!r}")
        nm, url_val = spec.split("=", 1)
        norm_nm = normalize_artifact_name(nm.strip(), expected_names or None)
        artifacts_by_name[norm_nm] = {"name": norm_nm, "kind": "link", "url": url_val.strip()}

    for spec in probe_specs or []:
        if "=" not in spec:
            raise ValueError(f"--probe 格式必须为 name=path_or_json，收到: {spec!r}")
        nm, val_str = spec.split("=", 1)
        norm_nm = normalize_artifact_name(nm.strip(), expected_names or None)
        artifacts_by_name[norm_nm] = load_probe_artifact(norm_nm, val_str, project_dir=proj_path)

    for spec in image_specs or []:
        if "=" not in spec:
            raise ValueError(f"--image 格式必须为 name=path，收到: {spec!r}")
        nm, p_str = spec.split("=", 1)
        norm_nm = normalize_artifact_name(nm.strip(), expected_names or None)
        img_path = _resolve_input_path(p_str.strip(), proj_path)
        artifacts_by_name[norm_nm] = load_image_artifact(norm_nm, img_path)

    # 2. Auto-discover remaining task_card.outputs if cached
    missing_required_links: list[str] = []
    for out in outputs_spec:
        if not isinstance(out, dict):
            continue
        out_name = str(out.get("name") or "").strip()
        if not out_name:
            continue
        required = out.get("required", True) is not False
        raw_path = str(out.get("path") or "")
        resolved_path_str = render_template(raw_path, vars_dict).strip()
        resolved_base = _win_basename(resolved_path_str) if resolved_path_str else ""

        out_aliases = [str(a).strip() for a in (out.get("aliases") or []) if str(a).strip()]
        if (
            out_name in artifacts_by_name
            or normalize_artifact_name(out_name, expected_names or None) in artifacts_by_name
            or (resolved_base and resolved_base in artifacts_by_name)
            or any(al in artifacts_by_name for al in out_aliases)
        ):
            continue

        kind = str(out.get("kind") or ("probe" if out.get("probe") else "text")).strip()
        if kind == "link":
            found_var, link_val = lookup_template_var(vars_dict, out_name)
            link_str = str(link_val).strip() if found_var and link_val else ""
            if link_str:
                artifacts_by_name[out_name] = {"name": out_name, "kind": "link", "url": link_str}
            elif required:
                missing_required_links.append(out_name)
            continue

        if not resolved_path_str or "{{" in resolved_path_str:
            if required:
                print(
                    f"{_style_yellow('[WARN]')} 产物 {out_name} 路径未解析 ({resolved_path_str or '空'})，将交由服务端门禁裁决",
                    file=sys.stderr,
                )
            continue

        target_path = _resolve_input_path(resolved_path_str, proj_path)
        if kind == "probe":
            discovered_probe: dict[str, Any] | None = None
            if target_path.name.lower().endswith(".probe.json") and target_path.is_file():
                discovered_probe = load_probe_artifact(out_name, str(target_path), project_dir=proj_path)
            else:
                for cand in find_probe_json_candidates(target_path, out_name):
                    if cand.is_file():
                        discovered_probe = load_probe_artifact(out_name, str(cand), project_dir=proj_path)
                        break
                if discovered_probe is None and target_path.is_file():
                    discovered_probe = load_probe_artifact(out_name, str(target_path), project_dir=proj_path)
                if discovered_probe is None and out_name == "denoised_audio" and proj_path is not None:
                    dn_probe_cand = discover_denoised_audio_file(
                        proj_path,
                        demand=((cache or {}).get("video") or {}).get("demand") if isinstance((cache or {}).get("video"), dict) else None,
                        vars_dict=vars_dict,
                    )
                    if dn_probe_cand is not None:
                        discovered_probe = load_probe_artifact(out_name, str(dn_probe_cand), project_dir=proj_path)
                if discovered_probe is None and out_name == "tts_voice" and proj_path is not None:
                    for alt_tts in (
                        proj_path / "00_素材" / "tts_voice.probe.json",
                        proj_path / "00_素材" / "tts_voice.wav",
                        proj_path / "00_素材" / "tts_voice.mp3",
                        proj_path / "00_素材" / "tts_voice.m4a",
                    ):
                        if alt_tts.is_file():
                            discovered_probe = load_probe_artifact(out_name, str(alt_tts), project_dir=proj_path)
                            break
                if discovered_probe is None and out_name == "bg_motion" and proj_path is not None:
                    for alt_bg in (
                        proj_path / "00_素材" / "bg_motion.probe.json",
                        proj_path / "00_素材" / "bg_motion.mp4",
                        proj_path / "00_素材" / "背景视频.mp4",
                    ):
                        if alt_bg.is_file():
                            discovered_probe = load_probe_artifact(out_name, str(alt_bg), project_dir=proj_path)
                            break
                if discovered_probe is None and out_name in ("raw_audio", "source_audio", "denoised_audio") and target_path.parent.is_dir():
                    audio_cands = sorted(
                        p for p in target_path.parent.iterdir()
                        if p.is_file()
                        and p.suffix.lower() in AUDIO_FALLBACK_EXTS
                        and not _is_placeholder_media_name(p.name)
                        and (out_name != "denoised_audio" or _is_enhanced_audio_name(p.name))
                    )
                    if audio_cands:
                        discovered_probe = load_probe_artifact(out_name, str(audio_cands[0]), project_dir=proj_path)
                # B5/B6: Nonexistent Windows absolute path for raw_audio/denoised_audio/raw_video -> scan <project_dir>/00_原片/
                if (
                    discovered_probe is None
                    and out_name in ("raw_audio", "source_audio", "denoised_audio", "raw_video")
                    and proj_path is not None
                    and (_is_windows_abs_path(resolved_path_str) or target_path.is_absolute() or not target_path.parent.is_dir())
                ):
                    scanned = _scan_original_media_dir_for_probe(
                        proj_path / "00_原片",
                        out_name,
                        target_basename=_win_basename(resolved_path_str),
                    )
                    if scanned is not None:
                        discovered_probe = load_probe_artifact(out_name, str(scanned), project_dir=proj_path)
            if discovered_probe is not None:
                artifacts_by_name[out_name] = discovered_probe
            elif required:
                print(
                    f"{_style_yellow('[WARN]')} 未自动发现必需 probe {out_name} ({target_path})，将交由服务端门禁裁决",
                    file=sys.stderr,
                )
        elif kind == "image":
            if target_path.is_file():
                artifacts_by_name[out_name] = load_image_artifact(out_name, target_path)
            elif required:
                print(
                    f"{_style_yellow('[WARN]')} 未自动发现必需图片 {out_name} ({target_path})，将交由服务端门禁裁决",
                    file=sys.stderr,
                )
        else:
            resolved_text_path: Path | None = target_path if target_path.is_file() else None
            if resolved_text_path is None and proj_path is not None:
                resolved_text_path = _resolve_text_output_fallback(out_name, target_path, proj_path, vars_dict)
            if resolved_text_path is not None and resolved_text_path.is_file():
                art = load_text_artifact(out_name, resolved_text_path)
                if kind == "peaks":
                    art["kind"] = "peaks"
                artifacts_by_name[out_name] = art
            elif required:
                print(
                    f"{_style_yellow('[WARN]')} 未自动发现必需产物 {out_name} ({target_path})，将交由服务端门禁裁决",
                    file=sys.stderr,
                )

    if missing_required_links and not dry_run:
        raise ValueError(
            f"缺少必需链接产物（请用 --link <name>=<url> 传入）: {', '.join(missing_required_links)}"
        )

    # 2b. Pre-submit A2_LOCK freshness guard (block stale local files BEFORE calling /api/agent/submit)
    if not dry_run:
        _validate_a2_lock_freshness(task_id, cache, task_card, vars_dict, artifacts_by_name)

    # 3. Selftest & script_hashes
    wf_dir = cfg.workflow_dir
    if skip_selftest:
        selftest_ok = False
        wf_ver, _ = read_version_manifest_meta(wf_dir)
    else:
        st = run_workflow_selftest(wf_dir)
        selftest_ok = bool(st["selftest_ok"])
        wf_ver = st["workflow_version"]

    script_hashes = compute_script_hashes(wf_dir)

    # 4. Merge run_<id>.json
    run_cache = load_run_cache(cfg, task_id) or {}
    started_at = str(run_cache.get("started_at") or utc_now_iso())
    duration_s = float(run_cache.get("duration_s") or 0.0)
    exit_code = int(exit_code_override) if exit_code_override is not None else int(run_cache.get("exit_code") or 0)

    if log_file:
        _, log_text = read_utf8_bytes(_resolve_input_path(log_file, proj_path))
    else:
        log_text = str(run_cache.get("log_text") or "")

    payload = {
        "task_id": int(task_id),
        "started_at": started_at,
        "exit_code": exit_code,
        "duration_s": duration_s,
        "log_text": redact_secrets(log_text, cfg.secrets()),
        "cli_version": CLI_VERSION,
        "selftest_ok": selftest_ok,
        "workflow_version": wf_ver,
        "script_hashes": script_hashes,
        "artifacts": [sanitize_artifact_dict(a) for a in artifacts_by_name.values()],
    }
    _enforce_submit_payload_size_limit(payload)
    return payload, cache, vars_dict


def _perform_submit(
    cfg: RuntimeConfig,
    task_id: int,
    *,
    project_dir: str | None = None,
    var_list: list[str] | None = None,
    manifest_path: str | None = None,
    artifact_specs: list[str] | None = None,
    link_specs: list[str] | None = None,
    probe_specs: list[str] | None = None,
    image_specs: list[str] | None = None,
    log_file: str | None = None,
    exit_code_override: int | None = None,
    skip_selftest: bool = False,
) -> tuple[bool, dict[str, Any]]:
    payload, cache, vars_dict = _build_submit_payload(
        cfg,
        task_id,
        project_dir=project_dir,
        var_list=var_list,
        manifest_path=manifest_path,
        artifact_specs=artifact_specs,
        link_specs=link_specs,
        probe_specs=probe_specs,
        image_specs=image_specs,
        log_file=log_file,
        exit_code_override=exit_code_override,
        skip_selftest=skip_selftest,
        dry_run=False,
    )

    attempt_num = int(((cache or {}).get("task") or {}).get("attempt") or 0)
    payload_sig = _compute_submit_payload_sig(task_id, attempt_num, payload)
    attempt_path, idempotency_key = _get_or_create_submit_idempotency_key(
        cfg, task_id, attempt_num, payload_sig
    )
    payload["idempotency_key"] = idempotency_key
    _enforce_submit_payload_size_limit(payload)

    resp = _post_submit_resilient(cfg, task_id, payload, attempt_path, idempotency_key)
    all_passed = resp.get("all_passed") is True
    if all_passed:
        try:
            _best_effort_upload_review_audio(cfg, cache, resp, vars_dict, project_dir)
        except Exception as exc:
            # Best-effort review audio upload must never fail submit
            print(
                f"[WARN] [review-audio] 自动上传审查音轨失败（不影响任务提交）: "
                f"{redact_secrets(str(exc), cfg.secrets())}",
                file=sys.stderr,
            )
    return all_passed, resp


def _print_submit_result(
    resp: dict[str, Any],
    *,
    compact: bool = False,
    fallback_task_id: int | None = None,
    fallback_node_key: str = "",
) -> None:
    task = resp.get("task") or {}
    all_passed = resp.get("all_passed") is True
    cb = resp.get("circuit_breaker") or {}
    is_frozen = bool(cb.get("triggered")) or str(task.get("status") or "").strip().lower() == "frozen"
    eff_tid = task.get("id") if task.get("id") is not None else (fallback_task_id if fallback_task_id is not None else "-")
    eff_node = str(task.get("node_key") or fallback_node_key or "-").strip() or "-"
    review_url = str(resp.get("review_url") or "").strip()
    if compact and all_passed and not is_frozen:
        print(f"[SUBMIT PASS] #{eff_tid} {eff_node}")
        if review_url:
            print(f"  [REVIEW_DIRECT_URL] {review_url}")
        for extra in _collect_compact_warnings_and_notices(resp, max_lines=1):
            print(f"  {extra}")
        return

    status_badge = _style_green("ALL PASSED") if all_passed else _style_red("FAILED")
    print(
        f"[submit] 任务 #{eff_tid} ({eff_node}) "
        f"-> status={task.get('status', '-')}, run_id={resp.get('run_id', '-')}, {status_badge}"
    )
    if review_url:
        print(_style_green(f"  [审核直达链接] {review_url}"))
    gate_results = resp.get("gate_results") or []
    for gr in gate_results:
        g_ok = bool(gr.get("passed"))
        tag = _style_green("PASS") if g_ok else _style_red("FAIL")
        sev = gr.get("severity", "hard")
        print(f"  [{tag}] {gr.get('gate_key')} ({sev}): {gr.get('message', '')}")

    if not all_passed:
        failed_gates = [gr for gr in gate_results if isinstance(gr, dict) and not gr.get("passed")]
        if not failed_gates and isinstance(task.get("feedback"), dict):
            fb_gates = task["feedback"].get("failed_gates")
            if isinstance(fb_gates, list):
                failed_gates = [g for g in fb_gates if isinstance(g, dict)]
        if failed_gates:
            print(_style_red("  ========== 门禁失败明细 (FAILED GATES) =========="))
            for fg in failed_gates:
                gk = fg.get("gate_key") or "UNKNOWN_GATE"
                sev = fg.get("severity", "hard")
                msg = fg.get("message") or "(无详细说明)"
                print(_style_red(f"  ✗ {gk} ({sev}): {msg}"))
                hint = str((fg.get("metrics") or {}).get("hint") or "").strip() if isinstance(fg.get("metrics"), dict) else ""
                if hint and hint not in msg:
                    print(_style_yellow(f"    ↳ 建议: {hint}"))
            print(_style_red("  ================================================="))

    cb = resp.get("circuit_breaker") or {}
    if cb.get("triggered"):
        tripped = ", ".join(str(g.get("gate_key")) for g in (cb.get("tripped_gates") or []))
        frozen_ids = cb.get("frozen_task_ids") or resp.get("frozen_task_ids") or []
        print(
            _style_red(
                f"  [熔断警告] 触发整列熔断 (node={cb.get('node_key')}, gates={tripped}, frozen_tasks={frozen_ids})！请立即排查并用 block 上报补丁。"
            )
        )
    elif task.get("status") == "frozen":
        print(_style_red("  [熔断提示] 当前任务已被冻结 (frozen)，禁止强行重提，请检查门禁原因或执行 block。"))
    elif all_passed:
        print("  [提示] 看板已同步，请继续执行 harness_cli.py claim 或 harness_cli.py status 检查下一节点。")

    cs = resp.get("credit_summary")
    if isinstance(cs, dict):
        rate_str = _format_on_time_rate(cs.get("on_time_rate"))
        print(
            f"  [信用分] {cs.get('credit_score', '-')}/100 "
            f"(tier={cs.get('tier', 'normal')}, strikes={int(cs.get('strikes') or 0)}, 准时率={rate_str})"
        )
    _print_notices(resp.get("notices"))


def _auto_sync_fetch_files_for_run(
    cfg: RuntimeConfig,
    task_id: int,
    cache: dict[str, Any],
    vars_dict: dict[str, Any],
    *,
    force: bool = False,
    project_dir: str | None = None,
    var_list: list[str] | None = None,
) -> tuple[bool, list[dict[str, Any]], list[str]]:
    """Sync available fetch_files before `run` when missing or local SHA-256 differs from server."""
    if force:
        return _perform_fetch(cfg, task_id, project_dir=project_dir, var_list=var_list)

    task_card = cache.get("task_card") if isinstance(cache.get("task_card"), dict) else {}
    fetch_files = (
        list(cache.get("fetch_files") or [])
        if cache.get("fetch_files") is not None
        else list(task_card.get("fetch_files") or [])
    )
    if not fetch_files:
        return True, [], []

    node_key = str(
        (cache.get("task") or {}).get("node_key")
        or task_card.get("node_key")
        or ""
    ).strip()
    is_a2_lock = node_key in ("A2_LOCK", "KB_A2_LOCK")

    records: list[dict[str, Any]] = []
    errors: list[str] = []
    cache_dirty = False

    for ff in fetch_files:
        if not isinstance(ff, dict) or ff.get("available") is not True:
            continue
        art_name = str(ff.get("artifact") or ff.get("name") or "").strip()
        if not art_name:
            continue
        ff_from = ff.get("from_node")
        optional = bool(ff.get("optional", False))
        raw_dest = str(ff.get("dest") or art_name)
        resolved_dest = render_template(raw_dest, vars_dict).strip()
        dest_path = Path(resolved_dest) if resolved_dest else Path(art_name)

        expected_sha = str(ff.get("sha256") or "").strip().lower()
        sync_reason = ""
        if not dest_path.is_file():
            sync_reason = "missing"
        elif expected_sha:
            try:
                local_sha = sha256_bytes(dest_path.read_bytes()).lower()
            except OSError:
                local_sha = ""
            if local_sha != expected_sha:
                sync_reason = f"sha_mismatch(local={local_sha[:12] or 'err'}, server={expected_sha[:12]})"

        if not sync_reason:
            continue

        try:
            art = _fetch_single_artifact(cfg, task_id, art_name, from_node=ff_from)
        except ApiError as exc:
            if exc.status == 404 and optional:
                records.append({
                    "name": art_name,
                    "from_node": ff_from,
                    "dest": str(dest_path),
                    "optional": True,
                    "status": "skipped_404",
                })
                continue
            errors.append(f"自动同步必需文件 {art_name} 失败 ({exc.code}): {exc.message}")
            continue
        except Exception as exc:
            errors.append(f"自动同步 {art_name} 失败: {exc}")
            continue

        try:
            rec = _write_fetched_artifact(
                art,
                dest_path,
                art_name=art_name,
                from_node=ff_from,
                unlock_lock_outputs=is_a2_lock,
            )
            rec["sync_reason"] = sync_reason
            records.append(rec)
            if _update_cached_fetch_file_meta(cache, art_name, ff_from, rec):
                cache_dirty = True
        except Exception as exc:
            errors.append(f"自动写入 {art_name} 失败: {exc}")

    if cache_dirty:
        write_json_file(cfg.task_cache_path(task_id), cache)

    return len(errors) == 0, records, errors


def _unlock_a2_lock_dirs_for_task(
    cache: dict[str, Any],
    task_card: dict[str, Any],
    vars_dict: dict[str, Any],
) -> list[str]:
    """Unlock pre-existing read-only SRT_LOCKED.* files across candidate A2_LOCK output directories."""
    candidate_dirs: list[Path] = []
    fetch_files = (
        cache.get("fetch_files")
        if isinstance(cache.get("fetch_files"), list)
        else (task_card.get("fetch_files") if isinstance(task_card.get("fetch_files"), list) else [])
    )
    for ff in fetch_files:
        if isinstance(ff, dict):
            raw_dest = str(ff.get("dest") or "").strip()
            resolved = render_template(raw_dest, vars_dict).strip() if raw_dest else ""
            if resolved and "{{" not in resolved:
                candidate_dirs.append(Path(resolved).parent)
    for out in task_card.get("outputs") or []:
        if isinstance(out, dict):
            raw_path = str(out.get("path") or "").strip()
            resolved = render_template(raw_path, vars_dict).strip() if raw_path else ""
            if resolved and "{{" not in resolved:
                candidate_dirs.append(Path(resolved).parent)
    proj_str = str(vars_dict.get("project_dir") or "").strip()
    if proj_str:
        candidate_dirs.append(Path(proj_str) / "03_人工核对")

    unlocked: list[str] = []
    seen: set[Path] = set()
    for d in candidate_dirs:
        try:
            key = d.resolve()
        except OSError:
            key = d
        if key in seen:
            continue
        seen.add(key)
        unlocked.extend(_unlock_a2_lock_outputs(d))
    return unlocked


def _build_a0_denoise_pending_guide(task_id: int, vars_dict: dict[str, Any]) -> dict[str, Any]:
    proj_str = str(vars_dict.get("project_dir") or "").strip()
    proj_path = Path(proj_str) if (proj_str and "{{" not in proj_str) else None
    src_file = discover_source_audio_file(proj_path, vars_dict=vars_dict) if (proj_path and proj_path.is_dir()) else None
    raw_ref = str(vars_dict.get("raw_audio") or "").strip()
    if src_file is not None:
        src_display = str(src_file)
        src_stem = src_file.stem
    elif raw_ref and "{{" not in raw_ref:
        src_display = raw_ref
        src_stem = Path(_win_basename(raw_ref)).stem or "<source_stem>"
    else:
        src_display = str(proj_path / "00_原片" / "<源音频文件>") if proj_path else "00_原片/<源音频文件>"
        src_stem = "<source_stem>"

    expected_denoised = (
        str(proj_path / "00_原片" / f"{src_stem}-enhanced-v2.mp3")
        if proj_path is not None
        else f"00_原片/{src_stem}-enhanced-v2.mp3"
    )
    steps = [
        f"1) 源音频已就绪路径: {src_display}",
        "2) 打开 https://podcast.adobe.com/en/enhance（严格单文件单新会话 1 file = 1 fresh session；保持 Enhance v2 默认参数 Speech 50% / Music 10% / Background 10%；等待处理完成，期间切勿刷新或关闭页面）",
        f"3) 下载增强音频保存至 {expected_denoised}（若浏览器因非 ASCII 中文文件名清洗成 __*-enhanced-v2.mp3，必须还原为 {src_stem}-enhanced-v2.mp3），完成后重新运行: harness_cli.py run --task-id {task_id}",
        f"4) 【红线】若页面出现登录墙 (login wall)、验证码 (CAPTCHA) 或上传/处理卡死 (upload hang)，严禁循环重试或用未降噪原音频顶替，请立即运行 `harness_cli.py ask --task-id {task_id} --urgent --message \"A0_DENOISE 遇到登录墙/验证码/卡死，请协助\"` 通知用户！",
    ]
    return {
        "code": "A0_DENOISE_PENDING_ENHANCE",
        "status": "pending_enhance",
        "task_id": task_id,
        "source_audio": src_display,
        "expected_denoised_audio": expected_denoised,
        "enhance_url": "https://podcast.adobe.com/en/enhance",
        "enhance_defaults": {"version": "Enhance v2", "speech": "50%", "music": "10%", "background": "10%"},
        "steps": steps,
    }


def _extract_a2_mismatch_report_summary(
    vars_dict: dict[str, Any],
    prepared_cmds: list[str],
    *,
    max_lines: int = 60,
    max_chars: int = 4000,
) -> tuple[Path | None, str]:
    proj_str = str(vars_dict.get("project_dir") or "").strip()
    proj_path = Path(proj_str) if (proj_str and "{{" not in proj_str) else None

    candidates: list[Path] = []
    for cmd_s in prepared_cmds:
        m = re.search(r'--out-check-report(?:\s+|=)(?:"([^"]+)"|\'([^\']+)\'|(\S+))', cmd_s)
        if m:
            raw_rep = (m.group(1) or m.group(2) or m.group(3) or "").strip()
            if raw_rep:
                candidates.append(_resolve_input_path(raw_rep, proj_path))
    if proj_path is not None:
        candidates.extend([
            proj_path / "02_A字幕" / "文案音频核对报告.md",
            proj_path / "03_人工核对" / "文案音频核对报告.md",
            proj_path / "文案音频核对报告.md",
        ])

    seen: set[str] = set()
    for cand in candidates:
        key = str(cand)
        if key in seen:
            continue
        seen.add(key)
        if not _is_nonempty_file(cand):
            continue
        try:
            raw_txt = cand.read_bytes().decode("utf-8-sig", errors="replace").strip()
        except OSError:
            continue
        if not raw_txt:
            continue
        lines = [ln.rstrip() for ln in raw_txt.splitlines()]
        kept = lines[:max_lines]
        summary = "\n".join(kept).strip()
        if len(lines) > max_lines:
            summary += f"\n... (共 {len(lines)} 行，完整报告见 {cand})"
        if len(summary) > max_chars:
            summary = summary[:max_chars].rstrip() + f"\n... (完整报告见 {cand})"
        return cand, summary
    return None, ""


def cmd_run(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    task_id = int(args.task_id)
    cache = load_task_cache(cfg, task_id)
    if cache is None:
        recovered_ctx, _ = _refresh_live_task_context(cfg, task_id, None)
        if isinstance(recovered_ctx, dict) and isinstance(recovered_ctx.get("task"), dict):
            cache = recovered_ctx
            write_json_file(cfg.task_cache_path(task_id), cache)
            if not cfg.json_mode:
                print(
                    _style_yellow(
                        f"[run 自动补卡] 本地缺少 {cfg.task_cache_path(task_id).name}，已从服务端 context 自动恢复缓存并继续执行。"
                    ),
                    file=sys.stderr,
                )
        else:
            print(
                f"错误: 未找到缓存任务 {cfg.task_cache_path(task_id)}，且无法从服务端拉取上下文，请先执行 claim",
                file=sys.stderr,
            )
            return 1
    else:
        cache, _ = _refresh_live_task_context(cfg, task_id, cache)
    assert cache is not None
    task_card = cache.get("task_card") or {}
    node_key = str(
        (cache.get("task") or {}).get("node_key")
        or task_card.get("node_key")
        or ""
    ).strip()
    overrides = parse_var_overrides(args.var, project_dir=getattr(args, "project_dir", None))
    base_eff_vars = build_effective_vars(cache.get("resolved_vars"), overrides)
    vars_dict = resolve_local_project_vars(
        base_eff_vars,
        cache=cache,
        node_key=node_key,
        overrides=overrides,
    )

    raw_cmds = task_card.get("init_commands") if args.init else task_card.get("commands")
    cmd_list = [str(c) for c in (raw_cmds or [])]

    def _prepare_commands(vdict: dict[str, Any]) -> list[str]:
        out_cmds: list[str] = []
        for raw_c in cmd_list:
            rendered = rewrite_python_command(render_command_template(raw_c, vdict))
            if not args.init:
                rendered = _maybe_inject_a2_transcript_arg(rendered, vdict, node_key=node_key)
            out_cmds.append(rendered)
        return out_cmds

    prepared_cmds = _prepare_commands(vars_dict)

    raw_allow = task_card.get("allow_exit_codes")
    allow_codes = [int(c) for c in raw_allow] if isinstance(raw_allow, list) and raw_allow else [0]

    run_cwd = str(cfg.workflow_dir) if (cfg.workflow_dir and cfg.workflow_dir.is_dir()) else str(Path.cwd())

    if args.dry_run:
        if cfg.json_mode:
            print_json({
                "ok": True,
                "dry_run": True,
                "task_id": task_id,
                "node_key": node_key or None,
                "cwd": run_cwd,
                "allow_exit_codes": allow_codes,
                "commands": prepared_cmds,
            })
        else:
            print(f"[run --dry-run] task=#{task_id}, cwd={run_cwd}, allow_exit_codes={allow_codes}")
            for idx, c in enumerate(prepared_cmds, 1):
                print(f"  {idx}. {c}")
            if not prepared_cmds:
                print("  (无命令可执行)")
        return 0

    compact_mode = (not cfg.json_mode) and _is_compact(args)

    if args.auto_fetch or not getattr(args, "no_auto_fetch", False):
        fetch_ok, fetch_recs, fetch_errs = _auto_sync_fetch_files_for_run(
            cfg,
            task_id,
            cache,
            vars_dict,
            force=bool(args.auto_fetch),
            project_dir=getattr(args, "project_dir", None),
            var_list=args.var,
        )
        if not cfg.json_mode and not compact_mode:
            for rec in fetch_recs:
                if rec["status"] == "fetched":
                    reason_part = f" [{rec['sync_reason']}]" if rec.get("sync_reason") else ""
                    print(
                        f"[auto-fetch] {rec['name']} -> {rec['dest']} "
                        f"(SHA-256={rec['sha256'][:12]}...){reason_part}"
                    )
                    if rec.get("unlocked_files"):
                        print(f"[auto-fetch] 已解锁只读文件: {', '.join(rec['unlocked_files'])}")
        if not fetch_ok:
            for err in fetch_errs:
                print(f"{_style_red('[ERR]')} {err}", file=sys.stderr)
            return 1
        if fetch_recs:
            vars_dict = resolve_local_project_vars(
                base_eff_vars,
                cache=cache,
                node_key=node_key,
                overrides=overrides,
            )
            prepared_cmds = _prepare_commands(vars_dict)

    if node_key in ("A2_LOCK", "KB_A2_LOCK"):
        unlocked_before_run = _unlock_a2_lock_dirs_for_task(cache, task_card, vars_dict)
        if unlocked_before_run and not cfg.json_mode and not compact_mode:
            print(f"[run] 已解锁只读锁定文件: {', '.join(unlocked_before_run)}")

    started_at = utc_now_iso()
    t0 = time.monotonic()
    stop_event = threading.Event()
    run_lease = int(args.lease_seconds) if getattr(args, "lease_seconds", None) is not None else None
    hb_thread = _start_heartbeat_thread(cfg, task_id, run_lease, stop_event, task_cache=cache)

    log_lines: list[str] = []
    final_exit_code = 0
    cmd_records: list[dict[str, Any]] = []
    child_env = dict(os.environ)
    child_env["PYTHONUTF8"] = "1"
    child_env["PYTHONIOENCODING"] = "utf-8"
    _apply_lang_env_vars(child_env, vars_dict, cache=cache)
    is_audio_check_node = (
        node_key in ("A2_BUILD", "KB_A2")
        or any(("a2_build_srt.py" in c or "kb_a2.py" in c) for c in prepared_cmds)
    )
    if is_audio_check_node:
        key_sync = _sync_agent_runtime_keys(cfg, None, fetch_if_missing=True)
        if key_sync.get("key"):
            child_env["GEMINI_API_KEY"] = str(key_sync["key"])

    try:
        for idx, cmd_str in enumerate(prepared_cmds, 1):
            log_lines.append(f"$ {cmd_str}")
            if not cfg.json_mode and not compact_mode:
                print(f"[run {idx}/{len(prepared_cmds)}] {cmd_str}")

            cmd_t0 = time.monotonic()
            proc = subprocess.run(
                cmd_str,
                shell=True,
                cwd=run_cwd,
                env=child_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=False,
            )
            cmd_elapsed = round(time.monotonic() - cmd_t0, 2)
            out_txt = proc.stdout.decode("utf-8", errors="replace") if proc.stdout else ""
            out_txt = redact_secrets(out_txt, cfg.secrets())
            rc = int(proc.returncode)
            if out_txt:
                log_lines.append(out_txt.rstrip("\n"))
                if not cfg.json_mode:
                    if not compact_mode:
                        print(out_txt, end="" if out_txt.endswith("\n") else "\n")
                    elif rc != 0:
                        print(
                            f"[RUN EXIT={rc}] ({idx}/{len(prepared_cmds)}, {cmd_elapsed:.1f}s) $ {cmd_str}",
                            file=sys.stderr,
                        )
                        print(out_txt, end="" if out_txt.endswith("\n") else "\n", file=sys.stderr)
            if not cfg.json_mode and compact_mode and rc == 0:
                print(f"[RUN OK] ({idx}/{len(prepared_cmds)}, {cmd_elapsed:.1f}s)")

            final_exit_code = rc
            cmd_records.append({"command": cmd_str, "exit_code": rc, "elapsed_s": cmd_elapsed})
            if rc not in allow_codes:
                log_lines.append(f"[ABORT] exit_code={rc} not in allow_exit_codes={allow_codes}")
                break

        if not prepared_cmds:
            log_lines.append("(no commands configured)")
            if not cfg.json_mode and compact_mode:
                print("[RUN OK] (0/0, 0.0s)")
    finally:
        stop_event.set()
        hb_thread.join(timeout=2.0)

    finished_at = utc_now_iso()
    duration_s = round(time.monotonic() - t0, 3)
    full_log = redact_secrets("\n".join(log_lines), cfg.secrets())
    run_record: dict[str, Any] = {
        "task_id": task_id,
        "started_at": started_at,
        "finished_at": finished_at,
        "duration_s": duration_s,
        "exit_code": final_exit_code,
        "allow_exit_codes": allow_codes,
        "commands": cmd_records,
        "log_text": full_log,
    }

    allowed = final_exit_code in allow_codes
    if not allowed:
        is_a0_pending = (
            final_exit_code == 2
            and (
                node_key == "A0_DENOISE"
                or any("a0_denoise_check.py" in c for c in prepared_cmds)
                or "A0_DENOISE_PENDING_ENHANCE" in full_log
            )
        )
        if is_a0_pending:
            guide = _build_a0_denoise_pending_guide(task_id, vars_dict)
            run_record["status"] = "pending_enhance"
            run_record["code"] = "A0_DENOISE_PENDING_ENHANCE"
            run_record["denoise_guide"] = guide
            write_json_file(cfg.run_cache_path(task_id), run_record)
            if cfg.json_mode:
                print_json({
                    "ok": False,
                    "code": "A0_DENOISE_PENDING_ENHANCE",
                    "pending_enhance": True,
                    "denoise_guide": guide,
                    "run": run_record,
                })
            else:
                print(
                    _style_stream(
                        f"\n================ ⏸ A0_DENOISE 待执行降噪指引 (A0_DENOISE_PENDING_ENHANCE) ================",
                        "1;33",
                        sys.stderr,
                    ),
                    file=sys.stderr,
                )
                print(
                    f"  任务 #{task_id} 尚未检测到降噪后音频 (exit_code=2，非脚本崩溃)，请严格按以下步骤操作：",
                    file=sys.stderr,
                )
                for step_line in guide["steps"]:
                    print(f"  {step_line}", file=sys.stderr)
                print(
                    _style_stream(
                        "==========================================================================================",
                        "1;33",
                        sys.stderr,
                    ),
                    file=sys.stderr,
                )
            return 2

        is_a2_cmd = (
            node_key in ("A2_BUILD", "KB_A2")
            or any(("a2_build_srt.py" in c or "kb_a2.py" in c) for c in prepared_cmds)
        )
        rep_path, rep_summary = (
            _extract_a2_mismatch_report_summary(vars_dict, prepared_cmds)
            if is_a2_cmd
            else (None, "")
        )
        if rep_path is not None and rep_summary:
            rep_summary = redact_secrets(rep_summary, cfg.secrets())
            run_record["mismatch_report_path"] = str(rep_path)
            run_record["mismatch_report_summary"] = rep_summary

        write_json_file(cfg.run_cache_path(task_id), run_record)
        if cfg.json_mode:
            err_out: dict[str, Any] = {"ok": False, "run": run_record}
            if rep_path is not None and rep_summary:
                err_out["code"] = "A2_SCRIPT_AUDIO_MISMATCH"
                err_out["mismatch_report_path"] = str(rep_path)
                err_out["mismatch_report"] = rep_summary
            print_json(err_out)
        else:
            print(
                f"{_style_red('[run FAIL]')} task=#{task_id} exit_code={final_exit_code} "
                f"(允许退出码: {allow_codes})，记录已保存至 {cfg.run_cache_path(task_id)}",
                file=sys.stderr,
            )
            if rep_path is not None and rep_summary:
                print(
                    _style_stream(
                        f"========== ❌ 文案与音频核对不一致报告 ({rep_path}) ==========",
                        "1;31",
                        sys.stderr,
                    ),
                    file=sys.stderr,
                )
                print(rep_summary, file=sys.stderr)
                print(
                    _style_stream(
                        "============================================================================",
                        "1;31",
                        sys.stderr,
                    ),
                    file=sys.stderr,
                )
        return 1

    write_json_file(cfg.run_cache_path(task_id), run_record)

    if args.auto_submit:
        all_passed, submit_resp = _perform_submit(
            cfg,
            task_id,
            project_dir=getattr(args, "project_dir", None),
            var_list=args.var,
        )
        if cfg.json_mode:
            print_json({"ok": all_passed, "run": run_record, "submit": submit_resp})
        else:
            _print_submit_result(
                submit_resp,
                compact=compact_mode,
                fallback_task_id=task_id,
                fallback_node_key=node_key,
            )
        return 0 if all_passed else 1

    if cfg.json_mode:
        print_json({"ok": True, "run": run_record})
    elif not compact_mode:
        print(
            f"[run PASS] task=#{task_id} exit_code={final_exit_code} "
            f"(duration={duration_s}s) -> {cfg.run_cache_path(task_id)}"
        )
    return 0


def cmd_submit(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    task_id = int(args.task_id)
    cached_before = load_task_cache(cfg, task_id) or {}
    fallback_node_key = str(
        (cached_before.get("task") or {}).get("node_key")
        or (cached_before.get("task_card") or {}).get("node_key")
        or ""
    ).strip()
    all_passed, resp = _perform_submit(
        cfg,
        task_id,
        project_dir=getattr(args, "project_dir", None),
        var_list=args.var,
        manifest_path=args.artifacts,
        artifact_specs=args.artifact,
        link_specs=args.link,
        probe_specs=args.probe,
        image_specs=args.image,
        log_file=args.log_file,
        exit_code_override=args.exit_code,
        skip_selftest=bool(args.skip_selftest),
    )
    if cfg.json_mode:
        print_json(resp)
    else:
        _print_submit_result(
            resp,
            compact=_is_compact(args),
            fallback_task_id=task_id,
            fallback_node_key=fallback_node_key,
        )
    return 0 if all_passed else 1


B_TABLE_PLACEHOLDER_TOKENS = ("placeholder", "standin", "dummy", "todo", "synth_")


def _is_b_table_filled(project_dir: Path | str) -> bool:
    """Return True iff 04_B语义/b_table.tsv has >=1 filled data rows and b_meta.json has valid bgm.track_path."""
    proj = Path(project_dir)
    tsv_path = proj / "04_B语义" / "b_table.tsv"
    meta_path = proj / "04_B语义" / "b_meta.json"
    if not tsv_path.is_file() or not meta_path.is_file():
        return False
    try:
        with tsv_path.open("r", encoding="utf-8-sig", newline="") as fh:
            raw_rows = list(csv.reader(fh, delimiter="\t"))
    except Exception:
        return False
    rows = [r for r in raw_rows if any(c.strip() for c in r)]
    if len(rows) < 2:
        return False
    header = [c.strip() for c in rows[0]]
    sec_idx = header.index("段落类型") if "段落类型" in header else 3
    for row in rows[1:]:
        if len(row) <= sec_idx or not row[sec_idx].strip():
            return False
    try:
        meta = safe_load_json_file(meta_path)
    except Exception:
        return False
    if not isinstance(meta, dict):
        return False
    bgm = meta.get("bgm")
    if not isinstance(bgm, dict):
        return False
    track_path = bgm.get("track_path")
    if not isinstance(track_path, str) or not track_path.strip():
        return False
    low_tp = track_path.strip().lower()
    if any(tok in low_tp for tok in B_TABLE_PLACEHOLDER_TOKENS):
        return False
    return True


def _strip_b_template_force_flags(cmd: str) -> str:
    if "make_b_table_template.py" not in (cmd or ""):
        return cmd
    return re.sub(r"(?<!\S)--(?:force|overwrite)(?!\S)", "", cmd).strip()


def _resolve_autopilot_project_dir(
    resp: dict[str, Any],
    args: argparse.Namespace,
    cfg: RuntimeConfig,
) -> str:
    rv = resp.get("resolved_vars") if isinstance(resp.get("resolved_vars"), dict) else {}
    video = resp.get("video") if isinstance(resp.get("video"), dict) else {}
    task = resp.get("task") if isinstance(resp.get("task"), dict) else {}
    raw_proj = str(rv.get("project_dir") or "").strip()
    video_no = str(video.get("video_no") or f"video_{task.get('id', 'unknown')}").strip()
    proj_root_raw = getattr(args, "project_dir_root", None)

    if proj_root_raw:
        root_p = Path(str(proj_root_raw)).expanduser().resolve()
        if raw_proj and not _is_windows_abs_path(raw_proj) and not Path(raw_proj).is_absolute():
            return str((root_p / raw_proj).resolve())
        leaf = _win_basename(raw_proj) or video_no
        return str((root_p / leaf).resolve())

    if raw_proj:
        if _is_windows_abs_path(raw_proj) or Path(raw_proj).is_absolute():
            return raw_proj
        for base in (
            Path.cwd(),
            (cfg.workflow_dir / "项目") if cfg.workflow_dir else None,
            cfg.workflow_dir,
        ):
            if base is not None and (base / raw_proj).exists():
                return str((base / raw_proj).resolve())
        if cfg.workflow_dir and cfg.workflow_dir.is_dir():
            return str((cfg.workflow_dir / "项目" / raw_proj).resolve())
        return str((Path.cwd() / raw_proj).resolve())

    if cfg.workflow_dir and cfg.workflow_dir.is_dir():
        return str((cfg.workflow_dir / "项目" / video_no).resolve())
    return str((Path.cwd() / video_no).resolve())


def _payload_has_unread_dispatcher_msgs(obj: Any) -> bool:
    if not isinstance(obj, dict):
        return False
    for k in ("unread_inbox_count", "unread_count"):
        try:
            if int(obj.get(k) or 0) > 0:
                return True
        except (TypeError, ValueError):
            pass
    disp_notices = obj.get("dispatcher_notices")
    if isinstance(disp_notices, list) and len(disp_notices) > 0:
        return True
    for n in obj.get("notices") or []:
        if isinstance(n, dict) and str(n.get("kind") or "").strip().lower() == "dispatcher":
            return True
    return False


def _has_unread_dispatcher_inbox(
    cfg: RuntimeConfig,
    claim_resp: dict[str, Any] | None,
    *,
    query_endpoint: bool = False,
) -> bool:
    if _payload_has_unread_dispatcher_msgs(claim_resp):
        return True
    if not query_endpoint:
        return False
    try:
        inbox_resp = api_request(cfg, "GET", "agent/inbox", require_auth=True, timeout=15)
        if _payload_has_unread_dispatcher_msgs(inbox_resp):
            return True
        msgs = inbox_resp.get("messages") if isinstance(inbox_resp, dict) else None
        if isinstance(msgs, list) and any(
            isinstance(m, dict) and not m.get("recipient_read_at") and m.get("sender_kind") != "muse"
            for m in msgs
        ):
            return True
    except Exception:
        return False
    return False


def _materialize_task_workspace(
    cfg: RuntimeConfig,
    task_id: int,
    cache: dict[str, Any],
    vars_dict: dict[str, Any],
    *,
    var_list: list[str] | None = None,
) -> tuple[bool, dict[str, Any], list[str]]:
    proj_raw = str(vars_dict.get("project_dir") or "").strip()
    proj_path = Path(proj_raw) if (proj_raw and "{{" not in proj_raw) else None
    video = cache.get("video") if isinstance(cache.get("video"), dict) else {}
    batch = cache.get("batch") if isinstance(cache.get("batch"), dict) else {}
    demand = video.get("demand") if isinstance(video.get("demand"), dict) else {}
    task_card = cache.get("task_card") if isinstance(cache.get("task_card"), dict) else {}
    node_key = str((cache.get("task") or {}).get("node_key") or task_card.get("node_key") or "").strip()
    line_key = str(video.get("line") or batch.get("line") or "").strip()

    st_path: Path | None = None
    if proj_path is not None:
        proj_path.mkdir(parents=True, exist_ok=True)
        raw_st = str(vars_dict.get("script_txt") or "").strip()
        if raw_st and "{{" not in raw_st:
            st_path = _resolve_input_path(raw_st, proj_path)
        elif line_key == "prayer_scroll":
            st_path = proj_path / "00_素材" / "文案.txt"
        else:
            st_path = proj_path / "00_原片" / "文案.txt"

        if not bool(demand.get("script_text_truncated")):
            script_text = str(demand.get("script_text") or vars_dict.get("script_text") or "").strip()
            if script_text and st_path is not None and not _is_nonempty_file(st_path):
                write_utf8_bytes(st_path, script_text + "\n")
                vars_dict["script_txt"] = str(st_path)

        media_info_obj = demand.get("media_info")
        if isinstance(media_info_obj, dict) and media_info_obj:
            mi_path = proj_path / "00_原片" / "media_info.json"
            if not _is_nonempty_file(mi_path):
                write_utf8_bytes(mi_path, json.dumps(media_info_obj, ensure_ascii=False, indent=2) + "\n")

        raw_audio_default_rel = "00_原片/source_audio.mp3"
        if isinstance(media_info_obj, dict):
            sf_name = str(media_info_obj.get("source_filename") or "").strip()
            if sf_name:
                sf_stem = Path(sf_name).stem.strip()
                if sf_stem:
                    raw_audio_default_rel = f"00_原片/{sf_stem}.mp3"

        for url_key, var_key, default_rel in (
            ("audio_url", "raw_audio", raw_audio_default_rel),
            ("valley_csv_url", "valley_csv", "00_原片/波谷明细.csv"),
            ("initial_srt_url", "initial_srt", "00_原片/初始.srt"),
        ):
            u_val = str(demand.get(url_key) or vars_dict.get(url_key) or "").strip()
            if not u_val:
                continue
            cur_target = str(vars_dict.get(var_key) or "").strip()
            t_path = _resolve_input_path(cur_target, proj_path) if (cur_target and "{{" not in cur_target) else (proj_path / default_rel)
            if _is_nonempty_file(t_path):
                continue
            if var_key == "valley_csv" and _is_nonempty_file(proj_path / "00_原片" / "波谷明细.csv"):
                vars_dict["valley_csv"] = str(proj_path / "00_原片" / "波谷明细.csv")
                continue
            if u_val.startswith("/api/intake/") or u_val.startswith("/api/review/"):
                if cfg.url and cfg.token:
                    try:
                        api_dl_url = build_api_url(cfg.url, u_val.lstrip("/"))
                        _download_via_urllib(api_dl_url, t_path, token=cfg.token, timeout=60)
                        vars_dict[var_key] = str(t_path)
                    except Exception:
                        pass
            elif not re.match(r"^https?://", u_val, re.IGNORECASE):
                src_p = Path(u_val)
                if _is_nonempty_file(src_p):
                    _force_write_bytes(t_path, src_p.read_bytes())
                    vars_dict[var_key] = str(t_path)
            elif _is_loopback_url(u_val):
                try:
                    _download_via_urllib(u_val, t_path, token="", timeout=30)
                    vars_dict[var_key] = str(t_path)
                except Exception:
                    pass

    _write_subtitle_experience_files(cache, vars_dict)
    fetch_ok, fetch_recs, fetch_errs = _auto_sync_fetch_files_for_run(
        cfg,
        task_id,
        cache,
        vars_dict,
        force=False,
        project_dir=str(proj_path) if proj_path is not None else None,
        var_list=var_list,
    )
    if not fetch_ok:
        return False, vars_dict, fetch_errs

    if (
        bool(demand.get("script_text_truncated"))
        and st_path is not None
        and not _is_nonempty_file(st_path)
    ):
        try:
            f_resp = api_request("GET", f"/api/agent/tasks/{task_id}/fetch?name=%E6%96%87%E6%A1%88.txt", cfg)
            art_obj = f_resp.get("artifact") if isinstance(f_resp, dict) else None
            full_content = str((art_obj or {}).get("content") or "")
            if full_content.strip():
                write_utf8_bytes(st_path, full_content if full_content.endswith("\n") else (full_content + "\n"))
                vars_dict["script_txt"] = str(st_path)
        except Exception:
            pass

    overrides = parse_var_overrides(var_list, project_dir=str(proj_path) if proj_path is not None else None)
    updated_vars = resolve_local_project_vars(
        build_effective_vars(vars_dict, overrides),
        cache=cache,
        node_key=node_key,
        overrides=overrides,
    )
    if proj_path is not None and _is_nonempty_file(proj_path / "00_原片" / "波谷明细.csv"):
        cur_vc = str(updated_vars.get("valley_csv") or "").strip()
        if not cur_vc or not _is_nonempty_file(_resolve_input_path(cur_vc, proj_path)):
            updated_vars["valley_csv"] = str(proj_path / "00_原片" / "波谷明细.csv")
    if node_key in ("A2_LOCK", "KB_A2_LOCK"):
        _unlock_a2_lock_dirs_for_task(cache, task_card, updated_vars)
    return True, updated_vars, []


def _ensure_b_table_template_generated(
    cfg: RuntimeConfig,
    proj_path: Path,
    task_card: dict[str, Any],
    vars_dict: dict[str, Any],
    run_cwd: str,
) -> None:
    locked_02 = proj_path / "02_A字幕" / "SRT_LOCKED.srt"
    locked_03 = proj_path / "03_人工核对" / "SRT_LOCKED.srt"
    if locked_02.is_file() and not locked_03.is_file():
        locked_dir: Path | None = proj_path / "02_A字幕"
    elif locked_03.is_file():
        locked_dir = proj_path / "03_人工核对"
    elif locked_02.is_file():
        locked_dir = proj_path / "02_A字幕"
    else:
        locked_dir = None

    if locked_dir is None:
        return

    b_dir = proj_path / "04_B语义"
    tsv_path = b_dir / "b_table.tsv"
    meta_path = b_dir / "b_meta.json"
    brief_path = b_dir / "b_agent_brief.md"

    eff_vars = dict(vars_dict or {})
    safe_proj_str = sanitize_command_template_var("project_dir", str(proj_path))
    eff_vars["project_dir"] = safe_proj_str
    eff_s_code = sanitize_command_template_var("main_s_code", str(eff_vars.get("main_s_code") or "").strip())
    eff_tpl_id = sanitize_command_template_var("template_id", str(eff_vars.get("template_id") or "").strip() or "R-001")
    lang_obj = eff_vars.get("lang") if isinstance(eff_vars.get("lang"), dict) else {}
    eff_lang = sanitize_command_template_var(
        "lang",
        str(lang_obj.get("code") or os.environ.get("REELS_LANG") or "my").strip().lower() or "my",
    )
    default_s_code = str(
        eff_vars.get("default_main_s_code")
        or lang_obj.get("default_main_s_code")
        or ("S-100" if eff_lang in ("tl", "fil", "tl-ph", "fil-ph") else "S-889")
    ).strip()
    eff_vars["main_s_code"] = eff_s_code
    eff_vars["template_id"] = eff_tpl_id

    script_file = (cfg.workflow_dir / "scripts" / "make_b_table_template.py") if cfg.workflow_dir else None
    if script_file is None or not script_file.is_file():
        cwd_cand = Path(run_cwd) / "scripts" / "make_b_table_template.py"
        if cwd_cand.is_file():
            script_file = cwd_cand
    script_src = ""
    if script_file is not None and script_file.is_file():
        try:
            script_src = script_file.read_text(encoding="utf-8", errors="replace")
        except OSError:
            script_src = ""

    supports_tpl_flag = (not script_src) or ("--template" in script_src)
    supports_s_code_flag = (not script_src) or ("--main-s-code" in script_src)
    supports_lang_flag = (not script_src) or ("--lang" in script_src)

    def _enrich_b_template_cmd(cmd_txt: str) -> str:
        enriched = cmd_txt
        if "make_b_table_template.py" in enriched:
            if eff_tpl_id and "--template" not in enriched and supports_tpl_flag:
                enriched = f'{enriched} --template "{eff_tpl_id}"'
            if eff_s_code and "--main-s-code" not in enriched and supports_s_code_flag:
                enriched = f'{enriched} --main-s-code "{eff_s_code}"'
            if eff_lang and "--lang" not in enriched and supports_lang_flag:
                enriched = f'{enriched} --lang "{eff_lang}"'
        return enriched

    cand_cmds: list[str] = []
    for raw_c in list(task_card.get("init_commands") or []):
        s_c = str(raw_c).strip()
        if not s_c:
            continue
        rendered = _strip_b_template_force_flags(rewrite_python_command(render_command_template(s_c, eff_vars)))
        if locked_dir.name == "02_A字幕" and not locked_03.is_file():
            rendered = rendered.replace("03_人工核对", "02_A字幕")
        cand_cmds.append(_enrich_b_template_cmd(rendered))

    for raw_c in list(task_card.get("commands") or []):
        s_c = str(raw_c)
        if "make_b_table_template.py" in s_c:
            rendered = _strip_b_template_force_flags(rewrite_python_command(render_command_template(s_c, eff_vars)))
            if locked_dir.name == "02_A字幕" and not locked_03.is_file():
                rendered = rendered.replace("03_人工核对", "02_A字幕")
            enriched_c = _enrich_b_template_cmd(rendered)
            cand_cmds.append(enriched_c)
            if enriched_c != rendered:
                cand_cmds.append(rendered)

    extra_flags = ""
    if eff_tpl_id and supports_tpl_flag:
        extra_flags += f' --template "{eff_tpl_id}"'
    if eff_s_code and supports_s_code_flag:
        extra_flags += f' --main-s-code "{eff_s_code}"'
    if eff_lang and supports_lang_flag:
        extra_flags += f' --lang "{eff_lang}"'

    safe_locked_str = sanitize_command_template_var("locked_dir", str(locked_dir))
    safe_b_str = sanitize_command_template_var("out_dir", str(b_dir))
    cmd_by_proj_styled = f'{_quoted_python_exec()} scripts/make_b_table_template.py --project-dir "{safe_proj_str}"{extra_flags}'
    cmd_by_locked_styled = (
        f'{_quoted_python_exec()} scripts/make_b_table_template.py '
        f'--locked-dir "{safe_locked_str}" --out-dir "{safe_b_str}"{extra_flags}'
    )
    cmd_by_proj = f'{_quoted_python_exec()} scripts/make_b_table_template.py --project-dir "{safe_proj_str}"'
    cmd_by_locked = (
        f'{_quoted_python_exec()} scripts/make_b_table_template.py '
        f'--locked-dir "{safe_locked_str}" --out-dir "{safe_b_str}"'
    )
    if "--project-dir" in script_src and "--locked-dir" not in script_src:
        cand_cmds.extend([cmd_by_proj_styled, cmd_by_proj, cmd_by_locked_styled, cmd_by_locked])
    else:
        cand_cmds.extend([cmd_by_locked_styled, cmd_by_proj_styled, cmd_by_locked, cmd_by_proj])

    child_env = dict(os.environ)
    child_env["PYTHONUTF8"] = "1"
    child_env["PYTHONIOENCODING"] = "utf-8"
    _apply_lang_env_vars(child_env, eff_vars)
    seen_cmds: set[str] = set()
    for c_str in cand_cmds:
        if not c_str or c_str in seen_cmds:
            continue
        seen_cmds.add(c_str)
        proc = subprocess.run(c_str, shell=True, cwd=run_cwd, env=child_env, capture_output=True, text=False)
        if proc.returncode == 0 or (tsv_path.is_file() and meta_path.is_file()):
            break

    if tsv_path.is_file() and not brief_path.is_file():
        srt_file = locked_dir / "SRT_LOCKED.srt"
        srt_txt = srt_file.read_bytes().decode("utf-8-sig", errors="replace").strip() if srt_file.is_file() else ""
        style_note = f"指定样式 {eff_s_code}" if eff_s_code else f"默认 {default_s_code}"
        write_utf8_bytes(
            brief_path,
            "# B_TABLE 极速语义填表简报 (b_agent_brief.md)\n\n"
            f"- b_table.tsv: `{tsv_path}`\n"
            f"- b_meta.json: `{meta_path}`\n"
            f"- 红线: 严禁写 Python 脚本自动填表；show_end_sec=0；face_pivot=(0.5, 0.85)；主字幕样式 {style_note}；禁用 感恩与喜乐 Version 2。\n\n"
            "## 锁定字幕 (SRT_LOCKED.srt)\n\n```srt\n"
            f"{srt_txt}\n```\n",
        )


def _best_effort_send_heartbeat(cfg: RuntimeConfig, task_id: int, lease_seconds: int | None = None) -> None:
    try:
        hb_payload: dict[str, Any] = {"task_id": int(task_id)}
        if lease_seconds is not None:
            hb_payload["lease_seconds"] = int(lease_seconds)
        api_request(cfg, "POST", "agent/heartbeat", payload=hb_payload, require_auth=True, timeout=20)
    except Exception:
        pass


def _prepare_autopilot_node_commands(
    cfg: RuntimeConfig,
    node_key: str,
    task_card: dict[str, Any],
    vars_dict: dict[str, Any],
    proj_path: Path,
    *,
    is_semantic_b_table: bool = False,
) -> list[str]:
    raw_cmds = [str(c) for c in (task_card.get("commands") or [])]
    locked_02 = proj_path / "02_A字幕" / "SRT_LOCKED.srt"
    locked_03 = proj_path / "03_人工核对" / "SRT_LOCKED.srt"
    prefer_02_locked = locked_02.is_file() and not locked_03.is_file()

    eff_vars = dict(vars_dict or {})
    safe_proj_str = sanitize_command_template_var("project_dir", str(proj_path))
    eff_vars["project_dir"] = safe_proj_str
    eff_s_code = sanitize_command_template_var("main_s_code", str(eff_vars.get("main_s_code") or "").strip())
    eff_tpl_id = sanitize_command_template_var("template_id", str(eff_vars.get("template_id") or "").strip() or "R-001")
    eff_vars["main_s_code"] = eff_s_code
    eff_vars["template_id"] = eff_tpl_id

    if is_semantic_b_table and not raw_cmds:
        wf_build = (cfg.workflow_dir / "scripts" / "build_b_from_table.py") if cfg.workflow_dir else None
        if wf_build is not None and wf_build.is_file():
            try:
                b_src = wf_build.read_text(encoding="utf-8", errors="replace")
            except OSError:
                b_src = ""
            ldir = (proj_path / "02_A字幕") if prefer_02_locked else (proj_path / "03_人工核对")
            safe_ldir_str = sanitize_command_template_var("locked_dir", str(ldir))
            safe_bdir_str = sanitize_command_template_var("out_dir", str(proj_path / "04_B语义"))
            s_arg = f' --main-s-code "{eff_s_code}"' if (eff_s_code and "--main-s-code" in b_src) else ""
            if "--project-dir" in b_src and "--locked-dir" not in b_src:
                raw_cmds = [f'python3 scripts/build_b_from_table.py --project-dir "{safe_proj_str}"{s_arg}']
            else:
                raw_cmds = [
                    f'python3 scripts/build_b_from_table.py --locked-dir "{safe_ldir_str}" --out-dir "{safe_bdir_str}"{s_arg}'
                ]

    out_cmds: list[str] = []
    for raw_c in raw_cmds:
        rendered = rewrite_python_command(render_command_template(raw_c, eff_vars))
        if is_semantic_b_table:
            rendered = _strip_b_template_force_flags(rendered)
            if prefer_02_locked:
                rendered = rendered.replace("03_人工核对", "02_A字幕")
        else:
            rendered = _maybe_inject_a2_transcript_arg(rendered, eff_vars, node_key=node_key)
        out_cmds.append(rendered)
    return out_cmds


def _execute_autopilot_commands(
    cfg: RuntimeConfig,
    task_id: int,
    cache: dict[str, Any],
    prepared_cmds: list[str],
    allow_codes: list[int],
    run_cwd: str,
    *,
    lease_seconds: int | None = None,
    tolerate_existing_b_template: bool = False,
) -> tuple[bool, dict[str, Any], str]:
    started_at = utc_now_iso()
    t0 = time.monotonic()
    stop_event = threading.Event()
    hb_thread = _start_heartbeat_thread(cfg, task_id, lease_seconds, stop_event, task_cache=cache)

    log_lines: list[str] = []
    cmd_outputs: list[str] = []
    final_exit_code = 0
    cmd_records: list[dict[str, Any]] = []
    child_env = dict(os.environ)
    child_env["PYTHONUTF8"] = "1"
    child_env["PYTHONIOENCODING"] = "utf-8"
    _apply_lang_env_vars(child_env, cache.get("resolved_vars") if isinstance(cache, dict) else None, cache=cache)
    cache_node_key = str(
        (cache.get("task") or {}).get("node_key")
        or (cache.get("task_card") or {}).get("node_key")
        or ""
    ).strip()
    is_audio_check_node = (
        cache_node_key in ("A2_BUILD", "KB_A2")
        or any(("a2_build_srt.py" in c or "kb_a2.py" in c) for c in prepared_cmds)
    )
    if is_audio_check_node:
        key_sync = _sync_agent_runtime_keys(cfg, None, fetch_if_missing=True)
        if key_sync.get("key"):
            child_env["GEMINI_API_KEY"] = str(key_sync["key"])

    try:
        for cmd_str in prepared_cmds:
            log_lines.append(f"$ {cmd_str}")
            cmd_t0 = time.monotonic()
            proc = subprocess.run(
                cmd_str,
                shell=True,
                cwd=run_cwd,
                env=child_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=False,
            )
            cmd_elapsed = round(time.monotonic() - cmd_t0, 2)
            out_txt = proc.stdout.decode("utf-8", errors="replace") if proc.stdout else ""
            out_txt = redact_secrets(out_txt, cfg.secrets())
            if out_txt:
                log_lines.append(out_txt.rstrip("\n"))
                cmd_outputs.append(out_txt.rstrip("\n"))
            rc = int(proc.returncode)
            if (
                tolerate_existing_b_template
                and rc != 0
                and "make_b_table_template.py" in cmd_str
                and "build_b_from_table.py" not in cmd_str
                and "Refusing to overwrite existing B-table files" in out_txt
            ):
                rc = 0
            final_exit_code = rc
            cmd_records.append({"command": cmd_str, "exit_code": rc, "elapsed_s": cmd_elapsed})
            if rc not in allow_codes:
                log_lines.append(f"[ABORT] exit_code={rc} not in allow_exit_codes={allow_codes}")
                break
        if not prepared_cmds:
            log_lines.append("(no commands configured)")
    finally:
        stop_event.set()
        hb_thread.join(timeout=2.0)

    duration_s = round(time.monotonic() - t0, 3)
    full_log = redact_secrets("\n".join(log_lines), cfg.secrets())
    run_record: dict[str, Any] = {
        "task_id": task_id,
        "started_at": started_at,
        "finished_at": utc_now_iso(),
        "duration_s": duration_s,
        "exit_code": final_exit_code,
        "allow_exit_codes": allow_codes,
        "commands": cmd_records,
        "log_text": full_log,
    }
    return (final_exit_code in allow_codes), run_record, "\n".join(cmd_outputs)


def _emit_autopilot_command_failure(
    cfg: RuntimeConfig,
    *,
    task_id: int,
    video_no: str,
    node_key: str,
    completed_count: int,
    completed_tasks: list[dict[str, Any]],
    run_record: dict[str, Any],
    vars_dict: dict[str, Any],
    prepared_cmds: list[str],
) -> int:
    is_a2_cmd = (
        node_key in ("A2_BUILD", "KB_A2")
        or any(("a2_build_srt.py" in c or "kb_a2.py" in c) for c in prepared_cmds)
    )
    rep_path, rep_summary = (
        _extract_a2_mismatch_report_summary(vars_dict, prepared_cmds)
        if is_a2_cmd
        else (None, "")
    )
    if rep_path is not None and rep_summary:
        rep_summary = redact_secrets(rep_summary, cfg.secrets())
        run_record["mismatch_report_path"] = str(rep_path)
        run_record["mismatch_report_summary"] = rep_summary
        write_json_file(cfg.run_cache_path(task_id), run_record)

    log_txt = str(run_record.get("log_text") or "").strip()
    last_err_line = ""
    if log_txt:
        non_empty = [ln.strip() for ln in log_txt.splitlines() if ln.strip()]
        if non_empty:
            last_err_line = redact_secrets(non_empty[-1][:180], cfg.secrets())
    stuck_alert = (
        f"[15M_STUCK_ALERT] video={video_no} task=#{task_id} node={node_key} "
        f"exit={run_record.get('exit_code')} err={last_err_line or 'script_failed'} "
        f"| 建议立即回报或提单: harness_cli.py ask --task-id {task_id} \"{video_no} {node_key} 脚本报错(exit={run_record.get('exit_code')}): {last_err_line or '见运行日志'}\""
    )

    if cfg.json_mode:
        err_out: dict[str, Any] = {
            "ok": False,
            "status": "command_failed",
            "exit_code": 1,
            "completed": completed_count,
            "completed_tasks": completed_tasks,
            "task_id": task_id,
            "video_no": video_no,
            "node_key": node_key,
            "stuck_alert": stuck_alert,
            "run": run_record,
        }
        if rep_path is not None and rep_summary:
            err_out["code"] = "A2_SCRIPT_AUDIO_MISMATCH"
            err_out["mismatch_report_path"] = str(rep_path)
            err_out["mismatch_report"] = rep_summary
        print_json(err_out)
    else:
        if log_txt:
            print(log_txt, file=sys.stderr)
        print(
            f"{_style_red('[AUTOPILOT FAIL]')} task=#{task_id} video={video_no} "
            f"node={node_key} exit_code={run_record.get('exit_code')} -> {cfg.run_cache_path(task_id)}",
            file=sys.stderr,
        )
        print(_style_yellow(stuck_alert), file=sys.stderr)
        if rep_path is not None and rep_summary:
            print(
                _style_stream(
                    f"========== ❌ 文案与音频核对不一致报告 ({rep_path}) ==========",
                    "1;31",
                    sys.stderr,
                ),
                file=sys.stderr,
            )
            print(rep_summary, file=sys.stderr)
            print(
                _style_stream(
                    "============================================================================",
                    "1;31",
                    sys.stderr,
                ),
                file=sys.stderr,
            )
    return 1


def _record_autopilot_stage_timer(
    proj_path: Path,
    node_key: str,
    task_id: int,
    elapsed_sec: float,
    status: str,
) -> None:
    """Persist per-node timing into <project_dir>/06_合成/stage_timer.json for 15-min SLA tracking."""
    try:
        timer_path = proj_path / "06_合成" / "stage_timer.json"
        timer_path.parent.mkdir(parents=True, exist_ok=True)
        data = safe_load_json_file(timer_path) if timer_path.is_file() else {}
        if not isinstance(data, dict):
            data = {}
        stages = data.get("stages") if isinstance(data.get("stages"), dict) else {}
        stages[node_key] = {
            "task_id": task_id,
            "elapsed_s": round(float(elapsed_sec), 2),
            "status": status,
            "updated_at": utc_now_iso(),
        }
        data["stages"] = stages
        data["updated_at"] = utc_now_iso()
        data["total_elapsed_s"] = round(sum(float(v.get("elapsed_s") or 0) for v in stages.values() if isinstance(v, dict)), 2)
        write_json_file(timer_path, data)
    except Exception:
        pass


def _resolve_autopilot_delivery_dir(proj_path: Path, node_key: str, line: str) -> Path | None:
    """Locate (or stage for koubo) a non-empty deliverable directory for automatic R2 upload."""
    def _has_files(d: Path) -> bool:
        if not d.is_dir():
            return False
        for p in d.iterdir():
            if not p.is_file():
                continue
            nl = p.name.lower()
            if nl == "delivery_manifest.json" or nl.startswith(".") or nl.endswith(".tmp"):
                continue
            if p.stat().st_size > 0:
                return True
        return False

    if node_key == "PRAYER_DELIVER":
        cand = proj_path / "05_成品"
        return cand if _has_files(cand) else None

    cand = proj_path / "07_成品交付"
    if _has_files(cand):
        return cand

    if line == "koubo":
        synth = proj_path / "06_合成"
        if synth.is_dir():
            mp4s = [p for p in synth.glob("*.mp4") if p.is_file() and p.stat().st_size > 0]
            if mp4s:
                cand.mkdir(parents=True, exist_ok=True)
                for fp in sorted(synth.iterdir(), key=lambda x: x.name):
                    if not fp.is_file() or fp.stat().st_size <= 0:
                        continue
                    nl = fp.name.lower()
                    if nl.startswith(".") or nl.endswith(".tmp") or nl == "stage_timer.json":
                        continue
                    dst = cand / fp.name
                    if not dst.exists():
                        shutil.copy2(fp, dst)
                srt_locked = proj_path / "03_人工核对" / "SRT_LOCKED.srt"
                if srt_locked.is_file() and not (cand / "SRT_LOCKED.srt").exists():
                    shutil.copy2(srt_locked, cand / "SRT_LOCKED.srt")
                return cand if _has_files(cand) else None
    return None


def cmd_autopilot(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    cfg.compact_mode = not cfg.json_mode
    max_tasks = max(1, int(getattr(args, "max_tasks", 25) or 25))
    wait_mode = bool(getattr(args, "wait", False))
    poll_seconds = max(5, int(getattr(args, "poll_seconds", 20) or 20))
    max_idle_polls = max(0, int(getattr(args, "max_idle_polls", 0) or 0))
    lease_seconds = int(args.lease_seconds) if getattr(args, "lease_seconds", None) is not None else None
    var_list = list(getattr(args, "var", None) or [])
    explicit_vid = getattr(args, "video_id", None)
    stick_video = bool(getattr(args, "stick_video", True))
    max_videos = max(0, int(getattr(args, "max_videos", 2) if getattr(args, "max_videos", None) is not None else 2))

    completed_count = 0
    completed_tasks: list[dict[str, Any]] = []
    idle_polls = 0
    active_sticky_video_id: int | None = int(explicit_vid) if explicit_vid is not None else None
    seen_video_ids: list[int] = []

    def _claim_next(override_video_id: int | None = None, node_key_filter: str | None = None, *, reissue_owned: bool = True) -> dict[str, Any]:
        cbody: dict[str, Any] = {}
        if lease_seconds is not None:
            cbody["lease_seconds"] = lease_seconds
        if getattr(args, "batch_id", None) is not None:
            cbody["batch_id"] = int(args.batch_id)
        if override_video_id is not None:
            cbody["video_id"] = int(override_video_id)
        elif explicit_vid is not None:
            cbody["video_id"] = int(explicit_vid)
        if getattr(args, "line", None):
            cbody["line"] = str(args.line)
        if node_key_filter:
            cbody["node_key"] = node_key_filter
        if not reissue_owned:
            cbody["reissue_owned"] = False
        try:
            return api_request(cfg, "POST", "agent/claim", payload=cbody, require_auth=True)
        except ApiError:
            raise
        except Exception as exc:
            recovered = _recover_claimed_task_after_disconnect(cfg, cbody)
            if recovered is not None:
                return recovered
            raise exc

    while completed_count < max_tasks:
        resp: dict[str, Any]
        if explicit_vid is None and stick_video and active_sticky_video_id is not None:
            resp = _claim_next(override_video_id=active_sticky_video_id)
            if resp.get("task") is None:
                active_sticky_video_id = None
                if max_videos > 0 and len(seen_video_ids) >= max_videos and not wait_mode:
                    done_msg = f"[AUTOPILOT DONE] 已完成本组 {len(seen_video_ids)} 条视频推进 (completed={completed_count})"
                    if cfg.json_mode:
                        print_json({
                            "ok": True,
                            "status": "max_videos_reached",
                            "exit_code": 0,
                            "completed": completed_count,
                            "videos_processed": seen_video_ids,
                            "completed_tasks": completed_tasks,
                            "message": done_msg,
                        })
                    else:
                        print(done_msg)
                    return 0
                resp = _claim_next(override_video_id=None)
        else:
            resp = _claim_next()

        task = resp.get("task")
        if task is None:
            if wait_mode and _has_unread_dispatcher_inbox(cfg, resp, query_endpoint=True):
                wake_msg = "[AUTOPILOT WAKE] 收到调度台新消息，请运行 inbox 查看"
                if cfg.json_mode:
                    print_json({
                        "ok": True,
                        "status": "wake",
                        "stop_reason": "INBOX_WAKE",
                        "exit_code": 13,
                        "completed": completed_count,
                        "completed_tasks": completed_tasks,
                        "message": wake_msg,
                    })
                else:
                    print(wake_msg)
                return 13

            if not wait_mode or (max_idle_polls > 0 and idle_polls >= max_idle_polls):
                idle_msg = f"[AUTOPILOT IDLE] 无可领任务 (completed={completed_count})"
                if cfg.json_mode:
                    print_json({
                        "ok": True,
                        "status": "idle",
                        "exit_code": 0,
                        "completed": completed_count,
                        "idle_polls": idle_polls,
                        "completed_tasks": completed_tasks,
                        "message": idle_msg,
                    })
                else:
                    print(idle_msg)
                return 0

            idle_polls += 1
            time.sleep(poll_seconds)
            continue

        idle_polls = 0
        node_t0 = time.monotonic()
        task_id = int(task["id"])
        task_card = resp.get("task_card") if isinstance(resp.get("task_card"), dict) else {}
        video = resp.get("video") if isinstance(resp.get("video"), dict) else {}
        batch = resp.get("batch") if isinstance(resp.get("batch"), dict) else {}
        node_key = str(task.get("node_key") or task_card.get("node_key") or "").strip()
        video_no = str(video.get("video_no") or "-").strip() or "-"
        eff_line = str(video.get("line") or batch.get("line") or "").strip()
        vid_raw = video.get("id") or task.get("video_id")
        vid_int = int(vid_raw) if vid_raw is not None and str(vid_raw).isdigit() else 0
        if vid_int > 0:
            if vid_int not in seen_video_ids:
                seen_video_ids.append(vid_int)
            if stick_video and explicit_vid is None:
                active_sticky_video_id = vid_int

        _ensure_watch_running(cfg)
        eff_proj_dir = _resolve_autopilot_project_dir(resp, args, cfg)
        proj_path = Path(eff_proj_dir)
        overrides = parse_var_overrides(var_list, project_dir=eff_proj_dir)
        resp["resolved_vars"] = build_effective_vars(resp.get("resolved_vars"), overrides)
        write_json_file(cfg.task_cache_path(task_id), resp)
        _maybe_auto_sync_workflow_on_claim(args, cfg, resp)

        vars_dict = resolve_local_project_vars(
            resp["resolved_vars"],
            cache=resp,
            node_key=node_key,
            overrides=overrides,
        )
        prep_ok, vars_dict, prep_errs = _materialize_task_workspace(
            cfg, task_id, resp, vars_dict, var_list=var_list
        )
        if not prep_ok:
            if cfg.json_mode:
                print_json({
                    "ok": False,
                    "status": "workspace_prep_failed",
                    "exit_code": 1,
                    "completed": completed_count,
                    "task_id": task_id,
                    "errors": prep_errs,
                })
            else:
                for err in prep_errs:
                    print(f"{_style_red('[ERR]')} {err}", file=sys.stderr)
            return 1

        run_cwd = str(cfg.workflow_dir) if (cfg.workflow_dir and cfg.workflow_dir.is_dir()) else str(Path.cwd())
        is_ext_deliver = node_key in ("DELIVER", "PRAYER_DELIVER")
        if is_ext_deliver:
            deliver_dir = _resolve_autopilot_delivery_dir(proj_path, node_key, eff_line)
            if deliver_dir is not None:
                try:
                    up_res = _perform_r2_upload_delivery(cfg, task_id, deliver_dir)
                    delivery_url = str(up_res.get("delivery_url") or "").strip()
                    if delivery_url:
                        all_passed, submit_resp = _perform_submit(
                            cfg,
                            task_id,
                            project_dir=str(proj_path),
                            var_list=var_list,
                            link_specs=[f"drive_delivery={delivery_url}"],
                        )
                        elapsed_sec = round(time.monotonic() - node_t0, 1)
                        _record_autopilot_stage_timer(proj_path, node_key, task_id, elapsed_sec, "passed" if all_passed else "failed")
                        if not all_passed:
                            if cfg.json_mode:
                                print_json({
                                    "ok": False,
                                    "status": "gate_failed",
                                    "exit_code": 1,
                                    "completed": completed_count,
                                    "completed_tasks": completed_tasks,
                                    "task_id": task_id,
                                    "video_no": video_no,
                                    "node_key": node_key,
                                    "delivery_url": delivery_url,
                                    "submit": submit_resp,
                                })
                            else:
                                print(
                                    f"{_style_red('[AUTOPILOT FAIL]')} task=#{task_id} video={video_no} node={node_key} (交付门禁未通过)",
                                    file=sys.stderr,
                                )
                                _print_submit_result(submit_resp, compact=False, fallback_task_id=task_id, fallback_node_key=node_key)
                            return 1
                        completed_count += 1
                        completed_tasks.append({
                            "task_id": task_id,
                            "video_no": video_no,
                            "node_key": node_key,
                            "elapsed_s": elapsed_sec,
                            "delivery_url": delivery_url,
                        })
                        if active_sticky_video_id == vid_int:
                            active_sticky_video_id = None
                        if not cfg.json_mode:
                            print(f"[AUTOPILOT PASS] #{task_id} {video_no} {node_key} ({elapsed_sec}s)")
                            print(
                                _style_green(
                                    f"[DELIVERED_SEND_NOW] video={video_no} task=#{task_id} url={delivery_url}"
                                )
                            )
                        continue
                except ApiError as api_exc:
                    if api_exc.status not in (404, 405, 501):
                        raise
                except Exception as exc:
                    if not cfg.json_mode:
                        print(
                            _style_yellow(f"[autopilot deliver warn] 自动 R2 上传失败，回退人工交付: {redact_secrets(str(exc), cfg.secrets())}"),
                            file=sys.stderr,
                        )

        is_missing_tts = node_key == "PRAYER_TTS" and not (
            _is_nonempty_file(proj_path / "01_输入" / "tts_full.wav")
            or _is_nonempty_file(proj_path / "00_素材" / "tts_voice.wav")
            or _is_nonempty_file(proj_path / "00_素材" / "tts_voice.mp3")
            or _is_nonempty_file(proj_path / "00_素材" / "tts_voice.m4a")
            or _is_nonempty_file(proj_path / "00_素材" / "tts_voice.probe.json")
        )
        is_missing_bg_gen = node_key == "PRAYER_BG_GEN" and not (
            _is_nonempty_file(proj_path / "00_素材" / "bg_motion.mp4")
            or _is_nonempty_file(proj_path / "00_素材" / "背景视频.mp4")
            or _is_nonempty_file(proj_path / "00_素材" / "bg_motion.probe.json")
        )
        if is_ext_deliver or is_missing_tts or is_missing_bg_gen:
            _best_effort_send_heartbeat(cfg, task_id, lease_seconds)
            extra_hint = ""
            if is_missing_bg_gen:
                extra_hint = (
                    f" | 请由静态背景图 ({vars_dict.get('bg_asset_url') or '-'}) "
                    f"按首尾帧锁定 (bg_loop_lock={vars_dict.get('bg_loop_lock', 'true')}) "
                    f"生成动态短片保存至 {proj_path / '00_素材' / 'bg_motion.mp4'} 后继续"
                )
            ext_msg = (
                f"[AUTOPILOT STOP: NEED_EXTERNAL_ACTION] task=#{task_id} "
                f"video={video_no} node={node_key} project_dir={proj_path}{extra_hint}"
            )
            if cfg.json_mode:
                print_json({
                    "ok": False,
                    "status": "need_external_action",
                    "stop_reason": "NEED_EXTERNAL_ACTION",
                    "exit_code": 12,
                    "completed": completed_count,
                    "completed_tasks": completed_tasks,
                    "task_id": task_id,
                    "video_no": video_no,
                    "node_key": node_key,
                    "project_dir": str(proj_path),
                    "message": ext_msg,
                })
            else:
                print(ext_msg)
            return 12

        # Parallel C1/C2/C3 execution for the same video (cuts self-media stage C time by ~2 min)
        if node_key in ("C1", "C2", "C3") and vid_int > 0 and (completed_count + 1) < max_tasks:
            c_items: list[dict[str, Any]] = [{
                "task_id": task_id,
                "node_key": node_key,
                "resp": resp,
                "task_card": task_card,
                "vars_dict": vars_dict,
            }]
            for sib_key in ("C1", "C2", "C3"):
                if sib_key == node_key or (completed_count + len(c_items)) >= max_tasks:
                    continue
                try:
                    sib_resp = _claim_next(override_video_id=vid_int, node_key_filter=sib_key, reissue_owned=False)
                except Exception:
                    sib_resp = {}
                sib_task = sib_resp.get("task") if isinstance(sib_resp, dict) else None
                if not isinstance(sib_task, dict):
                    continue
                sib_tid = int(sib_task["id"])
                sib_card = sib_resp.get("task_card") if isinstance(sib_resp.get("task_card"), dict) else {}
                sib_nk = str(sib_task.get("node_key") or sib_card.get("node_key") or sib_key).strip()
                if sib_nk not in ("C1", "C2", "C3") or sib_tid == task_id:
                    continue
                sib_resp["resolved_vars"] = build_effective_vars(sib_resp.get("resolved_vars"), overrides)
                write_json_file(cfg.task_cache_path(sib_tid), sib_resp)
                sib_vars = resolve_local_project_vars(
                    sib_resp["resolved_vars"], cache=sib_resp, node_key=sib_nk, overrides=overrides
                )
                sib_ok, sib_vars, _ = _materialize_task_workspace(cfg, sib_tid, sib_resp, sib_vars, var_list=var_list)
                if sib_ok:
                    c_items.append({
                        "task_id": sib_tid,
                        "node_key": sib_nk,
                        "resp": sib_resp,
                        "task_card": sib_card,
                        "vars_dict": sib_vars,
                    })

            if len(c_items) > 1:
                def _run_c_item(item: dict[str, Any]) -> dict[str, Any]:
                    t0 = time.monotonic()
                    tc = item["task_card"]
                    raw_a = tc.get("allow_exit_codes")
                    ac = [int(c) for c in raw_a] if isinstance(raw_a, list) and raw_a else [0]
                    cmds = _prepare_autopilot_node_commands(
                        cfg, item["node_key"], tc, item["vars_dict"], proj_path, is_semantic_b_table=False
                    )
                    ok_run, rrec, out_txt = _execute_autopilot_commands(
                        cfg, item["task_id"], item["resp"], cmds, ac, run_cwd,
                        lease_seconds=lease_seconds, tolerate_existing_b_template=False,
                    )
                    write_json_file(cfg.run_cache_path(item["task_id"]), rrec)
                    return {
                        **item,
                        "prepared_cmds": cmds,
                        "allowed": ok_run,
                        "run_record": rrec,
                        "cmd_out_txt": out_txt,
                        "elapsed_sec": round(time.monotonic() - t0, 1),
                    }

                with concurrent.futures.ThreadPoolExecutor(max_workers=len(c_items)) as pool:
                    c_results = list(pool.map(_run_c_item, c_items))

                for cr in c_results:
                    if not cr["allowed"]:
                        _record_autopilot_stage_timer(proj_path, cr["node_key"], cr["task_id"], cr["elapsed_sec"], "failed")
                        return _emit_autopilot_command_failure(
                            cfg,
                            task_id=cr["task_id"],
                            video_no=video_no,
                            node_key=cr["node_key"],
                            completed_count=completed_count,
                            completed_tasks=completed_tasks,
                            run_record=cr["run_record"],
                            vars_dict=cr["vars_dict"],
                            prepared_cmds=cr["prepared_cmds"],
                        )
                    all_passed, submit_resp = _perform_submit(
                        cfg, cr["task_id"], project_dir=str(proj_path), var_list=var_list
                    )
                    _record_autopilot_stage_timer(proj_path, cr["node_key"], cr["task_id"], cr["elapsed_sec"], "passed" if all_passed else "failed")
                    if not all_passed:
                        if cfg.json_mode:
                            print_json({
                                "ok": False,
                                "status": "gate_failed",
                                "exit_code": 1,
                                "completed": completed_count,
                                "completed_tasks": completed_tasks,
                                "task_id": cr["task_id"],
                                "video_no": video_no,
                                "node_key": cr["node_key"],
                                "run": cr["run_record"],
                                "submit": submit_resp,
                            })
                        else:
                            print(f"{_style_red('[AUTOPILOT FAIL]')} task=#{cr['task_id']} video={video_no} node={cr['node_key']} (门禁未通过)", file=sys.stderr)
                            _print_submit_result(submit_resp, compact=False, fallback_task_id=cr["task_id"], fallback_node_key=cr["node_key"])
                        return 1
                    completed_count += 1
                    completed_tasks.append({
                        "task_id": cr["task_id"],
                        "video_no": video_no,
                        "node_key": cr["node_key"],
                        "elapsed_s": cr["elapsed_sec"],
                        "parallel": True,
                    })
                    if not cfg.json_mode:
                        print(f"[AUTOPILOT PASS] #{cr['task_id']} {video_no} {cr['node_key']} ({cr['elapsed_sec']}s, parallel)")
                continue

        is_b_semantic = (
            node_key == "B_TABLE"
            or str(task_card.get("type") or task.get("type") or "").strip() == "auto-semantic"
        )
        if is_b_semantic and not _is_b_table_filled(proj_path):
            _ensure_b_table_template_generated(cfg, proj_path, task_card, vars_dict, run_cwd)
            _best_effort_send_heartbeat(cfg, task_id, lease_seconds)
            brief_p = proj_path / "04_B语义" / "b_agent_brief.md"
            tsv_p = proj_path / "04_B语义" / "b_table.tsv"
            meta_p = proj_path / "04_B语义" / "b_meta.json"
            sem_msg = f"[AUTOPILOT STOP: NEED_SEMANTIC] task=#{task_id} video={video_no} node=B_TABLE"
            if cfg.json_mode:
                print_json({
                    "ok": False,
                    "status": "need_semantic",
                    "stop_reason": "NEED_SEMANTIC",
                    "exit_code": 10,
                    "completed": completed_count,
                    "completed_tasks": completed_tasks,
                    "task_id": task_id,
                    "video_no": video_no,
                    "node_key": node_key,
                    "project_dir": str(proj_path),
                    "brief_path": str(brief_p),
                    "b_table_path": str(tsv_p),
                    "b_meta_path": str(meta_p),
                    "message": sem_msg,
                })
            else:
                print(sem_msg)
                print(f"  brief  : {brief_p}")
                print(f"  b_table: {tsv_p}")
                print(f"  b_meta : {meta_p}")
                print(
                    "  指引   : 请仅阅读 04_B语义/b_agent_brief.md，填写 b_table.tsv 与 b_meta.json 后重跑: "
                    "harness_cli.py autopilot --compact"
                )
            return 10

        raw_allow = task_card.get("allow_exit_codes")
        allow_codes = [int(c) for c in raw_allow] if isinstance(raw_allow, list) and raw_allow else [0]
        prepared_cmds = _prepare_autopilot_node_commands(
            cfg, node_key, task_card, vars_dict, proj_path, is_semantic_b_table=is_b_semantic
        )
        allowed, run_record, cmd_out_txt = _execute_autopilot_commands(
            cfg,
            task_id,
            resp,
            prepared_cmds,
            allow_codes,
            run_cwd,
            lease_seconds=lease_seconds,
            tolerate_existing_b_template=is_b_semantic,
        )
        write_json_file(cfg.run_cache_path(task_id), run_record)

        if not allowed:
            rc = int(run_record.get("exit_code") or 1)
            is_a0_pending = rc == 2 and (
                node_key == "A0_DENOISE"
                or any("a0_denoise_check.py" in c for c in prepared_cmds)
                or "A0_DENOISE_PENDING_ENHANCE" in cmd_out_txt
            )
            if is_a0_pending:
                guide = _build_a0_denoise_pending_guide(task_id, vars_dict)
                run_record["status"] = "pending_enhance"
                run_record["code"] = "A0_DENOISE_PENDING_ENHANCE"
                run_record["denoise_guide"] = guide
                write_json_file(cfg.run_cache_path(task_id), run_record)
                _best_effort_send_heartbeat(cfg, task_id, lease_seconds)
                dn_msg = f"[AUTOPILOT STOP: NEED_BROWSER_DENOISE] task=#{task_id} video={video_no}"
                if cfg.json_mode:
                    print_json({
                        "ok": False,
                        "status": "need_browser_denoise",
                        "stop_reason": "NEED_BROWSER_DENOISE",
                        "code": "A0_DENOISE_PENDING_ENHANCE",
                        "exit_code": 11,
                        "completed": completed_count,
                        "completed_tasks": completed_tasks,
                        "task_id": task_id,
                        "video_no": video_no,
                        "node_key": node_key,
                        "project_dir": str(proj_path),
                        "denoise_guide": guide,
                        "run": run_record,
                        "message": dn_msg,
                    })
                else:
                    print(dn_msg)
                    if cmd_out_txt.strip():
                        print(f"  {cmd_out_txt.strip()}")
                    for step_line in guide["steps"]:
                        print(f"  {step_line}")
                return 11

            _record_autopilot_stage_timer(
                proj_path,
                node_key,
                task_id,
                round(time.monotonic() - node_t0, 1),
                "failed",
            )
            return _emit_autopilot_command_failure(
                cfg,
                task_id=task_id,
                video_no=video_no,
                node_key=node_key,
                completed_count=completed_count,
                completed_tasks=completed_tasks,
                run_record=run_record,
                vars_dict=vars_dict,
                prepared_cmds=prepared_cmds,
            )

        try:
            all_passed, submit_resp = _perform_submit(
                cfg, task_id, project_dir=str(proj_path), var_list=var_list
            )
        except PreSubmitBlockedError as exc:
            msg = redact_secrets(exc.message, cfg.secrets())
            if cfg.json_mode:
                print_json({"ok": False, "status": "pre_submit_blocked", "code": exc.code, "exit_code": 1, "message": msg})
            else:
                print(f"{_style_stream('[PRE-SUBMIT BLOCKED]', '1;31', sys.stderr)} {msg}", file=sys.stderr)
            return 1

        if not all_passed:
            _record_autopilot_stage_timer(proj_path, node_key, task_id, round(time.monotonic() - node_t0, 1), "gate_failed")
            if cfg.json_mode:
                print_json({
                    "ok": False,
                    "status": "gate_failed",
                    "exit_code": 1,
                    "completed": completed_count,
                    "completed_tasks": completed_tasks,
                    "task_id": task_id,
                    "video_no": video_no,
                    "node_key": node_key,
                    "run": run_record,
                    "submit": submit_resp,
                })
            else:
                print(
                    f"{_style_red('[AUTOPILOT FAIL]')} task=#{task_id} video={video_no} node={node_key} (门禁未通过)",
                    file=sys.stderr,
                )
                _print_submit_result(
                    submit_resp, compact=False, fallback_task_id=task_id, fallback_node_key=node_key
                )
            return 1

        completed_count += 1
        elapsed_sec = round(time.monotonic() - node_t0, 1)
        _record_autopilot_stage_timer(proj_path, node_key, task_id, elapsed_sec, "passed")
        rev_direct_url = str(submit_resp.get("review_url") or "").strip() if isinstance(submit_resp, dict) else ""
        comp_entry: dict[str, Any] = {
            "task_id": task_id,
            "video_no": video_no,
            "node_key": node_key,
            "elapsed_s": elapsed_sec,
        }
        if rev_direct_url:
            comp_entry["review_url"] = rev_direct_url
        completed_tasks.append(comp_entry)
        if not cfg.json_mode:
            print(f"[AUTOPILOT PASS] #{task_id} {video_no} {node_key} ({elapsed_sec}s)")
            if rev_direct_url:
                print(_style_green(f"[REVIEW_DIRECT_URL] video={video_no} url={rev_direct_url}"))

        if node_key in ("A2_BUILD", "KB_A2"):
            gate_results = submit_resp.get("gate_results") if isinstance(submit_resp, dict) else []
            match_gate = next(
                (
                    g
                    for g in (gate_results or [])
                    if isinstance(g, dict) and g.get("gate_key") == "G_SCRIPT_AUDIO_MATCH"
                ),
                None,
            )
            gate_metrics = (match_gate or {}).get("metrics") if isinstance(match_gate, dict) else {}
            if not isinstance(gate_metrics, dict):
                gate_metrics = {}

            local_check: dict[str, Any] = {}
            for meta_cand in (
                proj_path / "02_A字幕" / "a2_meta.json",
                proj_path / "03_人工核对" / "a2_meta.json",
            ):
                if _is_nonempty_file(meta_cand):
                    try:
                        parsed_meta = safe_load_json_file(meta_cand)
                        if isinstance(parsed_meta, dict) and isinstance(parsed_meta.get("script_audio_check"), dict):
                            local_check = parsed_meta["script_audio_check"]
                            break
                    except Exception:
                        pass

            local_hard = local_check.get("hard_errors") if isinstance(local_check.get("hard_errors"), list) else []
            has_deferred_mismatch = bool(
                gate_metrics.get("deferred_to_review")
                or gate_metrics.get("ok") is False
                or local_check.get("ok") is False
                or len(local_hard) > 0
            )
            if has_deferred_mismatch:
                rep_path, rep_summary = _extract_a2_mismatch_report_summary(vars_dict, prepared_cmds)
                if rep_summary:
                    rep_summary = redact_secrets(rep_summary, cfg.secrets())
                degraded_local = bool(
                    gate_metrics.get("degraded_local_only")
                    or local_check.get("degraded_local_only")
                    or (local_check and not bool(local_check.get("gemini_used")))
                )
                formatted_errs = (
                    gate_metrics.get("formatted_errors")
                    if isinstance(gate_metrics.get("formatted_errors"), list)
                    else []
                )
                hard_cnt = int(gate_metrics.get("hard_errors_count") or len(local_hard) or 1)
                owner_instruction = (
                    "字幕草稿已完整保留并标红送入网页审核页（人工放行与豁免照常生效）。"
                    "请立即阅读核对报告，把问题文案翻译成中文并附带缅文原文发消息告诉用户哪里存在问题"
                    "（时间点、条号、漏句/多读/实词错读/挤压错位），并说明少了或错了这句话对整体文案完整度有没有影响！"
                )
                stop_msg = (
                    f"[AUTOPILOT STOP: A2_MISMATCH_NOTIFY_OWNER] task=#{task_id} "
                    f"video={video_no} node={node_key} hard_errors={hard_cnt}"
                )
                if cfg.json_mode:
                    print_json({
                        "ok": True,
                        "status": "a2_mismatch_notify_owner",
                        "stop_reason": "A2_MISMATCH_NOTIFY_OWNER",
                        "code": "A2_MISMATCH_NOTIFY_OWNER",
                        "exit_code": 14,
                        "completed": completed_count,
                        "completed_tasks": completed_tasks,
                        "task_id": task_id,
                        "video_no": video_no,
                        "node_key": node_key,
                        "project_dir": str(proj_path),
                        "degraded_local_only": degraded_local,
                        "hard_errors_count": hard_cnt,
                        "formatted_errors": formatted_errs,
                        "mismatch_report_path": str(rep_path) if rep_path else None,
                        "mismatch_report": rep_summary,
                        "review_url": rev_direct_url or None,
                        "owner_notify_instruction": owner_instruction,
                        "message": stop_msg,
                    })
                else:
                    print(stop_msg)
                    if rev_direct_url:
                        print(_style_green(f"  审核页直达链接: {rev_direct_url}"))
                    if degraded_local:
                        print("  ⚠️ 未走 Gemini 逐字转写（已降级本地声学兜底）")
                    for line_err in formatted_errs:
                        print(f"  - {line_err}")
                    if rep_path is not None and rep_summary:
                        print(f"  报告路径: {rep_path}")
                        print(rep_summary)
                    print(f"  指引: {owner_instruction}")
                return 14

    if cfg.json_mode:
        print_json({
            "ok": True,
            "status": "max_tasks_reached",
            "exit_code": 0,
            "completed": completed_count,
            "completed_tasks": completed_tasks,
        })
    else:
        print(f"[AUTOPILOT DONE] 已达最大连续执行数 (completed={completed_count})")
    return 0


def cmd_block(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    diff_text = args.diff_text or ""
    if args.diff_file:
        _, file_diff = read_utf8_bytes(Path(args.diff_file))
        diff_text = file_diff if not diff_text else diff_text

    log_text = ""
    if args.log_file:
        log_text = Path(args.log_file).read_bytes().decode("utf-8", errors="replace")
    else:
        run_cache = load_run_cache(cfg, int(args.task_id))
        if run_cache:
            log_text = str(run_cache.get("log_text") or "")

    payload = {
        "task_id": int(args.task_id),
        "reason": args.reason,
        "script_name": (args.script_name or "").strip(),
        "diff_text": diff_text,
        "log_text": redact_secrets(log_text, cfg.secrets()),
    }
    resp = api_request(cfg, "POST", "agent/block", payload=payload, require_auth=True)
    if cfg.json_mode:
        print_json(resp)
    else:
        task = resp.get("task") or {}
        patch = resp.get("patch")
        print(f"[block] 任务 #{task.get('id', args.task_id)} 已上报阻塞 (status={task.get('status', '-')})")
        if isinstance(patch, dict):
            print(
                f"  已创建补丁 #{patch.get('id')} ({patch.get('script_name')}, status={patch.get('status')}) 等待 Owner 审批"
            )
        _print_notices(resp.get("notices"))
    return 0


def _print_feedback_block(fb: Any, indent: str = "  ") -> None:
    if isinstance(fb, str) and fb.strip():
        try:
            fb = parse_json_text(fb)
        except Exception:
            print(f"{indent}{fb}")
            return
    if not isinstance(fb, dict):
        return
    if fb.get("reason"):
        print(f"{indent}原因: {fb.get('reason')}")
    if fb.get("rejected_by"):
        print(f"{indent}驳回人: {fb.get('rejected_by')}")
    for fg in fb.get("failed_gates") or []:
        if isinstance(fg, dict):
            gk = fg.get("gate_key") or "UNKNOWN_GATE"
            sev = fg.get("severity") or "hard"
            msg = fg.get("message") or ""
            print(f"{indent}- {gk} ({sev}): {msg}")
            hint = str((fg.get("metrics") or {}).get("hint") or "").strip() if isinstance(fg.get("metrics"), dict) else ""
            if hint and hint not in msg:
                print(f"{indent}  ↳ 建议: {hint}")
    cb = fb.get("circuit_breaker")
    if isinstance(cb, dict) and cb.get("triggered"):
        print(f"{indent}[熔断] node={cb.get('node_key')}, gates={cb.get('tripped_gates')}")


def cmd_task_feedback(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    task_id = int(args.task_id)
    resp = api_request(cfg, "GET", f"agent/tasks/{task_id}/feedback", require_auth=True)
    if cfg.json_mode:
        print_json(resp)
        return 0

    print(
        f"[task-feedback] 任务 #{resp.get('task_id', task_id)} "
        f"| status={resp.get('status', '-')} | attempt={resp.get('attempt', '-')}"
    )
    if resp.get("feedback"):
        print("当前反馈:")
        _print_feedback_block(resp.get("feedback"), indent="  ")

    history = resp.get("history") or []
    if history:
        print(f"历史记录 ({len(history)} 条):")
        for h in history:
            if not isinstance(h, dict):
                continue
            print(
                f"  * [{h.get('created_at', '-')}] attempt={h.get('attempt', 0)} "
                f"event={h.get('event_type', '-')}"
            )
            _print_feedback_block(h.get("feedback") if h.get("feedback") is not None else h.get("feedback_json"), indent="    ")

    runs = resp.get("recent_runs") or []
    if runs:
        print(f"最近运行 ({len(runs)} 次):")
        for r in runs:
            if not isinstance(r, dict):
                continue
            print(
                f"  - run #{r.get('id', '-')} attempt={r.get('attempt', '-')} "
                f"exit={r.get('exit_code', '-')} selftest={r.get('selftest_ok', '-')} "
                f"wf={r.get('workflow_version', '-')} ({r.get('finished_at') or r.get('started_at') or '-'})"
            )
    _print_notices(resp.get("notices"))
    return 0


def cmd_dry_run(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    task_id = int(args.task_id)
    payload, _cache, _vars = _build_submit_payload(
        cfg,
        task_id,
        project_dir=getattr(args, "project_dir", None),
        var_list=args.var,
        manifest_path=args.artifacts,
        artifact_specs=args.artifact,
        link_specs=args.link,
        probe_specs=args.probe,
        image_specs=args.image,
        log_file=args.log_file,
        exit_code_override=args.exit_code,
        skip_selftest=bool(args.skip_selftest),
        dry_run=True,
    )
    resp = api_request(cfg, "POST", "agent/dry-run", payload=payload, require_auth=True, timeout=120)
    all_passed = resp.get("all_passed") is not False

    if cfg.json_mode:
        print_json(resp)
    else:
        badge = _style_green("ALL PASSED") if all_passed else _style_red("FAILED")
        print(f"[dry-run] 任务 #{task_id} 预演门禁 -> {badge} (仅预演评估，不计 attempt、不写库、不触发熔断)")
        for gr in resp.get("gate_results") or []:
            if not isinstance(gr, dict):
                continue
            g_ok = bool(gr.get("passed"))
            tag = _style_green("PASS") if g_ok else _style_red("FAIL")
            sev = gr.get("severity", "hard")
            print(f"  [{tag}] {gr.get('gate_key')} ({sev}): {gr.get('message', '')}")
            if not g_ok:
                hint = str((gr.get("metrics") or {}).get("hint") or "").strip() if isinstance(gr.get("metrics"), dict) else ""
                if hint and hint not in str(gr.get("message") or ""):
                    print(_style_yellow(f"    ↳ 建议: {hint}"))
        if resp.get("hard_failed"):
            print(_style_red(f"  hard_failed: {', '.join(str(x) for x in resp['hard_failed'])}"))
        if resp.get("soft_failed"):
            print(_style_yellow(f"  soft_failed: {', '.join(str(x) for x in resp['soft_failed'])}"))
        _print_notices(resp.get("notices"))
    return 0 if all_passed else 1


def cmd_self_requeue(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    task_id = int(args.task_id)
    reason = str(args.reason or "").strip()
    if not reason:
        raise ValueError("--reason 不能为空")
    payload: dict[str, Any] = {"reason": reason}
    if getattr(args, "reset_downstream", None) is not None:
        payload["reset_downstream"] = bool(args.reset_downstream)
    resp = api_request(
        cfg,
        "POST",
        f"agent/tasks/{task_id}/self-requeue",
        payload=payload,
        require_auth=True,
    )
    if cfg.json_mode:
        print_json(resp)
    else:
        task_obj = resp.get("task") if isinstance(resp.get("task"), dict) else {}
        new_status = task_obj.get("status") or resp.get("status") or "ready"
        ds_keys = resp.get("reset_downstream_node_keys") or []
        ds_info = f", 已级联重置下游={','.join(ds_keys)}" if ds_keys else ""
        print(f"[self-requeue] 任务 #{task_id} 已自助重置 -> status={new_status}{ds_info}")
        print(f"  原因: {reason}")
        if resp.get("notify_owner_hint"):
            print(f"  📣 {resp['notify_owner_hint']}")
        _print_notices(resp.get("notices"))
    return 0


def cmd_release(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    task_id = int(args.task_id)
    reason = str(getattr(args, "reason", "") or "").strip() or "Muse 主动释放任务"
    resp = api_request(
        cfg,
        "POST",
        f"agent/tasks/{task_id}/release",
        payload={"reason": reason},
        require_auth=True,
    )
    try:
        cfg.task_cache_path(task_id).unlink(missing_ok=True)
    except OSError:
        pass
    if cfg.json_mode:
        print_json(resp)
    else:
        task_obj = resp.get("task") if isinstance(resp.get("task"), dict) else {}
        new_status = task_obj.get("status") or "ready"
        cd_s = int(resp.get("cooldown_seconds") or 600)
        print(
            f"[release] 任务 #{task_id} 已自助释放回队列 -> status={new_status} "
            f"（本 Agent {cd_s}s 冷却期内不重复领回，其他空闲 Muse 可立即领取）"
        )
        print(f"  原因: {reason}")
        _print_notices(resp.get("notices"))
    return 0


def _send_dispatch_message_core(args: argparse.Namespace, cfg: RuntimeConfig, *, is_reply: bool = False) -> int:
    parts: list[str] = []
    file_path = getattr(args, "file_path", None)
    if file_path:
        parts.append(_read_utf8_text_file(file_path, "--file"))
    msg_opt = getattr(args, "message_text", None)
    if msg_opt is not None:
        clean_opt = str(msg_opt).strip()
        if clean_opt:
            parts.append(clean_opt)
    pos_parts = getattr(args, "message_parts", None) or []
    pos_text = " ".join(str(x) for x in pos_parts).strip()
    if pos_text:
        parts.append(pos_text)

    body_text = "\n".join(parts).strip()
    if not body_text:
        raise ValueError("消息内容不能为空，请提供消息正文、--message 或 --file")

    task_id: int | None = None
    if getattr(args, "task_id", None) is not None:
        task_id = int(args.task_id)
        if task_id <= 0:
            raise ValueError("--task-id 必须为正整数")

    reply_to_msg_id: int | None = None
    if getattr(args, "message_id", None) is not None:
        reply_to_msg_id = int(args.message_id)
        if reply_to_msg_id <= 0:
            raise ValueError("--message-id 必须为正整数")

    urgent = False if is_reply else bool(getattr(args, "urgent", False))
    payload: dict[str, Any] = {
        "body": body_text,
        "task_id": task_id,
        "urgent": urgent,
    }
    if is_reply or reply_to_msg_id is not None:
        payload["is_reply"] = True
    if reply_to_msg_id is not None:
        payload["reply_to_message_id"] = reply_to_msg_id

    resp = api_request(
        cfg,
        "POST",
        "agent/dispatch/messages",
        payload=payload,
        require_auth=True,
    )
    if int(resp.get("unreplied_urgent_count") or 0) == 0:
        _clear_alert_kinds(cfg, {"urgent_reply_required"})

    if cfg.json_mode:
        print_json(resp)
        return 0

    msg_obj = resp.get("message") if isinstance(resp.get("message"), dict) else {}
    tk_obj = resp.get("ticket") if isinstance(resp.get("ticket"), dict) else {}
    msg_id = resp.get("message_id") if resp.get("message_id") is not None else msg_obj.get("id")
    ticket_id = resp.get("ticket_id") if resp.get("ticket_id") is not None else tk_obj.get("id")
    replied_ids = resp.get("replied_message_ids") if isinstance(resp.get("replied_message_ids"), list) else []

    cmd_tag = "reply" if is_reply else "ask"
    urg_tag = f" {_style_red('[URGENT]')}" if urgent else ""
    task_tag = f" | task=#{task_id}" if task_id is not None else ""
    ticket_tag = f" | ticket=#{ticket_id}" if ticket_id is not None else ""
    replied_tag = f" | 已回复解除紧急呼叫={replied_ids}" if replied_ids else ""
    print(
        f"[{cmd_tag}]{urg_tag} 消息已发送至调度频道: "
        f"message=#{msg_id if msg_id is not None else '-'}{ticket_tag}{task_tag}{replied_tag}"
    )
    _print_notices(resp.get("notices"))
    return 0


def cmd_ask(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    return _send_dispatch_message_core(args, cfg, is_reply=False)


def cmd_reply(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    return _send_dispatch_message_core(args, cfg, is_reply=True)


def cmd_inbox(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    query: dict[str, str] = {}
    include_all = bool(getattr(args, "all", False))
    if include_all:
        query["all"] = "1"
    since_id = getattr(args, "since_id", None)
    if since_id is not None:
        sid = int(since_id)
        if sid <= 0:
            raise ValueError("--since-id 必须为正整数")
        query["since_id"] = str(sid)

    resp = api_request(
        cfg,
        "GET",
        "agent/dispatch/messages",
        query=query or None,
        require_auth=True,
    )
    if cfg.json_mode:
        print_json(resp)
        return 0

    raw_msgs = [m for m in (resp.get("messages") or []) if isinstance(m, dict)]
    if raw_msgs and all(m.get("id") is not None for m in raw_msgs):
        try:
            msgs = sorted(
                raw_msgs,
                key=lambda m: (int(m["id"]), str(m.get("created_at") or "")),
            )
        except (TypeError, ValueError):
            msgs = raw_msgs
    else:
        msgs = raw_msgs

    mode_label = "历史消息" if include_all else "未读消息"
    channel_str = str(resp.get("channel") or "").strip()
    chan_tag = f" ({channel_str})" if channel_str else ""
    if not msgs:
        print(f"[inbox]{chan_tag} 暂无{mode_label}。")
        _print_notices(resp.get("notices"))
        return 0

    print(f"[inbox]{chan_tag} 共 {len(msgs)} 条{mode_label} (从旧到新):")
    for m in msgs:
        mid = m.get("id", "-")
        sender_name = str(m.get("sender_name") or "").strip()
        sender_kind = str(m.get("sender_kind") or "").strip()
        if sender_name and sender_kind and sender_name != sender_kind:
            sender_str = f"{sender_name} ({sender_kind})"
        else:
            sender_str = sender_name or sender_kind or "-"
        created_at = str(m.get("created_at") or "-")
        tid = m.get("task_id")
        task_part = f" | task=#{tid}" if tid is not None else ""
        tkid = m.get("ticket_id")
        ticket_part = f" | ticket=#{tkid}" if tkid is not None else ""
        urg_tag = f" {_style_red('[URGENT]')}" if m.get("urgent") else ""
        read_tag = ""
        if include_all and sender_kind != "muse":
            read_tag = " [已读]" if m.get("recipient_read_at") else " [未读]"
        print(f"  #{mid} [{created_at}] {sender_str}{urg_tag}{task_part}{ticket_part}{read_tag}")
        body_txt = redact_secrets(str(m.get("body") or "").strip(), cfg.secrets())
        for line in (body_txt.splitlines() or [""]):
            print(f"    {line}")

    _print_notices(resp.get("notices"))
    if not include_all:
        _clear_alert_kinds(cfg, {"unread_inbox", "dispatcher"})
    return 0


def _pid_is_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(0x1000, False, int(pid))
            if not handle:
                return False
            try:
                exit_code = ctypes.c_ulong()
                if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                    return exit_code.value == 259  # STILL_ACTIVE
                return False
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            pass
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _save_alerts_state(cfg: RuntimeConfig, payload: dict[str, Any] | None) -> None:
    alerts = [a for a in ((payload or {}).get("alerts") or []) if isinstance(a, dict)]
    if not alerts:
        try:
            if cfg.alerts_path.exists():
                cfg.alerts_path.unlink()
        except OSError:
            pass
        return
    cfg.state_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = cfg.alerts_path.with_suffix(".json.tmp")
    data = {
        "updated_at": str((payload or {}).get("updated_at") or utc_now_iso()),
        "has_alerts": True,
        "alerts": alerts,
    }
    tmp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp_path, cfg.alerts_path)


def _load_alerts_state(cfg: RuntimeConfig) -> dict[str, Any] | None:
    if not cfg.alerts_path.is_file():
        return None
    try:
        raw = json.loads(cfg.alerts_path.read_text(encoding="utf-8", errors="ignore"))
        if not isinstance(raw, dict):
            return None
        alerts = [a for a in (raw.get("alerts") or []) if isinstance(a, dict)]
        if not alerts:
            return None
        return {
            "updated_at": str(raw.get("updated_at") or ""),
            "has_alerts": True,
            "alerts": alerts,
        }
    except Exception:
        return None


def _clear_alert_kinds(cfg: RuntimeConfig, kinds: set[str]) -> None:
    cur = _load_alerts_state(cfg)
    if not cur:
        return
    kept = [a for a in cur["alerts"] if str(a.get("kind") or "").lower() not in kinds]
    _save_alerts_state(cfg, {"updated_at": utc_now_iso(), "alerts": kept})


def _extract_alerts_from_poll(status_resp: dict[str, Any] | None, inbox_resp: dict[str, Any] | None) -> dict[str, Any]:
    alerts: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str, str]] = set()
    st = status_resp if isinstance(status_resp, dict) else {}
    ib = inbox_resp if isinstance(inbox_resp, dict) else {}

    for n in st.get("notices") or []:
        if not isinstance(n, dict):
            continue
        kind = str(n.get("kind") or "").strip().lower()
        if kind not in {"nudge", "dispatcher", "sla_warning", "sla_overdue", "paused", "unread_inbox", "urgent_reply_required", "sla_reclaimed"}:
            continue
        msg = str(n.get("message") or "").strip()
        tid = str(n.get("task_id") or "")
        key = (kind, tid, msg)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        alerts.append({
            "kind": kind,
            "severity": str(n.get("severity") or ("urgent" if kind in {"sla_overdue", "paused", "urgent_reply_required", "sla_reclaimed"} else "warn")),
            "task_id": n.get("task_id"),
            "notice_id": n.get("id"),
            "message_id": n.get("message_id"),
            "message": msg,
            "created_at": n.get("created_at") or st.get("now") or utc_now_iso(),
        })

    for ut in st.get("unlocked_human_tasks") or []:
        if not isinstance(ut, dict):
            continue
        tid = str(ut.get("task_id") or "")
        vid = ut.get("video_id")
        vno = str(ut.get("video_no") or vid or "")
        nk = str(ut.get("node_key") or "")
        resume_cmd = f"harness_cli.py autopilot --video-id {vid} --compact" if vid else f"harness_cli.py claim --task-id {tid}"
        msg = f"人工审核已放行，任务 #{tid} ({vno} · {nk}) 已解锁就绪，请立刻连跑收口：{resume_cmd}"
        key = ("human_unlocked", tid, nk)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        alerts.append({
            "kind": "human_unlocked",
            "severity": "info",
            "task_id": ut.get("task_id"),
            "video_id": vid,
            "video_no": ut.get("video_no"),
            "node_key": ut.get("node_key"),
            "message": msg,
            "created_at": st.get("now") or utc_now_iso(),
        })

    for m in ib.get("messages") or []:
        if not isinstance(m, dict):
            continue
        mid = str(m.get("id") or "")
        sender = str(m.get("sender_name") or m.get("sender_kind") or "dispatcher")
        body_preview = str(m.get("body") or "").strip().replace("\n", " ")[:120]
        needs_reply = bool(m.get("urgent")) and not m.get("replied_at")
        kind = "urgent_reply_required" if needs_reply else "unread_inbox"
        msg = (
            f"紧急呼叫 #{mid}（{sender}）待回复：{body_preview}（仅提示，不拦截干活）"
            if needs_reply
            else f"收件箱未读消息 #{mid}（{sender}）：{body_preview}"
        )
        key = (kind, mid, "")
        if key in seen_keys:
            continue
        seen_keys.add(key)
        alerts.append({
            "kind": kind,
            "severity": "urgent" if (m.get("urgent") or needs_reply) else "warn",
            "message_id": m.get("id"),
            "task_id": m.get("task_id"),
            "message": msg,
            "created_at": m.get("created_at") or utc_now_iso(),
        })

    return {
        "updated_at": utc_now_iso(),
        "has_alerts": bool(alerts),
        "alerts": alerts,
    }


def _print_local_alerts_banner(cfg: RuntimeConfig, *, cmd_name: str = "") -> None:
    if cmd_name in {"watch", "ack", "reply"}:
        return
    state = _load_alerts_state(cfg)
    if not state or not state.get("alerts"):
        return
    alerts = state["alerts"]
    target = sys.stderr if cfg.json_mode else sys.stdout
    has_urgent = any(str(a.get("severity") or "").lower() == "urgent" for a in alerts)
    needs_reply = any(str(a.get("kind") or "").lower() == "urgent_reply_required" for a in alerts)
    color = "1;31" if has_urgent else "1;33"
    print(
        _style_stream(
            f"================ ⚠ 后台守护检测到 {len(alerts)} 条待处理提醒 (alerts.json) ================",
            color,
            target,
        ),
        file=target,
    )
    for item in alerts[:8]:
        kind = str(item.get("kind") or "alert").upper()
        msg = redact_secrets(str(item.get("message") or "").strip(), cfg.secrets())
        print(_style_stream(f"  [{kind}] {msg}", color, target), file=target)
    if len(alerts) > 8:
        print(_style_stream(f"  ... 还有 {len(alerts) - 8} 条提醒", color, target), file=target)
    hint_line = (
        "  => 存在紧急呼叫提醒（仅提示，不拦截领单/提交且不扣信用分），建议抽空执行 `harness_cli.py reply --message-id <id> \"<回复内容>\"`"
        if needs_reply
        else "  => 以上提醒仅作提示（不拦截领单/提交且不扣信用分），可按需执行 `harness_cli.py inbox` / `harness_cli.py ack --all` 清理"
    )
    print(_style_stream(hint_line, color, target), file=target)
    print(_style_stream("========================================================================", color, target), file=target)


def _run_watch_poll(cfg: RuntimeConfig) -> dict[str, Any]:
    watch_headers = {"X-Harness-Watch": "1"}
    status_resp = api_request(cfg, "GET", "agent/status", require_auth=True, extra_headers=watch_headers)
    inbox_resp = api_request(
        cfg,
        "GET",
        "agent/dispatch/messages",
        query={"peek": "1"},
        require_auth=True,
        extra_headers=watch_headers,
    )
    payload = _extract_alerts_from_poll(status_resp, inbox_resp)

    # Best-effort check for workflow bundle updates (version or ZIP SHA drift) & CLI updates
    now_str = status_resp.get("now") or utc_now_iso()
    try:
        bundle_meta = api_request(cfg, "GET", "agent/bundle", require_auth=True, extra_headers=watch_headers, timeout=12)
        if isinstance(bundle_meta, dict) and (bundle_meta.get("version") or bundle_meta.get("sha256")):
            remote_ver = str(bundle_meta.get("version") or "").strip()
            remote_sha = str(bundle_meta.get("sha256") or "").strip().lower()
            changelog = str(bundle_meta.get("changelog") or "").strip()
            local_ver = ""
            if cfg.workflow_dir and cfg.workflow_dir.is_dir():
                local_ver, _ = read_version_manifest_meta(cfg.workflow_dir)
            local_sha = _load_local_bundle_sha(cfg, cfg.workflow_dir)
            sha_drift = bool(remote_sha and local_sha and remote_sha != local_sha)
            ver_drift = bool(remote_ver and local_ver and remote_ver != local_ver)
            if sha_drift or ver_drift:
                reason = f"v{local_ver or '?'} -> v{remote_ver or '?'}" if ver_drift else f"同版补丁更新 (sha:{remote_sha[:8]})"
                summary_txt = f"：{changelog}" if changelog else ""
                payload["alerts"].append({
                    "kind": "workflow_update",
                    "severity": "warn",
                    "version": remote_ver,
                    "bundle_sha256": remote_sha,
                    "changelog": changelog,
                    "message": f"工作流已发布更新 ({reason}){summary_txt}，请执行 `harness_cli.py sync-workflow`",
                    "created_at": now_str,
                })
                payload["has_alerts"] = True
    except Exception:
        pass

    try:
        who_meta = api_request(cfg, "GET", "agent/whoami", require_auth=True, extra_headers=watch_headers, timeout=12)
        cli_meta = who_meta.get("cli_meta") if isinstance(who_meta, dict) else None
        remote_cli_ver = str((cli_meta or {}).get("version") or "").strip() if isinstance(cli_meta, dict) else ""
        if remote_cli_ver:
            rv = _parse_ver_tuple(remote_cli_ver)
            lv = _parse_ver_tuple(CLI_VERSION)
            if (rv is not None and lv is not None and rv > lv) or (rv is None and remote_cli_ver != CLI_VERSION):
                payload["alerts"].append({
                    "kind": "cli_update",
                    "severity": "warn",
                    "version": remote_cli_ver,
                    "message": f"CLI 已发布新版 v{remote_cli_ver}（当前 v{CLI_VERSION}），请执行 `harness_cli.py self-update`",
                    "created_at": now_str,
                })
                payload["has_alerts"] = True
    except Exception:
        pass

    _save_alerts_state(cfg, payload)
    return {
        "ok": True,
        "polled_at": payload["updated_at"],
        "has_alerts": payload["has_alerts"],
        "alerts_count": len(payload["alerts"]),
        "alerts": payload["alerts"],
        "alerts_path": str(cfg.alerts_path),
        "last_status_at": status_resp.get("last_status_at"),
        "last_watch_at": status_resp.get("last_watch_at"),
        "unread_messages_count": len(inbox_resp.get("messages") or []),
        "unreplied_urgent_count": int(status_resp.get("unreplied_urgent_count") or 0),
    }


def _spawn_watch_background(
    cfg: RuntimeConfig,
    *,
    interval: int = 300,
    max_iterations: int = 0,
    args: argparse.Namespace | None = None,
) -> tuple[bool, int]:
    """Ensure background `watch` daemon is running; returns (started_now, pid)."""
    if cfg.watch_pid_path.is_file():
        try:
            existing_pid = int(cfg.watch_pid_path.read_text(encoding="utf-8").strip())
        except Exception:
            existing_pid = 0
        if _pid_is_alive(existing_pid):
            return False, existing_pid

    cfg.state_dir.mkdir(parents=True, exist_ok=True)
    child_cmd = [sys.executable, str(Path(__file__).resolve())]
    cfg_arg = getattr(args, "config", None) if args is not None else None
    if cfg_arg or cfg.config_path.is_file():
        child_cmd.extend(["--config", str(cfg.config_path)])
    if (args is not None and getattr(args, "url", None)) or cfg.url:
        child_cmd.extend(["--url", cfg.url])
    if (args is not None and getattr(args, "token", None)) or cfg.token:
        child_cmd.extend(["--token", cfg.token])
    if (args is not None and getattr(args, "state_dir", None)) or cfg.state_dir:
        child_cmd.extend(["--state-dir", str(cfg.state_dir)])
    child_cmd.extend(["watch", "--interval", str(max(15, int(interval or 300)))])
    if max_iterations > 0:
        child_cmd.extend(["--max-iterations", str(max_iterations)])

    log_fh = open(cfg.watch_log_path, "a", encoding="utf-8")
    try:
        popen_kwargs: dict[str, Any] = {
            "stdin": subprocess.DEVNULL,
            "stdout": log_fh,
            "stderr": subprocess.STDOUT,
            "close_fds": os.name != "nt",
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = (
                getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
                | getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
            )
        else:
            popen_kwargs["start_new_session"] = True
        proc = subprocess.Popen(child_cmd, **popen_kwargs)
    finally:
        log_fh.close()
    cfg.watch_pid_path.write_text(str(proc.pid), encoding="utf-8")
    return True, int(proc.pid)


def _ensure_watch_running(cfg: RuntimeConfig) -> int | None:
    """Silently ensure `watch --background` is alive unless MUSE_NO_AUTO_WATCH=1."""
    if os.environ.get("MUSE_NO_AUTO_WATCH", "").strip() == "1":
        return None
    try:
        _started, pid = _spawn_watch_background(cfg, interval=300)
        return pid
    except Exception:
        return None


def cmd_ack(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    notice_ids = [int(x) for x in (getattr(args, "notice_id", None) or []) if int(x) > 0]
    message_ids = [int(x) for x in (getattr(args, "message_id", None) or []) if int(x) > 0]
    task_id = getattr(args, "task_id", None)
    ack_all = bool(getattr(args, "all", False)) or (not notice_ids and not message_ids and task_id is None)
    payload: dict[str, Any] = {"all": ack_all}
    if notice_ids:
        payload["notice_ids"] = notice_ids
    if message_ids:
        payload["message_ids"] = message_ids
    if task_id is not None:
        payload["task_id"] = int(task_id)

    resp = api_request(cfg, "POST", "agent/notices/ack", payload=payload, require_auth=True)
    # Never hide urgent_reply_required alerts on ack; only `reply` / `ask` clears them.
    _clear_alert_kinds(cfg, {"unread_inbox", "dispatcher", "nudge", "sla_warning", "sla_reclaimed"} if ack_all else {"unread_inbox", "dispatcher", "nudge"})

    if cfg.json_mode:
        print_json(resp)
        return 0

    print(
        f"[ack] 已确认 notices={resp.get('acked_notices_count', 0)}, "
        f"messages={resp.get('acked_messages_count', 0)}, at={resp.get('acked_at', '-')}"
    )
    _print_notices(resp.get("notices"))
    return 0


def cmd_watch(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    interval = max(15, int(getattr(args, "interval", 300) or 300))
    run_once = bool(getattr(args, "once", False))
    background = bool(getattr(args, "background", False))
    stop = bool(getattr(args, "stop", False))
    max_iterations = max(0, int(getattr(args, "max_iterations", 0) or 0))

    if stop:
        if not cfg.watch_pid_path.is_file():
            msg = "[watch] 未找到运行中的守护进程 PID 文件"
            print_json({"ok": True, "stopped": False, "reason": "not_running"}) if cfg.json_mode else print(msg)
            return 0
        try:
            pid = int(cfg.watch_pid_path.read_text(encoding="utf-8").strip())
        except Exception:
            pid = 0
        stopped = False
        if pid > 0 and _pid_is_alive(pid):
            try:
                import signal

                os.kill(pid, signal.SIGTERM)
                stopped = True
            except OSError:
                stopped = False
        try:
            cfg.watch_pid_path.unlink(missing_ok=True)
        except OSError:
            pass
        if cfg.json_mode:
            print_json({"ok": True, "stopped": stopped, "pid": pid})
        else:
            print(f"[watch] {'已停止守护进程' if stopped else '已清理陈旧 PID'} (pid={pid})")
        return 0

    if background:
        started_now, pid = _spawn_watch_background(
            cfg,
            interval=interval,
            max_iterations=max_iterations,
            args=args,
        )
        if not started_now:
            if cfg.json_mode:
                print_json({"ok": True, "already_running": True, "pid": pid, "alerts_path": str(cfg.alerts_path)})
            else:
                print(f"[watch] 后台守护已在运行 (pid={pid}, alerts={cfg.alerts_path})")
            return 0
        if cfg.json_mode:
            print_json({"ok": True, "started": True, "pid": pid, "interval": interval, "alerts_path": str(cfg.alerts_path)})
        else:
            print(f"[watch] 后台守护已启动 (pid={pid}, interval={interval}s, alerts={cfg.alerts_path})")
        return 0

    if run_once:
        res = _run_watch_poll(cfg)
        if cfg.json_mode:
            print_json(res)
        else:
            print(f"[watch] 单次巡检完成 alerts={res['alerts_count']} unread={res['unread_messages_count']} path={cfg.alerts_path}")
            for a in res["alerts"]:
                print(f"  - [{str(a.get('kind') or '').upper()}] {a.get('message')}")
        return 0

    cfg.state_dir.mkdir(parents=True, exist_ok=True)
    cfg.watch_pid_path.write_text(str(os.getpid()), encoding="utf-8")
    iteration = 0
    try:
        while True:
            iteration += 1
            try:
                res = _run_watch_poll(cfg)
                if not cfg.json_mode:
                    print(
                        f"[watch] #{iteration} polled_at={res['polled_at']} alerts={res['alerts_count']} unread={res['unread_messages_count']}",
                        flush=True,
                    )
            except Exception as exc:
                if not cfg.json_mode:
                    print(f"[watch] #{iteration} 轮询失败: {redact_secrets(str(exc), cfg.secrets())}", file=sys.stderr, flush=True)
            if max_iterations > 0 and iteration >= max_iterations:
                break
            time.sleep(interval)
    finally:
        try:
            if cfg.watch_pid_path.is_file() and cfg.watch_pid_path.read_text(encoding="utf-8").strip() == str(os.getpid()):
                cfg.watch_pid_path.unlink(missing_ok=True)
        except OSError:
            pass
    return 0


DELIVERY_SINGLE_UPLOAD_MAX_BYTES = 20 * 1024 * 1024
DELIVERY_MULTIPART_CHUNK_BYTES = 15 * 1024 * 1024


def _collect_delivery_files(dir_path: Path) -> list[Path]:
    if not dir_path.is_dir():
        raise RuntimeError(f"--dir 指定的交付目录不存在: {dir_path}")
    out: list[Path] = []
    for p in sorted(dir_path.iterdir(), key=lambda x: x.name):
        if not p.is_file():
            continue
        name_lower = p.name.lower()
        if name_lower == "delivery_manifest.json" or name_lower.startswith(".") or name_lower.endswith(".tmp"):
            continue
        if re.search(r"(placeholder|standin|synth_|dummy)", name_lower):
            continue
        if p.stat().st_size <= 0:
            continue
        out.append(p)
    if not out:
        raise RuntimeError(f"交付目录内没有可上传的有效文件: {dir_path}")
    return out


def _perform_r2_upload_delivery(
    cfg: RuntimeConfig,
    task_id: int,
    dir_path: Path,
    *,
    out_manifest: str | Path | None = None,
) -> dict[str, Any]:
    if task_id <= 0:
        raise ValueError("--task-id 必须为正整数")
    resolved_dir = dir_path.expanduser().resolve()
    files = _collect_delivery_files(resolved_dir)

    init_resp = api_request(cfg, "POST", f"agent/tasks/{task_id}/delivery/init", payload={}, require_auth=True)
    token = str(init_resp.get("token") or "").strip()
    if not token:
        raise RuntimeError(f"delivery/init 未返回有效 token: {init_resp}")

    # SHA-256 预检去重：同视频重试时已存在于 R2 的大文件直接秒连，0 字节重传
    file_entries = []
    sha_by_name: dict[str, str] = {}
    for fp in files:
        f_sha = sha256_file(fp)
        sha_by_name[fp.name] = f_sha
        file_entries.append({"name": fp.name, "size": fp.stat().st_size, "sha256": f_sha})
    deduped_names: set[str] = set()
    try:
        chk_resp = api_request(
            cfg,
            "POST",
            f"agent/tasks/{task_id}/delivery/check",
            payload={"token": token, "files": file_entries},
            require_auth=True,
        )
        for item in chk_resp.get("files") or []:
            if isinstance(item, dict) and item.get("deduplicated") and item.get("name"):
                deduped_names.add(str(item["name"]))
    except Exception:
        pass

    uploaded_files: list[dict[str, Any]] = []
    for fp in files:
        size = fp.stat().st_size
        mime = mimetypes.guess_type(str(fp))[0] or "application/octet-stream"
        enc_name = urllib.parse.quote(fp.name, safe="")
        file_sha = sha_by_name.get(fp.name) or sha256_file(fp)
        if fp.name in deduped_names:
            uploaded_files.append({"name": fp.name, "size": size, "sha256": file_sha, "deduplicated": True})
            continue
        if size <= DELIVERY_SINGLE_UPLOAD_MAX_BYTES:
            data_bytes = fp.read_bytes()
            api_upload_binary(
                cfg,
                "PUT",
                f"agent/tasks/{task_id}/delivery/files/{enc_name}?token={urllib.parse.quote(token, safe='')}",
                data_bytes,
                content_type=mime,
                extra_headers={"X-Content-Sha256": file_sha},
                require_auth=True,
                timeout=300,
            )
        else:
            mp_create = api_request(
                cfg,
                "POST",
                f"agent/tasks/{task_id}/delivery/multipart/create",
                payload={"token": token, "filename": fp.name, "content_type": mime},
                require_auth=True,
            )
            upload_id = str(mp_create.get("upload_id") or "").strip()
            if not upload_id:
                raise RuntimeError(f"multipart/create 未返回 upload_id: {mp_create}")
            parts: list[dict[str, Any]] = []
            part_num = 1
            with fp.open("rb") as fh:
                while True:
                    chunk = fh.read(DELIVERY_MULTIPART_CHUNK_BYTES)
                    if not chunk:
                        break
                    q = urllib.parse.urlencode({
                        "token": token,
                        "upload_id": upload_id,
                        "part_number": str(part_num),
                        "filename": fp.name,
                    })
                    part_resp = api_upload_binary(
                        cfg,
                        "PUT",
                        f"agent/tasks/{task_id}/delivery/multipart/part?{q}",
                        chunk,
                        content_type="application/octet-stream",
                        require_auth=True,
                        timeout=300,
                    )
                    parts.append({"part_number": part_num, "etag": part_resp.get("etag")})
                    part_num += 1
            api_request(
                cfg,
                "POST",
                f"agent/tasks/{task_id}/delivery/multipart/complete",
                payload={
                    "token": token,
                    "upload_id": upload_id,
                    "filename": fp.name,
                    "parts": parts,
                    "size": size,
                    "content_type": mime,
                    "sha256": file_sha,
                },
                require_auth=True,
            )
        uploaded_files.append({"name": fp.name, "size": size, "sha256": file_sha})

    fin_payload: dict[str, Any] = {"token": token}
    ann_file = resolved_dir / "delivery_annotation.json"
    if ann_file.is_file():
        try:
            ann_parsed = json.loads(ann_file.read_text(encoding="utf-8-sig"))
            if isinstance(ann_parsed, dict):
                fin_payload["delivery_annotation"] = ann_parsed
        except Exception:
            pass

    fin_resp = api_request(
        cfg,
        "POST",
        f"agent/tasks/{task_id}/delivery/finalize",
        payload=fin_payload,
        require_auth=True,
    )
    delivery_url = str(fin_resp.get("delivery_url") or init_resp.get("delivery_url") or "").strip()
    manifest_obj = fin_resp.get("manifest") or {
        "storage": "cloudflare_r2",
        "delivery_token": token,
        "delivery_url": delivery_url,
        "expires_at": fin_resp.get("expires_at"),
        "files": uploaded_files,
    }
    manifest_out = (
        Path(out_manifest).expanduser().resolve()
        if out_manifest
        else (resolved_dir / "delivery_manifest.json")
    )
    manifest_out.write_text(json.dumps(manifest_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {
        "ok": True,
        "storage": "cloudflare_r2",
        "task_id": task_id,
        "token": token,
        "delivery_url": delivery_url,
        "expires_at": fin_resp.get("expires_at"),
        "files_count": len(uploaded_files),
        "total_bytes": sum(f["size"] for f in uploaded_files),
        "manifest_path": str(manifest_out),
    }


def cmd_upload_delivery(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    out_payload = _perform_r2_upload_delivery(
        cfg,
        int(args.task_id),
        Path(args.dir),
        out_manifest=getattr(args, "out_manifest", None),
    )
    if cfg.json_mode:
        print_json(out_payload)
        return 0
    print(f"[upload-delivery] 上传完成 ({out_payload['files_count']} 个文件) -> {out_payload['delivery_url']}")
    print(f"  manifest: {out_payload['manifest_path']}")
    print(f"  expires : {out_payload.get('expires_at')}")
    return 0


def _load_json_arg_or_file(raw: str, label: str) -> Any:
    text = str(raw or "").strip()
    if not text:
        return None
    p = Path(text)
    if p.is_file():
        content = p.read_bytes().decode("utf-8-sig")
    else:
        content = text
    try:
        return json.loads(content)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{label} JSON 解析失败: {exc}") from exc


def _read_utf8_text_file(path_str: str, label: str) -> str:
    p = Path(path_str)
    if not p.is_file():
        raise RuntimeError(f"{label} 文件不存在: {p}")
    return p.read_bytes().decode("utf-8-sig").strip()


GENERIC_AUDIO_BARE_NAMES = frozenset({
    "audio.mp3",
    "audio.wav",
    "audio.m4a",
    "audio-enhanced-v2.mp3",
    "audio-enhanced-v2.wav",
    "denoised.mp3",
    "denoised.wav",
    "master.mp3",
    "master.wav",
})


def _probe_audio_duration_sec(audio_file: Path) -> float | None:
    ffprobe_bin = shutil.which("ffprobe")
    if not ffprobe_bin or "ffprobe" not in Path(ffprobe_bin).name.lower() or not audio_file.is_file():
        return None
    try:
        proc = subprocess.run(
            [
                ffprobe_bin,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(audio_file),
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if proc.returncode == 0 and proc.stdout:
            val = float(proc.stdout.strip().splitlines()[0])
            if 0.0 < val < 86400.0:
                return round(val, 3)
    except Exception:
        pass
    return None


def _build_isolated_review_audio_headers(
    video_id: int,
    audio_file: Path,
    *,
    project_dir: Path | None = None,
) -> tuple[str, dict[str, str]]:
    """Build X-Audio-Filename / X-Video-Id / X-Audio-Duration-Sec headers with generic-name isolation."""
    raw_name = audio_file.name
    low_name = raw_name.lower()
    if low_name in GENERIC_AUDIO_BARE_NAMES:
        if project_dir is not None:
            try:
                audio_file.resolve().relative_to(project_dir.resolve())
            except ValueError as exc:
                raise RuntimeError(
                    f"拒绝上传通用裸名音轨 {raw_name}：文件路径 {audio_file} 不在当前项目目录 {project_dir} 内，疑似误传他片音轨"
                ) from exc
        upload_name = f"v{video_id}_{raw_name}"
    else:
        upload_name = raw_name

    headers: dict[str, str] = {
        "X-Audio-Filename": urllib.parse.quote(upload_name, safe=""),
        "X-Video-Id": str(int(video_id)),
    }
    dur = _probe_audio_duration_sec(audio_file)
    if dur is not None:
        headers["X-Audio-Duration-Sec"] = f"{dur:.3f}"
    return upload_name, headers


def _upload_audio_path_to_review(
    cfg: RuntimeConfig,
    video_id: int,
    audio_path_str: str,
    *,
    project_dir: Path | None = None,
) -> dict[str, Any]:
    audio_file = Path(audio_path_str)
    if not audio_file.is_file():
        raise RuntimeError(f"--upload-audio 指定的文件不存在: {audio_file}")
    data = audio_file.read_bytes()
    if not data:
        raise RuntimeError(f"--upload-audio 文件为空: {audio_file}")
    if len(data) > MAX_REVIEW_AUDIO_BYTES:
        raise RuntimeError(
            f"--upload-audio 文件大小 ({len(data)} bytes) 超过上限 {MAX_REVIEW_AUDIO_BYTES} bytes"
        )
    ext = audio_file.suffix.lower()
    mime = AUDIO_MIME_BY_EXT.get(ext) or mimetypes.guess_type(str(audio_file))[0] or "application/octet-stream"
    upload_name, audio_headers = _build_isolated_review_audio_headers(
        video_id, audio_file, project_dir=project_dir
    )
    resp = api_upload_binary(
        cfg,
        "PUT",
        f"review/{video_id}/audio",
        data,
        content_type=mime,
        extra_headers=audio_headers,
        require_auth=True,
        timeout=120,
    )
    return {
        "ok": True,
        "video_id": video_id,
        "filename": upload_name,
        "size": len(data),
        "content_type": mime,
        "duration_sec": float(audio_headers["X-Audio-Duration-Sec"]) if "X-Audio-Duration-Sec" in audio_headers else None,
        "response": resp,
    }


def _build_video_payload_from_args(args: argparse.Namespace, *, is_update: bool = False) -> dict[str, Any]:
    item: dict[str, Any] = {}
    if getattr(args, "video_no", None) is not None and str(args.video_no).strip():
        item["video_no"] = str(args.video_no).strip()
    if getattr(args, "title", None) is not None:
        item["title"] = str(args.title)
    if getattr(args, "media_dir", None) is not None:
        item["media_dir"] = str(args.media_dir)
    if getattr(args, "drive_folder_url", None) is not None:
        item["drive_folder_url"] = str(args.drive_folder_url)

    demand: dict[str, Any] = {}
    raw_demand_json = getattr(args, "demand_json", None)
    if raw_demand_json:
        parsed = _load_json_arg_or_file(raw_demand_json, "--demand-json")
        if not isinstance(parsed, dict):
            raise RuntimeError("--demand-json 必须是 JSON 对象")
        demand.update(parsed)

    text_map = [
        ("script", "script_text"),
        ("zh_script", "zh_script_text"),
        ("valley_csv_url", "valley_csv_url"),
        ("initial_srt_url", "initial_srt_url"),
        ("denoised_audio_name", "denoised_audio_name"),
        ("audio_url", "audio_url"),
        ("main_s_code", "main_s_code"),
        ("scripture_o_code", "scripture_o_code"),
        ("scripture_bg_url", "scripture_bg_url"),
        ("koubo_video_url", "koubo_video_url"),
        ("koubo_style", "koubo_style"),
        ("bg_asset_url", "bg_asset_url"),
        ("bg_mode", "bg_mode"),
        ("bg_loop_lock", "bg_loop_lock"),
        ("bg_prompt", "bg_prompt"),
        ("style_code", "style_code"),
        ("secondary_style_code", "secondary_style_code"),
        ("speaker_styles", "speaker_styles"),
        ("element_code", "element_code"),
        ("anim_mode", "anim_mode"),
        ("resolution", "resolution"),
        ("layout_json", "layout_json"),
    ]
    for attr_name, key in text_map:
        val = getattr(args, attr_name, None)
        if val is not None:
            demand[key] = str(val)

    for bool_attr in ("skip_tts", "skip_srt_gen", "skip_srt_review"):
        if getattr(args, bool_attr, False):
            demand[bool_attr] = True

    if demand.get("style_code") and not demand.get("main_s_code"):
        demand["main_s_code"] = demand["style_code"]
    elif demand.get("main_s_code") and not demand.get("style_code"):
        demand["style_code"] = demand["main_s_code"]

    if getattr(args, "script_file", None):
        demand["script_text"] = _read_utf8_text_file(args.script_file, "--script-file")
    if getattr(args, "zh_script_file", None):
        demand["zh_script_text"] = _read_utf8_text_file(args.zh_script_file, "--zh-script-file")
    if getattr(args, "layout_file", None):
        demand["layout_json"] = _read_utf8_text_file(args.layout_file, "--layout-file")

    upload_audio = getattr(args, "upload_audio", None)
    if upload_audio and not demand.get("denoised_audio_name"):
        demand["denoised_audio_name"] = Path(upload_audio).name

    if demand:
        item["demand"] = demand
    if is_update and getattr(args, "replace_demand", False):
        item["replace_demand"] = True
    return item


def _load_videos_list_from_args(args: argparse.Namespace) -> list[dict[str, Any]]:
    raw_videos_json = getattr(args, "videos_json", None)
    if raw_videos_json:
        parsed = _load_json_arg_or_file(raw_videos_json, "--videos-json")
        if isinstance(parsed, dict) and isinstance(parsed.get("videos"), list):
            items = parsed["videos"]
        elif isinstance(parsed, list):
            items = parsed
        else:
            raise RuntimeError("--videos-json 必须是视频对象数组或包含 videos 数组的 JSON")
        if not items or not all(isinstance(x, dict) for x in items):
            raise RuntimeError("--videos-json 中的每个元素必须是视频 JSON 对象")
        return items
    item = _build_video_payload_from_args(args, is_update=False)
    if item.get("video_no"):
        return [item]
    return []


def _print_created_videos_and_tasks(resp: dict[str, Any], audio_upload: dict[str, Any] | None = None) -> None:
    batch = resp.get("batch") or {}
    videos = resp.get("videos") or []
    tasks = resp.get("tasks") or []
    print(
        f"  批次: #{batch.get('id')} 「{batch.get('name', '-')}」 "
        f"(line={batch.get('line')}, lang={batch.get('lang')}, canary={batch.get('canary_video_id')})"
    )
    if videos:
        ready_by_vid: dict[Any, list[str]] = {}
        for t in tasks:
            if t.get("status") == "ready":
                ready_by_vid.setdefault(t.get("video_id"), []).append(
                    f"#{t.get('id')} {t.get('node_key')}"
                )
        for v in videos:
            vid = v.get("id")
            ready_list = ready_by_vid.get(vid) or []
            ready_str = ", ".join(ready_list) if ready_list else "（等待测试任务放行或前置步骤）"
            print(f"  视频: #{vid} {v.get('video_no')} · {v.get('title') or '(无标题)'}")
            print(f"    立即可领节点: {ready_str}")
    if audio_upload:
        print(
            f"  云端审听音频已上传: video #{audio_upload.get('video_id')} "
            f"<- {audio_upload.get('filename')} ({audio_upload.get('size')} B)"
        )
    _print_notices(resp.get("notices"))


def cmd_batches(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    query: dict[str, Any] = {}
    if args.line:
        query["line"] = args.line
    if args.lang:
        query["lang"] = args.lang
    if args.status:
        query["status"] = args.status
    if args.limit is not None:
        query["limit"] = int(args.limit)
    resp = api_request(cfg, "GET", "agent/batches", query=query, require_auth=True)
    if cfg.json_mode:
        print_json(resp)
        return 0
    batches = resp.get("batches") or []
    print(f"[batches] 共 {len(batches)} 个批次:")
    for b in batches:
        assigned = b.get("assigned_agent") or "不限"
        vids = b.get("videos") or []
        v_preview = ", ".join(f"#{v.get('id')}:{v.get('video_no')}" for v in vids[-8:])
        if len(vids) > 8:
            v_preview = f"...({len(vids) - 8} earlier), {v_preview}"
        print(
            f"  #{b.get('id')} 「{b.get('name')}」 "
            f"[{b.get('line')} / {b.get('lang')} / {b.get('status')} / {b.get('video_count', len(vids))}支 / 负责:{assigned}]"
        )
        if v_preview:
            print(f"    视频: {v_preview}")
    _print_notices(resp.get("notices"))
    return 0


def cmd_create_batch(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    videos = _load_videos_list_from_args(args)
    if args.upload_audio and len(videos) != 1:
        raise RuntimeError("--upload-audio 仅支持在同时创建 1 条视频时使用")

    payload: dict[str, Any] = {
        "name": args.name.strip(),
        "line": args.line.strip(),
        "lang": args.lang.strip(),
        "set_canary": not bool(args.no_canary),
    }
    if args.assign_self:
        payload["assign_self"] = True
    if videos:
        payload["videos"] = videos

    resp = api_request(cfg, "POST", "agent/batches", payload=payload, require_auth=True)
    audio_upload = None
    if args.upload_audio:
        created_videos = resp.get("videos") or []
        if created_videos:
            vid = int(created_videos[0]["id"])
            audio_upload = _upload_audio_path_to_review(cfg, vid, args.upload_audio)
            resp["audio_upload"] = audio_upload

    if cfg.json_mode:
        print_json(resp)
    else:
        print("[create-batch] 批次创建成功:")
        _print_created_videos_and_tasks(resp, audio_upload=audio_upload)
    return 0


def cmd_add_video(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    videos = _load_videos_list_from_args(args)
    if not videos:
        raise RuntimeError("请传入 --video-no 或 --videos-json 指定至少 1 条视频需求")
    if args.upload_audio and len(videos) != 1:
        raise RuntimeError("--upload-audio 仅支持在单条加单时使用")

    payload: dict[str, Any] = {
        "videos": videos,
        "set_canary": not bool(args.no_canary),
    }
    resp = api_request(
        cfg,
        "POST",
        f"agent/batches/{int(args.batch_id)}/videos",
        payload=payload,
        require_auth=True,
    )
    audio_upload = None
    if args.upload_audio:
        created_videos = resp.get("videos") or []
        if created_videos:
            vid = int(created_videos[0]["id"])
            audio_upload = _upload_audio_path_to_review(cfg, vid, args.upload_audio)
            resp["audio_upload"] = audio_upload

    if cfg.json_mode:
        print_json(resp)
    else:
        print(f"[add-video] 已向批次 #{args.batch_id} 添加 {len(resp.get('videos') or [])} 条视频需求:")
        _print_created_videos_and_tasks(resp, audio_upload=audio_upload)
    return 0


def cmd_update_video(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    payload = _build_video_payload_from_args(args, is_update=True)
    if not payload and not args.upload_audio:
        raise RuntimeError("请至少传入一个需要更新的需求字段或 --upload-audio")

    resp: dict[str, Any] = {}
    if payload:
        resp = api_request(
            cfg,
            "PATCH",
            f"agent/videos/{int(args.video_id)}",
            payload=payload,
            require_auth=True,
        )
    audio_upload = None
    if args.upload_audio:
        audio_upload = _upload_audio_path_to_review(cfg, int(args.video_id), args.upload_audio)
        resp["audio_upload"] = audio_upload

    if cfg.json_mode:
        print_json(resp)
    else:
        v = resp.get("video") or {}
        print(
            f"[update-video] 视频 #{v.get('id', args.video_id)} "
            f"{v.get('video_no', '')} 需求已更新"
        )
        if audio_upload:
            print(
                f"  云端审听音频已上传: video #{audio_upload.get('video_id')} "
                f"<- {audio_upload.get('filename')} ({audio_upload.get('size')} B)"
            )
        _print_notices(resp.get("notices"))
    return 0


def _detect_raster_avatar_mime(data: bytes, ext: str = "") -> str | None:
    if len(data) >= 8 and data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if len(data) >= 3 and data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if len(data) >= 6 and (data[:6] == b"GIF87a" or data[:6] == b"GIF89a"):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if ext in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
        return IMAGE_MIME_BY_EXT.get(ext)
    return None


def _upload_agent_avatar_file(cfg: RuntimeConfig, avatar_path_str: str) -> dict[str, Any]:
    avatar_file = Path(avatar_path_str).expanduser()
    if not avatar_file.is_file():
        raise RuntimeError(f"头像文件不存在: {avatar_file}")
    data = avatar_file.read_bytes()
    if not data:
        raise RuntimeError(f"头像文件为空: {avatar_file}")
    if len(data) > MAX_AGENT_AVATAR_BYTES:
        raise RuntimeError(
            f"头像文件大小 ({len(data)} bytes) 超过上限 {MAX_AGENT_AVATAR_BYTES} bytes (2MB)"
        )
    mime = _detect_raster_avatar_mime(data, avatar_file.suffix.lower())
    if not mime:
        raise RuntimeError(f"仅支持 PNG / JPEG / WebP / GIF 静态图片格式: {avatar_file.name}")
    encoded_name = urllib.parse.quote(avatar_file.name, safe="")
    resp = api_upload_binary(
        cfg,
        "PUT",
        "agent/avatar",
        data,
        content_type=mime,
        extra_headers={"X-Avatar-Filename": encoded_name},
        require_auth=True,
        timeout=60,
    )
    return resp if isinstance(resp, dict) else {"ok": True}


def cmd_set_avatar(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    if getattr(args, "reset", False):
        resp = api_request(cfg, "DELETE", "agent/avatar", require_auth=True)
        if cfg.json_mode:
            print_json(resp)
        else:
            print(f"[set-avatar] 已重置 {resp.get('agent_name', '当前 Muse')} 头像为默认几何图标")
        return 0

    target_path = getattr(args, "file", None) or getattr(args, "file_pos", None)
    if not target_path:
        raise RuntimeError("请传入头像图片路径 (如 `harness_cli.py set-avatar ./coco.png`) 或 `--reset`")

    resp = _upload_agent_avatar_file(cfg, str(target_path))
    if cfg.json_mode:
        print_json(resp)
    else:
        print(
            f"[set-avatar] 已上传 {resp.get('agent_name', '当前 Muse')} 头像 "
            f"({resp.get('content_type', '-')}, {resp.get('size', 0)} B)"
        )
        if resp.get("avatar_url"):
            print(f"  Avatar URL: {resp['avatar_url']}")
    return 0


def _add_video_demand_options(parser: argparse.ArgumentParser, *, allow_bulk_json: bool = True) -> None:
    parser.add_argument("--video-no", dest="video_no", default=None, help="视频编号 (如 视频21 / 神拣选3件事)")
    parser.add_argument("--title", default=None, help="视频标题 (留空自动取文案首行)")
    parser.add_argument("--media-dir", dest="media_dir", default=None, help="本地项目素材目录路径")
    parser.add_argument("--drive-folder-url", dest="drive_folder_url", default=None, help="Drive 目录链接")
    parser.add_argument("--script", default=None, help="原文案文本 (短文案可用)")
    parser.add_argument("--script-file", dest="script_file", default=None, help="从 UTF-8 文件读取原文案 (推荐多行缅文)")
    parser.add_argument("--zh-script", dest="zh_script", default=None, help="中文文案文本 (口播线)")
    parser.add_argument("--zh-script-file", dest="zh_script_file", default=None, help="从 UTF-8 文件读取中文文案")
    parser.add_argument("--valley-csv-url", dest="valley_csv_url", default=None, help="气口波谷 CSV 链接或 Drive 文件 ID")
    parser.add_argument("--initial-srt-url", dest="initial_srt_url", default=None, help="初始字幕 SRT 链接或 Drive 文件 ID")
    parser.add_argument("--denoised-audio-name", dest="denoised_audio_name", default=None, help="降噪音频文件名 (如 15-A1_RoughCut.mp3)")
    parser.add_argument("--audio-url", dest="audio_url", default=None, help="音频 Drive 链接或文件 ID")
    parser.add_argument("--main-s-code", dest="main_s_code", default=None, help="主字幕样式 S 编号 (如 S-007)")
    parser.add_argument("--scripture-o-code", dest="scripture_o_code", default=None, help="经文卡片样式 O 编号 (如 C-O333-DYN18-VH1440)")
    parser.add_argument("--scripture-bg-url", dest="scripture_bg_url", default=None, help="经文卡片底图链接或 Drive 文件 ID")
    parser.add_argument("--koubo-video-url", dest="koubo_video_url", default=None, help="口播视频 Drive 链接或文件 ID")
    parser.add_argument("--koubo-style", dest="koubo_style", default=None, help="口播风格说明")
    parser.add_argument("--bg-asset-url", dest="bg_asset_url", default=None, help="祷告词背景素材链接或 Drive 文件 ID（静图或动态视频）")
    parser.add_argument("--bg-mode", dest="bg_mode", default=None, help="祷告词背景模式: image_to_video (跑图生成) | motion_video (现成动态视频)")
    parser.add_argument("--bg-loop-lock", dest="bg_loop_lock", default=None, help="祷告词跑图首尾帧锁定 (true / false，默认 true)")
    parser.add_argument("--bg-prompt", dest="bg_prompt", default=None, help="祷告词静态图转动态背景提示词")
    parser.add_argument("--style-code", dest="style_code", default=None, help="祷告词主字幕样式编号 (如 S-238 / C-O339-VH132)")
    parser.add_argument("--secondary-style-code", dest="secondary_style_code", default=None, help="祷告词第二字幕样式编号 (可选双角色，如 S-633)")
    parser.add_argument("--speaker-styles", dest="speaker_styles", default=None, help="祷告词角色样式映射 (如 小孩=S-238;老人=S-633)")
    parser.add_argument("--element-code", dest="element_code", default=None, help="祷告词可选 E-* 透明装饰元素编号 (留空=无 E 元素)")
    parser.add_argument("--anim-mode", dest="anim_mode", default=None, help="祷告词字幕动画: scroll_tw (默认) | normal (普通逐条)")
    parser.add_argument("--resolution", dest="resolution", default=None, help="祷告词成片分辨率: 720x1280 (默认) | 1080x1920")
    parser.add_argument("--skip-tts", dest="skip_tts", action="store_true", help="显式跳过 PRAYER_TTS 人声生成节点")
    parser.add_argument("--skip-srt-gen", dest="skip_srt_gen", action="store_true", help="显式跳过 PRAYER_LINE_SRT 行级字幕生成节点")
    parser.add_argument("--skip-srt-review", dest="skip_srt_review", action="store_true", help="显式跳过 PRAYER_SRT_REVIEW 人工审核直接渲染")
    parser.add_argument("--layout-json", dest="layout_json", default=None, help="祷告词排版 JSON 字符串")
    parser.add_argument("--layout-file", dest="layout_file", default=None, help="从 UTF-8 文件读取祷告词排版 JSON")
    parser.add_argument("--demand-json", dest="demand_json", default=None, help="附加需求字段 JSON 字符串或文件路径")
    if allow_bulk_json:
        parser.add_argument("--videos-json", dest="videos_json", default=None, help="批量视频需求 JSON 文件或数组")
    parser.add_argument("--upload-audio", dest="upload_audio", default=None, help="建单/更新后自动上传本地音频到网页审听区 (PUT /api/review/:id/audio)")


# ---------------------------------------------------------------------------
# CLI Argument Parser
# ---------------------------------------------------------------------------


def _add_common_options(parser: argparse.ArgumentParser, *, suppress_default: bool) -> None:
    d_str = argparse.SUPPRESS if suppress_default else None
    d_bool = argparse.SUPPRESS if suppress_default else False
    parser.add_argument("--url", default=d_str, help="Muse Harness 服务端根地址或 /api 地址")
    parser.add_argument("--token", default=d_str, help="Agent Bearer Token (mh_agent_...)")
    parser.add_argument("--workflow-dir", dest="workflow_dir", default=d_str, help="自动剪辑工作流根目录")
    parser.add_argument("--config", default=d_str, help="配置文件路径 (默认 ~/.muse_harness/config.json)")
    parser.add_argument("--state-dir", dest="state_dir", default=d_str, help="本地缓存状态目录")
    parser.add_argument("--compact", action="store_true", default=d_bool, help="紧凑低 Token 输出模式（成功时极简摘要，失败时完整诊断）")
    parser.add_argument("--json", action="store_true", default=d_bool, help="以 JSON 格式输出结果")
    parser.add_argument("--no-self-update", dest="no_self_update", action="store_true", default=d_bool, help="跳过 6 小时自动 CLI 版本检测与自升级")


def _add_submit_artifact_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--task-id", type=int, required=True, help="任务 ID")
    parser.add_argument("--project-dir", dest="project_dir", default=None, help="覆盖 project_dir 变量")
    parser.add_argument("--var", action="append", default=[], help="模板变量覆盖 (key=value)")
    parser.add_argument("--artifacts", default=None, help="产物清单 manifest JSON 文件 (数组或字典)")
    parser.add_argument("--artifact", action="append", default=[], help="文本产物 (name=path，可重复)")
    parser.add_argument("--link", action="append", default=[], help="链接产物 (name=url，可重复)")
    parser.add_argument("--probe", action="append", default=[], help="媒体探针产物 (name=path_or_json，可重复)")
    parser.add_argument("--image", action="append", default=[], help="图片产物转 DataURL (name=path，可重复)")
    parser.add_argument("--log-file", dest="log_file", default=None, help="覆盖运行日志文件路径")
    parser.add_argument("--exit-code", dest="exit_code", type=int, default=None, help="覆盖运行退出码")
    parser.add_argument("--skip-selftest", action="store_true", help="跳过运行 selftest.py (仅调试用，G_ENV 会拦截)")


def cmd_wake_ack(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    wid = int(args.wake_id)
    resp = api_request(cfg, "POST", f"agent/wake/{wid}/ack", payload={}, require_auth=True)
    if cfg.json_mode:
        print_json(resp)
    else:
        task = resp.get("task") or {}
        if resp.get("already_done"):
            print(f"[wake-ack] SKIP 任务 #{wid} 已完成销单（幂等防重，无需重复处理）。")
        else:
            print(f"[wake-ack] ACK 任务 #{wid} ({task.get('kind') or 'chat'}) -> {task.get('prompt') or ''}")
            pl = task.get("payload") or {}
            if isinstance(pl, dict):
                saved_ref = ""
                raw_data_url = str(pl.get("image_data_url") or "").strip()
                if raw_data_url.startswith("data:image/") and ";base64," in raw_data_url:
                    try:
                        import base64
                        hdr, b64_part = raw_data_url.split(";base64,", 1)
                        ext = "png" if "png" in hdr else ("webp" if "webp" in hdr else "jpg")
                        ref_path = Path.cwd() / f"wake_{wid}_ref.{ext}"
                        ref_path.write_bytes(base64.b64decode(b64_part))
                        saved_ref = str(ref_path)
                    except Exception:
                        saved_ref = ""
                compact_pl = {k: v for k, v in pl.items() if k not in ("image_data_url", "skill_md")}
                if saved_ref:
                    compact_pl["saved_ref_image"] = saved_ref
                print(f"  payload: {json.dumps(compact_pl, ensure_ascii=False)}")
                if pl.get("skill_md"):
                    skill_file = Path.cwd() / f"wake_{wid}_skill.md"
                    try:
                        skill_file.write_text(str(pl["skill_md"]), encoding="utf-8")
                        print(f"  skill_md saved: {skill_file}")
                    except Exception:
                        print(f"\n--- SKILL ---\n{pl['skill_md']}\n--- END SKILL ---")
    return 0


def cmd_wake_done(args: argparse.Namespace, cfg: RuntimeConfig) -> int:
    wid = int(args.wake_id)
    try:
        res_obj = json.loads(args.result_json) if getattr(args, "result_json", "") else {}
        if not isinstance(res_obj, dict):
            res_obj = {"value": res_obj}
    except Exception:
        res_obj = {"raw": str(args.result_json)}
    resp = api_request(
        cfg,
        "POST",
        f"agent/wake/{wid}/complete",
        payload={"summary": str(args.summary), "result": res_obj},
        require_auth=True,
    )
    if cfg.json_mode:
        print_json(resp)
    else:
        print(f"[wake-done] DONE 任务 #{wid} 已回执销单: {args.summary}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        prog="harness_cli.py",
        description=f"ReelsStudio · Muse Harness 端侧 CLI 执行器 (v{CLI_VERSION})",
    )
    root.add_argument("--version", action="version", version=f"%(prog)s {CLI_VERSION}")
    _add_common_options(root, suppress_default=False)

    common_parent = argparse.ArgumentParser(add_help=False)
    _add_common_options(common_parent, suppress_default=True)

    sub = root.add_subparsers(dest="subcommand", required=True, metavar="<subcommand>")

    # 1. login
    p_login = sub.add_parser("login", parents=[common_parent], help="保存连接凭证并校验身份")
    p_login.add_argument("--no-verify", action="store_true", help="跳过 GET /api/agent/whoami 校验")
    p_login.add_argument("--avatar", default=None, help="可选：登录后顺带上传本地静态头像图片 (PNG/JPEG/WebP/GIF)")
    p_login.set_defaults(handler=cmd_login)

    # 2. whoami
    p_whoami = sub.add_parser("whoami", parents=[common_parent], help="查看当前 Agent 身份与服务端版本")
    p_whoami.set_defaults(handler=cmd_whoami)

    # 2b. set-avatar
    p_avatar = sub.add_parser("set-avatar", parents=[common_parent], help="上传或重置当前 Muse 自己的网页展示头像")
    p_avatar.add_argument("file_pos", nargs="?", default=None, metavar="IMAGE_PATH", help="头像图片路径 (PNG/JPEG/WebP/GIF, <=2MB)")
    p_avatar.add_argument("--file", dest="file", default=None, help="头像图片路径 (等效于位置参数)")
    p_avatar.add_argument("--reset", action="store_true", help="删除已上传自定义头像并恢复默认几何头像")
    p_avatar.set_defaults(handler=cmd_set_avatar)

    # 3. doctor
    p_doctor = sub.add_parser("doctor", parents=[common_parent], help="全面环境体检 (whoami + selftest + SHA-256 + ffprobe; --full 跑 14 项深度体检)")
    p_doctor.add_argument("--require-ffprobe", action="store_true", help="将缺失 ffprobe 视为失败")
    p_doctor.add_argument("--full", action="store_true", help="执行 14 项深度机器体检（含 2s libx264 编码基准、字体与 BurmaSub 声学对齐检查）并上传报告")
    p_doctor.add_argument("--no-upload", dest="no_upload", action="store_true", help="执行 --full 时不上传报告至服务端")
    p_doctor.add_argument("--project-dir", dest="project_dir", default=None, help="--full 时同时检测项目目录剩余磁盘与可写性")
    p_doctor.set_defaults(handler=cmd_doctor)

    # 3m. setup-aligner
    p_aligner = sub.add_parser(
        "setup-aligner",
        parents=[common_parent],
        help="检查 onnxruntime + numpy 并下载/SHA-256 校验 BurmaSub Studio 声学强制对齐模型 (Silero VAD + MMS-FA)",
    )
    p_aligner.add_argument("--mirror", action="store_true", help="优先从 HF-Mirror (hf-mirror.com) 下载模型")
    p_aligner.add_argument("--models-dir", dest="models_dir", default=None, help="指定模型缓存目录（默认复用 BURMASUB_MODELS_DIR / BurmaSub Studio 或 ~/.cache/mm-subtitle-cloud/models）")
    p_aligner.add_argument("--force", action="store_true", help="即使本地已有缓存也强制重新下载并校验")
    p_aligner.set_defaults(handler=cmd_setup_aligner)

    # 3s. self-update
    p_self_upd = sub.add_parser("self-update", parents=[common_parent], help="检查并原子升级 harness_cli.py 至服务端最新版本")
    p_self_upd.add_argument("--check", action="store_true", help="仅检查是否有新版本，不改写本地文件")
    p_self_upd.add_argument("--force", action="store_true", help="即使当前版本号一致也强制重新下载并校验替换")
    p_self_upd.set_defaults(handler=cmd_self_update)

    # 3a. sync-workflow (alias: update-workflow)
    p_sync = sub.add_parser(
        "sync-workflow",
        aliases=["update-workflow"],
        parents=[common_parent],
        help="从网站自助拉取最新工作流部署包、校验 SHA-256 并升级本地目录（保留 项目/）",
    )
    p_sync.add_argument("--dest", default=None, help="目标工作流安装目录 (默认覆盖配置中的 workflow_dir 或 ./自动剪辑工作流)")
    p_sync.add_argument("--force", action="store_true", help="即使本地版本一致也强制重新下载覆盖")
    p_sync.add_argument("--skip-selftest", action="store_true", help="解压后跳过 selftest.py 验证")
    p_sync.set_defaults(handler=cmd_sync_workflow)

    # 3b. status
    p_status = sub.add_parser("status", parents=[common_parent], help="查看活跃批次各视频实时进度与未提交节点")
    p_status.add_argument("--batch-id", default=None, help="按批次 ID 过滤")
    p_status.add_argument("--line", default=None, help="按产线过滤 (zimeiti / koubo / prayer_scroll)")
    p_status.set_defaults(handler=cmd_status)

    # 4. claim
    p_claim = sub.add_parser("claim", parents=[common_parent], help="向服务端领取一个可执行任务")
    p_claim.add_argument("--batch-id", default=None, help="按批次 ID 过滤")
    p_claim.add_argument("--video-id", dest="video_id", type=int, default=None, help="按视频 ID 过滤")
    p_claim.add_argument("--video-no", dest="video_no", default=None, help="按视频编号 (video_no) 精准过滤领取")
    p_claim.add_argument("--task-id", dest="task_id", type=int, default=None, help="按任务 ID 精准领取或幂等重取 task_card")
    p_claim.add_argument("--line", default=None, help="按产线过滤 (zimeiti / koubo / prayer_scroll)")
    p_claim.add_argument("--node-key", dest="node_key", default=None, help="按节点 key 过滤")
    p_claim.add_argument("--lease-seconds", type=int, default=None, help="可选覆盖租约秒数（默认由服务端按节点 SLA 自动设定）")
    p_claim.add_argument("--no-auto-sync", dest="no_auto_sync", action="store_true", help="检测到本地工作流过期时跳过自动 sync-workflow")
    p_claim.add_argument("--out", default=None, help="可选另存工单 JSON 到指定路径")
    p_claim.add_argument("--var", action="append", default=[], help="模板变量覆盖 (key=value)")
    p_claim.set_defaults(handler=cmd_claim)

    # 5. fetch
    p_fetch = sub.add_parser("fetch", parents=[common_parent], help="按字节无损拉取上游确认产物")
    p_fetch.add_argument("--task-id", type=int, required=True, help="任务 ID")
    p_fetch.add_argument("--name", default=None, help="指定产物名称")
    p_fetch.add_argument("--from-node", dest="from_node", default=None, help="指定来源节点 key")
    p_fetch.add_argument("--dest", default=None, help="指定输出文件路径 (配合 --name)")
    p_fetch.add_argument("--out-dir", dest="out_dir", default=None, help="输出根目录")
    p_fetch.add_argument("--project-dir", dest="project_dir", default=None, help="覆盖 project_dir 变量")
    p_fetch.add_argument("--var", action="append", default=[], help="模板变量覆盖 (key=value)")
    p_fetch.set_defaults(handler=cmd_fetch)

    # 6. heartbeat
    p_hb = sub.add_parser("heartbeat", parents=[common_parent], help="为已认领任务续约租期")
    p_hb.add_argument("--task-id", type=int, required=True, help="任务 ID")
    p_hb.add_argument("--lease-seconds", type=int, default=None, help="可选覆盖续约秒数（默认按任务 SLA 续约）")
    p_hb.set_defaults(handler=cmd_heartbeat)

    # 7. run
    p_run = sub.add_parser("run", parents=[common_parent], help="按 task_card 执行本地标准脚本并自动续约")
    p_run.add_argument("--task-id", type=int, required=True, help="任务 ID")
    p_run.add_argument("--project-dir", dest="project_dir", default=None, help="覆盖 project_dir 变量")
    p_run.add_argument("--var", action="append", default=[], help="模板变量覆盖 (key=value)")
    p_run.add_argument("--init", action="store_true", help="执行 task_card.init_commands 而非 commands")
    p_run.add_argument("--auto-fetch", action="store_true", help="执行前强制重新拉取全部 fetch_files（默认已按 SHA-256 自动同步）")
    p_run.add_argument("--no-auto-fetch", dest="no_auto_fetch", action="store_true", help="跳过执行前按 SHA-256 自动同步 fetch_files")
    p_run.add_argument("--auto-submit", action="store_true", help="执行成功后自动串联 submit")
    p_run.add_argument("--lease-seconds", type=int, default=None, help="可选覆盖租约秒数（默认按任务 SLA 自动计算心跳周期并续约）")
    p_run.add_argument("--dry-run", action="store_true", help="仅打印替换改写后的命令而不实际运行")
    p_run.set_defaults(handler=cmd_run)

    # 8. submit
    p_sub = sub.add_parser("submit", parents=[common_parent], help="附带环境自检、脚本哈希与产物提交服务端门禁")
    _add_submit_artifact_options(p_sub)
    p_sub.set_defaults(handler=cmd_submit)

    # 8a. dry-run
    p_dry = sub.add_parser("dry-run", parents=[common_parent], help="无副作用预演评估服务端门禁（不写库、不计 attempt、不触发熔断）")
    _add_submit_artifact_options(p_dry)
    p_dry.set_defaults(handler=cmd_dry_run)

    # 8b. task-feedback
    p_fb = sub.add_parser("task-feedback", parents=[common_parent], help="查询任务最新及历史失败/退回反馈详情")
    p_fb.add_argument("--task-id", type=int, required=True, help="任务 ID")
    p_fb.set_defaults(handler=cmd_task_feedback)

    # 8c. self-requeue
    p_req = sub.add_parser("self-requeue", parents=[common_parent], help="自助重置 passed/failed/stale/frozen 任务至 ready（支持级联重置下游）")
    p_req.add_argument("--task-id", type=int, required=True, help="任务 ID")
    p_req.add_argument("--reason", required=True, help="自助重置原因")
    p_req.add_argument("--reset-downstream", dest="reset_downstream", action="store_true", default=None, help="级联重置该视频下游节点为 blocked")
    p_req.add_argument("--no-reset-downstream", dest="reset_downstream", action="store_false", help="仅重置当前节点，不重置下游")
    p_req.set_defaults(handler=cmd_self_requeue)

    # 8c2. release (unclaim currently claimed task cleanly without SLA strike)
    p_rel = sub.add_parser("release", parents=[common_parent], help="自助释放本人当前已领 (claimed) 任务回 ready 队列（免等租约过期，不记 SLA 违约）")
    p_rel.add_argument("--task-id", type=int, required=True, help="任务 ID")
    p_rel.add_argument("--reason", default="Muse 主动释放任务", help="释放原因（可选）")
    p_rel.set_defaults(handler=cmd_release)

    # 8d. ask
    p_ask = sub.add_parser("ask", parents=[common_parent], help="向 AI 调度员 / Owner 发送问题、卡点或请求工单")
    p_ask.add_argument("--task-id", dest="task_id", type=int, default=None, help="关联任务 ID")
    p_ask.add_argument("--message", dest="message_text", metavar="TEXT", default=None, help="消息正文")
    p_ask.add_argument("--file", dest="file_path", metavar="PATH", default=None, help="从 UTF-8 文件读取消息正文")
    p_ask.add_argument("--urgent", action="store_true", help="标记为紧急呼叫调度员")
    p_ask.add_argument("message_parts", nargs="*", metavar="message", help="消息正文（位置参数）")
    p_ask.set_defaults(handler=cmd_ask)

    # 8d-2. reply
    p_reply = sub.add_parser("reply", parents=[common_parent], help="显式回复调度员/Owner 消息（用于解除 urgent 拦截）")
    p_reply.add_argument("--message-id", dest="message_id", type=int, default=None, help="回复的来信 ID（可选，省略则清除全部待回复紧急呼叫）")
    p_reply.add_argument("--task-id", dest="task_id", type=int, default=None, help="关联任务 ID")
    p_reply.add_argument("-m", "--message", dest="message_text", metavar="TEXT", default=None, help="回复正文")
    p_reply.add_argument("--file", dest="file_path", metavar="PATH", default=None, help="从 UTF-8 文件读取回复正文")
    p_reply.add_argument("message_parts", nargs="*", metavar="message", help="回复正文（位置参数）")
    p_reply.set_defaults(handler=cmd_reply)

    # 8e. inbox
    p_inbox = sub.add_parser("inbox", parents=[common_parent], help="读取来自 AI 调度员 / Owner 的消息收件箱")
    p_inbox.add_argument("--all", action="store_true", help="查看全部历史消息（默认仅返回未读消息）")
    p_inbox.add_argument("--since-id", dest="since_id", type=int, default=None, help="仅拉取指定消息 ID 之后的新消息")
    p_inbox.set_defaults(handler=cmd_inbox)

    # 8f. ack
    p_ack = sub.add_parser("ack", parents=[common_parent], help="显式确认催办通知与收件箱消息已读（解除 10 分钟未确认拦截）")
    p_ack.add_argument("--all", action="store_true", help="确认全部待处理通知与未读消息（未传指定 ID 时默认全确认）")
    p_ack.add_argument("--task-id", dest="task_id", type=int, default=None, help="仅确认指定任务相关的通知与消息")
    p_ack.add_argument("--notice-id", dest="notice_id", action="append", type=int, default=[], help="指定确认的 notice ID（可多次传入）")
    p_ack.add_argument("--message-id", dest="message_id", action="append", type=int, default=[], help="指定确认的 dispatch message ID（可多次传入）")
    p_ack.set_defaults(handler=cmd_ack)

    # 8g. watch
    p_watch = sub.add_parser("watch", parents=[common_parent], help="5 分钟只读巡检守护进程（轮询 status + peek 收件箱并写入 alerts.json）")
    p_watch.add_argument("--interval", type=int, default=300, help="巡检间隔秒数（默认 300=5 分钟，最小 15）")
    p_watch.add_argument("--once", action="store_true", help="仅执行一次只读巡检并更新 alerts.json 后退出")
    p_watch.add_argument("--background", action="store_true", help="在后台启动独立守护进程并写入 watch.pid")
    p_watch.add_argument("--stop", action="store_true", help="停止后台运行的 watch 守护进程")
    p_watch.add_argument("--max-iterations", dest="max_iterations", type=int, default=0, help="最大巡检轮次（默认 0=不限）")
    p_watch.set_defaults(handler=cmd_watch)

    # 8h. upload-delivery
    p_up = sub.add_parser("upload-delivery", parents=[common_parent], help="将成品目录直传至平台 Cloudflare R2，免权限生成 30 天交付链接与 manifest")
    p_up.add_argument("--task-id", dest="task_id", type=int, required=True, help="交付节点 task_id")
    p_up.add_argument("--dir", required=True, help="待上传成品目录路径 (如 07_成品交付 或 05_成品)")
    p_up.add_argument("--out-manifest", dest="out_manifest", default=None, help="可选自定义 delivery_manifest.json 输出路径")
    p_up.set_defaults(handler=cmd_upload_delivery)

    # 9. block
    p_block = sub.add_parser("block", parents=[common_parent], help="上报脚本缺陷阻塞与补丁供 Owner 审批")
    p_block.add_argument("--task-id", type=int, required=True, help="任务 ID")
    p_block.add_argument("--reason", required=True, help="阻塞原因描述")
    p_block.add_argument("--script-name", dest="script_name", default="", help="缺陷脚本名称 (如 scripts/a2_build_srt.py)")
    p_block.add_argument("--diff-file", dest="diff_file", default=None, help="补丁 diff 文件路径 (UTF-8)")
    p_block.add_argument("--diff-text", dest="diff_text", default=None, help="直接传入补丁文本")
    p_block.add_argument("--log-file", dest="log_file", default=None, help="附加运行日志文件路径")
    p_block.set_defaults(handler=cmd_block)

    # 10. batches (list existing batches & videos for Agent intake)
    p_batches = sub.add_parser("batches", parents=[common_parent], help="查看现有批次与视频列表（便于自助加单）")
    p_batches.add_argument("--line", default=None, help="按业务线过滤 (zimeiti / koubo / prayer_scroll)")
    p_batches.add_argument("--lang", default=None, help="按语言过滤 (如 my)")
    p_batches.add_argument("--status", default="active", help="按状态过滤 (默认 active，all=全部)")
    p_batches.add_argument("--limit", type=int, default=30, help="返回最多批次数量 (默认 30)")
    p_batches.set_defaults(handler=cmd_batches)

    # 11. create-batch (Agent self-service batch + video intake)
    p_cb = sub.add_parser("create-batch", parents=[common_parent], help="自助新建批次（可同时添加首批视频并上传审听音频）")
    p_cb.add_argument("--name", required=True, help="批次名称 (如 1206)")
    p_cb.add_argument("--line", default="zimeiti", help="业务线 (zimeiti / koubo / prayer_scroll，默认 zimeiti)")
    p_cb.add_argument("--lang", default="my", help="语言代码 (默认 my)")
    p_cb.add_argument("--assign-self", dest="assign_self", action="store_true", help="将本批次指定给当前 Muse 专属负责")
    p_cb.add_argument("--no-canary", dest="no_canary", action="store_true", help="不设测试任务门控（全部并行放行）")
    _add_video_demand_options(p_cb, allow_bulk_json=True)
    p_cb.set_defaults(handler=cmd_create_batch)

    # 12. add-video (Agent self-service add video(s) to existing batch)
    p_av = sub.add_parser("add-video", parents=[common_parent], help="向已有批次自助新增视频需求并初始化任务节点")
    p_av.add_argument("--batch-id", dest="batch_id", type=int, required=True, help="目标批次 ID")
    p_av.add_argument("--no-canary", dest="no_canary", action="store_true", help="若批次尚无测试任务也不自动设为测试任务")
    _add_video_demand_options(p_av, allow_bulk_json=True)
    p_av.set_defaults(handler=cmd_add_video)

    # 13. update-video (Agent supplement/update incomplete demand fields)
    p_uv = sub.add_parser("update-video", parents=[common_parent], help="补全或更新已有视频的需求资料（如补音频链接/本地音频）")
    p_uv.add_argument("--video-id", dest="video_id", type=int, required=True, help="目标视频 ID")
    p_uv.add_argument("--replace-demand", dest="replace_demand", action="store_true", help="完全覆盖原 demand 而非增量合并")
    _add_video_demand_options(p_uv, allow_bulk_json=False)
    p_uv.set_defaults(handler=cmd_update_video)

    # 14. autopilot (Zero-LLM-token pure-Python deterministic execution loop)
    p_auto = sub.add_parser(
        "autopilot",
        parents=[common_parent],
        help="零 LLM Token 纯 Python 自动巡航循环（连跑确定性 auto 节点，遇语义填表/降噪/外部上传智能停靠）",
    )
    p_auto.add_argument("--line", default=None, help="按产线过滤 (zimeiti / koubo / prayer_scroll)")
    p_auto.add_argument("--batch-id", dest="batch_id", type=int, default=None, help="按批次 ID 过滤")
    p_auto.add_argument("--video-id", dest="video_id", type=int, default=None, help="按视频 ID 过滤")
    p_auto.add_argument("--stick-video", dest="stick_video", action="store_true", default=True, help="默认开启：单条视频连跑到底再切下一条（防贪多烂尾）")
    p_auto.add_argument("--no-stick-video", dest="stick_video", action="store_false", help="关闭单条连跑粘滞，自由按服务端优先级领单")
    p_auto.add_argument("--max-videos", dest="max_videos", type=int, default=2, help="单次 autopilot 最多连续推进的视频数（默认 2=两条一组，0=不限）")
    p_auto.add_argument("--max-tasks", dest="max_tasks", type=int, default=25, help="单次最多连续执行任务数 (默认 25)")
    p_auto.add_argument("--project-dir-root", dest="project_dir_root", default=None, help="项目工作区父目录")
    p_auto.add_argument("--workflow-root", dest="workflow_root", default=None, help="自动剪辑工作流根目录 (--workflow-dir 别名)")
    p_auto.add_argument("--wait", action="store_true", help="无任务时在纯 Python 中零 Token 休眠轮询")
    p_auto.add_argument("--poll-seconds", dest="poll_seconds", type=int, default=20, help="--wait 轮询间隔秒数 (默认 20，最小 5)")
    p_auto.add_argument("--max-idle-polls", dest="max_idle_polls", type=int, default=0, help="--wait 最大空闲轮询次数 (0=不限)")
    p_auto.add_argument("--lease-seconds", dest="lease_seconds", type=int, default=None, help="可选覆盖租约秒数")
    p_auto.add_argument("--no-auto-sync", dest="no_auto_sync", action="store_true", help="跳过领单时自动工作流版本同步")
    p_auto.add_argument("--var", action="append", default=[], help="模板变量覆盖 (key=value)")
    p_auto.set_defaults(handler=cmd_autopilot)

    # 15. run-chain (零驻守确定性本地串跑壳，等价于单轮无驻守 autopilot)
    p_chain = sub.add_parser(
        "run-chain",
        parents=[common_parent],
        help="零驻守确定性本地串跑壳：一口气连跑同一视频的连续机械步骤并在关键关口向服务端门禁验真，遇 AI 填表/人工听审即停靠退出",
    )
    p_chain.add_argument("--line", default=None, help="按产线过滤 (zimeiti / koubo / prayer_scroll)")
    p_chain.add_argument("--batch-id", dest="batch_id", type=int, default=None, help="按批次 ID 过滤")
    p_chain.add_argument("--video-id", dest="video_id", type=int, default=None, help="按视频 ID 过滤")
    p_chain.add_argument("--stick-video", dest="stick_video", action="store_true", default=True)
    p_chain.add_argument("--max-videos", dest="max_videos", type=int, default=2)
    p_chain.add_argument("--max-tasks", dest="max_tasks", type=int, default=25)
    p_chain.add_argument("--project-dir-root", dest="project_dir_root", default=None)
    p_chain.add_argument("--workflow-root", dest="workflow_root", default=None)
    p_chain.add_argument("--lease-seconds", dest="lease_seconds", type=int, default=None)
    p_chain.add_argument("--no-auto-sync", dest="no_auto_sync", action="store_true")
    p_chain.add_argument("--var", action="append", default=[])
    p_chain.set_defaults(handler=cmd_autopilot, wait=False, poll_seconds=20, max_idle_polls=0)

    # 16. wake-ack & wake-done (零驻守工作群 @Muse 呼叫任务幂等认领与销单)
    p_wack = sub.add_parser("wake-ack", parents=[common_parent], help="按 #ID 幂等认领工作群 @Muse 呼叫任务并拉取详情")
    p_wack.add_argument("--id", dest="wake_id", type=int, required=True, help="服务器任务 #ID")
    p_wack.set_defaults(handler=cmd_wake_ack)

    p_wdone = sub.add_parser("wake-done", parents=[common_parent], help="按 #ID 提交任务结果回执并幂等销单")
    p_wdone.add_argument("--id", dest="wake_id", type=int, required=True, help="服务器任务 #ID")
    p_wdone.add_argument("--summary", required=True, help="回执摘要（将自动同步到左侧工作群）")
    p_wdone.add_argument("--result-json", dest="result_json", default="{}", help="可选结构化结果 JSON 字符串")
    p_wdone.set_defaults(handler=cmd_wake_done)

    # 17. update (一键更新 CLI + 工作流 + selftest 自检)
    p_upd = sub.add_parser("update", parents=[common_parent], help="一键更新 CLI 与工作流（优先 <750KB 增量包，保留 项目/ 目录并跑 selftest）")
    p_upd.add_argument("--dest", default=None, help="目标工作流目录（默认自动探测或复用 config.json 中的 workflow_dir）")
    p_upd.add_argument("--force", action="store_true", help="忽略本地版本缓存强制拉取完整包覆盖修复")
    p_upd.add_argument("--skip-selftest", dest="skip_selftest", action="store_true", help="跳过更新后自动执行 selftest.py")
    p_upd.set_defaults(handler=cmd_update)

    return root


def main(argv: list[str] | None = None) -> int:
    _configure_stdio_utf8()
    parser = build_parser()
    args = parser.parse_args(argv)
    cfg = RuntimeConfig(args)

    try:
        reexeced, reexec_code = _maybe_auto_self_update(args, cfg, argv)
        if reexeced:
            return reexec_code
        _print_local_alerts_banner(cfg, cmd_name=str(getattr(args, "command", "") or ""))
        return int(args.handler(args, cfg))
    except PreSubmitBlockedError as exc:
        msg = redact_secrets(exc.message, cfg.secrets())
        if cfg.json_mode:
            print_json({"ok": False, "code": exc.code, "message": msg})
        else:
            print(f"{_style_stream('[PRE-SUBMIT BLOCKED]', '1;31', sys.stderr)} {msg}", file=sys.stderr)
        return int(exc.exit_code)
    except ApiError as exc:
        err_notices = _extract_error_field(exc.body, "notices")
        err_overdue = _extract_error_field(exc.body, "overdue_tasks")
        err_credit = _extract_error_field(exc.body, "credit_summary")
        if cfg.json_mode:
            err_payload: dict[str, Any] = {
                "ok": False,
                "status": exc.status,
                "code": exc.code,
                "message": exc.message,
                "error": exc.body,
            }
            if isinstance(err_notices, list):
                err_payload["notices"] = err_notices
            if isinstance(err_overdue, list):
                err_payload["overdue_tasks"] = err_overdue
            if isinstance(err_credit, dict):
                err_payload["credit_summary"] = err_credit
            print_json(err_payload)
        else:
            print(
                f"{_style_stream('[API ERROR]', '1;31', sys.stderr)} HTTP {exc.status} ({exc.code}): {exc.message}",
                file=sys.stderr,
            )
            if isinstance(err_overdue, list) and err_overdue:
                _print_overdue_tasks(err_overdue, file=sys.stderr)
            if exc.code == "AGENT_URGENT_REPLY_REQUIRED":
                rec_cmd = _extract_error_field(exc.body, "recovery_command") or 'python harness_cli.py reply "<回复内容>"'
                print(
                    _style_stream(
                        f"  [紧急呼叫未回复] {rec_cmd}（仅 ack/inbox 不会解除拦截，可用 inbox 查看完整消息）",
                        "1;31",
                        sys.stderr,
                    ),
                    file=sys.stderr,
                )
            elif exc.code == "AGENT_ONBOARDING_INCOMPLETE":
                onb = _extract_error_field(exc.body, "onboarding")
                cmds = onb.get("recovery_commands") if isinstance(onb, dict) else None
                if isinstance(cmds, list) and cmds:
                    print(
                        _style_stream(
                            f"  [上岗三项门禁] 请依次执行: {' && '.join(str(c) for c in cmds)}",
                            "1;33",
                            sys.stderr,
                        ),
                        file=sys.stderr,
                    )
            elif exc.code == "AGENT_PAUSED_STRIKES":
                print(
                    _style_stream(
                        "  [已暂停领单] 当前 Agent 因多次 2× 超时被自动暂停，请联系 Owner 恢复领单后再继续。",
                        "1;31",
                        sys.stderr,
                    ),
                    file=sys.stderr,
                )
            if isinstance(err_notices, list) and err_notices:
                _print_notices(err_notices, file=sys.stderr)
        return 1
    except Exception as exc:
        msg = redact_secrets(str(exc), cfg.secrets())
        if cfg.json_mode:
            print_json({"ok": False, "message": msg})
        else:
            print(f"{_style_red('[ERROR]')} {msg}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
