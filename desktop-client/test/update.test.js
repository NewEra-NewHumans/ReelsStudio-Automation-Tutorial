'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');

const {
  parseRepo,
  pickAsset,
  sha256Hex,
  verifySha256,
  parseSha256File,
} = require('../src/lib/update');

test('parseRepo：owner/repo 与各种 URL 写法', () => {
  assert.deepEqual(parseRepo('NewEra-NewHumans/reelsstudio-desktop'), {
    owner: 'NewEra-NewHumans',
    repo: 'reelsstudio-desktop',
    slug: 'NewEra-NewHumans/reelsstudio-desktop',
  });
  assert.equal(
    parseRepo('https://github.com/owner/repo').slug,
    'owner/repo',
  );
  assert.equal(parseRepo('https://github.com/owner/repo.git').slug, 'owner/repo');
  assert.equal(parseRepo('git@github.com:owner/repo.git').slug, 'owner/repo');
  assert.equal(parseRepo('  owner/repo  ').slug, 'owner/repo');
});

test('parseRepo：空与非法返回 null', () => {
  for (const bad of [
    '', '   ', null, undefined, 'onlyowner', 'a/b/c', '/repo', 'owner/',
    '-owner/repo', 'owner-/repo', 'own er/repo', 'owner/re po',
    'https://example.com/owner/repo/extra',
  ]) {
    assert.equal(parseRepo(bad), null, JSON.stringify(bad));
  }
});

const RELEASE_ASSETS = [
  { name: 'ReelsStudio-0.1.0-win-x64-Setup.exe' },
  { name: 'ReelsStudio-0.1.0-win-arm64-Setup.exe' },
  { name: 'ReelsStudio-0.1.0-win-x64-portable.zip' },
  { name: 'ReelsStudio-0.1.0-mac-arm64.dmg' },
  { name: 'ReelsStudio-0.1.0-mac-x64.dmg' },
  { name: 'ReelsStudio-0.1.0-mac-universal.zip' },
  { name: 'ReelsStudio-0.1.0-linux-x64.AppImage' },
  { name: 'ReelsStudio-0.1.0-linux-arm64.deb' },
  { name: 'SHA256SUMS.txt' },
  { name: 'latest.yml' },
  { name: 'ReelsStudio-0.1.0-win-x64-Setup.exe.blockmap' },
];

test('pickAsset：按平台/架构选包', () => {
  assert.equal(
    pickAsset(RELEASE_ASSETS, 'win32', 'x64').name,
    'ReelsStudio-0.1.0-win-x64-Setup.exe',
  );
  assert.equal(
    pickAsset(RELEASE_ASSETS, 'win32', 'arm64').name,
    'ReelsStudio-0.1.0-win-arm64-Setup.exe',
  );
  assert.equal(
    pickAsset(RELEASE_ASSETS, 'darwin', 'arm64').name,
    'ReelsStudio-0.1.0-mac-arm64.dmg',
  );
  assert.equal(
    pickAsset(RELEASE_ASSETS, 'darwin', 'x64').name,
    'ReelsStudio-0.1.0-mac-x64.dmg',
  );
  assert.equal(
    pickAsset(RELEASE_ASSETS, 'linux', 'x64').name,
    'ReelsStudio-0.1.0-linux-x64.AppImage',
  );
  assert.equal(
    pickAsset(RELEASE_ASSETS, 'linux', 'arm64').name,
    'ReelsStudio-0.1.0-linux-arm64.deb',
  );
});

test('pickAsset：别名、兜底与挑不到', () => {
  assert.equal(pickAsset(RELEASE_ASSETS, 'windows', 'amd64').name.includes('win-x64'), true);
  assert.equal(pickAsset(RELEASE_ASSETS, 'macos', 'aarch64').name.includes('mac-arm64'), true);
  // 只有 universal mac 包时也能选。
  assert.equal(
    pickAsset([{ name: 'App-mac-universal.zip' }], 'darwin', 'arm64').name,
    'App-mac-universal.zip',
  );
  // 没写平台/架构的 exe 可兜底给 Windows。
  assert.equal(pickAsset([{ name: 'App-Setup.exe' }], 'win32', 'x64').name, 'App-Setup.exe');
  // darwin 文件名含 win，不能误选给 Windows。
  assert.equal(pickAsset([{ name: 'App-darwin-arm64.zip' }], 'win32', 'arm64'), null);
  // 只有校验文件/其它平台包时挑不到。
  assert.equal(pickAsset([{ name: 'latest.yml' }, { name: 'a.sha256' }], 'win32', 'x64'), null);
  assert.equal(pickAsset([], 'win32', 'x64'), null);
  assert.equal(pickAsset(null, 'win32', 'x64'), null);
  assert.equal(pickAsset(RELEASE_ASSETS, 'plan9', 'x64'), null);
});

test('SHA256 校验：正确/错误/前缀/大小写', () => {
  const data = Buffer.from('hello reelsstudio', 'utf8');
  const expected = crypto.createHash('sha256').update(data).digest('hex');
  assert.equal(sha256Hex(data), expected);
  assert.equal(verifySha256(data, expected), true);
  assert.equal(verifySha256(data, expected.toUpperCase()), true);
  assert.equal(verifySha256(data, `sha256:${expected}`), true); // GitHub digest 写法
  assert.equal(verifySha256(Buffer.from('tampered'), expected), false);
  assert.equal(verifySha256(data, 'not-a-hash'), false);
  assert.equal(verifySha256(data, ''), false);
  assert.equal(verifySha256(null, expected), false);
});

test('parseSha256File：多行/星号/裸哈希/找不到', () => {
  const hexA = 'a'.repeat(64);
  const hexB = 'b'.repeat(64);
  const text = [
    `${hexA}  ReelsStudio-win-x64-Setup.exe`,
    `${hexB} *ReelsStudio-mac-arm64.dmg`,
    '',
  ].join('\n');
  assert.equal(parseSha256File(text, 'ReelsStudio-win-x64-Setup.exe'), hexA);
  assert.equal(parseSha256File(text, 'ReelsStudio-mac-arm64.dmg'), hexB);
  // 传完整路径也按文件名比对。
  assert.equal(
    parseSha256File(text, 'C:\\Users\\Maria\\Downloads\\ReelsStudio-win-x64-Setup.exe'),
    hexA,
  );
  assert.equal(parseSha256File(text, '不存在的包.exe'), null);
  assert.equal(parseSha256File(text), hexA); // 不指定文件名取第一条
  assert.equal(parseSha256File(`${hexA}\n`, '随便什么.exe'), hexA); // 单行裸哈希
  assert.equal(parseSha256File('', 'a.exe'), null);
  assert.equal(parseSha256File('没有哈希的文本', 'a.exe'), null);
  assert.equal(parseSha256File(null, 'a.exe'), null);
});
