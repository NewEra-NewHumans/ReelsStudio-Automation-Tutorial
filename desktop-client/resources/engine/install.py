#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ReelsStudio Muse v2.8.14 一键安装、接入与更新脚本（纯标准库，零后台驻守）."""
from __future__ import annotations
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_ORIGIN = "https://reelsstudio-muse-harness.mmreels-studio.workers.dev"


def _run(cmd: list[str], *, check: bool = True, env: dict | None = None) -> int:
    proc = subprocess.run(cmd, cwd=str(ROOT), env=env)
    if check and proc.returncode != 0:
        raise SystemExit(proc.returncode)
    return proc.returncode


def _read_local_config() -> dict:
    for p in (ROOT / "muse_config.json", Path.home() / ".muse_harness" / "config.json"):
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
    return {}


def main() -> int:
    ap = argparse.ArgumentParser(description="ReelsStudio Muse 一键安装、接入与更新")
    ap.add_argument("--token", default="", help="网页生成的 mh_agent_... 令牌")
    ap.add_argument("--url", default="", help="可选：覆盖工作台网址")
    ap.add_argument("--update", action="store_true", help="一键增量更新工作流与 CLI 并跑通自检")
    ap.add_argument("--skip-doctor", action="store_true", help="跳过环境体检")
    args = ap.parse_args()

    cli = ROOT / "harness_cli.py"
    if not cli.is_file():
        print("ERR: 缺少 harness_cli.py，请在完整解压目录内执行。", file=sys.stderr)
        return 1

    if args.update:
        return _run([sys.executable, "-X", "utf8", str(cli), "update"], check=False)

    # 自动收敛旧版 ~/auto_edit_wf 目录至唯一标准目录 ~/reelsstudio_wf（保留 项目/ 数据）
    legacy_wf = Path.home() / "auto_edit_wf"
    canon_wf = Path.home() / "reelsstudio_wf"
    if ROOT.resolve() == canon_wf.resolve() and legacy_wf.exists() and not legacy_wf.is_symlink():
        import shutil
        leg_proj = legacy_wf / "项目"
        if leg_proj.is_dir():
            tgt_proj = ROOT / "项目"
            tgt_proj.mkdir(parents=True, exist_ok=True)
            for item in leg_proj.iterdir():
                dst = tgt_proj / item.name
                if not dst.exists():
                    if item.is_dir():
                        shutil.copytree(item, dst)
                    else:
                        shutil.copy2(item, dst)
        for stale in ("VERSION.json", "scripts", "render_engine", "rules", "templates", "schemas", "muse_bundle"):
            sp = legacy_wf / stale
            if sp.is_file() or sp.is_symlink():
                sp.unlink(missing_ok=True)
            elif sp.is_dir():
                shutil.rmtree(sp, ignore_errors=True)
        print("已将旧目录 ~/auto_edit_wf 自动合并统一至 ~/reelsstudio_wf")

    print("1/3 运行离线引擎自检 (scripts/selftest.py)...")
    _run([sys.executable, "-X", "utf8", str(ROOT / "scripts" / "selftest.py")])

    cfg = _read_local_config()
    raw_url = (args.url or cfg.get("api_base") or cfg.get("url") or DEFAULT_ORIGIN).strip().rstrip("/")
    base_origin = raw_url[:-4] if raw_url.endswith("/api") else raw_url
    api_url = f"{base_origin}/api"
    tok = (args.token or os.environ.get("MUSE_HARNESS_TOKEN", "") or str(cfg.get("token") or "")).strip()
    if tok.startswith("<"):
        tok = ""

    if tok:
        print("2/3 保存配置并绑定 Muse 身份...")
        # 令牌走环境变量，不进命令行；login 落盘到 ~/.muse_harness/config.json（0600）
        _env = dict(os.environ, MUSE_HARNESS_TOKEN=tok, MUSE_HARNESS_URL=base_origin)
        _run([
            sys.executable, "-X", "utf8", str(cli),
            "login", "--url", api_url, "--workflow-dir", str(ROOT),
        ], env=_env)
        (ROOT / "muse_config.json").write_text(
            json.dumps({
                "url": base_origin,
                "api_base": api_url,
                "workflow_dir": str(ROOT),
                "zero_daemon": True,
            }, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print("3/3 验证身份与上传深度体检...")
        _run([sys.executable, "-X", "utf8", str(cli), "whoami"], env=_env)
        if not args.skip_doctor:
            _run([sys.executable, "-X", "utf8", str(cli), "doctor", "--full"], check=False, env=_env)
        print("\nMUSE_INSTALL_PASS: 接入与自检全部完成！后续更新只需运行: python3 harness_cli.py update")
    else:
        print("\nSELFTEST_OK: 离线包完好。请再运行下面 1 条命令完成 Token 绑定：")
        print('   MUSE_HARNESS_TOKEN="<在网页 #/muse/manage 生成的 mh_agent_...>" python3 install.py')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
