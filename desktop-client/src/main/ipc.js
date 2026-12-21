'use strict';

const fs = require('fs');
const path = require('path');
const {
  assertString, assertPlainObject, assertPathAllowed, redact, libFn,
} = require('./util');
const { checkEnv, publicEnv } = require('./env');
const { engineInfo, runHarness, verifyTokenWithWhoami } = require('./engine');
const { extractFiles } = require('./extract');
const updater = require('./updater');
const { createOffline } = require('./offline');
const { canUseNetwork, TARGET_LANGUAGES } = require('../lib/offline');
const { ensurePluginFolder, openFolderWithFallback } = require('./plugin');

/**
 * IPC 契约实现（见 CONTRACT.md）。全部 handler 失败抛 Error 带中文消息，
 * 令牌绝不回传渲染进程、绝不进命令行、日志一律脱敏。
 *
 * ctx: { ipcMain, dialog, shell, getWindow, store, version,
 *        engineDir, pluginFolder, updatesDir }
 */
function registerIpc(ctx) {
  const { ipcMain, dialog, shell, store } = ctx;

  function emitLog(source, line) {
    const win = ctx.getWindow && ctx.getWindow();
    if (!win || win.isDestroyed()) return;
    const safe = redact(line, store.getCachedToken());
    try {
      win.webContents.send('api:log', { source: String(source || 'app'), line: safe });
    } catch (_) {}
  }

  function handle(name, fn) {
    ipcMain.handle(`api:${name}`, async (_event, ...args) => {
      try {
        return await fn(...args);
      } catch (err) {
        const message = redact(err && err.message ? err.message : String(err), store.getCachedToken());
        throw new Error(message);
      }
    });
  }

  const offline = createOffline({
    userDataDir: ctx.userDataDir, engineDir: ctx.engineDir, version: ctx.version,
    bundledRuntimesDir: ctx.bundledRuntimesDir,
    emitLog, checkEnvFn: checkEnv,
  });
  function isOfflineMode() { return store.getSettings().mode !== 'muse'; }
  function assertMuseMode(what, feature) {
    const gate = canUseNetwork(store.getSettings(), feature || 'museCollab');
    if (!gate.ok) {
      throw new Error(`${what}已停用：${gate.message}。切到顶部「联网协同」并开启对应子开关后可用。自媒体原视频、音频、帧、成片在任何模式下都不上传。`);
    }
  }

  async function currentToken() {
    return store.loadToken();
  }

  function ensurePlugin() {
    return ensurePluginFolder(ctx.pluginSourceDir, ctx.pluginFolder);
  }
  function allowedRoots() {
    const settings = store.getSettings();
    return [settings.outputDir, ctx.engineDir, ctx.pluginFolder, ctx.updatesDir,
      path.join(ctx.userDataDir, 'runtimes'), path.join(ctx.userDataDir, 'models'),
      path.join(ctx.userDataDir, 'local-tasks'), path.join(ctx.userDataDir, 'handoff'),
      ...(ctx.bundledRuntimesDir ? [ctx.bundledRuntimesDir] : [])];
  }

  // ---------- 状态 / 环境 ----------
  handle('getStatus', async () => {
    const settings = store.getSettings();
    const env = await checkEnv(false);
    const engine = engineInfo(ctx.engineDir);
    return {
      version: ctx.version,
      workbenchUrl: settings.workbenchUrl,
      tokenBound: store.tokenBoundSync(),
      plugin: (() => { const info = ensurePlugin(); return {
        folder: ctx.pluginFolder, manifestOk: info.manifestOk, version: info.version,
        online: null,
        note: info.manifestOk
          ? '待接入：桌面端检测不到 Chrome 插件在线状态，请在 Chrome 扩展页确认已加载该文件夹。'
          : '插件 manifest 异常：' + info.manifestError,
      }; })(),
      targetLanguages: TARGET_LANGUAGES,
      env: publicEnv(env),
      engine: { installed: engine.installed, version: engine.version, dir: engine.dir },
      updateRepo: settings.updateRepo,
      outputDir: settings.outputDir,
      recentTasks: store.getRecent(),
      wizardDone: settings.wizardDone,
      mode: settings.mode,
      onlineUpdateCheck: settings.onlineUpdateCheck,
      workbenchSync: settings.workbenchSync,
      museCollab: settings.museCollab,
      localTasks: offline.listLocalTasks().slice(0, 20),
      privacyNote: '自媒体素材仅本地处理，不上传 Muse/云端',
    };
  });

  handle('checkEnv', async () => publicEnv(await checkEnv(true)));

  handle('openExternal', async (url) => {
    assertMuseMode('打开工作台链接', 'workbenchSync');
    assertString(url, 'url', { max: 4096 });
    let parsed;
    try { parsed = new URL(url.trim()); } catch (_) { throw new Error('网址不合法'); }
    if (parsed.protocol !== 'https:') throw new Error('只允许打开 https 链接');
    if (parsed.username || parsed.password) throw new Error('链接不能包含账号密码');
    await shell.openExternal(parsed.toString());
    return { ok: true };
  });

  // ---------- 令牌绑定 ----------
  handle('bindToken', async (token) => {
    assertMuseMode('绑定工作台令牌', 'museCollab');
    assertString(token, 'token', { max: 1024 });
    const trimmed = token.trim();
    if (!store.isValidTokenFormat(trimmed)) {
      throw new Error('令牌格式不对：应为 mh_agent_ 开头。请在工作台「Muse 管理」页生成令牌后整段粘贴。');
    }
    if (!store.encryptionAvailable()) {
      throw new Error('系统安全存储（safeStorage）不可用，已拒绝明文保存令牌。请在已登录的系统账户下运行本软件后重试。');
    }
    const settings = store.getSettings();
    // 先用 whoami 验证（令牌只走 env，不调 login），成功才保存；失败不保存并返回真实报错尾部
    const whoamiSummary = await verifyTokenWithWhoami({
      engineDir: ctx.engineDir, settings, token: trimmed, emitLog,
    });
    await store.saveToken(trimmed);
    emitLog('engine', '令牌绑定成功（已加密保存）。');
    return { ok: true, whoamiSummary };
  });

  handle('unbindToken', async () => {
    await store.clearToken();
    // 同步清理引擎旧版可能明文落盘的令牌副本，避免解绑后仍留明文
    try {
      const os = require('os');
      const cfgFile = path.join(os.homedir(), '.muse_harness', 'config.json');
      const cfg = JSON.parse(fs.readFileSync(cfgFile, 'utf8'));
      if (cfg && typeof cfg === 'object' && cfg.token) {
        delete cfg.token;
        fs.writeFileSync(cfgFile, JSON.stringify(cfg, null, 2) + '\n', { mode: 0o600 });
        try { fs.chmodSync(cfgFile, 0o600); } catch (_) {}
        emitLog('engine', '已清理引擎配置文件中的旧明文令牌。');
      }
    } catch (_) {}
    emitLog('engine', '令牌已解绑。');
    return { ok: true };
  });

  // ---------- 引擎命令 ----------
  const ENGINE_COMMANDS = {
    selftest: () => ['selftest'],
    doctor: () => ['doctor'],
    'doctor-full': () => ['doctor', '--full'],
    'setup-aligner': (opts) => (opts && opts.mirror ? ['setup-aligner', '--mirror'] : ['setup-aligner']),
    update: () => ['update'],
    whoami: () => ['whoami', '--json', '--no-self-update'],
    status: () => ['status'],
  };

  handle('runEngine', async (cmd, opts) => {
    assertString(cmd, 'cmd', { max: 64 });
    if (!Object.prototype.hasOwnProperty.call(ENGINE_COMMANDS, cmd)) {
      throw new Error(`不允许的引擎命令：${cmd}`);
    }
    if (opts !== undefined) assertPlainObject(opts, 'opts');
    if (opts && opts.mirror !== undefined && typeof opts.mirror !== 'boolean') {
      throw new Error('参数不合法：mirror 应为布尔值');
    }
    if (['update', 'whoami', 'status', 'setup-aligner'].includes(cmd)) assertMuseMode('该引擎联网命令', cmd === 'setup-aligner' ? 'modelDownload' : 'workbenchSync');
    const token = isOfflineMode() ? null : await currentToken();
    if (cmd === 'whoami' && !token) {
      throw new Error('尚未绑定令牌，请先在向导或设置里绑定 mh_agent 令牌。');
    }
    const settings = store.getSettings();
    const args = ENGINE_COMMANDS[cmd](opts || {});
    // selftest 若部署包里有独立脚本则优先跑脚本，否则走 harness 子命令
    if (cmd === 'selftest') {
      const script = findSelftestScript(ctx.engineDir);
      if (script) return runSelftestScript(script, settings, token);
    }
    const r = await runHarness({
      engineDir: ctx.engineDir, settings, token, args, emitLog, source: 'engine',
      timeoutMs: cmd === 'whoami' ? 60000 : 0,
    });
    return { ok: r.ok, exitCode: r.exitCode, tail: r.tail };
  });

  function findSelftestScript(engineDir) {
    const candidates = ['selftest.py', 'self_test.py', 'scripts/selftest.py', 'scripts/self_test.py'];
    for (const rel of candidates) {
      const p = path.join(engineDir, rel);
      if (fs.existsSync(p)) return p;
    }
    return null;
  }

  async function runSelftestScript(script, settings, token) {
    const { runCommand } = require('./util');
    const env = await checkEnv(false);
    if (!env.python.ok) throw new Error('未找到 Python 3，无法运行自检。请先安装 Python 3 后重新检测。');
    emitLog('engine', `$ ${env.python.cmd} ${path.basename(script)}`);
    const r = await runCommand({
      cmd: env.python.cmd,
      args: env.python.prefixArgs.concat([script]),
      cwd: path.dirname(script),
      env: Object.assign({}, process.env, {
        PYTHONUTF8: '1',
        PYTHONIOENCODING: 'utf-8',
        MUSE_HARNESS_URL: settings.workbenchUrl,
        // 自检不需要令牌，不注入
      }),
      onLine: (line) => emitLog('engine', line),
    });
    return { ok: r.exitCode === 0, exitCode: r.exitCode, tail: redact(r.tail, token) };
  }

  // ---------- 剪辑任务 ----------
  handle('parseWake', async (text) => {
    if (typeof text !== 'string') throw new Error('参数不合法：text');
    const parse = libFn('wake', ['parseWakeId', 'parseWake']);
    let taskId = null;
    if (parse) {
      try { taskId = parse(text); } catch (_) { taskId = null; }
    } else {
      const m = text.match(/#\s*(\d+)/) || text.trim().match(/^(\d+)$/);
      taskId = m ? m[1] : null;
    }
    return { taskId: taskId === null || taskId === undefined ? null : String(taskId) };
  });

  handle('runTask', async (input) => {
    assertMuseMode('领取工作台任务', 'workbenchSync');
    assertPlainObject(input, 'task');
    let taskId = input.taskId;
    if (typeof taskId === 'number') taskId = String(taskId);
    assertString(taskId, 'taskId', { max: 64 });
    const parse = libFn('wake', ['parseWakeId', 'parseWake']);
    let normalized = null;
    if (parse) {
      try { normalized = parse(taskId); } catch (_) { normalized = null; }
    }
    if (normalized === null || normalized === undefined) {
      const m = taskId.trim().match(/^#?(\d+)$/);
      normalized = m ? m[1] : null;
    }
    if (!normalized) throw new Error('任务 ID 不合法：应为纯数字或 #数字');
    taskId = String(normalized);
    let summary = typeof input.summary === 'string' ? input.summary.trim() : '';
    if (!summary) summary = '任务已完成';
    if (summary.length > 2000) throw new Error('完成摘要太长（上限 2000 字）');

    const token = await currentToken();
    if (!token) throw new Error('尚未绑定令牌，无法领取服务器任务。请先绑定 mh_agent 令牌。');
    const settings = store.getSettings();
    const steps = [
      { name: '领取任务（wake-ack）', args: ['wake-ack', '--id', taskId] },
      { name: '执行剪辑链（run-chain）', args: ['run-chain'] },
      { name: '回销任务（wake-done）', args: ['wake-done', '--id', taskId, '--summary', summary] },
    ];
    for (const step of steps) {
      emitLog('task', `任务 #${taskId}：${step.name} …`);
      let r;
      try {
        r = await runHarness({
          engineDir: ctx.engineDir, settings, token,
          args: step.args, emitLog, source: 'task',
        });
      } catch (err) {
        store.addRecent({ taskId, time: new Date().toISOString(), ok: false, status: '失败', step: step.name, error: redact(err.message, token) });
        throw new Error(`任务 #${taskId} 在「${step.name}」失败，未销单：${err.message}`);
      }
      if (!r.ok) {
        store.addRecent({
          taskId, time: new Date().toISOString(), ok: false, status: '失败', step: step.name,
          error: `退出码 ${r.exitCode}`,
        });
        throw new Error(
          `任务 #${taskId} 在「${step.name}」失败（退出码 ${r.exitCode}），已停止且未销单。`
          + (r.tail ? `\n${r.tail}` : ''),
        );
      }
    }
    store.addRecent({ taskId, time: new Date().toISOString(), ok: true, status: '已完成', summary });
    emitLog('task', `任务 #${taskId} 已完成并回销。`);
    return { ok: true, taskId };
  });

  // ---------- 本地提取 ----------
  handle('extract', async (input) => {
    assertPlainObject(input, 'extract');
    const { files, mode } = input;
    let { semitones } = input;
    if (!Array.isArray(files) || files.length === 0 || files.length > 100) {
      throw new Error('请选择 1–100 个要提取的文件');
    }
    for (const f of files) {
      assertString(f, 'file', { max: 8192 });
      if (!path.isAbsolute(f)) throw new Error(`文件路径必须是绝对路径：${f}`);
      if (/^\\\\/.test(f)) throw new Error(`不支持网络共享（UNC）路径，请先把文件复制到本机：${f}`);
    }
    if (!Number.isInteger(mode) || mode < 1 || mode > 7) {
      throw new Error('提取模式应为 1–7');
    }
    if (semitones === undefined || semitones === null) semitones = 3.6;
    if (typeof semitones !== 'number' || !Number.isFinite(semitones) || semitones < -12 || semitones > 12) {
      throw new Error('变音半音数应为 -12 到 12 之间的数字');
    }
    return extractFiles({ files, mode, semitones }, emitLog);
  });

  handle('pickFiles', async () => {
    const win = ctx.getWindow && ctx.getWindow();
    const result = await dialog.showOpenDialog(win || undefined, {
      title: '选择要提取的音视频文件',
      properties: ['openFile', 'multiSelections'],
      filters: [
        { name: '音视频文件', extensions: ['mp4', 'mov', 'mkv', 'avi', 'webm', 'm4v', 'mp3', 'wav', 'm4a', 'aac', 'flac', 'ogg'] },
        { name: '所有文件', extensions: ['*'] },
      ],
    });
    if (result.canceled) return [];
    return result.filePaths || [];
  });

  handle('pickFolder', async () => {
    const win = ctx.getWindow && ctx.getWindow();
    const result = await dialog.showOpenDialog(win || undefined, {
      title: '选择文件夹',
      properties: ['openDirectory', 'createDirectory'],
    });
    if (result.canceled || !result.filePaths.length) return null;
    return result.filePaths[0];
  });

  // ---------- 成片管理 ----------
  handle('listOutputs', async () => {
    const { outputDir } = store.getSettings();
    let entries;
    try {
      entries = fs.readdirSync(outputDir, { withFileTypes: true });
    } catch (_) {
      return [];
    }
    const items = [];
    for (const entry of entries) {
      const full = path.join(outputDir, entry.name);
      try {
        const stat = fs.statSync(full);
        items.push({
          name: entry.name,
          path: full,
          isDir: stat.isDirectory(),
          mtime: stat.mtimeMs,
          size: stat.isDirectory() ? 0 : stat.size,
        });
      } catch (_) { /* 跳过无法读取的条目 */ }
    }
    items.sort((a, b) => b.mtime - a.mtime);
    return items.slice(0, 200);
  });

  handle('openPath', async (target) => {
    const real = assertPathAllowed(target, allowedRoots());
    // 可执行文件不直接打开执行（成片目录混入 exe/bat 点开即运行），只允许定位
    const ext = path.extname(real).toLowerCase();
    if (['.exe', '.bat', '.cmd', '.lnk', '.scr', '.msi', '.ps1', '.sh', '.command', '.app', '.com', '.vbs', '.js', '.jar'].includes(ext)) {
      throw new Error('出于安全原因，软件内不直接运行可执行文件；请用「定位」在文件夹中确认后再手动打开。');
    }
    if (real === path.resolve(ctx.pluginFolder)) ensurePlugin();
    return openFolderWithFallback(shell, real);
  });

  handle('revealPath', async (target) => {
    const real = assertPathAllowed(target, allowedRoots());
    shell.showItemInFolder(real);
    return { ok: true };
  });

  // ---------- 设置 / 向导 ----------
  handle('getSettings', async () => store.getSettings());

  handle('saveSettings', async (patch) => {
    assertPlainObject(patch, 'settings');
    const allowed = {};
    for (const key of ['workbenchUrl', 'outputDir', 'updateRepo', 'language', 'mode', 'onlineUpdateCheck', 'workbenchSync', 'museCollab']) {
      if (patch[key] !== undefined) allowed[key] = patch[key];
    }
    return store.saveSettings(allowed);
  });

  handle('completeWizard', async () => store.completeWizard());

  // ---------- 更新 ----------
  handle('checkUpdate', async () => {
    if (!canUseNetwork(store.getSettings(), 'autoUpdate').ok) {
      return { configured: true, disabled: true, current: ctx.version, latest: null, hasUpdate: false, asset: null,
        note: '联网更新检查已关闭（零联网）。可下载更新包后在设置里导入更新，或开启联网检查。' };
    }
    return updater.checkUpdate({
    settings: store.getSettings(),
    currentVersion: ctx.version,
    });
  });

  handle('downloadUpdate', async () => {
    if (!canUseNetwork(store.getSettings(), 'autoUpdate').ok) throw new Error('自动检查更新未开启（离线本地或子开关关闭），已拦截下载。请导入本地更新包，或切到联网协同并开启自动检查更新。');
    return updater.downloadUpdate({
    settings: store.getSettings(),
    currentVersion: ctx.version,
    updatesDir: ctx.updatesDir,
    emitLog,
    });
  });

  // ---------- v0.2.0 离线：本地任务 / 模型 / 交接包 / 导入更新 ----------
  handle('listLocalTasks', async () => offline.listLocalTasks());
  handle('createLocalTask', async (input) => { assertPlainObject(input, 'task'); return offline.createLocalTask(input); });
  handle('runLocalTask', async (id) => { assertString(id, 'id', { max: 128 }); return offline.runLocalTask(id); });
  handle('exportHandoff', async (opts) => {
    assertPlainObject(opts || {}, 'handoff');
    return offline.exportHandoff(opts || {});
  });
  handle('importResultPackage', async (file) => { assertString(file, 'file', { max: 8192 }); return offline.importResultPackage(file); });
  handle('importUpdatePackage', async (file, opts) => {
    assertString(file, 'file', { max: 8192 });
    return offline.importUpdatePackage(file, { confirmDowngrade: !!(opts && opts.confirmDowngrade) });
  });
  handle('listModels', async () => offline.listModels());
  handle('downloadModel', async (id) => { assertString(id, 'id', { max: 128 }); assertMuseMode('在线下载模型', 'modelDownload'); return offline.downloadModel(id); });
  handle('deleteModel', async (id) => { assertString(id, 'id', { max: 128 }); return offline.deleteModel(id); });
  handle('listRuntimes', async () => offline.runtimes.listRuntimes());
  handle('downloadRuntime', async (id) => { assertString(id, 'id', { max: 128 }); assertMuseMode('在线下载运行时', 'modelDownload'); return offline.runtimes.downloadRuntime(id); });
  handle('importRuntime', async (id, file, opts) => {
    assertString(id, 'id', { max: 128 }); assertString(file, 'file', { max: 8192 });
    return offline.runtimes.importRuntime(id, file, { confirmUnverified: !!(opts && opts.confirmUnverified) });
  });
  handle('deleteRuntime', async (id) => { assertString(id, 'id', { max: 128 }); return offline.runtimes.deleteRuntime(id); });
  handle('openPluginFolder', async () => { ensurePlugin(); return openFolderWithFallback(shell, ctx.pluginFolder); });
  handle('pickPackageFile', async () => {
    const win = ctx.getWindow && ctx.getWindow();
    const result = await dialog.showOpenDialog(win || undefined, {
      title: '选择更新包 / 结果包',
      properties: ['openFile'],
      filters: [{ name: '包文件', extensions: ['zip', 'exe', 'dmg', 'pkg', 'msi'] }, { name: '所有文件', extensions: ['*'] }],
    });
    if (result.canceled || !result.filePaths.length) return null;
    return result.filePaths[0];
  });

  return { emitLog };
}

module.exports = { registerIpc };
