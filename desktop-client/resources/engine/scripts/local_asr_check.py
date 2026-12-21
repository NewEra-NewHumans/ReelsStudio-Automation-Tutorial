#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A2 本地 ASR 核对（v0.2.0）：替代 Gemini 联网双检，音频只在本机。
whisper-cli + ggml 模型就绪时本地转写（缅语 my）；缺运行时/模型明确退出 3 标注待安装。
macOS 版 whisper-cli 随包内置（CI 从官方 v1.9.2 源码构建），--bundled-runtime-dir 优先于用户安装副本。
也支持 --transcript-file 用已有本地转写文本做相似度核对（离线可测）。"""
from __future__ import annotations
import argparse, difflib, json, platform, re, shutil, subprocess, sys, tempfile
from pathlib import Path

def _arch_key() -> str:
    m = platform.machine().lower()
    return "arm64" if m in ("arm64", "aarch64") else "x64"

def find_whisper_cli(bundled_runtime_dir: str, runtime_dir: str) -> tuple[str | None, str]:
    """返回 (whisper-cli 路径, 来源)：内置 > 用户安装 > PATH。架构子目录严格匹配本机架构。"""
    if bundled_runtime_dir:
        base = Path(bundled_runtime_dir) / "whisper-cli"
        for cand in (base / _arch_key() / "whisper-cli", base / "whisper-cli"):
            if cand.is_file():
                return str(cand), "bundled"
    if runtime_dir:
        root = Path(runtime_dir) / "whisper-cli"
        if root.is_dir():
            for cand in sorted(root.rglob("whisper-cli*")):
                if cand.is_file() and cand.name in ("whisper-cli", "whisper-cli.exe"):
                    return str(cand), "user-installed"
    cli = shutil.which("whisper-cli") or shutil.which("whisper-cpp")
    return (cli, "path") if cli else (None, "missing")

def norm(s: str) -> str:
    return re.sub(r"[\s\W_]+", "", s or "", flags=re.UNICODE).lower()

def main() -> int:
    ap = argparse.ArgumentParser(description="本地 ASR 核对（离线）")
    ap.add_argument("--audio", default="")
    ap.add_argument("--script", required=True)
    ap.add_argument("--model-dir", default="")
    ap.add_argument("--lang", default="my")
    ap.add_argument("--transcript-file", default="")
    ap.add_argument("--out-json", default="")
    ap.add_argument("--min-sim", type=float, default=0.55)
    ap.add_argument("--runtime-dir", default="", help="userData/runtimes 目录")
    ap.add_argument("--bundled-runtime-dir", default="", help="随包内置 runtimes 目录（macOS whisper-cli，优先）")
    args = ap.parse_args()
    script_text = Path(args.script).read_text(encoding="utf-8", errors="ignore")
    transcript = ""
    engine = "transcript-file"
    cli_source = "transcript-file"
    if args.transcript_file:
        transcript = Path(args.transcript_file).read_text(encoding="utf-8", errors="ignore")
    else:
        model_dir = Path(args.model_dir) if args.model_dir else None
        model = model_dir / "ggml-small.bin" if model_dir else None
        cli, cli_source = find_whisper_cli(args.bundled_runtime_dir, args.runtime_dir)
        if not cli or not model or not model.is_file():
            print("[本地ASR] 待安装：需要 whisper-cli 运行时 + ggml-small.bin 模型（模型管理页下载模型；缅语准确率待真机验证）", file=sys.stderr)
            return 3
        if not args.audio or not Path(args.audio).is_file():
            print("[本地ASR] 音频不存在", file=sys.stderr); return 2
        engine = "whisper.cpp-local"
        with tempfile.TemporaryDirectory() as td:
            wav = Path(td) / "in.wav"
            ffmpeg = shutil.which("ffmpeg")
            if not ffmpeg:
                print("[本地ASR] 未找到 FFmpeg", file=sys.stderr); return 2
            r = subprocess.run([ffmpeg, "-nostdin", "-hide_banner", "-protocol_whitelist", "file,pipe",
                                "-i", args.audio, "-vn", "-ar", "16000", "-ac", "1", "-y", str(wav)],
                               capture_output=True, text=True)
            if r.returncode != 0:
                print(f"[本地ASR] 转码失败：{r.stderr[-500:]}", file=sys.stderr); return 3
            whisper_lang = "tl" if args.lang.lower() in ("fil", "fil-ph", "tl-ph", "tagalog", "filipino") else args.lang
            r = subprocess.run([cli, "-m", str(model), "-l", whisper_lang, "-f", str(wav), "-otxt", "-of", str(Path(td) / "out"), "-nt"],
                               capture_output=True, text=True)
            txt = Path(td) / "out.txt"
            if r.returncode != 0 or not txt.is_file():
                print(f"[本地ASR] whisper-cli 失败：{r.stderr[-500:]}", file=sys.stderr); return 3
            transcript = txt.read_text(encoding="utf-8", errors="ignore")
    sim = difflib.SequenceMatcher(None, norm(script_text), norm(transcript)).ratio() if norm(script_text) else 0.0
    report = {"engine": engine, "cli_source": cli_source, "lang": args.lang, "similarity": round(sim, 4),
              "min_sim": args.min_sim, "ok": sim >= args.min_sim, "uploaded": False,
              "needs_review": sim < args.min_sim,
              "note": "本地核对，未上传音频；低相似度标记人工复核，不自动放行"}
    if args.out_json:
        Path(args.out_json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out_json).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[本地ASR] engine={engine} similarity={sim:.3f} ok={report['ok']}（未上传）")
    return 0 if report["ok"] else 4

if __name__ == "__main__":
    raise SystemExit(main())
