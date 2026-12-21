'use strict';

const fs = require('fs');
const path = require('path');
const { atomicWriteFile, libFn, assertString } = require('./util');

const DEFAULT_WORKBENCH_URL = 'https://reelsstudio-muse-harness.mmreels-studio.workers.dev';
// 默认更新源：Maria 选定的公开仓库，Release 附件从这里查版/下载
const DEFAULT_UPDATE_REPO = 'NewEra-NewHumans/ReelsStudio-Automation-Tutorial';

/**
 * settings / recent / token 存储。
 * ctx: { userDataDir, documentsDir, safeStorage }
 * 令牌只以 safeStorage 加密形式存 userData/token.bin，绝不明文落盘、绝不回传渲染进程。
 */
function createStore(ctx) {
  const settingsFile = path.join(ctx.userDataDir, 'settings.json');
  const recentFile = path.join(ctx.userDataDir, 'recent.json');
  const tokenFile = path.join(ctx.userDataDir, 'token.bin');

  const defaults = {
    workbenchUrl: DEFAULT_WORKBENCH_URL,
    outputDir: path.join(ctx.documentsDir || ctx.userDataDir, 'ReelsStudio成片'),
    updateRepo: DEFAULT_UPDATE_REPO,
    wizardDone: false,
    language: 'zh',
    mode: 'offline', // v0.2.0 默认纯离线本地 AI；muse=Muse 协同（需联网）
    onlineUpdateCheck: false, // 自动检查更新子开关，默认关
    workbenchSync: false,
    museCollab: false,
  };

  let settingsCache = null;
  let cachedToken = null; // 仅内存，用于子进程 env 注入与日志脱敏
  let tokenLoaded = false;

  function readJson(file, fallback) {
    try {
      const raw = fs.readFileSync(file, 'utf8');
      const parsed = JSON.parse(raw);
      return parsed && typeof parsed === 'object' ? parsed : fallback;
    } catch (_) {
      return fallback;
    }
  }

  function getSettings() {
    if (!settingsCache) {
      const saved = readJson(settingsFile, {});
      // 加载时复验工作台网址：settings.json 被改成 http/带账号密码时回退默认，防令牌明文/外送
      let savedUrl = defaults.workbenchUrl;
      if (typeof saved.workbenchUrl === 'string' && saved.workbenchUrl) {
        try {
          const u = new URL(saved.workbenchUrl);
          if (u.protocol === 'https:' && !u.username && !u.password) savedUrl = saved.workbenchUrl.replace(/\/+$/, '');
        } catch (_) {}
      }
      settingsCache = {
        workbenchUrl: savedUrl,
        outputDir: typeof saved.outputDir === 'string' && saved.outputDir ? saved.outputDir : defaults.outputDir,
        updateRepo: typeof saved.updateRepo === 'string' && saved.updateRepo.trim() ? saved.updateRepo.trim() : defaults.updateRepo,
        wizardDone: saved.wizardDone === true,
        language: ['zh', 'en', 'fil'].includes(saved.language) ? saved.language : 'zh',
        mode: ['offline', 'muse'].includes(saved.mode) ? saved.mode : 'offline',
        onlineUpdateCheck: saved.onlineUpdateCheck === true,
        workbenchSync: saved.workbenchSync === true,
        museCollab: saved.museCollab === true,
      };
    }
    return Object.assign({}, settingsCache);
  }

  function persistSettings() {
    // settings.json 不含令牌
    atomicWriteFile(settingsFile, JSON.stringify(settingsCache, null, 2) + '\n');
  }

  function saveSettings(patch) {
    const current = getSettings();
    const next = Object.assign({}, current);
    if (patch.workbenchUrl !== undefined) {
      const raw = assertString(patch.workbenchUrl, 'workbenchUrl', { max: 2048 }).trim();
      let url;
      try { url = new URL(raw); } catch (_) { throw new Error('工作台网址不合法'); }
      if (url.protocol !== 'https:') throw new Error('工作台网址必须是 https');
      if (url.username || url.password) throw new Error('工作台网址不能包含账号密码');
      next.workbenchUrl = raw.replace(/\/+$/, '');
    }
    if (patch.outputDir !== undefined) {
      if (patch.outputDir === '' || patch.outputDir === null) {
        next.outputDir = defaults.outputDir;
      } else {
        const dir = assertString(patch.outputDir, 'outputDir', { max: 8192 }).trim();
        if (!path.isAbsolute(dir)) throw new Error('成片目录必须是绝对路径');
        next.outputDir = dir;
      }
    }
    if (patch.updateRepo !== undefined) {
      const repo = typeof patch.updateRepo === 'string' ? patch.updateRepo.trim() : '';
      let normalized = repo;
      if (repo !== '') {
        const parseRepo = libFn('update', 'parseRepo');
        let ok = /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(repo);
        if (parseRepo) {
          try {
            const parsed = parseRepo(repo);
            ok = !!parsed;
            if (parsed && parsed.slug) normalized = parsed.slug;
            else if (parsed && parsed.owner && parsed.repo) normalized = `${parsed.owner}/${parsed.repo}`;
          } catch (_) { ok = false; }
        }
        if (!ok) throw new Error('更新仓库格式应为 owner/repo，或留空');
      }
      next.updateRepo = normalized || defaults.updateRepo;
    }
    if (patch.mode !== undefined) {
      if (!['offline', 'muse'].includes(patch.mode)) throw new Error('模式只支持 offline / muse');
      next.mode = patch.mode;
    }
    if (patch.onlineUpdateCheck !== undefined) {
      if (typeof patch.onlineUpdateCheck !== 'boolean') throw new Error('onlineUpdateCheck 应为布尔值');
      next.onlineUpdateCheck = patch.onlineUpdateCheck;
    }
    for (const k of ['workbenchSync', 'museCollab']) {
      if (patch[k] !== undefined) {
        if (typeof patch[k] !== 'boolean') throw new Error(k + ' 应为布尔值');
        next[k] = patch[k];
      }
    }
    if (patch.language !== undefined) {
      if (!['zh', 'en', 'fil'].includes(patch.language)) throw new Error('界面语言只支持 zh / en / fil');
      next.language = patch.language;
    }
    settingsCache = next;
    persistSettings();
    return getSettings();
  }

  function completeWizard() {
    getSettings();
    settingsCache.wizardDone = true;
    persistSettings();
    return { ok: true };
  }

  // ---------- recentTasks ----------
  function getRecent() {
    const data = readJson(recentFile, []);
    const list = Array.isArray(data) ? data : (Array.isArray(data.tasks) ? data.tasks : []);
    return list.slice(0, 20);
  }
  function addRecent(entry) {
    const list = [entry].concat(getRecent()).slice(0, 20);
    try { atomicWriteFile(recentFile, JSON.stringify(list, null, 2) + '\n'); } catch (_) {}
    return list;
  }

  // ---------- token ----------
  function encryptionAvailable() {
    try {
      return !!(ctx.safeStorage && ctx.safeStorage.isEncryptionAvailable());
    } catch (_) {
      return false;
    }
  }

  function isValidTokenFormat(token) {
    const fn = libFn('token', 'isValidTokenFormat');
    if (fn) {
      try { return !!fn(token); } catch (_) { /* 落到本地校验 */ }
    }
    return typeof token === 'string' && /^mh_agent_[A-Za-z0-9._-]{8,512}$/.test(token.trim());
  }

  // 优先用 lib 的 createTokenStore（注入 safeStorage+fs），签名不合时回退本地实现。
  function libTokenStore() {
    const create = libFn('token', 'createTokenStore');
    if (!create) return null;
    try {
      const store = create({
        encrypt: (plain) => ctx.safeStorage.encryptString(String(plain)),
        decrypt: (data) => {
          const buf = Buffer.isBuffer(data) ? data : Buffer.from(String(data), 'base64');
          return ctx.safeStorage.decryptString(buf);
        },
        readFile: () => {
          try { return fs.readFileSync(tokenFile); } catch (_) { return null; }
        },
        writeFile: (...args) => {
          const data = args.length >= 2 ? args[1] : args[0];
          const buf = Buffer.isBuffer(data) ? data : Buffer.from(String(data), 'base64');
          fs.mkdirSync(path.dirname(tokenFile), { recursive: true });
          fs.writeFileSync(tokenFile, buf, { mode: 0o600 });
          try { fs.chmodSync(tokenFile, 0o600); } catch (_) {}
        },
        removeFile: () => {
          try { fs.unlinkSync(tokenFile); } catch (_) {}
        },
      });
      if (!store || typeof store !== 'object') return null;
      const pick = (...names) => {
        for (const n of names) if (typeof store[n] === 'function') return store[n].bind(store);
        return null;
      };
      const save = pick('save', 'set', 'store', 'write');
      const load = pick('load', 'get', 'read');
      const clear = pick('clear', 'remove', 'delete', 'unbind');
      if (!save || !load) return null;
      return { save, load, clear };
    } catch (_) {
      return null;
    }
  }

  async function saveToken(token) {
    if (!encryptionAvailable()) {
      throw new Error('系统安全存储（safeStorage）不可用，已拒绝明文保存令牌。请在已登录的系统账户下运行本软件后重试。');
    }
    const libStore = libTokenStore();
    if (libStore) {
      await libStore.save(token);
      // 回读验证确实落盘且可解密，避免 lib 实现差异导致假成功
      const back = await libStore.load();
      if (back !== token) throw new Error('令牌保存后回读校验失败，未绑定');
    } else {
      const encrypted = ctx.safeStorage.encryptString(token);
      fs.mkdirSync(path.dirname(tokenFile), { recursive: true });
      fs.writeFileSync(tokenFile, encrypted, { mode: 0o600 });
      try { fs.chmodSync(tokenFile, 0o600); } catch (_) {}
    }
    cachedToken = token;
    tokenLoaded = true;
  }

  async function loadToken() {
    if (tokenLoaded) return cachedToken;
    tokenLoaded = true;
    cachedToken = null;
    if (!fs.existsSync(tokenFile)) return null;
    if (!encryptionAvailable()) return null;
    try {
      const libStore = libTokenStore();
      if (libStore) {
        const value = await libStore.load();
        cachedToken = typeof value === 'string' && value ? value : null;
      } else {
        cachedToken = ctx.safeStorage.decryptString(fs.readFileSync(tokenFile)) || null;
      }
    } catch (_) {
      cachedToken = null;
    }
    return cachedToken;
  }

  async function clearToken() {
    const libStore = libTokenStore();
    if (libStore && libStore.clear) {
      try { await libStore.clear(); } catch (_) {}
    }
    try { fs.unlinkSync(tokenFile); } catch (_) {}
    cachedToken = null;
    tokenLoaded = true;
    return { ok: true };
  }

  function tokenBoundSync() {
    try {
      return fs.existsSync(tokenFile) && fs.statSync(tokenFile).size > 0;
    } catch (_) {
      return false;
    }
  }

  return {
    getSettings, saveSettings, completeWizard,
    getRecent, addRecent,
    encryptionAvailable, isValidTokenFormat,
    saveToken, loadToken, clearToken, tokenBoundSync,
    getCachedToken: () => cachedToken,
    paths: { settingsFile, recentFile, tokenFile },
  };
}

module.exports = { createStore, DEFAULT_WORKBENCH_URL, DEFAULT_UPDATE_REPO };
