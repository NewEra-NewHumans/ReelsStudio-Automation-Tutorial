'use strict';

/**
 * 联网更新的纯逻辑：解析 GitHub 仓库、按平台/架构从 Release 附件里选包、
 * SHA256 校验与 .sha256 文件解析。不发网络请求（主进程负责下载）。
 */

const crypto = require('node:crypto');

/**
 * 解析更新源仓库。接受 'owner/repo'、完整 GitHub URL、
 * git@github.com:owner/repo.git。空字符串/空值返回 null（未配置），
 * 格式不对也返回 null（不抛错，设置页据此提示）。
 */
function parseRepo(input) {
  if (input === null || input === undefined) return null;
  let text = String(input).trim();
  if (!text) return null;

  text = text.replace(/^git@github\.com:/i, '');
  text = text.replace(/^https?:\/\/github\.com\//i, '');
  text = text.replace(/\.git$/i, '').replace(/\/+$/, '');

  const parts = text.split('/');
  if (parts.length !== 2) return null;
  const [owner, repo] = parts;
  // GitHub 用户名：字母数字与连字符，不以连字符开头/结尾，最长 39。
  if (!/^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$/.test(owner)) return null;
  if (!/^[A-Za-z0-9._-]+$/.test(repo) || repo === '.' || repo === '..') return null;
  return { owner, repo, slug: `${owner}/${repo}` };
}

const PLATFORM_ALIASES = {
  win32: 'win32', win: 'win32', windows: 'win32',
  darwin: 'darwin', mac: 'darwin', macos: 'darwin', osx: 'darwin',
  linux: 'linux',
};

const ARCH_ALIASES = {
  x64: 'x64', amd64: 'x64', x86_64: 'x64',
  arm64: 'arm64', aarch64: 'arm64',
  ia32: 'ia32', x86: 'ia32', i386: 'ia32',
  universal: 'universal',
};

// 各平台可接受的安装包扩展名及偏好分（越高越优先）。
const PLATFORM_EXTENSIONS = {
  win32: [['.exe', 50], ['.msi', 40], ['.zip', 20]],
  darwin: [['.dmg', 50], ['.pkg', 40], ['.zip', 20]],
  linux: [['.appimage', 50], ['.deb', 40], ['.rpm', 30], ['.tar.gz', 20], ['.tgz', 20]],
};

function detectPlatformToken(name) {
  const lower = name.toLowerCase();
  // 注意 darwin 里含 win，必须先判 darwin/mac。
  if (/(darwin|macos|mac|osx)/.test(lower)) return 'darwin';
  if (/(win32|windows|win|setup)/.test(lower)) return 'win32';
  if (/(linux|appimage|ubuntu|debian)/.test(lower)) return 'linux';
  return null;
}

function detectArchToken(name) {
  const lower = name.toLowerCase();
  if (/universal/.test(lower)) return 'universal';
  if (/(arm64|aarch64)/.test(lower)) return 'arm64';
  if (/(x64|amd64|x86_64)/.test(lower)) return 'x64';
  if (/(ia32|x86|i386)/.test(lower)) return 'ia32';
  return null;
}

/**
 * 从 Release 附件列表里挑当前平台/架构的安装包，挑不到返回 null。
 * assets 元素至少含 name（GitHub API 的 asset 对象可直接传）。
 * 校验文件（.sha256/.yml/.blockmap 等）与明显属于其它平台/架构的包会被排除；
 * 文件名没写平台/架构的包可作为兜底，但优先级低于明确匹配的。
 */
function pickAsset(assets, platform, arch) {
  if (!Array.isArray(assets)) return null;
  const targetPlatform = PLATFORM_ALIASES[String(platform || '').toLowerCase()];
  if (!targetPlatform) return null;
  const targetArch = ARCH_ALIASES[String(arch || '').toLowerCase()] || null;
  const extensions = PLATFORM_EXTENSIONS[targetPlatform];

  let best = null;
  let bestScore = -Infinity;
  for (const asset of assets) {
    const name = asset && typeof asset.name === 'string' ? asset.name : '';
    if (!name) continue;
    const lower = name.toLowerCase();

    const extEntry = extensions.find(([ext]) => lower.endsWith(ext));
    if (!extEntry) continue; // 非本平台安装包（含校验/元数据文件）

    const assetPlatform = detectPlatformToken(name);
    if (assetPlatform && assetPlatform !== targetPlatform) continue;

    const assetArch = detectArchToken(name);
    if (
      targetArch && assetArch && assetArch !== 'universal' && assetArch !== targetArch
    ) {
      continue;
    }

    let score = extEntry[1];
    if (assetPlatform === targetPlatform) score += 10;
    if (targetArch && assetArch === targetArch) score += 10;
    else if (assetArch === 'universal') score += 5;
    // 安装版优先于免安装/便携版。
    if (/setup|installer|install/.test(lower)) score += 3;
    if (/portable|免安装/.test(lower)) score -= 3;

    if (score > bestScore) {
      bestScore = score;
      best = asset;
    }
  }
  return best;
}

function sha256Hex(data) {
  const buffer = Buffer.isBuffer(data) ? data : Buffer.from(data);
  return crypto.createHash('sha256').update(buffer).digest('hex');
}

/**
 * 校验数据 SHA256 是否等于期望值。期望值可带 GitHub digest 的
 * 'sha256:' 前缀、大小写不限；格式不对返回 false（不抛错）。
 */
function verifySha256(data, expectedHex) {
  if (data === null || data === undefined) return false;
  const expected = String(expectedHex || '').trim().toLowerCase().replace(/^sha256:/, '');
  if (!/^[0-9a-f]{64}$/.test(expected)) return false;
  let actual;
  try {
    actual = sha256Hex(data);
  } catch {
    return false;
  }
  return crypto.timingSafeEqual(
    Buffer.from(actual, 'hex'),
    Buffer.from(expected, 'hex'),
  );
}

/**
 * 解析 .sha256 校验文件文本，返回指定文件名的期望哈希（小写 hex），
 * 找不到返回 null。支持常见写法：
 *   <hex>  filename / <hex> *filename / 只有一行 <hex>。
 * filename 可传完整路径，只比对文件名部分（两种分隔符都认）。
 */
function parseSha256File(text, filename) {
  if (typeof text !== 'string' || !text.trim()) return null;
  const wanted = filename
    ? String(filename).split(/[\\/]/).pop().toLowerCase()
    : null;

  const entries = [];
  for (const rawLine of text.split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line) continue;
    const match = line.match(/^([0-9a-fA-F]{64})(?:\s+\*?(.+))?$/);
    if (!match) continue;
    entries.push({
      hex: match[1].toLowerCase(),
      name: match[2] ? match[2].trim().split(/[\\/]/).pop().toLowerCase() : null,
    });
  }
  if (entries.length === 0) return null;
  if (!wanted) return entries[0].hex;

  const matched = entries.find((entry) => entry.name === wanted);
  if (matched) return matched.hex;
  // 文件里只有一行裸哈希（没写文件名）时就用它。
  if (entries.length === 1 && entries[0].name === null) return entries[0].hex;
  return null;
}

module.exports = {
  parseRepo,
  pickAsset,
  sha256Hex,
  verifySha256,
  parseSha256File,
};
