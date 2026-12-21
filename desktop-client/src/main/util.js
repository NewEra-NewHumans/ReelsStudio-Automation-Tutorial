'use strict';

const fs = require('fs');
const path = require('path');
const https = require('https');
const { spawn } = require('child_process');

// ---------- lib 懒加载（src/lib 由另一模块提供，按 CONTRACT.md 签名调用） ----------
const libCache = new Map();
function loadLib(name) {
  if (libCache.has(name)) return libCache.get(name);
  let entry;
  try {
    entry = { mod: require(path.join(__dirname, '..', 'lib', name)), error: null };
  } catch (err) {
    entry = { mod: null, error: err };
  }
  libCache.set(name, entry);
  return entry;
}
function libFn(libName, fnNames) {
  const { mod } = loadLib(libName);
  if (!mod) return null;
  for (const n of [].concat(fnNames)) {
    if (typeof mod[n] === 'function') return mod[n].bind(mod);
  }
  return null;
}
function requireLibFn(libName, fnNames, what) {
  const fn = libFn(libName, fnNames);
  if (fn) return fn;
  const { error } = loadLib(libName);
  const detail = error ? `（${error.message}）` : '';
  throw new Error(`${what}不可用：内部模块 src/lib/${libName}.js 未就绪${detail}`);
}

// ---------- 日志脱敏 ----------
function redact(text, secret) {
  let s = String(text == null ? '' : text);
  if (secret) s = s.split(secret).join('***');
  // 兜底：任何形似令牌的字符串一律打码
  s = s.replace(/mh_agent_[A-Za-z0-9._-]+/g, '***');
  return s;
}

// ---------- 参数校验 ----------
function assertString(v, name, { max = 4096, allowEmpty = false } = {}) {
  if (typeof v !== 'string' || (!allowEmpty && v.trim() === '') || v.length > max) {
    throw new Error(`参数不合法：${name}`);
  }
  return v;
}
function assertPlainObject(v, name) {
  if (!v || typeof v !== 'object' || Array.isArray(v)) throw new Error(`参数不合法：${name}`);
  return v;
}

// ---------- 路径 ----------
function isPathInside(child, parent) {
  const fn = libFn('paths', 'isPathInside');
  if (fn) {
    try { return !!fn(child, parent); } catch (_) { /* 落到本地实现 */ }
  }
  let c = path.resolve(child);
  let p = path.resolve(parent);
  if (process.platform === 'win32') { c = c.toLowerCase(); p = p.toLowerCase(); }
  return c === p || c.startsWith(p + path.sep);
}

function realpathOrResolve(p) {
  try { return fs.realpathSync(p); } catch (_) { return path.resolve(p); }
}

/** 校验 target 位于任一白名单根目录内（realpath 防符号链接穿越），返回 realpath。 */
function assertPathAllowed(target, roots) {
  assertString(target, 'path', { max: 8192 });
  if (!path.isAbsolute(target)) throw new Error('路径必须是绝对路径');
  const real = realpathOrResolve(target);
  for (const root of roots) {
    if (!root) continue;
    if (isPathInside(real, realpathOrResolve(root))) return real;
  }
  throw new Error('该路径不在允许打开的范围内（仅限成片目录、引擎目录、插件目录与更新目录）');
}

function atomicWriteFile(file, data) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const tmp = `${file}.tmp-${process.pid}-${Date.now()}`;
  fs.writeFileSync(tmp, data);
  fs.renameSync(tmp, file);
}

// ---------- 子进程（参数数组、shell:false） ----------
/**
 * 运行命令并逐行回调日志。
 * opts: {cmd,args,cwd,env,timeoutMs,onLine(source-less line),binaryStdout}
 * 返回 {exitCode, stdout(string|Buffer), stderr, tail, timedOut}
 * spawn 本身失败（ENOENT 等）时 reject，err.code 保留。
 */
function runCommand(opts) {
  const { cmd, args = [], cwd, env, timeoutMs = 0, onLine, binaryStdout = false } = opts;
  return new Promise((resolve, reject) => {
    let child;
    try {
      child = spawn(cmd, args, {
        shell: false,
        windowsHide: true,
        cwd: cwd || undefined,
        env: env || process.env,
      });
    } catch (err) {
      reject(err);
      return;
    }
    const stdoutChunks = [];
    let stderrBuf = '';
    let stdoutLineBuf = '';
    let stderrLineBuf = '';
    const tailLines = [];
    let timedOut = false;
    let settled = false;

    const pushTail = (line) => {
      tailLines.push(line);
      if (tailLines.length > 80) tailLines.shift();
    };
    const emitLines = (buf, isStderr) => {
      const parts = buf.split(/\r\n|\r|\n/);
      const rest = parts.pop();
      for (const line of parts) {
        if (line === '') continue;
        pushTail(line);
        if (onLine) { try { onLine(line, isStderr); } catch (_) {} }
      }
      return rest;
    };

    let timer = null;
    let killTimer = null;
    if (timeoutMs > 0) {
      timer = setTimeout(() => {
        timedOut = true;
        try { child.kill('SIGTERM'); } catch (_) {}
        killTimer = setTimeout(() => { try { child.kill('SIGKILL'); } catch (_) {} }, 3000);
      }, timeoutMs);
    }

    child.stdout.on('data', (chunk) => {
      if (binaryStdout) { stdoutChunks.push(chunk); return; }
      const text = chunk.toString('utf8');
      stdoutChunks.push(text);
      stdoutLineBuf = emitLines(stdoutLineBuf + text, false);
    });
    child.stderr.on('data', (chunk) => {
      const text = chunk.toString('utf8');
      stderrBuf += text;
      if (stderrBuf.length > 262144) stderrBuf = stderrBuf.slice(-262144);
      stderrLineBuf = emitLines(stderrLineBuf + text, true);
    });
    child.on('error', (err) => {
      if (settled) return;
      settled = true;
      if (timer) clearTimeout(timer);
      if (killTimer) clearTimeout(killTimer);
      reject(err);
    });
    child.on('close', (code) => {
      if (settled) return;
      settled = true;
      if (timer) clearTimeout(timer);
      if (killTimer) clearTimeout(killTimer);
      if (!binaryStdout && stdoutLineBuf) { pushTail(stdoutLineBuf); if (onLine) onLine(stdoutLineBuf, false); }
      if (stderrLineBuf) { pushTail(stderrLineBuf); if (onLine) onLine(stderrLineBuf, true); }
      resolve({
        exitCode: code,
        stdout: binaryStdout ? Buffer.concat(stdoutChunks) : stdoutChunks.join(''),
        stderr: stderrBuf,
        tail: tailLines.slice(-40).join('\n'),
        timedOut,
      });
    });
  });
}

// ---------- HTTPS（仅 https，带超时与大小上限） ----------
function httpsGet(urlStr, { timeoutMs = 10000, maxBytes = 2 * 1024 * 1024, headers = {}, redirects = 0, allowedHost } = {}) {
  return new Promise((resolve, reject) => {
    let url;
    try { url = new URL(urlStr); } catch (_) { reject(new Error('网址不合法')); return; }
    if (url.protocol !== 'https:') { reject(new Error('只允许 https 链接')); return; }
    if (allowedHost && !allowedHost(url.hostname)) {
      reject(new Error(`不允许的下载域名：${url.hostname}`));
      return;
    }
    const req = https.request(url, {
      method: 'GET',
      headers: Object.assign({ 'User-Agent': 'ReelsStudio-Desktop-Client' }, headers),
      timeout: timeoutMs,
    }, (res) => {
      const status = res.statusCode || 0;
      if ([301, 302, 303, 307, 308].includes(status) && res.headers.location) {
        res.resume();
        if (redirects >= 5) { reject(new Error('重定向次数过多')); return; }
        const next = new URL(res.headers.location, url).toString();
        resolve(httpsGet(next, { timeoutMs, maxBytes, headers, redirects: redirects + 1, allowedHost }));
        return;
      }
      const chunks = [];
      let total = 0;
      res.on('data', (chunk) => {
        total += chunk.length;
        if (total > maxBytes) {
          req.destroy();
          reject(new Error('响应内容过大，已中止'));
          return;
        }
        chunks.push(chunk);
      });
      res.on('end', () => resolve({ status, headers: res.headers, body: Buffer.concat(chunks) }));
      res.on('error', reject);
    });
    req.on('timeout', () => req.destroy(new Error(`请求超时（${Math.round(timeoutMs / 1000)} 秒）`)));
    req.on('error', reject);
    req.end();
  });
}

/** 流式下载到文件并计算 SHA256。返回 {size, sha256}。 */
function httpsDownloadToFile(urlStr, destFile, { timeoutMs = 120000, maxBytes = 2 * 1024 * 1024 * 1024, onProgress, redirects = 0, allowedHost } = {}) {
  const crypto = require('crypto');
  return new Promise((resolve, reject) => {
    let url;
    try { url = new URL(urlStr); } catch (_) { reject(new Error('下载网址不合法')); return; }
    if (url.protocol !== 'https:') { reject(new Error('只允许 https 下载')); return; }
    if (allowedHost && !allowedHost(url.hostname)) {
      reject(new Error(`不允许的下载域名：${url.hostname}`));
      return;
    }
    const req = https.request(url, {
      method: 'GET',
      headers: { 'User-Agent': 'ReelsStudio-Desktop-Client', Accept: 'application/octet-stream' },
      timeout: timeoutMs,
    }, (res) => {
      const status = res.statusCode || 0;
      if ([301, 302, 303, 307, 308].includes(status) && res.headers.location) {
        res.resume();
        if (redirects >= 5) { reject(new Error('重定向次数过多')); return; }
        const next = new URL(res.headers.location, url).toString();
        resolve(httpsDownloadToFile(next, destFile, { timeoutMs, maxBytes, onProgress, redirects: redirects + 1, allowedHost }));
        return;
      }
      if (status !== 200) {
        res.resume();
        reject(new Error(`下载失败：服务器返回 ${status}`));
        return;
      }
      const hash = crypto.createHash('sha256');
      const out = fs.createWriteStream(destFile);
      let total = 0;
      let failed = false;
      const fail = (err) => {
        if (failed) return;
        failed = true;
        try { out.destroy(); } catch (_) {}
        reject(err);
      };
      res.on('data', (chunk) => {
        total += chunk.length;
        if (total > maxBytes) { req.destroy(); fail(new Error('下载文件过大，已中止')); return; }
        hash.update(chunk);
        if (onProgress) { try { onProgress(total); } catch (_) {} }
      });
      res.pipe(out);
      res.on('error', fail);
      out.on('error', fail);
      out.on('finish', () => {
        if (!failed) resolve({ size: total, sha256: hash.digest('hex') });
      });
    });
    req.on('timeout', () => req.destroy(new Error('下载超时')));
    req.on('error', reject);
    req.end();
  });
}

module.exports = {
  loadLib, libFn, requireLibFn,
  redact, assertString, assertPlainObject,
  isPathInside, realpathOrResolve, assertPathAllowed,
  atomicWriteFile, runCommand, httpsGet, httpsDownloadToFile,
};
