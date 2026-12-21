#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage execution timer utility appending timing rows to 项目/<视频名>/交接状态.md."""
from __future__ import annotations

import argparse
import re
import subprocess
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator

SECTION_HEADING = "## 耗时记录"
TABLE_HEADER = "| 阶段 | 开始 | 结束 | 耗时秒 |"
TABLE_ALIGN = "| :--- | :--- | :--- | ---: |"


def _format_row(stage_label: str, start_str: str, end_str: str, elapsed_sec: float) -> str:
    safe_label = str(stage_label).replace("|", "/").strip()
    return f"| {safe_label} | {start_str} | {end_str} | {elapsed_sec:.2f} |"


def append_timing_row(
    status_path: Path,
    stage_label: str,
    start_str: str,
    end_str: str,
    elapsed_sec: float,
    *,
    project_name: str = "",
) -> Path:
    """Append a timing row to the '## 耗时记录' table inside status_path, preserving existing content."""
    status_path = Path(status_path)
    status_path.parent.mkdir(parents=True, exist_ok=True)
    new_row = _format_row(stage_label, start_str, end_str, elapsed_sec)

    if not status_path.exists() or not status_path.read_text(encoding="utf-8").strip():
        proj_title = project_name or status_path.parent.name
        content = "\n".join([
            f"# 交接状态 · `{proj_title}`",
            "",
            SECTION_HEADING,
            "",
            TABLE_HEADER,
            TABLE_ALIGN,
            new_row,
            "",
        ])
        status_path.write_text(content, encoding="utf-8")
        return status_path

    raw = status_path.read_text(encoding="utf-8")
    lines = raw.splitlines()
    heading_re = re.compile(r"^##\s+耗时记录(?:\s|$)")
    sec_idx = next((i for i, ln in enumerate(lines) if heading_re.match(ln.strip())), None)

    if sec_idx is None:
        base = raw.rstrip("\r\n")
        addition = "\n".join(["", SECTION_HEADING, "", TABLE_HEADER, TABLE_ALIGN, new_row, ""])
        status_path.write_text(f"{base}\n{addition}", encoding="utf-8")
        return status_path

    # Find section end and the last Markdown table row inside '## 耗时记录'
    sec_end = len(lines)
    for i in range(sec_idx + 1, len(lines)):
        if re.match(r"^##\s+", lines[i].strip()):
            sec_end = i
            break

    last_table_line = None
    for i in range(sec_idx + 1, sec_end):
        if lines[i].lstrip().startswith("|"):
            last_table_line = i

    if last_table_line is not None:
        lines.insert(last_table_line + 1, new_row)
    else:
        insert_block = ["", TABLE_HEADER, TABLE_ALIGN, new_row]
        lines[sec_idx + 1:sec_idx + 1] = insert_block

    status_path.write_text("\n".join(lines).rstrip("\r\n") + "\n", encoding="utf-8")
    return status_path


@contextmanager
def stage(stage_name: str, project_dir: str | Path, *, status_filename: str = "交接状态.md") -> Iterator[dict]:
    """Context manager measuring stage wall time and logging it to <project_dir>/交接状态.md."""
    proj_path = Path(project_dir)
    status_path = proj_path / status_filename
    start_dt = datetime.now().astimezone()
    start_str = start_dt.strftime("%Y-%m-%d %H:%M:%S")
    t0 = time.perf_counter()
    info = {
        "stage": str(stage_name),
        "start": start_str,
        "end": "",
        "elapsed_sec": 0.0,
        "status_path": str(status_path),
        "failed": False,
    }
    try:
        yield info
    except BaseException:
        info["failed"] = True
        raise
    finally:
        end_dt = datetime.now().astimezone()
        end_str = end_dt.strftime("%Y-%m-%d %H:%M:%S")
        elapsed_sec = round(time.perf_counter() - t0, 2)
        info["end"] = end_str
        info["elapsed_sec"] = elapsed_sec
        label = f"{stage_name} [FAILED]" if info["failed"] else str(stage_name)
        append_timing_row(
            status_path,
            label,
            start_str,
            end_str,
            elapsed_sec,
            project_name=proj_path.name,
        )


def main() -> int:
    ap = argparse.ArgumentParser(
        description="阶段耗时记录器：执行命令并把开始/结束/耗时秒追加到 项目/<名>/交接状态.md",
        epilog="示例: python stage_timer.py --stage C2 --project 项目/视频5 -- python scripts/render_subs.py ...",
    )
    ap.add_argument("--stage", required=True, help="阶段名称 (如 A1 / C2 / W8)")
    ap.add_argument("--project", required=True, help="项目目录路径 (包含 交接状态.md)")
    ap.add_argument("--status-file", default="交接状态.md", help="状态文件名 (默认 交接状态.md)")
    ap.add_argument("cmd", nargs=argparse.REMAINDER, help="可选子命令 (前可加 -- 分隔)")
    args = ap.parse_args()

    cmd = list(args.cmd)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]

    with stage(args.stage, Path(args.project), status_filename=args.status_file) as rec:
        if cmd:
            subprocess.run(cmd, check=True)
    print(f"STAGE_TIMER: {rec['stage']} elapsed={rec['elapsed_sec']:.2f}s -> {rec['status_path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
