#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build all-in-one Muse markdown bundle and 自动剪辑工作流_Muse部署包.zip."""
from __future__ import annotations

import argparse
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _read_version(root: Path) -> str:
    """Read package version from VERSION.json, falling back to 2.5.2."""
    ver_path = root / "VERSION.json"
    if ver_path.is_file():
        try:
            data = json.loads(ver_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("version"):
                return str(data["version"]).strip()
        except Exception:
            pass
    return "2.5.2"


def build_all_in_one(root: Path | None = None) -> Path:
    """Assemble muse_bundle/00_自动剪辑工作流_单文件全合一版.md from all skills/*/SKILL.md."""
    base = Path(root).resolve() if root is not None else ROOT
    ver = _read_version(base)
    skill_dirs = sorted([d for d in (base / "skills").iterdir() if d.is_dir()])
    parts = [
        f"# 自动剪辑工作流 v{ver} · Muse 完整单文件全合一版（1 总控 + 12 分步任务卡）",
        "",
        "> 铁律：W0开机selftest + W11立项5门禁preflight；字幕<=23码位+长单词豁免；阶段B只填b_table.tsv+b_meta.json禁写Python；自媒体线run_stage_c并发+C2只走render_engine禁PIL；口播线W6→W7→W8一体合成不出绿幕；--template透传；stage_timer耗时记入交接状态.md。",
        "",
    ]
    for sd in skill_dirs:
        sm = sd / "SKILL.md"
        if sm.exists():
            parts.append("=" * 80)
            parts.append(f"## 【内嵌 Skill】[{sd.name}/SKILL.md]")
            parts.append("=" * 80)
            parts.append(sm.read_text(encoding="utf-8").strip())
            parts.append("")
    out_md = base / "muse_bundle" / "00_自动剪辑工作流_单文件全合一版.md"
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n".join(parts), encoding="utf-8")
    return out_md


DEFAULT_WORKSPACE_ORIGIN = "https://reelsstudio-muse-harness.mmreels-studio.workers.dev"


def _build_offline_audit_files(ver: str, origin: str = DEFAULT_WORKSPACE_ORIGIN) -> dict[str, str]:
    """Generate install.py, INSTALL_FOR_MUSE.md, SECURITY_AUDIT.md, and muse_config.template.json."""
    install_py = "\n".join([
        "#!/usr/bin/env python3",
        "# -*- coding: utf-8 -*-",
        f'"""ReelsStudio Muse v{ver} 一键安装、接入与更新脚本（纯标准库，零后台驻守）."""',
        "from __future__ import annotations",
        "import argparse",
        "import json",
        "import subprocess",
        "import sys",
        "from pathlib import Path",
        "",
        "ROOT = Path(__file__).resolve().parent",
        f'DEFAULT_ORIGIN = "{origin}"',
        "",
        "",
        "def _run(cmd: list[str], *, check: bool = True) -> int:",
        "    proc = subprocess.run(cmd, cwd=str(ROOT))",
        "    if check and proc.returncode != 0:",
        "        raise SystemExit(proc.returncode)",
        "    return proc.returncode",
        "",
        "",
        "def _read_local_config() -> dict:",
        '    for p in (ROOT / "muse_config.json", Path.home() / ".muse_harness" / "config.json"):',
        "        if p.is_file():",
        "            try:",
        '                data = json.loads(p.read_text(encoding="utf-8"))',
        "                if isinstance(data, dict):",
        "                    return data",
        "            except Exception:",
        "                pass",
        "    return {}",
        "",
        "",
        "def main() -> int:",
        '    ap = argparse.ArgumentParser(description="ReelsStudio Muse 一键安装、接入与更新")',
        '    ap.add_argument("--token", default="", help="网页生成的 mh_agent_... 令牌")',
        '    ap.add_argument("--url", default="", help="可选：覆盖工作台网址")',
        '    ap.add_argument("--update", action="store_true", help="一键增量更新工作流与 CLI 并跑通自检")',
        '    ap.add_argument("--skip-doctor", action="store_true", help="跳过环境体检")',
        "    args = ap.parse_args()",
        "",
        '    cli = ROOT / "harness_cli.py"',
        "    if not cli.is_file():",
        '        print("ERR: 缺少 harness_cli.py，请在完整解压目录内执行。", file=sys.stderr)',
        "        return 1",
        "",
        "    if args.update:",
        '        return _run([sys.executable, "-X", "utf8", str(cli), "update"], check=False)',
        "",
        "    # 自动收敛旧版 ~/auto_edit_wf 目录至唯一标准目录 ~/reelsstudio_wf（保留 项目/ 数据）",
        '    legacy_wf = Path.home() / "auto_edit_wf"',
        '    canon_wf = Path.home() / "reelsstudio_wf"',
        "    if ROOT.resolve() == canon_wf.resolve() and legacy_wf.exists() and not legacy_wf.is_symlink():",
        "        import shutil",
        '        leg_proj = legacy_wf / "项目"',
        "        if leg_proj.is_dir():",
        '            tgt_proj = ROOT / "项目"',
        "            tgt_proj.mkdir(parents=True, exist_ok=True)",
        "            for item in leg_proj.iterdir():",
        "                dst = tgt_proj / item.name",
        "                if not dst.exists():",
        "                    if item.is_dir():",
        "                        shutil.copytree(item, dst)",
        "                    else:",
        "                        shutil.copy2(item, dst)",
        '        for stale in ("VERSION.json", "scripts", "render_engine", "rules", "templates", "schemas", "muse_bundle"):',
        "            sp = legacy_wf / stale",
        "            if sp.is_file() or sp.is_symlink():",
        "                sp.unlink(missing_ok=True)",
        "            elif sp.is_dir():",
        "                shutil.rmtree(sp, ignore_errors=True)",
        '        print("已将旧目录 ~/auto_edit_wf 自动合并统一至 ~/reelsstudio_wf")',
        "",
        '    print("1/3 运行离线引擎自检 (scripts/selftest.py)...")',
        '    _run([sys.executable, "-X", "utf8", str(ROOT / "scripts" / "selftest.py")])',
        "",
        "    cfg = _read_local_config()",
        '    raw_url = (args.url or cfg.get("api_base") or cfg.get("url") or DEFAULT_ORIGIN).strip().rstrip("/")',
        '    base_origin = raw_url[:-4] if raw_url.endswith("/api") else raw_url',
        '    api_url = f"{base_origin}/api"',
        '    tok = (args.token or str(cfg.get("token") or "")).strip()',
        '    if tok.startswith("<"):',
        '        tok = ""',
        "",
        "    if tok:",
        '        print("2/3 保存配置并绑定 Muse 身份...")',
        "        _run([",
        '            sys.executable, "-X", "utf8", str(cli),',
        '            "login", "--url", api_url, "--token", tok, "--workflow-dir", str(ROOT),',
        "        ])",
        '        (ROOT / "muse_config.json").write_text(',
        "            json.dumps({",
        '                "url": base_origin,',
        '                "api_base": api_url,',
        '                "workflow_dir": str(ROOT),',
        '                "token": tok,',
        '                "zero_daemon": True,',
        '            }, ensure_ascii=False, indent=2) + "\\n",',
        '            encoding="utf-8",',
        "        )",
        '        print("3/3 验证身份与上传深度体检...")',
        '        _run([sys.executable, "-X", "utf8", str(cli), "whoami"])',
        "        if not args.skip_doctor:",
        '            _run([sys.executable, "-X", "utf8", str(cli), "doctor", "--full"], check=False)',
        '        print("\\nMUSE_INSTALL_PASS: 接入与自检全部完成！后续更新只需运行: python3 harness_cli.py update")',
        "    else:",
        '        print("\\nSELFTEST_OK: 离线包完好。请再运行下面 1 条命令完成 Token 绑定：")',
        "        print('   python3 install.py --token \"<在网页 #/muse/manage 生成的 mh_agent_...>\"')",
        "    return 0",
        "",
        "",
        'if __name__ == "__main__":',
        "    raise SystemExit(main())",
        "",
    ])
    install_md = "\n".join([
        f"# ReelsStudio · Muse 最简一键安装包 (v{ver})",
        "",
        "## 1. 一键安装与接入（解压后仅 1 条命令）",
        "1. 将本压缩包完整解压至 `~/reelsstudio_wf/`；",
        "2. 执行下面 **1 条命令**（自动跑 `selftest.py` + 绑定登录 + 上传 `doctor --full` 体检）：",
        "   ```bash",
        "   cd ~/reelsstudio_wf && python3 install.py --token \"<你的 mh_agent_... 令牌>\"",
        "   ```",
        "   > 若你已将网页下载的 `muse_config.json` 放入 `~/reelsstudio_wf/`，直接运行 `python3 install.py` 即可。",
        "",
        "## 2. 后续一键更新（仅 1 条命令，自动保留 `项目/` 目录）",
        "```bash",
        "cd ~/reelsstudio_wf && python3 harness_cli.py update",
        "```",
        "- 自动优先拉取 `<750KB` 增量脚本包并校验 SHA-256（同步更新内置 `harness_cli.py` 与 `scripts/*.py`），最后自动跑通 `selftest.py`。",
        "",
        "## 3. 安全与零驻守声明",
        "- **零后台驻守**：不启动任何 `nohup` / `systemd` / `watch --background` 常驻轮询进程。",
        "- **零远程盲执行**：所有脚本与渲染核均内置于本 `.zip` 包内，透明可审计。",
        f"- **唯一固定域名白名单**：`{origin}` 及只读官方字幕样式库。",
        "- **收到工作群 `@Muse` 唤醒口令 `处理服务器任务 #<ID>` 时**：`wake-ack --id <ID>` → `run-chain` → `wake-done --id <ID> --summary \"...\"`。",
        "",
    ])
    security_md = "\n".join([
        f"# SECURITY_AUDIT.md — ReelsStudio 离线包权限边界声明 (v{ver})",
        "",
        "## 网络访问白名单",
        f"- 工作台 API 驿站：`{origin}`（可由 `muse_config.json` 覆盖）",
        "- 官方只读字幕与覆层样式库：",
        "  - `https://mmreels-studio.mmreels-studio.workers.dev`（缅甸语 `my`）",
        "  - `https://tl-subtitle-cloud.wheeler2026.workers.dev`（拉丁系 6 语种 `tl/vi/en/es/pt/fr`）",
        "",
        "## 安全红线（100% 强制执行）",
        "1. **禁止常驻守护进程**：不安装 cron/systemd，不后台常驻挂机轮询。",
        "2. **禁止远程代码盲执行**：所有更新经 SHA-256 哈希核验且保留 `项目/` 工作目录。",
        "3. **禁止自媒体原片上云**：自媒体线仅读取脱敏/纯音频与 `_波谷明细.csv`，成品通过免权限 R2 `/d/...` 或达芬奇离线 XML 工程包交付。",
        "",
    ])
    config_tpl = json.dumps(
        {
            "url": origin,
            "api_base": f"{origin}/api",
            "workflow_dir": "~/reelsstudio_wf",
            "token": "<在此填入你的专属 mh_agent_... 令牌>",
            "zero_daemon": True,
        },
        ensure_ascii=False,
        indent=2,
    ) + "\n"
    return {
        "install.py": install_py,
        "INSTALL_FOR_MUSE.md": install_md,
        "SECURITY_AUDIT.md": security_md,
        "muse_config.template.json": config_tpl,
    }


def _locate_harness_cli(base: Path) -> Path | None:
    """Locate harness_cli.py from sibling muse-harness repo or workflow root."""
    candidates = [
        base.parent / "muse-harness" / "public" / "cli" / "harness_cli.py",
        base.parent / "muse-harness" / "cli" / "harness_cli.py",
        base / "harness_cli.py",
    ]
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def build_zip(root: Path | None = None) -> Path:
    """Package deployable 自动剪辑工作流_Muse部署包.zip without __pycache__ or .pyc."""
    base = Path(root).resolve() if root is not None else ROOT
    ver = _read_version(base)
    zip_path = base / "自动剪辑工作流_Muse部署包.zip"
    include_dirs = (
        "docs",
        "skills",
        "scripts",
        "rules",
        "schemas",
        "templates",
        "render_engine",
        "assets_catalog",
        "muse_bundle",
    )
    changelogs = sorted(p.name for p in base.glob("CHANGELOG_*.md") if p.is_file())
    include_files = [
        "自动剪辑工作流_表技一体工作表.xlsx",
        "README_上岗指南.md",
        "VERSION.json",
        *changelogs,
    ]
    seen_files: set[str] = set()
    unique_files: list[str] = []
    for fn in include_files:
        if fn not in seen_files:
            seen_files.add(fn)
            unique_files.append(fn)

    required_dir_assets = (
        "docs/Adobe-Podcast-Enhance降噪流程.md",
        "assets_catalog/ai_watermark_my.png",
        "render_engine/make_ai_watermark.mjs",
        "render_engine/r2/json/S-889.json",
        "scripts/a0_denoise_check.py",
        "scripts/burmese_text_align.py",
        "scripts/burmese_align.py",
        "scripts/burmese_asr_check.py",
        "scripts/prayer_intake.py",
        "scripts/prayer_assets.py",
    )
    for rel_asset in required_dir_assets:
        ap_file = base / rel_asset
        if not ap_file.is_file():
            raise FileNotFoundError(f"Required v2.5.2 bundle asset missing: {ap_file}")

    def _should_exclude(fp: Path) -> bool:
        if "__pycache__" in fp.parts or fp.suffix.lower() == ".pyc":
            return True
        return False

    audit_files = _build_offline_audit_files(ver)
    cli_src = _locate_harness_cli(base)

    bundled_arcs: set[str] = set()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fn in unique_files:
            p = base / fn
            if not p.is_file():
                raise FileNotFoundError(f"Required bundle file missing: {p}")
            zf.write(p, arcname=fn)
            bundled_arcs.add(fn)
        if cli_src is not None:
            zf.write(cli_src, arcname="harness_cli.py")
            bundled_arcs.add("harness_cli.py")
        for arc_name, text_body in audit_files.items():
            zf.writestr(arc_name, text_body.encode("utf-8"))
            bundled_arcs.add(arc_name)
        for dn in include_dirs:
            d = base / dn
            if not d.is_dir():
                raise FileNotFoundError(f"Required bundle directory missing: {d}")
            for fp in sorted(d.rglob("*")):
                if fp.is_file() and not _should_exclude(fp):
                    arc = fp.relative_to(base).as_posix()
                    zf.write(fp, arcname=arc)
                    bundled_arcs.add(arc)

    # 拆包 1：一次性静态资产基础包（字体 / 渲染核 / r2 样式 / 资产目录）
    base_zip_path = base / "自动剪辑工作流_静态基础包.zip"
    base_arcs: set[str] = set()
    with zipfile.ZipFile(base_zip_path, "w", compression=zipfile.ZIP_DEFLATED) as bzf:
        for dn in ("render_engine", "assets_catalog"):
            d = base / dn
            if d.is_dir():
                for fp in sorted(d.rglob("*")):
                    if fp.is_file() and not _should_exclude(fp):
                        arc = fp.relative_to(base).as_posix()
                        bzf.write(fp, arcname=arc)
                        base_arcs.add(arc)

    # 拆包 2：轻量脚本规则增量包（< 1MB，日常热更新仅拉此包）
    delta_zip_path = base / "自动剪辑工作流_增量脚本包.zip"
    delta_arcs: set[str] = set()
    with zipfile.ZipFile(delta_zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as dzf:
        for fn in unique_files:
            p = base / fn
            if p.is_file():
                dzf.write(p, arcname=fn)
                delta_arcs.add(fn)
        if cli_src is not None:
            dzf.write(cli_src, arcname="harness_cli.py")
            delta_arcs.add("harness_cli.py")
        for arc_name, text_body in audit_files.items():
            dzf.writestr(arc_name, text_body.encode("utf-8"))
            delta_arcs.add(arc_name)
        for dn in ("docs", "skills", "scripts", "rules", "schemas", "templates", "muse_bundle"):
            d = base / dn
            if d.is_dir():
                for fp in sorted(d.rglob("*")):
                    if fp.is_file() and not _should_exclude(fp):
                        arc = fp.relative_to(base).as_posix()
                        dzf.write(fp, arcname=arc)
                        delta_arcs.add(arc)

    # 强制校验：VERSION.json 登记的所有文件必须完整存在于全量包以及 base+delta 并集中
    ver_json_path = base / "VERSION.json"
    if ver_json_path.is_file():
        ver_data = json.loads(ver_json_path.read_text(encoding="utf-8"))
        tracked_files = sorted((ver_data.get("files") or {}).keys())
        missing_in_full = [rel for rel in tracked_files if rel not in bundled_arcs]
        assert not missing_in_full, f"Missing VERSION.json tracked files in full zip: {missing_in_full[:10]}"
        combined_split = base_arcs | delta_arcs
        missing_in_split = [rel for rel in tracked_files if rel not in combined_split]
        assert not missing_in_split, f"Missing VERSION.json tracked files in base+delta zips: {missing_in_split[:10]}"

    for req_script in (
        "install.py",
        "INSTALL_FOR_MUSE.md",
        "SECURITY_AUDIT.md",
        "muse_config.template.json",
        "docs/Adobe-Podcast-Enhance降噪流程.md",
        "scripts/a0_denoise_check.py",
        "scripts/burmese_text_align.py",
        "scripts/burmese_align.py",
        "scripts/burmese_asr_check.py",
        "scripts/prayer_intake.py",
        "scripts/prayer_assets.py",
        "render_engine/r2/plates/01-Emerald-Botanical.png",
        "render_engine/r2/plates/05-Violet-Aurora.png",
    ):
        assert req_script in bundled_arcs, f"Missing {req_script} in generated zip {zip_path}"
    if cli_src is not None:
        assert "harness_cli.py" in bundled_arcs, f"Missing harness_cli.py in generated zip {zip_path}"
    return zip_path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="生成 Muse 单文件全合一版文档与 自动剪辑工作流_Muse部署包.zip"
    )
    ap.add_argument("--root", default=str(ROOT), help="工作流根目录 (默认自动探测)")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()
    md_p = build_all_in_one(root)
    zp = build_zip(root)
    print(f"PACK_PASS: {md_p.name} ({md_p.stat().st_size}B), {zp.name} ({zp.stat().st_size}B)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
