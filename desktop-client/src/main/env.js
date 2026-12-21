'use strict';

const fs = require('fs');
const os = require('os');
const path = require('path');
const { runCommand } = require('./util');

/** 探测 python / ffmpeg / ffprobe：先 PATH，再常见安装目录。找不到不自动下载。 */

function commonBinDirs() {
  const home = os.homedir();
  if (process.platform === 'win32') {
    return [
      'C:\\ffmpeg\\bin',
      'C:\\Program Files\\ffmpeg\\bin',
      'C:\\Program Files (x86)\\ffmpeg\\bin',
      'C:\\ProgramData\\chocolatey\\bin',
      path.join(home, 'scoop', 'apps', 'ffmpeg', 'current', 'bin'),
      path.join(home, 'scoop', 'shims'),
      path.join(process.env.LOCALAPPDATA || path.join(home, 'AppData', 'Local'), 'Programs', 'ffmpeg', 'bin'),
      'C:\\Python312', 'C:\\Python311', 'C:\\Python310',
      path.join(process.env.LOCALAPPDATA || path.join(home, 'AppData', 'Local'), 'Programs', 'Python', 'Python312'),
      path.join(process.env.LOCALAPPDATA || path.join(home, 'AppData', 'Local'), 'Programs', 'Python', 'Python311'),
    ];
  }
  if (process.platform === 'darwin') {
    return ['/opt/homebrew/bin', '/usr/local/bin', '/opt/local/bin', '/usr/bin', path.join(home, '.local', 'bin')];
  }
  return ['/usr/local/bin', '/usr/bin', '/snap/bin', path.join(home, '.local', 'bin')];
}

function exeName(name) {
  return process.platform === 'win32' ? `${name}.exe` : name;
}

async function resolveOnPath(name) {
  try {
    const finder = process.platform === 'win32' ? 'where' : 'which';
    const r = await runCommand({ cmd: finder, args: [name], timeoutMs: 2000 });
    if (r.exitCode === 0) {
      const first = String(r.stdout).split(/\r?\n/).map((s) => s.trim()).filter(Boolean)[0];
      if (first) return first;
    }
  } catch (_) {}
  return null;
}

async function probeCandidate(cmd, prefixArgs, versionArgs) {
  try {
    const r = await runCommand({ cmd, args: prefixArgs.concat(versionArgs), timeoutMs: 2500 });
    if (r.exitCode !== 0) return null;
    const text = `${r.stdout || ''}\n${r.stderr || ''}`.trim();
    const firstLine = text.split(/\r?\n/).map((s) => s.trim()).filter(Boolean)[0] || '';
    if (!firstLine) return null;
    return firstLine;
  } catch (_) {
    return null;
  }
}

async function probeTool(name, versionArgs) {
  // 1) PATH
  const onPath = await resolveOnPath(name);
  const candidates = [];
  if (onPath) candidates.push(onPath);
  candidates.push(name); // 直接按名 spawn（PATH 查找）
  for (const dir of commonBinDirs()) {
    const p = path.join(dir, exeName(name));
    if (fs.existsSync(p)) candidates.push(p);
  }
  const seen = new Set();
  for (const cand of candidates) {
    if (seen.has(cand)) continue;
    seen.add(cand);
    const versionLine = await probeCandidate(cand, [], versionArgs);
    if (versionLine) {
      const m = versionLine.match(/(\d+\.\d+(?:\.\d+)?)/);
      return { ok: true, version: m ? m[1] : versionLine, path: cand === name && onPath ? onPath : cand, cmd: cand, prefixArgs: [] };
    }
  }
  return { ok: false, version: null, path: null, cmd: null, prefixArgs: [] };
}

async function probePython() {
  // 契约顺序：python3 → python → py -3（win）
  const specs = [
    { cmd: 'python3', prefixArgs: [] },
    { cmd: 'python', prefixArgs: [] },
  ];
  if (process.platform === 'win32') specs.push({ cmd: 'py', prefixArgs: ['-3'] });
  for (const spec of specs) {
    const versionLine = await probeCandidate(spec.cmd, spec.prefixArgs, ['--version']);
    // Windows 商店占位 python3 会无输出/报错，probeCandidate 已过滤
    if (versionLine && /python/i.test(versionLine)) {
      const m = versionLine.match(/(\d+\.\d+(?:\.\d+)?)/);
      const resolved = spec.prefixArgs.length ? null : await resolveOnPath(spec.cmd);
      return {
        ok: true,
        version: m ? m[1] : versionLine,
        path: resolved || spec.cmd,
        cmd: spec.cmd,
        prefixArgs: spec.prefixArgs,
      };
    }
  }
  // 常见目录兜底
  for (const dir of commonBinDirs()) {
    for (const name of ['python3', 'python']) {
      const p = path.join(dir, exeName(name));
      if (!fs.existsSync(p)) continue;
      const versionLine = await probeCandidate(p, [], ['--version']);
      if (versionLine && /python/i.test(versionLine)) {
        const m = versionLine.match(/(\d+\.\d+(?:\.\d+)?)/);
        return { ok: true, version: m ? m[1] : versionLine, path: p, cmd: p, prefixArgs: [] };
      }
    }
  }
  return { ok: false, version: null, path: null, cmd: null, prefixArgs: [] };
}

let cache = null;

async function checkEnv(force = false) {
  if (cache && !force) return cache;
  const [python, ffmpeg, ffprobe] = await Promise.all([
    probePython(),
    probeTool('ffmpeg', ['-version']),
    probeTool('ffprobe', ['-version']),
  ]);
  cache = {
    python, ffmpeg, ffprobe,
    node: { ok: true, version: process.versions.node, path: process.execPath, cmd: process.execPath, prefixArgs: [] },
  };
  return cache;
}

function publicEnv(env) {
  const pick = (t) => ({ ok: !!t.ok, version: t.version || null, path: t.path || null });
  return { python: pick(env.python), ffmpeg: pick(env.ffmpeg), node: pick(env.node) };
}

function ffmpegMissingMessage() {
  if (process.platform === 'win32') {
    return '未找到 ffmpeg/ffprobe，本地提取无法进行。请安装 ffmpeg（例如从 ffmpeg.org 下载 Windows 版，解压后把 bin 目录加入 PATH，或放到 C:\\ffmpeg\\bin），装好后回到本页重新检测。本软件不会自动下载 ffmpeg。';
  }
  if (process.platform === 'darwin') {
    return '未找到 ffmpeg/ffprobe，本地提取无法进行。请先安装 ffmpeg（终端运行 brew install ffmpeg，或把 ffmpeg/ffprobe 放到 /opt/homebrew/bin 或 /usr/local/bin），装好后回到本页重新检测。本软件不会自动下载 ffmpeg。';
  }
  return '未找到 ffmpeg/ffprobe，本地提取无法进行。请用系统包管理器安装 ffmpeg（例如 sudo apt install ffmpeg），装好后回到本页重新检测。本软件不会自动下载 ffmpeg。';
}

function pythonMissingMessage() {
  if (process.platform === 'win32') {
    return '未找到 Python，剪辑引擎无法运行。请从 python.org 安装 Python 3（安装时勾选 Add python.exe to PATH），装好后重新检测。';
  }
  return '未找到 Python 3，剪辑引擎无法运行。请先安装 Python 3（macOS 可用 brew install python3），装好后重新检测。';
}

module.exports = { checkEnv, publicEnv, ffmpegMissingMessage, pythonMissingMessage };
