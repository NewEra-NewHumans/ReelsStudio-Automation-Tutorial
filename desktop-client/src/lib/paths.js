'use strict';

/**
 * 路径穿越防护（纯词法判断，不碰文件系统）。
 * 同时认 POSIX（/）与 Windows（\、盘符、UNC）写法，
 * 这样在任一平台上校验另一平台风格的路径也不会漏。
 * 符号链接指向界外的情况由调用方先 realpath 再传入。
 */

function isWindowsStyle(p) {
  return /^[A-Za-z]:/.test(p) || p.includes('\\');
}

/**
 * 把路径词法归一成 { absolute, root, segments }：
 * - 分隔符统一按 / 切分（\ 也算分隔符）；
 * - '.' 段丢弃，'..' 段回退一层（绝对路径回退到根为止，
 *   相对路径保留开头的 ..）；
 * - root 形如 '/'、'C:/'、'//server/share/' 或 ''（相对路径）。
 */
function normalizePath(p) {
  const text = String(p).replace(/\\/g, '/');
  let root = '';
  let rest = text;

  const drive = text.match(/^([A-Za-z]:)(\/?)/);
  const unc = text.match(/^\/\/([^/]+)\/([^/]+)(\/?)/);
  if (drive) {
    root = `${drive[1].toUpperCase()}/`;
    rest = text.slice(drive[0].length);
  } else if (unc) {
    root = `//${unc[1]}/${unc[2]}/`;
    rest = text.slice(unc[0].length);
  } else if (text.startsWith('/')) {
    root = '/';
    rest = text.replace(/^\/+/, '');
  }

  const absolute = root !== '';
  const segments = [];
  for (const segment of rest.split('/')) {
    if (segment === '' || segment === '.') continue;
    if (segment === '..') {
      if (segments.length > 0 && segments[segments.length - 1] !== '..') {
        segments.pop();
      } else if (!absolute) {
        segments.push('..');
      }
      continue;
    }
    segments.push(segment);
  }
  return { absolute, root, segments };
}

function toComparable(normalized, caseInsensitive) {
  const joined = normalized.root + normalized.segments.join('/');
  return caseInsensitive ? joined.toLowerCase() : joined;
}

/**
 * child 是否位于 parent 之内（含 child 与 parent 相同——
 * 打开输出目录本身也应放行）。
 * 任一为空/非字符串、或一绝对一相对，返回 false。
 */
function isPathInside(child, parent) {
  if (typeof child !== 'string' || typeof parent !== 'string') return false;
  if (!child.trim() || !parent.trim()) return false;
  if (child.includes('\0') || parent.includes('\0')) return false;

  const childNorm = normalizePath(child);
  const parentNorm = normalizePath(parent);
  if (childNorm.absolute !== parentNorm.absolute) return false;

  // Windows 风格路径大小写不敏感；纯 POSIX 路径保持敏感。
  const caseInsensitive = isWindowsStyle(child) || isWindowsStyle(parent);
  const childText = toComparable(childNorm, caseInsensitive);
  const parentText = toComparable(parentNorm, caseInsensitive);

  if (childText === parentText) return true;
  const prefix = parentText.endsWith('/') ? parentText : `${parentText}/`;
  return childText.startsWith(prefix);
}

/**
 * 把 name 安全拼到 base 之下，返回拼接后的路径字符串
 * （分隔符跟随 base 的写法：base 含 \ 用 \，否则用 /）。
 * name 是绝对路径（/、C:\、\\UNC）、含 .. 段、为空或含 NUL 时抛 Error。
 * name 可以带子目录，如 'sub/file.txt'。
 */
function safeJoin(base, name) {
  if (typeof base !== 'string' || !base.trim()) {
    throw new Error('基础目录不能为空');
  }
  if (typeof name !== 'string' || !name.trim()) {
    throw new Error('文件名不能为空');
  }
  if (base.includes('\0') || name.includes('\0')) {
    throw new Error('路径不安全：包含非法字符');
  }
  const trimmedName = name.trim();
  if (
    trimmedName.startsWith('/')
    || trimmedName.startsWith('\\')
    || /^[A-Za-z]:/.test(trimmedName)
  ) {
    throw new Error(`路径不安全：不接受绝对路径「${name}」`);
  }
  const segments = trimmedName.split(/[\\/]+/).filter((s) => s !== '' && s !== '.');
  if (segments.some((s) => s === '..')) {
    throw new Error(`路径不安全：不接受 .. 穿越「${name}」`);
  }

  const separator = base.includes('\\') ? '\\' : '/';
  const cleanBase = base.replace(/[\\/]+$/, '');
  const result = segments.length === 0
    ? cleanBase
    : cleanBase + separator + segments.join(separator);

  if (!isPathInside(result, base)) {
    throw new Error(`路径不安全：「${name}」超出了目标目录`);
  }
  return result;
}

module.exports = { isPathInside, safeJoin };
