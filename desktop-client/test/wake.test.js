'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');

const { parseWakeId } = require('../src/lib/wake');

test('唤醒语解析：标准形式', () => {
  assert.equal(parseWakeId('处理服务器任务 #123'), 123);
  assert.equal(parseWakeId('处理服务器任务#123'), 123);
  assert.equal(parseWakeId('处理服务器任务 123'), 123);
  assert.equal(parseWakeId('请处理服务器任务 #42，谢谢'), 42);
  assert.equal(parseWakeId('任务 #7'), 7);
});

test('唤醒语解析：纯数字与 #数字', () => {
  assert.equal(parseWakeId('123'), 123);
  assert.equal(parseWakeId('#123'), 123);
  assert.equal(parseWakeId('  #123  '), 123);
  assert.equal(parseWakeId('１２３'), 123); // 全角数字
  assert.equal(parseWakeId('＃45'), 45); // 全角井号
  assert.equal(parseWakeId(88), 88);
});

test('唤醒语解析：非法输入返回 null', () => {
  const illegal = [
    '', '   ', 'hello', '处理服务器任务', '处理服务器任务 #', '任务',
    '#abc', 'abc123', '12a', '#12a', '-5', '1.5', '#0', '0',
    '处理服务器任务 #0', null, undefined, {}, [], NaN, 0, -3, 1.5,
    '99999999999999999999999', // 超出安全整数
  ];
  for (const input of illegal) {
    assert.equal(parseWakeId(input), null, JSON.stringify(input));
  }
});

test('唤醒语解析：多编号取第一个', () => {
  assert.equal(parseWakeId('处理服务器任务 #1 和 #2'), 1);
});
