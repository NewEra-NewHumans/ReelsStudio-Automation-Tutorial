'use strict';

const fs = require('fs');
const path = require('path');
const { runCommand, redact } = require('./util');
const { checkEnv, pythonMissingMessage } = require('./env');

/**
 * 引擎 = 部署包副本。首次运行把 resources/engine 复制到 userData/engine，
 * 已存在的文件一律不覆盖（尤其 项目/ 里的用户数据），仅补齐缺失文件。
 * 所有 harness 调用经环境变量 MUSE_HARNESS_TOKEN / MUSE_HARNESS_URL 传令牌，
 * 禁止调 login（它会把令牌明文写进 harness 配置文件），只用 whoami 验证。
 */

function copyMissing(srcDir, destDir, stats) {
  let entries;
  try { entries = fs.readdirSync(srcDir, { withFileTypes: true }); } catch (_) { return; }
  fs.mkdirSync(destDir, { recursive: true });
  for (const entry of entries) {
    const src = path.join(srcDir, entry.name);
    const dest = path.join(destDir, entry.name);
    if (entry.isSymbolicLink()) { stats.skipped += 1; continue; }
    if (entry.isDirectory()) {
      copyMissing(src, dest, stats);
    } else if (entry.isFile()) {
      if (fs.existsSync(dest)) { stats.skipped += 1; continue; }
      fs.copyFileSync(src, dest);
      try { fs.chmodSync(dest, fs.statSync(src).mode); } catch (_) {}
      stats.copied += 1;
    }
  }
}

// 升级刷新时绝不覆盖的用户数据：项目目录与本地配置/密钥类文件
const ENGINE_PRESERVE = new Set(['muse_config.json', 'token.bin', '.env', 'gemini_api_key.txt']);
function isPreserved(rel) {
  const parts = rel.split(path.sep);
  if (parts[0] === '项目') return true;
  const base = parts[parts.length - 1];
  return ENGINE_PRESERVE.has(base) || base.startsWith('.env.') || base.startsWith('gemini_api_key');
}

function readEngineManifestVersion(dir) {
  try {
    const m = JSON.parse(fs.readFileSync(path.join(dir, 'VERSION.json'), 'utf8'));
    return typeof m.version === 'string' ? m.version : null;
  } catch (_) { return null; }
}

function compareVersions(a, b) {
  const pa = String(a || '0').split('.').map((n) => parseInt(n, 10) || 0);
  const pb = String(b || '0').split('.').map((n) => parseInt(n, 10) || 0);
  for (let i = 0; i < Math.max(pa.length, pb.length); i += 1) {
    if ((pa[i] || 0) !== (pb[i] || 0)) return (pa[i] || 0) - (pb[i] || 0);
  }
  return 0;
}

function refreshEngine(srcDir, destDir, stats, relBase = '') {
  let entries;
  try { entries = fs.readdirSync(srcDir, { withFileTypes: true }); } catch (_) { return; }
  fs.mkdirSync(destDir, { recursive: true });
  for (const entry of entries) {
    const rel = relBase ? path.join(relBase, entry.name) : entry.name;
    if (isPreserved(rel)) { stats.skipped += 1; continue; }
    const src = path.join(srcDir, entry.name);
    const dest = path.join(destDir, entry.name);
    if (entry.isSymbolicLink()) { stats.skipped += 1; continue; }
    if (entry.isDirectory()) refreshEngine(src, dest, stats, rel);
    else if (entry.isFile()) {
      fs.copyFileSync(src, dest);
      try { fs.chmodSync(dest, fs.statSync(src).mode); } catch (_) {}
      stats.copied += 1;
    }
  }
}

function ensureEngineInstalled(resourcesDir, engineDir, emitLog) {
  const srcDir = path.join(resourcesDir, 'engine');
  const stats = { copied: 0, skipped: 0, sourceExists: fs.existsSync(srcDir), refreshed: false };
  if (!stats.sourceExists) {
    if (emitLog) emitLog('engine', '未找到内置引擎资源（resources/engine），引擎待接入：请确认安装包完整。');
    return stats;
  }
  // 内置引擎比 userData 副本新（覆盖升级）时整体刷新引擎文件，保留 项目/ 与用户配置；
  // 否则旧副本会让修复版永远生效不了（v0.2.0 CRLF 体检报错即需靠此刷新修复）。
  const bundledVer = readEngineManifestVersion(srcDir);
  const installedVer = readEngineManifestVersion(engineDir);
  if (bundledVer && (!installedVer || compareVersions(bundledVer, installedVer) > 0)) {
    refreshEngine(srcDir, engineDir, stats);
    stats.refreshed = true;
    if (emitLog) emitLog('engine', `引擎已升级到 v${bundledVer}（刷新 ${stats.copied} 个文件，项目与设置已保留）。`);
    return stats;
  }
  copyMissing(srcDir, engineDir, stats);
  if (emitLog && stats.copied > 0) {
    emitLog('engine', `引擎文件已补齐 ${stats.copied} 个到 ${engineDir}（已有文件未覆盖）。`);
  }
  return stats;
}

function findFileRecursive(root, fileName, maxDepth) {
  const queue = [{ dir: root, depth: 0 }];
  while (queue.length) {
    const { dir, depth } = queue.shift();
    let entries;
    try { entries = fs.readdirSync(dir, { withFileTypes: true }); } catch (_) { continue; }
    for (const entry of entries) {
      if (entry.isFile() && entry.name === fileName) return path.join(dir, entry.name);
    }
    if (depth < maxDepth) {
      for (const entry of entries) {
        if (entry.isDirectory() && entry.name !== '项目' && !entry.name.startsWith('.')) {
          queue.push({ dir: path.join(dir, entry.name), depth: depth + 1 });
        }
      }
    }
  }
  return null;
}

function findHarness(engineDir) {
  if (!engineDir || !fs.existsSync(engineDir)) return null;
  const direct = path.join(engineDir, 'harness_cli.py');
  if (fs.existsSync(direct)) return direct;
  return findFileRecursive(engineDir, 'harness_cli.py', 3);
}

function engineVersion(engineDir, harnessPath) {
  const candidates = [
    path.join(engineDir, 'VERSION'),
    path.join(engineDir, 'version.txt'),
    harnessPath ? path.join(path.dirname(harnessPath), 'VERSION') : null,
    harnessPath ? path.join(path.dirname(harnessPath), 'version.txt') : null,
  ].filter(Boolean);
  for (const file of candidates) {
    try {
      const text = fs.readFileSync(file, 'utf8').trim().split(/\r?\n/)[0].trim();
      if (text) return text.replace(/^v/i, '');
    } catch (_) {}
  }
  if (harnessPath) {
    try {
      const head = fs.readFileSync(harnessPath, 'utf8').slice(0, 65536);
      const m = head.match(/(?:__version__|VERSION|ENGINE_VERSION)\s*=\s*['"]([^'"]+)['"]/);
      if (m) return m[1].replace(/^v/i, '');
    } catch (_) {}
  }
  return null;
}

function engineInfo(engineDir) {
  const harnessPath = findHarness(engineDir);
  return {
    installed: !!harnessPath,
    version: harnessPath ? engineVersion(engineDir, harnessPath) : null,
    dir: engineDir,
    harnessPath,
  };
}

function buildHarnessEnv(settings, token, opts = {}) {
  const env = Object.assign({}, process.env, {
    PYTHONUTF8: '1',
    PYTHONIOENCODING: 'utf-8',
    NO_COLOR: '1',
    // 桌面端不让引擎静默拉起常驻 watch（令牌进命令行+关软件仍常驻）
    MUSE_NO_AUTO_WATCH: '1',
  });
  // 剔除可劫持 Python 模块加载的变量
  for (const k of ['PYTHONPATH', 'PYTHONSTARTUP', 'PYTHONHOME', 'PYTHONEXECUTABLE']) delete env[k];
  // 除显式 update 外，禁止引擎自更新静默下载执行新代码（doctor/status 等只读命令不该换代码）
  if (opts.allowSelfUpdate) delete env.HARNESS_NO_SELF_UPDATE;
  else env.HARNESS_NO_SELF_UPDATE = '1';
  if (settings && settings.mode !== 'muse') {
    // 纯离线：引擎子进程零联网守卫 + 不注入令牌/Gemini Key
    env.REELS_OFFLINE = '1'; env.BURMESE_ASR_NO_AUTO_GEMINI = '1';
    delete env.GEMINI_API_KEY; delete env.GOOGLE_API_KEY;
  }
  if (settings && settings.workbenchUrl) env.MUSE_HARNESS_URL = settings.workbenchUrl;
  if (token && !(settings && settings.mode !== 'muse')) env.MUSE_HARNESS_TOKEN = token;
  else delete env.MUSE_HARNESS_TOKEN;
  return env;
}

/**
 * 运行 harness 子命令。args 为参数数组，令牌只走 env，绝不进命令行。
 * 返回 {ok, exitCode, tail, stdout}，tail/stdout 已脱敏。
 */
async function runHarness({ engineDir, settings, token, args, emitLog, source = 'engine', timeoutMs = 0 }) {
  const harnessPath = findHarness(engineDir);
  if (!harnessPath) {
    throw new Error('剪辑引擎未安装（userData/engine 里找不到 harness_cli.py）。请确认安装包完整，或重新安装本软件。');
  }
  const envInfo = await checkEnv(false);
  if (!envInfo.python.ok) throw new Error(pythonMissingMessage());
  const python = envInfo.python;
  const fullArgs = python.prefixArgs.concat([harnessPath], args);
  if (emitLog) emitLog(source, `$ ${python.cmd} harness_cli.py ${args.join(' ')}`);
  let result;
  try {
    result = await runCommand({
      cmd: python.cmd,
      args: fullArgs,
      cwd: path.dirname(harnessPath),
      env: buildHarnessEnv(settings, token, { allowSelfUpdate: args[0] === 'update' }),
      timeoutMs,
      onLine: (line) => { if (emitLog) emitLog(source, redact(line, token)); },
    });
  } catch (err) {
    throw new Error(`无法启动 Python 运行引擎：${redact(err.message, token)}`);
  }
  if (result.timedOut) {
    throw new Error(`引擎命令超时已中止：harness_cli.py ${args.join(' ')}\n${redact(result.tail, token)}`);
  }
  return {
    ok: result.exitCode === 0,
    exitCode: result.exitCode,
    tail: redact(result.tail, token),
    stdout: redact(result.stdout, token),
    stderr: redact(result.stderr, token),
  };
}

/** 用 whoami 验证令牌（不调 login）。成功返回摘要字符串，失败抛带真实报错尾部的 Error。 */
async function verifyTokenWithWhoami({ engineDir, settings, token, emitLog }) {
  const r = await runHarness({
    engineDir, settings, token,
    args: ['whoami', '--json', '--no-self-update'],
    emitLog, source: 'engine', timeoutMs: 60000,
  });
  if (!r.ok) {
    const tail = (r.tail || r.stderr || r.stdout || '').trim();
    throw new Error(`令牌验证失败（whoami 退出码 ${r.exitCode}），未保存。${tail ? `\n${tail}` : ''}`);
  }
  if (!String(r.stdout || '').trim()) {
    throw new Error('令牌验证失败（whoami 无输出，引擎可能不完整），未保存。');
  }
  return summarizeWhoami(r.stdout);
}

function summarizeWhoami(stdout) {
  const text = String(stdout || '').trim();
  // stdout 里可能混有日志行，尝试截取 JSON 对象
  const start = text.indexOf('{');
  const end = text.lastIndexOf('}');
  if (start >= 0 && end > start) {
    try {
      const obj = JSON.parse(text.slice(start, end + 1));
      const pick = {};
      for (const key of ['name', 'username', 'user', 'email', 'account', 'id', 'user_id', 'display_name', 'role', 'plan']) {
        if (obj[key] !== undefined && obj[key] !== null && typeof obj[key] !== 'object') pick[key] = obj[key];
      }
      if (Object.keys(pick).length) {
        return Object.entries(pick).map(([k, v]) => `${k}: ${v}`).join('，');
      }
      return '令牌有效（工作台已确认身份）';
    } catch (_) {}
  }
  const firstLines = text.split(/\r?\n/).filter(Boolean).slice(0, 3).join(' ');
  return firstLines ? firstLines.slice(0, 300) : '令牌有效（工作台已确认身份）';
}

module.exports = {
  ensureEngineInstalled, findHarness, engineInfo, buildHarnessEnv, compareVersions,
  runHarness, verifyTokenWithWhoami, summarizeWhoami,
};
