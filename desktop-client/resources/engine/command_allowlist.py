#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""服务端任务命令白名单（C-01 / M-07 / M-08，v0.1.1 起）。

设计原则：默认拒绝。服务端下发的 task_card.commands / init_commands 只能是
「python [-X utf8] scripts/<白名单脚本>.py <逐项校验的参数>」一种形态，
经本模块解析成参数数组后以 shell=False 执行；任何 shell 结构（; && || | & < >
$() ${} 反引号 %VAR% $VAR 换行）一律拒绝，不做转义后放行。

盘点依据（2026-12-21）：skills/ 13 张任务卡 + templates/ + docs/ + muse_bundle
共 159 条示例命令，148 条为 python3 scripts/*.py（含 stage_timer.py 嵌套子命令），
ffprobe/curl 仅出现在说明文字、无完整任务命令形态，故 ffmpeg/ffprobe/curl/node/
python -c/-m 一律默认拒绝（待确认，见审核报告）。脚本内部调用 ffmpeg/node 属
本地可信代码，不受本白名单限制。

参数表 SCRIPT_SPECS 由各脚本 argparse 定义盘点生成后逐项分类（2026-12-21），
新增脚本/参数必须同步更新本表并补测试，否则默认拒绝。分类含义：
  bool          开关，无值
  num           数值（int/float 文本）
  text          普通文本（标题/编码/语言等），不作路径解释
  template      节奏模板 ID（如 R-001）或模板 JSON 路径（路径时按 ext_read 校验）
  basename      纯文件名（stage_timer --status-file），禁止目录成分
  path          读写路径，必须落在项目目录或引擎目录内（realpath 校验）
  write         输出路径，同 path（项目/引擎目录内）
  ext_read      外部只读素材路径（固定素材目录/BGM/音效/背景图等正常形态），
                允许项目外，但拒绝系统目录、密钥目录/文件、UNC、URL
  ext_read_multi 同 ext_read，可跟多个值（preflight --media）
  deny          脚本虽定义但禁止服务端使用（见 DENIED_FLAGS 说明）
"""
from __future__ import annotations

import os
import re
import shlex
import sys
from pathlib import Path
from typing import Any, Iterable, Sequence

# 禁止服务端使用的参数（脚本本地手工运行不受影响，只拦任务命令）
DENIED_FLAGS: dict[str, str] = {
    "--drive-check-cmd": "自定义命令模板，等于任意命令执行",
    "--ffmpeg": "指定要执行的程序路径",
    "--ffprobe": "指定要执行的程序路径",
    "--base-url": "改云端服务地址（下载/上传重定向）",
    "--gemini-key-file": "读取任意密钥文件",
    "--setup-models": "联网下载模型（应由本地显式安装流程做）",
    "--prefer-mirror": "切换模型下载镜像源",
    "--token": "令牌不进任务命令",
    "--url": "改服务地址",
}

# 明确排除的 scripts/ 脚本（维护/打包类，不属于三线任务；其余 41 个在表内）
EXCLUDED_SCRIPTS: dict[str, str] = {
    "combo_packs.py": "无 CLI 入口（共享库）",
    "generate_version.py": "维护脚本（改版本基线）",
    "pack_muse_bundle.py": "维护打包脚本",
    "build_workbook.py": "维护脚本（重建工作表）",
    "build_sfx_catalog.py": "维护脚本（重建音效目录）",
    "recompile_delivered_settings.py": "维护脚本（批量改已交付项目）",
}


# 脚本参数白名单表：脚本名 -> {flags: 参数->分类, pos: [位置参数名, 分类, nargs]}
SCRIPT_SPECS: dict[str, dict[str, Any]] = {
    'a0_denoise_check.py': {'flags': {'--allow-explicit-denoised': 'bool', '--denoised-audio': 'path', '--max-dur-diff-sec': 'num', '--no-fix-name': 'bool', '--out-report': 'write', '--project-dir': 'path', '--source-audio': 'path', '--strict-require-enhance': 'bool', '--valley': 'path'}, 'pos': []},
    'a1_rough_cut.py': {'flags': {'--audio': 'path', '--fps': 'num', '--intake-json': 'path', '--out-dir': 'write', '--speed': 'num', '--template': 'template', '--templates-dir': 'ext_read', '--valley': 'path'}, 'pos': []},
    'a2_build_srt.py': {'flags': {'--asr-srt': 'path', '--audio': 'path', '--block-on-mismatch': 'bool', '--forced-align': 'text', '--fps': 'num', '--gemini-key-file': 'deny', '--keeps': 'path', '--lang': 'text', '--max-chars': 'num', '--min-sim': 'num', '--min-valley-sec': 'num', '--out': 'write', '--out-check-report': 'write', '--out-meta': 'write', '--preset': 'text', '--script': 'path', '--skip-asr-check': 'bool', '--strict-match': 'bool', '--transcript': 'path', '--valleys': 'path'}, 'pos': []},
    'b6_merge.py': {'flags': {'--b-dir': 'path', '--locked-dir': 'path', '--out-dir': 'write', '--rules-dir': 'path', '--template': 'template', '--templates-dir': 'ext_read'}, 'pos': []},
    'build_b_from_table.py': {'flags': {'--locked-dir': 'path', '--main-s-code': 'text', '--meta': 'path', '--out-dir': 'write', '--sfx-catalog': 'ext_read', '--sfx-file-mode': 'text', '--source-size': 'text', '--stage-timer-dir': 'path', '--table': 'path', '--template': 'template', '--templates-dir': 'ext_read'}, 'pos': []},
    'build_multitrack_xml.py': {'flags': {'--a1-audio': 'path', '--assets': 'path', '--intake-json': 'path', '--keeps': 'path', '--master': 'path', '--media-dir': 'ext_read', '--out': 'write', '--sfx-catalog': 'ext_read', '--template': 'template', '--templates-dir': 'ext_read', '--title-duration-sec': 'num', '--title-png': 'ext_read'}, 'pos': []},
    'burmese_align.py': {'flags': {'--audio': 'path', '--check-models': 'bool', '--engine': 'text', '--json': 'bool', '--lang': 'text', '--lines-file': 'path', '--models-dir': 'ext_read', '--no-download': 'bool', '--out-json': 'path', '--prefer-mirror': 'deny', '--preset': 'text', '--setup-models': 'deny', '--verify-sha256': 'bool'}, 'pos': []},
    'burmese_asr_check.py': {'flags': {'--audio': 'path', '--gemini-key-file': 'deny', '--lang': 'text', '--no-auto-gemini': 'bool', '--out-json': 'path', '--out-report': 'write', '--script': 'path', '--strict': 'bool', '--transcript': 'path'}, 'pos': []},
    'burmese_linebreak.py': {'flags': {'--input': 'ext_read', '--json': 'bool', '--lang': 'text', '--max-chars': 'num', '--validate': 'bool', '-i': 'ext_read'}, 'pos': []},
    'burmese_text_align.py': {'flags': {'--lang': 'text', '--no-ignore-parens': 'bool', '--text': 'text', '--unwrap-quotes': 'bool'}, 'pos': []},
    'compile_setting_from_b3.py': {'flags': {'--allow-low-pivot': 'bool', '--b3': 'path', '--base-scale': 'num', '--master': 'path', '--name': 'text', '--out-dir': 'write', '--pivot-space': 'text', '--source-size': 'text', '--template-dir': 'ext_read', '--template-id': 'text'}, 'pos': []},
    'compose_final.py': {'flags': {'--ai-watermark': 'bool', '--ai-watermark-png': 'ext_read', '--allow-low-pivot': 'bool', '--base-scale': 'num', '--base-url': 'deny', '--bgm': 'ext_read', '--code': 'text', '--collage-out': 'write', '--keep-intermediate': 'bool', '--keeps': 'path', '--lang': 'text', '--locked-dir': 'path', '--master': 'path', '--master-video': 'path', '--media-dir': 'ext_read', '--no-ai-watermark': 'bool', '--offline': 'bool', '--out': 'write', '--pivot-space': 'text', '--project-dir': 'path', '--segment': 'path', '--sfx-dir': 'ext_read', '--source-size': 'text', '--template': 'template', '--template-dir': 'ext_read', '--template-id': 'text', '--templates-dir': 'ext_read', '--title-png': 'ext_read', '--title-sec': 'num', '--xml-out': 'write', '--zoom-ss': 'num'}, 'pos': []},
    'delivery_checker.py': {'flags': {'--delivery-dir': 'write', '--intake': 'path', '--no-auto-fix': 'bool', '--no-readme': 'bool', '--out-annotation': 'write', '--prefix': 'text', '--xml': 'path', '--zip': 'ext_read'}, 'pos': []},
    'intake_probe.py': {'flags': {'--input': 'ext_read', '--json': 'bool', '--no-valleys': 'bool', '--no-write': 'bool', '--out-dir': 'write', '-i': 'ext_read', '-o': 'write'}, 'pos': []},
    'kb_a2.py': {'flags': {'--align-engine': 'text', '--audio': 'path', '--block-on-mismatch': 'bool', '--clips': 'path', '--draft-srt': 'path', '--gemini-key-file': 'deny', '--lang': 'text', '--max-chars': 'num', '--offline': 'bool', '--out-check-report': 'write', '--out-dir': 'write', '--preset': 'text', '--project-dir': 'path', '--script': 'path', '--segments': 'path', '--skip-asr-check': 'bool', '--strict-match': 'bool', '--transcript': 'path'}, 'pos': []},
    'kb_assemble.py': {'flags': {'--clips-dir': 'ext_read', '--force-unsafe-order': 'bool', '--input-dir': 'ext_read', '--no-breath-cut': 'bool', '--order': 'path', '--out-dir': 'write', '--pause-min-sec': 'num', '--project-dir': 'path', '--reuse-existing': 'bool', '--script': 'path', '--srt': 'path', '--yes': 'bool'}, 'pos': []},
    'local_asr_check.py': {'flags': {'--audio': 'path', '--bundled-runtime-dir': 'ext_read', '--lang': 'text', '--min-sim': 'num', '--model-dir': 'ext_read', '--out-json': 'write', '--runtime-dir': 'ext_read', '--script': 'path', '--transcript-file': 'path'}, 'pos': []},
    'local_denoise.py': {'flags': {'--input': 'path', '--method': 'text', '--model-dir': 'ext_read', '--out': 'write', '--runtime-dir': 'ext_read'}, 'pos': []},
    'local_stage_b.py': {'flags': {'--cues': 'path', '--lang': 'text', '--model-dir': 'ext_read', '--out-dir': 'write', '--runtime-dir': 'ext_read', '--video-id': 'text'}, 'pos': []},
    'make_b_table_template.py': {'flags': {'--force': 'bool', '--lang': 'text', '--locked-dir': 'path', '--main-s-code': 'text', '--out-dir': 'write', '--overwrite': 'bool', '--source-size': 'text', '--template': 'template', '--video-id': 'text'}, 'pos': []},
    'make_fcp7_xml.py': {'flags': {'--intake-json': 'path', '--keeps': 'path', '--media-dir': 'ext_read', '--out': 'write', '--sequence-name': 'text'}, 'pos': []},
    'make_muse_tasks.py': {'flags': {'--master': 'path', '--media-dir': 'ext_read', '--out-dir': 'write', '--video-name': 'text'}, 'pos': []},
    'make_storyboard.py': {'flags': {'--b1': 'path', '--b3': 'path', '--master': 'path', '--out-dir': 'write', '--prefix': 'text'}, 'pos': []},
    'make_title_png.py': {'flags': {'--color': 'text', '--font-size': 'num', '--height': 'num', '--no-box': 'bool', '--out': 'write', '--preset': 'text', '--stroke-color': 'text', '--stroke-width': 'num', '--subtitle': 'text', '--subtitle-color': 'text', '--subtitle-size': 'num', '--text': 'text', '--top-y': 'num', '--wf-root': 'path', '--width': 'num'}, 'pos': []},
    'mm_text_render.py': {'flags': {'--check-fonts': 'bool', '--render-test': 'write'}, 'pos': []},
    'pack_delivery.py': {'flags': {'--intake-json': 'path', '--no-zip': 'bool', '--out-dir': 'write', '--prefix': 'text', '--project-dir': 'path', '--with-zip': 'bool'}, 'pos': []},
    'prayer_assets.py': {'flags': {'--dry-run': 'bool', '--element-code': 'text', '--lang': 'text', '--project-dir': 'path', '--resolution': 'text', '--secondary-style-code': 'text', '--speaker-styles': 'text', '--style-code': 'text'}, 'pos': []},
    'prayer_bg_loop.py': {'flags': {'--bg-video': 'ext_read', '--dry-run': 'bool', '--ffmpeg': 'deny', '--ffprobe': 'deny', '--fps': 'num', '--height': 'num', '--loop-lock': 'path', '--metrics-out': 'write', '--min-diff': 'num', '--out': 'write', '--project-dir': 'path', '--resolution': 'text', '--seamless-mode': 'path', '--tts-dur': 'num', '--tts-probe': 'path', '--width': 'num'}, 'pos': []},
    'prayer_intake.py': {'flags': {'--anim-mode': 'text', '--audio': 'path', '--bg-asset': 'ext_read', '--bg-loop-lock': 'text', '--bg-mode': 'text', '--element-code': 'text', '--ffmpeg': 'deny', '--ffprobe': 'deny', '--initial-srt': 'path', '--project-dir': 'path', '--resolution': 'text', '--script': 'path', '--secondary-style-code': 'text', '--speaker-styles': 'text', '--style-code': 'text'}, 'pos': []},
    'prayer_line_srt.py': {'flags': {'--cue-styles-out': 'write', '--fps': 'num', '--lang': 'text', '--max-chars': 'num', '--out': 'write', '--paragraph-pause': 'num', '--script': 'path', '--secondary-style-code': 'text', '--speaker-styles': 'text', '--style-code': 'text', '--tts-dur': 'num', '--tts-probe': 'path'}, 'pos': []},
    'prayer_qc.py': {'flags': {'--crf': 'num', '--dry-run': 'bool', '--ffmpeg': 'deny', '--ffprobe': 'deny', '--max-preview-mb': 'num', '--out-dir': 'write', '--prefix': 'text', '--video': 'path'}, 'pos': []},
    'prayer_render.py': {'flags': {'--anim': 'text', '--assets-json': 'path', '--base-url': 'deny', '--bg-video': 'ext_read', '--bgm': 'ext_read', '--bgm-db': 'num', '--cue-styles': 'path', '--dry-run': 'bool', '--ffmpeg': 'deny', '--ffprobe': 'deny', '--lang': 'text', '--layout': 'path', '--out': 'write', '--project-dir': 'path', '--resolution': 'text', '--secondary-style-code': 'text', '--srt': 'path', '--style-code': 'text', '--tts': 'path', '--tts-dur': 'num', '--tts-probe': 'path'}, 'pos': []},
    'preflight.py': {'flags': {'--allow-placeholder': 'bool', '--audio': 'path', '--bgm': 'ext_read', '--check-fixed-dir-exists': 'bool', '--delivery-mode': 'text', '--demand-sheet': 'ext_read', '--drive-check-cmd': 'deny', '--drive-target': 'text', '--drive-verified-json': 'path', '--eye-state': 'text', '--fixed-media-dir': 'ext_read', '--initial-srt': 'path', '--line': 'text', '--media': 'ext_read_multi', '--order': 'path', '--order-confirmed': 'bool', '--out': 'write', '--project-dir': 'path', '--prompt-file': 'ext_read', '--script': 'path', '--scripture-bg': 'ext_read', '--sfx-dir': 'ext_read', '--source-size': 'text', '--stage-timer-dir': 'path', '--valley': 'path', '--video-id': 'text'}, 'pos': []},
    'render_c1_card.py': {'flags': {'--b4': 'path', '--base-url': 'deny', '--bg': 'ext_read', '--bold-font': 'ext_read', '--crf': 'num', '--engine': 'text', '--fallback-font': 'ext_read', '--fps': 'num', '--height': 'num', '--lang': 'text', '--locked-srt': 'path', '--main-font': 'path', '--o-code': 'text', '--offline': 'bool', '--out-dir': 'write', '--prefix': 'text', '--preset': 'text', '--stage-timer-dir': 'path', '--width': 'num', '--zoom-end': 'num'}, 'pos': []},
    'render_c2_green_subs.py': {'flags': {'--base-url': 'deny', '--code': 'text', '--fps': 'num', '--height': 'num', '--keeps': 'path', '--lang': 'text', '--locked-sha': 'path', '--master': 'path', '--offline': 'bool', '--out': 'write', '--width': 'num'}, 'pos': []},
    'render_subs.py': {'flags': {'--anim': 'text', '--base-url': 'deny', '--code': 'text', '--cues-json': 'path', '--duration': 'num', '--dy': 'text', '--font': 'ext_read', '--fps': 'num', '--frames': 'num', '--green-clean': 'bool', '--height': 'num', '--keeps': 'path', '--lang': 'text', '--lh': 'text', '--locked-dir': 'path', '--locked-sha': 'path', '--ls': 'text', '--mode': 'text', '--offline': 'bool', '--out': 'write', '--scale': 'text', '--srt': 'path', '--video': 'path', '--width': 'num'}, 'pos': []},
    'rhythm_template.py': {'flags': {'--check-all': 'bool', '--schema': 'path', '--show': 'text', '--templates-dir': 'ext_read', '--validate': 'path'}, 'pos': []},
    'run_stage_c.py': {'flags': {'--ai-watermark': 'bool', '--ai-watermark-png': 'ext_read', '--allow-placeholder': 'bool', '--base-url': 'deny', '--bgm-file': 'ext_read', '--code': 'text', '--fps': 'num', '--lang': 'text', '--max-workers': 'num', '--media-dir': 'ext_read', '--media-name': 'text', '--music-dir': 'ext_read', '--no-ai-watermark': 'bool', '--offline': 'bool', '--pivot-space': 'text', '--prefix': 'text', '--project-dir': 'path', '--scripture-bg': 'ext_read', '--sequential': 'bool', '--sfx-catalog': 'ext_read', '--sfx-dir': 'ext_read', '--skip-c1': 'bool', '--skip-c2': 'bool', '--skip-c3': 'bool', '--skip-c4': 'bool', '--source-size': 'text', '--template-id': 'text', '--templates-dir': 'ext_read', '--title-png': 'ext_read'}, 'pos': []},
    'selftest.py': {'flags': {'--root': 'path'}, 'pos': []},
    'sheet_to_rules.py': {'flags': {}, 'pos': [['xlsx', 'path', '?'], ['rules_dir', 'write', '?']]},
    'srt_lock.py': {'flags': {'--allow-multiline': 'bool', '--audio-dur-sec': 'num', '--clips': 'path', '--fps': 'num', '--keeps': 'path', '--lang': 'text', '--max-chars': 'num'}, 'pos': [['input_srt', 'path', None], ['out_dir', 'write', None]]},
    'stage_timer.py': {'flags': {'--project': 'path', '--stage': 'text', '--status-file': 'basename'}, 'pos': [['cmd', 'nested', 'argparse.REMAINDER']]},
    'verify_lock.py': {'flags': {'--max-chars': 'num'}, 'pos': [['locked_dir', 'path', None], ['target', 'path', '?']]},
    'verify_multitrack.py': {'flags': {'--allow-placeholder': 'bool', '--assets': 'path', '--delivery-dir': 'write', '--expect-a1-audio': 'text', '--intake-json': 'path', '--locked-dir': 'path', '--master': 'path', '--no-auto-fix': 'bool', '--out': 'write', '--out-annotation': 'write', '--template': 'template', '--templates-dir': 'ext_read'}, 'pos': [['xml_path', 'path', None]]},
}

_PYTHON_NAMES = {"python", "python3", "python.exe", "python3.exe"}
# 引号外出现的 shell 结构一律拒绝；$()/反引号/${}/%VAR%/$VAR 即使在引号内也拒绝
# （正常标题/路径不需要它们，变量展开形态按 M-07 直接拦截而非转义放行）
_SHELL_OPS = ("&&", "||", ";", "|", "&", "<", ">", "\n", "\r", "\x00")
_EXPANSION_RE = re.compile(r"\$\(|\$\{|`|%[A-Za-z_][A-Za-z0-9_]*%|\$[A-Za-z_][A-Za-z0-9_]*")
_NUM_RE = re.compile(r"^-?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")
_WIN_ABS_RE = re.compile(r"^[A-Za-z]:[\\/]")
_SENSITIVE_DIR_NAMES = {".ssh", ".aws", ".gnupg", ".kube", ".docker", ".config"}
_SENSITIVE_FILE_RE = re.compile(
    r"(?i)(^|[/\\])(id_rsa|id_ed25519|id_ecdsa|credentials(\.json)?|\.env(\..*)?|"
    r"muse_config\.json|token\.bin|gemini_api_key[^/\\]*|[^/\\]*\.(pem|key|p12|pfx))$"
)
_SYSTEM_PREFIXES_POSIX = ("/etc", "/usr", "/bin", "/sbin", "/System", "/Library", "/private/etc", "/proc", "/sys", "/dev", "/boot", "/root")
_SYSTEM_PREFIXES_WIN = ("c:\\windows", "c:\\program files", "c:\\program files (x86)", "c:\\programdata")


class CommandRejected(ValueError):
    """任务命令被白名单拒绝；reason 可直接进日志/上报，不含密钥。"""

    def __init__(self, reason: str, command: str = ""):
        super().__init__(reason)
        self.reason = reason
        self.command = command

    def summary(self, max_len: int = 200) -> str:
        cmd = " ".join(str(self.command or "").split())
        if len(cmd) > max_len:
            cmd = cmd[:max_len] + "…"
        return f"[白名单拒绝] {self.reason} | 命令: {cmd}"


def _is_windows_abs(s: str) -> bool:
    return bool(_WIN_ABS_RE.match(s)) or s.startswith("\\\\")


def _scan_shell_structure(cmd: str) -> None:
    """拒绝 shell 结构。引号内的 ; & | < > 视为普通文本（argv 执行下无害，
    如标题含分号）；展开类 $() ${} 反引号 %VAR% $VAR 任何位置都拒绝。"""
    if "\x00" in cmd or "\n" in cmd or "\r" in cmd:
        raise CommandRejected("命令含换行/空字符", cmd)
    if _EXPANSION_RE.search(cmd):
        raise CommandRejected("命令含变量/命令展开（$()/${}/反引号/%VAR%/$VAR）", cmd)
    in_single = in_double = False
    i = 0
    while i < len(cmd):
        ch = cmd[i]
        if in_single:
            if ch == "'":
                in_single = False
        elif in_double:
            if ch == '"' and (i == 0 or cmd[i - 1] != "\\"):
                in_double = False
        elif ch == "'":
            in_single = True
        elif ch == '"':
            in_double = True
        elif cmd.startswith("&&", i) or cmd.startswith("||", i):
            raise CommandRejected("命令含 shell 连接符 &&/||（一条任务命令只能跑一个脚本）", cmd)
        elif ch in ";|&<>":
            raise CommandRejected(f"命令含 shell 元字符 {ch!r}", cmd)
        i += 1
    if in_single or in_double:
        raise CommandRejected("命令引号未闭合", cmd)


def _tokenize(cmd: str) -> list[str]:
    _scan_shell_structure(cmd)
    try:
        if os.name == "nt":
            # Windows: posix=False 保住反斜杠路径，再剥掉成对引号
            toks = shlex.split(cmd, posix=False)
            out = []
            for t in toks:
                if len(t) >= 2 and t[0] == t[-1] and t[0] in ("'", '"'):
                    t = t[1:-1]
                out.append(t)
            return out
        return shlex.split(cmd, posix=True)
    except ValueError as exc:
        raise CommandRejected(f"命令无法解析为参数数组: {exc}", cmd) from exc


def _realpath(p: Path) -> Path:
    # resolve() 会跟随符号链接，借此防符号链接逃逸；不存在的尾部按字面拼接后解析父链
    try:
        return p.resolve(strict=False)
    except (OSError, RuntimeError):
        return Path(os.path.abspath(str(p)))


def _within(path: Path, roots: Sequence[Path]) -> bool:
    rp = _realpath(path)
    for root in roots:
        rr = _realpath(root)
        if rp == rr or rr in rp.parents:
            return True
    return False


def _is_sensitive_path(raw: str, resolved: Path) -> bool:
    s = str(resolved).replace("\\", "/")
    low = s.lower()
    parts = {p.lower() for p in resolved.parts}
    if parts & _SENSITIVE_DIR_NAMES:
        return True
    if _SENSITIVE_FILE_RE.search(raw) or _SENSITIVE_FILE_RE.search(s):
        return True
    if os.name != "nt":
        if any(low == p.lower() or low.startswith(p.lower() + "/") for p in _SYSTEM_PREFIXES_POSIX):
            return True
    else:
        if any(low == p or low.startswith(p + "/") for p in _SYSTEM_PREFIXES_WIN):
            return True
    return False


class _Ctx:
    def __init__(self, *, workflow_dir: Path, project_dir: Path | None, cwd: Path):
        self.workflow_dir = _realpath(workflow_dir)
        self.project_dir = _realpath(project_dir) if project_dir else None
        self.cwd = _realpath(cwd)
        roots = [self.workflow_dir]
        if self.project_dir:
            roots.append(self.project_dir)
        self.roots = roots

    def resolve_arg_path(self, raw: str) -> Path:
        if _is_windows_abs(raw) and os.name != "nt":
            raise CommandRejected(f"路径为异平台绝对路径，无法校验: {raw}")
        p = Path(raw).expanduser()
        if not p.is_absolute():
            # 相对路径两种正常形态：技能卡相对项目目录（03_人工核对/...），
            # 引擎资源相对引擎目录（templates/...、rules、rules/*.json、工作表 xlsx）。
            first = p.parts[0] if p.parts else ""
            if first in ("templates", "rules", "schemas", "assets_catalog", "render_engine", "skills", "scripts") or raw.endswith(".xlsx"):
                return _realpath(self.workflow_dir / p)
            if self.project_dir:
                return _realpath(self.project_dir / p)
            return _realpath(self.cwd / p)
        return _realpath(p)

    def check_confined(self, raw: str, what: str) -> Path:
        if not raw.strip():
            raise CommandRejected(f"{what} 路径为空")
        if re.match(r"(?i)^[a-z][a-z0-9+.-]*://", raw) or raw.startswith("\\\\"):
            raise CommandRejected(f"{what} 不允许 URL/UNC 路径: {raw}")
        resolved = self.resolve_arg_path(raw)
        if _is_sensitive_path(raw, resolved):
            raise CommandRejected(f"{what} 指向敏感位置: {raw}")
        if not _within(resolved, self.roots):
            raise CommandRejected(
                f"{what} 路径越界（须在项目目录或引擎目录内）: {raw}"
            )
        return resolved

    def check_ext_read(self, raw: str, what: str) -> Path:
        if not raw.strip():
            raise CommandRejected(f"{what} 路径为空")
        if re.match(r"(?i)^[a-z][a-z0-9+.-]*://", raw) or raw.startswith("\\\\"):
            raise CommandRejected(f"{what} 不允许 URL/UNC 路径: {raw}")
        resolved = self.resolve_arg_path(raw)
        if _is_sensitive_path(raw, resolved):
            raise CommandRejected(f"{what} 指向敏感位置: {raw}")
        home = _realpath(Path.home())
        if resolved == home or resolved.parent == resolved:
            raise CommandRejected(f"{what} 不能是家目录/根目录本身: {raw}")
        return resolved


def _check_value(kind: str, flag: str, value: str, ctx: _Ctx, *, via_equals: bool) -> str:
    """校验单个参数值，返回应写入 argv 的值（路径类改写为解析后绝对路径）。"""
    if "\x00" in value or "\n" in value or "\r" in value:
        raise CommandRejected(f"参数 {flag} 含换行/空字符")
    if kind == "num":
        if not _NUM_RE.match(value.strip()):
            raise CommandRejected(f"参数 {flag} 应为数值，收到: {value!r}")
        return value
    if kind == "text":
        if len(value) > 4000:
            raise CommandRejected(f"参数 {flag} 文本过长")
        return value
    if kind == "basename":
        if not value or "/" in value or "\\" in value or value in (".", ".."):
            raise CommandRejected(f"参数 {flag} 只能是纯文件名: {value!r}")
        return value
    if kind == "template":
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", value):
            return value  # 模板 ID，如 R-001
        return str(ctx.check_ext_read(value, f"参数 {flag}"))
    if kind in ("path", "write"):
        if value == ".":
            # "." 指 cwd 或项目根；cwd 已限定为引擎目录，项目根由 --project-dir 另行校验
            return str(ctx.project_dir or ctx.cwd)
        return str(ctx.check_confined(value, f"参数 {flag}"))
    if kind == "ext_read":
        return str(ctx.check_ext_read(value, f"参数 {flag}"))
    raise CommandRejected(f"参数 {flag} 分类未知: {kind}")


def _validate_script_argv(script: str, args: list[str], ctx: _Ctx, depth: int) -> list[str]:
    spec = SCRIPT_SPECS[script]
    flags: dict[str, str] = spec["flags"]
    pos_specs: list = spec["pos"]
    out: list[str] = []
    pos_idx = 0
    i = 0
    while i < len(args):
        tok = args[i]
        if script == "stage_timer.py" and tok == "--":
            nested = args[i + 1:]
            if not nested:
                raise CommandRejected("stage_timer.py -- 后缺少子命令")
            out.append("--")
            out.extend(_validate_argv(nested, ctx, depth + 1))
            return out
        if tok in ("-h", "--help"):
            out.append(tok)
            i += 1
            continue
        if tok.startswith("-") and tok != "-" and not _NUM_RE.match(tok):
            if "=" in tok and tok.startswith("--"):
                flag, value = tok.split("=", 1)
                via_equals = True
            else:
                flag, value, via_equals = tok, None, False
            if flag in DENIED_FLAGS:
                raise CommandRejected(f"参数 {flag} 被禁止：{DENIED_FLAGS[flag]}")
            kind = flags.get(flag)
            if kind is None:
                raise CommandRejected(
                    f"脚本 {script} 不允许参数 {flag}（不在白名单表内，含缩写形态）"
                )
            if kind == "deny":
                raise CommandRejected(f"参数 {flag} 被禁止：{DENIED_FLAGS.get(flag, '危险参数')}")
            if kind == "bool":
                if via_equals:
                    raise CommandRejected(f"开关参数 {flag} 不接受 =值")
                out.append(flag)
                i += 1
                continue
            if kind == "ext_read_multi":
                vals = []
                if via_equals:
                    vals.append(value)
                    i += 1
                else:
                    i += 1
                    while i < len(args) and not (args[i].startswith("-") and not _NUM_RE.match(args[i])):
                        vals.append(args[i])
                        i += 1
                if not vals:
                    raise CommandRejected(f"参数 {flag} 缺少值")
                out.append(flag)
                for v in vals:
                    out.append(_check_value("ext_read", flag, v, ctx, via_equals=via_equals))
                continue
            if not via_equals:
                if i + 1 >= len(args):
                    raise CommandRejected(f"参数 {flag} 缺少值")
                value = args[i + 1]
                if value.startswith("-") and not _NUM_RE.match(value) and kind != "text":
                    raise CommandRejected(f"参数 {flag} 的值疑似另一个参数: {value!r}")
                i += 2
            else:
                i += 1
            assert value is not None
            out.append(flag)
            out.append(_check_value(kind, flag, value, ctx, via_equals=via_equals))
            continue
        # 位置参数
        if pos_idx >= len(pos_specs):
            raise CommandRejected(f"脚本 {script} 不允许额外位置参数: {tok!r}")
        pname, pkind, nargs = pos_specs[pos_idx]
        if pkind == "nested":
            # stage_timer 不带 -- 直接跟子命令的形态
            out.extend(_validate_argv(args[i:], ctx, depth + 1))
            return out
        out.append(_check_value(pkind, pname, tok, ctx, via_equals=False))
        if nargs != "?":
            pos_idx += 1
        else:
            pos_idx += 1
        i += 1
    return out


def _validate_argv(argv: list[str], ctx: _Ctx, depth: int = 0) -> list[str]:
    if depth > 2:
        raise CommandRejected("嵌套子命令层级过深")
    if not argv:
        raise CommandRejected("命令为空")
    prog = argv[0]
    prog_name = Path(prog.replace("\\", "/")).name.lower()
    # 允许的程序形态：python/python3（或当前解释器全路径，rewrite 后形态）
    is_current = False
    try:
        is_current = _realpath(Path(prog)) == _realpath(Path(sys.executable))
    except Exception:
        is_current = False
    if prog_name not in _PYTHON_NAMES and not is_current:
        raise CommandRejected(
            f"程序 {prog!r} 不在白名单内（只允许 python 跑引擎 scripts/ 内脚本；"
            "ffmpeg/ffprobe/curl/node 等默认拒绝，待确认）"
        )
    rest = argv[1:]
    # python 自身参数只允许 -X utf8（rewrite_python_command 注入形态）
    if rest[:2] == ["-X", "utf8"]:
        rest = rest[2:]
    elif rest and rest[0].startswith("-"):
        raise CommandRejected(f"python 参数 {rest[0]!r} 不允许（只允许 -X utf8 后跟脚本路径；-c/-m 默认拒绝，待确认）")
    if not rest:
        raise CommandRejected("python 后缺少脚本路径")
    script_raw = rest[0]
    if "{{" in script_raw or "}}" in script_raw:
        raise CommandRejected(f"脚本路径含未解析模板变量: {script_raw!r}")
    script_path = ctx.resolve_arg_path(script_raw)
    scripts_dir = _realpath(ctx.workflow_dir / "scripts")
    if script_path.parent != scripts_dir:
        raise CommandRejected(f"脚本不在引擎 scripts/ 目录内: {script_raw!r}")
    script = script_path.name
    if script in EXCLUDED_SCRIPTS:
        raise CommandRejected(f"脚本 {script} 不在任务白名单内：{EXCLUDED_SCRIPTS[script]}")
    if script not in SCRIPT_SPECS:
        raise CommandRejected(f"脚本 {script} 不在白名单表内（新增脚本须先登记）")
    if not script_path.is_file():
        raise CommandRejected(f"脚本文件不存在: {script_raw!r}")
    checked_args = _validate_script_argv(script, rest[1:], ctx, depth)
    return [sys.executable, "-X", "utf8", str(script_path), *checked_args]


def validate_task_command(
    cmd: str,
    *,
    workflow_dir: str | Path,
    project_dir: str | Path | None = None,
    cwd: str | Path | None = None,
) -> list[str]:
    """把服务端任务命令字符串校验并转换为可 shell=False 执行的参数数组。

    拒绝时抛 CommandRejected（reason + 命令摘要），调用方须记日志并如实上报
    任务失败，不得静默跳过或误销单。
    """
    raw = str(cmd or "").strip()
    if not raw:
        raise CommandRejected("命令为空", raw)
    if "{{" in raw or "}}" in raw:
        raise CommandRejected("命令含未解析模板变量 {{...}}", raw)
    wf = Path(workflow_dir)
    ctx = _Ctx(
        workflow_dir=wf,
        project_dir=Path(project_dir) if project_dir else None,
        cwd=Path(cwd) if cwd else wf,
    )
    # cwd 限定：只能是引擎目录或项目目录（防在任意目录执行相对路径脚本）
    if not _within(ctx.cwd, ctx.roots):
        raise CommandRejected(f"执行目录越界（须为引擎或项目目录）: {ctx.cwd}", raw)
    try:
        argv = _tokenize(raw)
        return _validate_argv(argv, ctx)
    except CommandRejected as exc:
        if not exc.command:
            exc.command = raw
        raise


# 子进程环境：剔除令牌与危险变量，只保留任务脚本需要的
_ENV_DROP_EXACT = {
    "MUSE_HARNESS_TOKEN",  # 工作台令牌绝不下发给任务命令
    "PYTHONPATH", "PYTHONSTARTUP", "PYTHONHOME", "PYTHONEXECUTABLE",
    "PYTHONINSPECT", "PYTHONBREAKPOINT", "NODE_OPTIONS", "BASH_ENV", "ENV",
    "ZDOTDIR", "PERL5LIB", "RUBYLIB", "GIT_SSH_COMMAND", "GIT_ASKPASS",
}
_ENV_DROP_PREFIXES = ("LD_", "DYLD_", "_PYTHON")


def build_task_child_env(base: dict[str, str] | None = None) -> dict[str, str]:
    """构造任务子进程 env：无工作台令牌、无 PYTHON*/LD_*/DYLD_* 注入面。

    GEMINI_API_KEY 不在此剔除：A2 音频核对脚本需要它，由调用方按节点显式注入，
    与工作台令牌无关。PYTHONUTF8/PYTHONIOENCODING 由本函数统一设置。
    """
    src = dict(os.environ if base is None else base)
    env = {
        k: v for k, v in src.items()
        if k not in _ENV_DROP_EXACT and not k.startswith(_ENV_DROP_PREFIXES)
    }
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env.pop("MUSE_HARNESS_TOKEN", None)
    return env


def check_server_path(
    raw: str,
    *,
    workflow_dir: str | Path,
    project_dir: str | Path | None = None,
    cwd: str | Path | None = None,
    what: str = "服务端路径",
) -> Path:
    """M-08：服务端指定的本地路径（fetch_files.dest / outputs.path 等）必须落在
    项目目录或引擎目录内，返回 realpath 解析结果；越界抛 CommandRejected。"""
    wf = Path(workflow_dir)
    ctx = _Ctx(
        workflow_dir=wf,
        project_dir=Path(project_dir) if project_dir else None,
        cwd=Path(cwd) if cwd else wf,
    )
    try:
        return ctx.check_confined(str(raw or "").strip(), what)
    except CommandRejected as exc:
        if not exc.command:
            exc.command = str(raw or "")
        raise


def check_project_dir_sane(raw: str | Path, *, workflow_dir: str | Path | None = None) -> Path:
    """项目目录本身的底线校验：不能是根目录/家目录/系统目录/引擎目录或其上级。

    项目目录通常由服务端 resolved_vars 给出（如桌面上的项目文件夹，属正常形态）；
    本校验只拦明显危险位置。是否进一步限定到某个项目根目录，待 Maria 确认。
    """
    p = _realpath(Path(str(raw)).expanduser())
    if p.parent == p:
        raise CommandRejected(f"项目目录不能是根目录: {raw}")
    if p == _realpath(Path.home()):
        raise CommandRejected(f"项目目录不能是家目录本身: {raw}")
    if _is_sensitive_path(str(raw), p):
        raise CommandRejected(f"项目目录指向敏感位置: {raw}")
    if workflow_dir:
        wf = _realpath(Path(workflow_dir))
        if p == wf or p in wf.parents:
            raise CommandRejected(f"项目目录不能是引擎目录或其上级: {raw}")
    return p


def check_external_read_path(
    raw: str,
    *,
    workflow_dir: str | Path,
    project_dir: str | Path | None = None,
    what: str = "外部素材路径",
) -> Path:
    """外部只读素材路径校验（固定素材目录等）：拒绝系统/密钥/UNC/URL。"""
    wf = Path(workflow_dir)
    ctx = _Ctx(workflow_dir=wf, project_dir=Path(project_dir) if project_dir else None, cwd=wf)
    try:
        return ctx.check_ext_read(str(raw or "").strip(), what)
    except CommandRejected as exc:
        if not exc.command:
            exc.command = str(raw or "")
        raise
