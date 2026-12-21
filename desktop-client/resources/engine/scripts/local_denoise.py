#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A0 本地降噪（v0.2.0）：媒体只在本机读写，绝不上传。
优先 DeepFilterNet（deep-filter 运行时+模型包就绪时）；否则 FFmpeg 本地降噪回退
（afftdn+anlmdn，非 AI，报告中如实标注 method=ffmpeg-local）。"""
from __future__ import annotations
import argparse, json, shutil, subprocess, sys
from pathlib import Path

def main() -> int:
    ap = argparse.ArgumentParser(description="本地降噪（离线）")
    ap.add_argument("--input", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--model-dir", default="")
    ap.add_argument("--method", default="auto", choices=["auto", "deepfilternet", "ffmpeg"])
    args = ap.parse_args()
    src, out = Path(args.input), Path(args.out)
    if not src.is_file():
        print(f"[本地降噪] 输入不存在：{src}", file=sys.stderr); return 2
    out.parent.mkdir(parents=True, exist_ok=True)
    model_dir = Path(args.model_dir) if args.model_dir else None
    df_bin = shutil.which("deep-filter")
    if not df_bin and model_dir:
        for cand in [model_dir / "deep-filter", model_dir / "deep-filter.exe"]:
            if cand.is_file(): df_bin = str(cand); break
    model_pkg = model_dir / "DeepFilterNet3_onnx.tar.gz" if model_dir else None
    method = "ffmpeg-local"
    if args.method in ("auto", "deepfilternet") and df_bin and model_pkg and model_pkg.is_file():
        # deep-filter CLI: deep-filter -m <model.tar.gz> <input> -o <outdir>（不同版本参数可能差异，失败如实报错不假装）
        r = subprocess.run([df_bin, "-m", str(model_pkg), str(src), "-o", str(out.parent)],
                           capture_output=True, text=True)
        produced = sorted(out.parent.glob(src.stem + "*.wav"))
        if r.returncode == 0 and produced:
            produced[-1].replace(out); method = "deepfilternet3"
        elif args.method == "deepfilternet":
            print(f"[本地降噪] DeepFilterNet 运行失败：{r.stderr[-500:]}", file=sys.stderr); return 3
        else:
            print("[本地降噪] DeepFilterNet 未就绪/失败，回退 FFmpeg 本地降噪（非 AI）")
    elif args.method == "deepfilternet":
        print("[本地降噪] DeepFilterNet 运行时或模型待安装（模型管理页下载模型，并安装 deep-filter 运行时）", file=sys.stderr)
        return 3
    if method == "ffmpeg-local":
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            print("[本地降噪] 未找到 FFmpeg", file=sys.stderr); return 2
        # 本地 FFT 降噪 + 非局部均值；协议白名单只允许本地文件
        cmd = [ffmpeg, "-nostdin", "-hide_banner", "-protocol_whitelist", "file,pipe",
               "-i", str(src), "-vn", "-af", "afftdn=nf=-25,anlmdn=s=7:p=0.002:r=0.002",
               "-ar", "48000", "-ac", "1", "-y", str(out)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0 or not out.is_file():
            print(f"[本地降噪] FFmpeg 降噪失败：{r.stderr[-800:]}", file=sys.stderr); return 3
    report = {"input": src.name, "output": out.name, "method": method,
              "ai": method == "deepfilternet3", "uploaded": False,
              "note": "媒体仅本地处理，未上传 Muse/云端" + ("" if method == "deepfilternet3" else "；当前为 FFmpeg 本地降噪回退（非 AI），DeepFilterNet 待运行时就绪")}
    out.with_suffix(".denoise.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[本地降噪] 完成 method={method} out={out.name}（未上传）")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
