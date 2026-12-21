'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');

const { parseVersion, compareVersions, isNewer } = require('../src/lib/version');

test('版本比较：基本大小与相等', () => {
  assert.equal(compareVersions('1.0.0', '1.0.0'), 0);
  assert.equal(compareVersions('1.0.1', '1.0.0'), 1);
  assert.equal(compareVersions('1.0.0', '1.0.1'), -1);
  assert.equal(compareVersions('1.10.0', '1.9.9'), 1); // 按数字比，不是字符串
  assert.equal(compareVersions('2.0.0', '1.99.99'), 1);
  assert.equal(compareVersions('0.1.0', '0.0.9'), 1);
});

test('版本比较：容忍 v 前缀与缺省段', () => {
  assert.equal(compareVersions('v1.2.3', '1.2.3'), 0);
  assert.equal(compareVersions('V1.2', '1.2.0'), 0);
  assert.equal(compareVersions('1', '1.0.0'), 0);
  assert.equal(compareVersions('v0.2.0', 'v0.1.9'), 1);
  assert.equal(compareVersions(' 1.0.0 ', '1.0.0'), 0);
});

test('版本比较：预发布与构建元数据', () => {
  assert.equal(compareVersions('1.0.0', '1.0.0-beta'), 1); // 正式版 > 预发布
  assert.equal(compareVersions('1.0.0-beta', '1.0.0'), -1);
  assert.equal(compareVersions('1.0.0-alpha', '1.0.0-beta'), -1);
  assert.equal(compareVersions('1.0.0-beta.2', '1.0.0-beta.11'), -1);
  assert.equal(compareVersions('1.0.0-beta', '1.0.0-beta.1'), -1);
  assert.equal(compareVersions('1.0.0-1', '1.0.0-alpha'), -1); // 数字段 < 文字段
  assert.equal(compareVersions('1.0.0+build.5', '1.0.0'), 0); // 构建元数据忽略
});

test('isNewer：有新版才 true，非法版本 false 不抛错', () => {
  assert.equal(isNewer('v0.2.0', '0.1.0'), true);
  assert.equal(isNewer('0.1.0', '0.1.0'), false);
  assert.equal(isNewer('0.1.0', '0.2.0'), false);
  assert.equal(isNewer('不是版本', '0.1.0'), false);
  assert.equal(isNewer('1.0.0', ''), false);
  assert.equal(isNewer(null, undefined), false);
});

test('parseVersion 与非法版本', () => {
  assert.deepEqual(parseVersion('v1.2.3-beta.1'), {
    major: 1, minor: 2, patch: 3, prerelease: ['beta', '1'],
  });
  for (const bad of ['', 'v', 'a.b.c', '1.2.3.4', '1..2', '1.0.0-', null, 123]) {
    assert.equal(parseVersion(bad), null, JSON.stringify(bad));
  }
  assert.throws(() => compareVersions('x', '1.0.0'), TypeError);
});
