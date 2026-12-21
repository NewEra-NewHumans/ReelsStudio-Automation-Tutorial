'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');

const { isPathInside, safeJoin } = require('../src/lib/paths');

test('isPathInside：正常包含与相同目录', () => {
  assert.equal(isPathInside('/home/user/out/a.mp3', '/home/user/out'), true);
  assert.equal(isPathInside('/home/user/out/sub/a.mp3', '/home/user/out/'), true);
  assert.equal(isPathInside('/home/user/out', '/home/user/out'), true);
  assert.equal(isPathInside('/anything', '/'), true);
  assert.equal(isPathInside('out/a.mp3', 'out'), true);
});

test('isPathInside：前缀相似但不在界内', () => {
  assert.equal(isPathInside('/home/user/output/a.mp3', '/home/user/out'), false);
  assert.equal(isPathInside('/home/user/outside', '/home/user/out'), false);
  assert.equal(isPathInside('/etc/passwd', '/home/user/out'), false);
});

test('isPathInside：.. 穿越被识破', () => {
  assert.equal(isPathInside('/home/user/out/../secret.txt', '/home/user/out'), false);
  assert.equal(isPathInside('/home/user/out/../../etc/passwd', '/home/user/out'), false);
  assert.equal(isPathInside('/home/user/out/sub/../a.mp3', '/home/user/out'), true);
  assert.equal(isPathInside('../out/a.mp3', 'out'), false);
});

test('isPathInside：Windows 路径（反斜杠/盘符/大小写）', () => {
  assert.equal(isPathInside('C:\\Users\\Maria\\out\\a.mp3', 'C:\\Users\\Maria\\out'), true);
  assert.equal(isPathInside('C:\\Users\\Maria\\out\\..\\secret.txt', 'C:\\Users\\Maria\\out'), false);
  assert.equal(isPathInside('c:\\users\\maria\\OUT\\a.mp3', 'C:\\Users\\Maria\\out'), true);
  assert.equal(isPathInside('C:/Users/Maria/out/a.mp3', 'C:\\Users\\Maria\\out'), true);
  assert.equal(isPathInside('D:\\out\\a.mp3', 'C:\\out'), false);
  assert.equal(
    isPathInside('\\\\server\\share\\out\\a.mp3', '\\\\server\\share\\out'),
    true,
  );
  assert.equal(
    isPathInside('\\\\server\\share\\out\\..\\secret', '\\\\server\\share\\out'),
    false,
  );
});

test('isPathInside：空值/类型不对/一绝对一相对', () => {
  assert.equal(isPathInside('', '/out'), false);
  assert.equal(isPathInside('/out/a', ''), false);
  assert.equal(isPathInside(null, '/out'), false);
  assert.equal(isPathInside('/out/a', undefined), false);
  assert.equal(isPathInside('relative/a', '/absolute'), false);
  assert.equal(isPathInside('/absolute/a', 'relative'), false);
});

test('safeJoin：正常拼接（分隔符跟随 base）', () => {
  assert.equal(safeJoin('/home/user/out', 'a.mp3'), '/home/user/out/a.mp3');
  assert.equal(safeJoin('/home/user/out/', 'sub/a.mp3'), '/home/user/out/sub/a.mp3');
  assert.equal(safeJoin('C:\\Users\\Maria\\out', 'a.mp3'), 'C:\\Users\\Maria\\out\\a.mp3');
  assert.equal(safeJoin('C:\\out', 'sub\\a.mp3'), 'C:\\out\\sub\\a.mp3');
  assert.equal(safeJoin('/out', './a.mp3'), '/out/a.mp3');
});

test('safeJoin：拒绝穿越与绝对路径', () => {
  const base = '/home/user/out';
  for (const bad of [
    '../secret.txt', 'sub/../../secret.txt', '..\\secret.txt',
    '/etc/passwd', '\\windows\\system32', 'C:\\secret.txt', 'C:/secret.txt',
    '\\\\server\\share\\secret', '', '   ', null, undefined,
  ]) {
    assert.throws(() => safeJoin(base, bad), Error, JSON.stringify(bad));
  }
  assert.throws(() => safeJoin('', 'a.mp3'), Error);
});
