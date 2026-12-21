'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const { createStore, DEFAULT_UPDATE_REPO } = require('../src/main/store');

function makeStore(savedSettings) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'reelsstudio-store-'));
  if (savedSettings !== undefined) {
    fs.writeFileSync(path.join(dir, 'settings.json'), JSON.stringify(savedSettings), 'utf8');
  }
  return createStore({ userDataDir: dir, documentsDir: dir, safeStorage: null });
}

test('默认更新源已配置为 Maria 的公开仓库', () => {
  assert.equal(DEFAULT_UPDATE_REPO, 'NewEra-NewHumans/ReelsStudio-Automation-Tutorial');
  assert.equal(makeStore().getSettings().updateRepo, DEFAULT_UPDATE_REPO);
});

test('老用户已保存空值时回退到默认更新源', () => {
  for (const saved of [{ updateRepo: '' }, { updateRepo: '   ' }, { updateRepo: null }, {}]) {
    assert.equal(makeStore(saved).getSettings().updateRepo, DEFAULT_UPDATE_REPO, JSON.stringify(saved));
  }
});

test('已保存的自定义更新仓库不被默认覆盖', () => {
  const store = makeStore({ updateRepo: 'someone/other-repo' });
  assert.equal(store.getSettings().updateRepo, 'someone/other-repo');
});

test('保存时清空更新仓库 = 恢复默认更新源', () => {
  const store = makeStore({ updateRepo: 'someone/other-repo' });
  assert.equal(store.saveSettings({ updateRepo: '' }).updateRepo, DEFAULT_UPDATE_REPO);
  assert.equal(store.getSettings().updateRepo, DEFAULT_UPDATE_REPO);
});

test('保存自定义更新仓库正常生效', () => {
  const store = makeStore();
  assert.equal(store.saveSettings({ updateRepo: 'owner/repo' }).updateRepo, 'owner/repo');
});
