'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');

const { isValidTokenFormat, createTokenStore } = require('../src/lib/token');

// 合成假令牌，仅测试用，不是真实密钥。
const FAKE_TOKEN = 'mh_agent_test1234ABCD';

test('令牌格式校验', () => {
  assert.equal(isValidTokenFormat(FAKE_TOKEN), true);
  assert.equal(isValidTokenFormat('mh_agent_a1b2c3d4'), true);
  assert.equal(isValidTokenFormat('mh_agent_with-dash_and.dot123'), true);
  assert.equal(isValidTokenFormat(`  ${FAKE_TOKEN}  `), true); // 粘贴带空白

  const invalid = [
    '', 'mh_agent_', 'mh_agent_short', 'agent_test1234ABCD',
    'MH_AGENT_test1234ABCD', 'mh_agent_has space1234',
    'mh_agent_has/slash1234', null, undefined, 123, {},
    `mh_agent_${'a'.repeat(600)}`,
  ];
  for (const input of invalid) {
    assert.equal(isValidTokenFormat(input), false, JSON.stringify(input));
  }
});

/** 假加密：简单反转+前缀，验证存储接口不落明文。 */
function makeFakeStore() {
  let stored = null;
  const store = createTokenStore({
    encrypt: (plain) => Buffer.from(`cipher:${[...plain].reverse().join('')}`, 'utf8'),
    decrypt: (cipher) => {
      const text = Buffer.from(cipher).toString('utf8');
      if (!text.startsWith('cipher:')) throw new Error('解不开');
      return [...text.slice('cipher:'.length)].reverse().join('');
    },
    readFile: async () => stored,
    writeFile: async (data) => { stored = data; },
    removeFile: async () => { stored = null; },
  });
  return { store, getStored: () => stored };
}

test('令牌存储：保存/读取/清除全流程，落盘不是明文', async () => {
  const { store, getStored } = makeFakeStore();
  assert.equal(await store.load(), null);
  assert.equal(await store.has(), false);

  await store.save(FAKE_TOKEN);
  assert.ok(Buffer.isBuffer(getStored()));
  assert.ok(!getStored().toString('utf8').includes(FAKE_TOKEN), '不许明文落盘');
  assert.equal(await store.load(), FAKE_TOKEN);
  assert.equal(await store.has(), true);

  await store.clear();
  assert.equal(await store.load(), null);
  assert.equal(await store.has(), false);
  await store.clear(); // 重复清除不报错
});

test('令牌存储：格式不对拒绝保存', async () => {
  const { store, getStored } = makeFakeStore();
  await assert.rejects(() => store.save('不是令牌'), /mh_agent_/);
  await assert.rejects(() => store.save(''), Error);
  assert.equal(getStored(), null);
});

test('令牌存储：文件不存在/密文损坏按未绑定处理', async () => {
  const enoent = () => {
    const err = new Error('no such file');
    err.code = 'ENOENT';
    throw err;
  };
  const missing = createTokenStore({
    encrypt: (p) => p,
    decrypt: (c) => c,
    readFile: enoent,
    writeFile: () => {},
    removeFile: enoent,
  });
  assert.equal(await missing.load(), null);
  await missing.clear(); // ENOENT 不抛

  const corrupted = createTokenStore({
    encrypt: (p) => p,
    decrypt: () => { throw new Error('bad cipher'); },
    readFile: () => Buffer.from('garbage'),
    writeFile: () => {},
    removeFile: () => {},
  });
  assert.equal(await corrupted.load(), null);
  assert.equal(await corrupted.has(), false);
});

test('令牌存储：缺依赖函数创建时就报错，其它 IO 错误不吞', async () => {
  assert.throws(() => createTokenStore({}), TypeError);
  assert.throws(() => createTokenStore(), TypeError);

  const ioError = createTokenStore({
    encrypt: (p) => p,
    decrypt: (c) => c,
    readFile: () => { throw new Error('磁盘坏了'); },
    writeFile: () => {},
    removeFile: () => {},
  });
  await assert.rejects(() => ioError.load(), /磁盘坏了/);
});
