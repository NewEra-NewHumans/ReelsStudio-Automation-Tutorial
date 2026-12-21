'use strict';

const fs = require('fs');
const path = require('path');
const { httpsGet, httpsDownloadToFile, libFn } = require('./util');

/**
 * 软件内更新检查：查 settings.updateRepo 的 GitHub Releases latest，
 * 下载安装包到 userData/updates 并校验 SHA256，校验通过才返回路径，
 * 不自动执行安装包（由用户手动打开安装，待真机验证）。
 */

let lastCheck = null; // {at, latest, hasUpdate, asset(full), assets}

function parseRepo(repoStr) {
  const fn = libFn('update', 'parseRepo');
  if (fn) {
    try {
      const parsed = fn(repoStr);
      if (parsed && parsed.owner && parsed.repo) return { owner: String(parsed.owner), repo: String(parsed.repo) };
      if (Array.isArray(parsed) && parsed.length === 2) return { owner: String(parsed[0]), repo: String(parsed[1]) };
      if (!parsed) return null;
    } catch (_) { return null; }
  }
  const m = String(repoStr || '').trim().match(/^([A-Za-z0-9_.-]+)\/([A-Za-z0-9_.-]+)$/);
  return m ? { owner: m[1], repo: m[2] } : null;
}

function isNewer(latest, current) {
  const fn = libFn('version', 'isNewer');
  if (fn) {
    try { return !!fn(latest, current); } catch (_) {}
  }
  const cmp = libFn('version', 'compareVersions');
  if (cmp) {
    try { return cmp(latest, current) > 0; } catch (_) {}
  }
  const norm = (v) => String(v || '').replace(/^v/i, '').split('-')[0].split('.').map((n) => parseInt(n, 10) || 0);
  const a = norm(latest);
  const b = norm(current);
  for (let i = 0; i < Math.max(a.length, b.length); i += 1) {
    if ((a[i] || 0) !== (b[i] || 0)) return (a[i] || 0) > (b[i] || 0);
  }
  return false;
}

function fallbackPickAsset(assets, platform, arch) {
  const usable = assets.filter((a) => a && a.name && a.browser_download_url
    && !/\.sha256$/i.test(a.name) && !/\.ya?ml$/i.test(a.name) && !/\.blockmap$/i.test(a.name));
  const platKeys = platform === 'win32' ? ['win', 'windows']
    : platform === 'darwin' ? ['mac', 'darwin', 'osx']
      : ['linux'];
  const extScore = (name) => {
    const lower = name.toLowerCase();
    if (platform === 'win32') return lower.endsWith('.exe') ? 3 : lower.endsWith('.msi') ? 2 : lower.endsWith('.zip') ? 1 : 0;
    if (platform === 'darwin') return lower.endsWith('.dmg') ? 3 : lower.endsWith('.pkg') ? 2 : lower.endsWith('.zip') ? 1 : 0;
    return lower.endsWith('.appimage') ? 3 : lower.endsWith('.deb') ? 2 : lower.endsWith('.tar.gz') ? 1 : 0;
  };
  const scored = usable.map((a) => {
    const lower = a.name.toLowerCase();
    let score = extScore(a.name) * 10;
    if (platKeys.some((k) => lower.includes(k))) score += 5;
    if (arch && lower.includes(arch.toLowerCase())) score += 3;
    if (arch === 'x64' && (lower.includes('x86_64') || lower.includes('amd64'))) score += 3;
    if (arch === 'arm64' && lower.includes('aarch64')) score += 3;
    return { asset: a, score };
  }).filter((s) => s.score > 0).sort((x, y) => y.score - x.score);
  return scored.length ? scored[0].asset : null;
}

function pickAsset(assets, platform, arch) {
  const fn = libFn('update', 'pickAsset');
  if (fn) {
    try {
      const picked = fn(assets, platform, arch);
      if (picked) return picked;
    } catch (_) {}
  }
  return fallbackPickAsset(assets, platform, arch);
}

function sanitizeAsset(asset) {
  if (!asset) return null;
  return {
    name: asset.name || null,
    size: typeof asset.size === 'number' ? asset.size : null,
    browser_download_url: asset.browser_download_url || null,
    digest: asset.digest || null,
  };
}

async function checkUpdate({ settings, currentVersion }) {
  const repoStr = (settings && settings.updateRepo) || '';
  if (!repoStr.trim()) {
    lastCheck = null;
    return {
      configured: false,
      current: currentVersion,
      latest: null,
      hasUpdate: false,
      asset: null,
      note: '未配置更新仓库（待配置）：在设置里填写 GitHub 仓库 owner/repo 后可检查更新。',
    };
  }
  const repo = parseRepo(repoStr);
  if (!repo) throw new Error('更新仓库格式应为 owner/repo');
  const apiUrl = `https://api.github.com/repos/${encodeURIComponent(repo.owner)}/${encodeURIComponent(repo.repo)}/releases/latest`;
  let res;
  try {
    res = await httpsGet(apiUrl, {
      timeoutMs: 10000,
      headers: { Accept: 'application/vnd.github+json' },
      allowedHost: (h) => h === 'api.github.com',
    });
  } catch (err) {
    throw new Error(`检查更新失败：${err.message}`);
  }
  if (res.status === 404) {
    return {
      configured: true, current: currentVersion, latest: null, hasUpdate: false, asset: null,
      note: `仓库 ${repo.owner}/${repo.repo} 还没有发布任何 Release。`,
    };
  }
  if (res.status === 403) {
    throw new Error('检查更新失败：GitHub API 限流（未登录每小时 60 次），请稍后再试。');
  }
  if (res.status !== 200) {
    throw new Error(`检查更新失败：GitHub 返回 ${res.status}`);
  }
  let release;
  try { release = JSON.parse(res.body.toString('utf8')); } catch (_) {
    throw new Error('检查更新失败：GitHub 返回内容无法解析');
  }
  const latest = release.tag_name || release.name || null;
  const assets = Array.isArray(release.assets) ? release.assets : [];
  const asset = pickAsset(assets, process.platform, process.arch);
  const hasUpdate = latest ? isNewer(latest, currentVersion) : false;
  lastCheck = { at: Date.now(), latest, hasUpdate, asset, assets };
  return {
    configured: true,
    current: currentVersion,
    latest,
    hasUpdate,
    asset: sanitizeAsset(asset),
    note: !latest
      ? '最新 Release 没有版本号。'
      : hasUpdate
        ? (asset ? `发现新版本 ${latest}，可下载 ${asset.name}（下载后校验 SHA256，需手动打开安装）。`
          : `发现新版本 ${latest}，但没有适合本机平台（${process.platform}/${process.arch}）的安装包。`)
        : `已是最新版本（${currentVersion}）。`,
  };
}

function expectedShaFromDigest(asset) {
  const digest = asset && asset.digest;
  if (typeof digest === 'string') {
    const m = digest.match(/^sha256:([a-fA-F0-9]{64})$/);
    if (m) return m[1].toLowerCase();
  }
  return null;
}

async function expectedShaFromSibling(asset, assets) {
  const siblings = assets.filter((a) => a && a.name && a.browser_download_url && (
    a.name === `${asset.name}.sha256`
    || /^sha256sums?(\.txt)?$/i.test(a.name)
    || a.name.toLowerCase() === 'checksums.txt'
  ));
  for (const sibling of siblings) {
    try {
      const res = await httpsGet(sibling.browser_download_url, {
        timeoutMs: 10000,
        maxBytes: 1024 * 1024,
        allowedHost: githubHostAllowed,
      });
      if (res.status !== 200) continue;
      const text = res.body.toString('utf8');
      const parse = libFn('update', 'parseSha256File');
      if (parse) {
        try {
          const parsed = parse(text, asset.name);
          if (typeof parsed === 'string' && /^[a-fA-F0-9]{64}$/.test(parsed)) return parsed.toLowerCase();
        } catch (_) {}
      }
      // 回退解析：找含文件名的行，或文件里唯一的哈希
      const lines = text.split(/\r?\n/);
      for (const line of lines) {
        const m = line.match(/([a-fA-F0-9]{64})/);
        if (m && line.includes(asset.name)) return m[1].toLowerCase();
      }
      const all = text.match(/[a-fA-F0-9]{64}/g) || [];
      if (all.length === 1) return all[0].toLowerCase();
    } catch (_) { /* 试下一个 */ }
  }
  return null;
}

function githubHostAllowed(hostname) {
  return hostname === 'github.com'
    || hostname === 'api.github.com'
    || hostname.endsWith('.githubusercontent.com');
}

async function downloadUpdate({ settings, currentVersion, updatesDir, emitLog }) {
  if (!settings || !settings.updateRepo || !settings.updateRepo.trim()) {
    throw new Error('未配置更新仓库（待配置），无法下载更新');
  }
  if (!lastCheck || Date.now() - lastCheck.at > 10 * 60 * 1000) {
    await checkUpdate({ settings, currentVersion });
  }
  if (!lastCheck || !lastCheck.hasUpdate) throw new Error('没有可用更新');
  const asset = lastCheck.asset;
  if (!asset || !asset.browser_download_url || !asset.name) {
    throw new Error('新版本没有适合本机平台的安装包');
  }
  const safeName = path.basename(asset.name);
  if (!safeName || safeName !== asset.name) throw new Error('安装包文件名不合法');

  let expected = expectedShaFromDigest(asset);
  if (!expected) expected = await expectedShaFromSibling(asset, lastCheck.assets || []);
  if (!expected) {
    throw new Error('该 Release 未提供 SHA256 校验信息（asset digest 或 .sha256 附件），已拒绝下载未经校验的安装包。');
  }

  fs.mkdirSync(updatesDir, { recursive: true });
  const partFile = path.join(updatesDir, `${safeName}.part`);
  const destFile = path.join(updatesDir, safeName);
  if (emitLog) emitLog('update', `开始下载 ${safeName} …`);
  let lastLoggedMb = -1;
  let downloaded;
  try {
    downloaded = await httpsDownloadToFile(asset.browser_download_url, partFile, {
      timeoutMs: 120000,
      allowedHost: githubHostAllowed,
      onProgress: (total) => {
        const mb = Math.floor(total / (1024 * 1024));
        if (emitLog && mb !== lastLoggedMb && mb % 10 === 0) {
          lastLoggedMb = mb;
          emitLog('update', `已下载 ${mb} MB …`);
        }
      },
    });
  } catch (err) {
    try { fs.unlinkSync(partFile); } catch (_) {}
    throw new Error(`下载更新失败：${err.message}`);
  }

  let verified = downloaded.sha256.toLowerCase() === expected;
  const verify = libFn('update', 'verifySha256');
  if (verify && downloaded.size <= 256 * 1024 * 1024) {
    try {
      verified = !!verify(fs.readFileSync(partFile), expected);
    } catch (_) { /* 保留本地比对结果 */ }
  }
  if (!verified) {
    try { fs.unlinkSync(partFile); } catch (_) {}
    throw new Error('SHA256 校验失败，下载文件已删除。请重新检查更新后再试；若反复失败，不要安装该包。');
  }
  fs.renameSync(partFile, destFile);
  if (emitLog) emitLog('update', `下载完成且 SHA256 校验通过：${destFile}（不会自动执行，请手动打开安装；自动安装待真机验证）`);
  return { ok: true, path: destFile, sha256: downloaded.sha256, version: lastCheck.latest };
}

module.exports = { checkUpdate, downloadUpdate };
