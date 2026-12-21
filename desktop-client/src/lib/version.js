'use strict';

/**
 * semver 版本比较：容忍 v 前缀、缺省的 minor/patch、预发布与构建元数据。
 * 例：v1.2.3、1.2、1.0.0-beta.1、v2.0.0+build.5。
 */

/** 解析版本串；无法解析返回 null。 */
function parseVersion(version) {
  if (typeof version !== 'string') return null;
  const text = version.trim().replace(/^[vV]/, '');
  if (!text) return null;

  const [coreAndPre] = text.split('+', 1); // 构建元数据不参与比较
  const dashIndex = coreAndPre.indexOf('-');
  const core = dashIndex === -1 ? coreAndPre : coreAndPre.slice(0, dashIndex);
  const prereleaseText = dashIndex === -1 ? '' : coreAndPre.slice(dashIndex + 1);

  const coreParts = core.split('.');
  if (coreParts.length > 3) return null;
  const numbers = [];
  for (const part of coreParts) {
    if (!/^\d+$/.test(part)) return null;
    numbers.push(Number(part));
  }
  while (numbers.length < 3) numbers.push(0);

  let prerelease = [];
  if (dashIndex !== -1) {
    if (!prereleaseText) return null;
    prerelease = prereleaseText.split('.');
    if (prerelease.some((part) => !/^[0-9A-Za-z-]+$/.test(part))) return null;
  }

  return {
    major: numbers[0],
    minor: numbers[1],
    patch: numbers[2],
    prerelease,
  };
}

function comparePrerelease(a, b) {
  // 正式版 > 预发布版（1.0.0 > 1.0.0-beta）。
  if (a.length === 0 && b.length === 0) return 0;
  if (a.length === 0) return 1;
  if (b.length === 0) return -1;
  const length = Math.max(a.length, b.length);
  for (let i = 0; i < length; i += 1) {
    if (i >= a.length) return -1; // 前缀相同、段数少者小
    if (i >= b.length) return 1;
    const left = a[i];
    const right = b[i];
    if (left === right) continue;
    const leftNumeric = /^\d+$/.test(left);
    const rightNumeric = /^\d+$/.test(right);
    if (leftNumeric && rightNumeric) {
      return Number(left) < Number(right) ? -1 : 1;
    }
    if (leftNumeric) return -1; // 数字段 < 文字段
    if (rightNumeric) return 1;
    return left < right ? -1 : 1;
  }
  return 0;
}

/**
 * 比较两个版本：a<b 返回 -1，相等 0，a>b 返回 1。
 * 任一版本无法解析时抛 TypeError（调用方想容错可用 isNewer）。
 */
function compareVersions(a, b) {
  const parsedA = parseVersion(a);
  const parsedB = parseVersion(b);
  if (!parsedA || !parsedB) {
    throw new TypeError(`无法解析版本号：${String(a)} / ${String(b)}`);
  }
  for (const key of ['major', 'minor', 'patch']) {
    if (parsedA[key] !== parsedB[key]) return parsedA[key] < parsedB[key] ? -1 : 1;
  }
  return comparePrerelease(parsedA.prerelease, parsedB.prerelease);
}

/** latest 是否比 current 新；任一无法解析返回 false（不误报更新）。 */
function isNewer(latest, current) {
  try {
    return compareVersions(latest, current) > 0;
  } catch {
    return false;
  }
}

module.exports = { parseVersion, compareVersions, isNewer };
