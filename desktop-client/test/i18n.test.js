'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const I18N = require('../src/renderer/i18n');
const { createStore } = require('../src/main/store');

const root = path.join(__dirname, '..');

test('三语词典 key 齐全一致且文案非空', () => {
  assert.deepEqual(I18N.LANGS, ['zh', 'en', 'fil']);
  const zhKeys = Object.keys(I18N.DICTS.zh).sort();
  assert.ok(zhKeys.length > 150, `词典 key 太少: ${zhKeys.length}`);
  for (const lang of I18N.LANGS) {
    assert.deepEqual(Object.keys(I18N.DICTS[lang]).sort(), zhKeys, `${lang} key 与 zh 不一致`);
    for (const key of zhKeys) {
      assert.equal(typeof I18N.DICTS[lang][key], 'string', `${lang}.${key} 不是字符串`);
      assert.ok(I18N.DICTS[lang][key].trim().length > 0, `${lang}.${key} 为空`);
    }
  }
});

test('三语占位符 {var} 一致', () => {
  const vars = (s) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
  for (const key of Object.keys(I18N.DICTS.zh)) {
    assert.deepEqual(vars(I18N.DICTS.en[key]), vars(I18N.DICTS.zh[key]), `en.${key} 占位符不一致`);
    assert.deepEqual(vars(I18N.DICTS.fil[key]), vars(I18N.DICTS.zh[key]), `fil.${key} 占位符不一致`);
  }
});

test('t() 按当前语言取词并插值，非法语言回退中文', () => {
  I18N.setLang('en');
  assert.equal(I18N.t('nav.home'), 'Home');
  assert.equal(I18N.t('log.count', { n: 3 }), '3 lines');
  I18N.setLang('fil');
  assert.equal(I18N.t('nav.settings'), 'Settings');
  assert.match(I18N.t('task.doneToast', { id: 7 }), /#7/);
  assert.equal(I18N.setLang('xx'), 'zh');
  assert.equal(I18N.t('nav.home'), '首页');
  assert.equal(I18N.normalize(undefined), 'zh');
  assert.equal(I18N.t('不存在的.key'), '不存在的.key');
});

test('index.html 的 data-i18n* key 都在词典里，且引入 i18n.js 与语言选择器', () => {
  const html = fs.readFileSync(path.join(root, 'src/renderer/index.html'), 'utf8');
  const keys = [...html.matchAll(/data-i18n(?:-html|-placeholder|-aria)?="([^"]+)"/g)].map((m) => m[1]);
  assert.ok(keys.length > 100, `静态文案挂载太少: ${keys.length}`);
  for (const key of keys) assert.ok(key in I18N.DICTS.zh, `index.html key 不在词典: ${key}`);
  assert.ok(html.includes('<script src="i18n.js"></script>'));
  assert.ok(html.indexOf('i18n.js') < html.indexOf('app.js'), 'i18n.js 必须先于 app.js 加载');
  assert.ok(html.includes('id="settingLanguage"'));
  for (const v of ['zh', 'en', 'fil']) assert.ok(html.includes(`<option value="${v}">`), `缺语言选项 ${v}`);
});

test('app.js 动态文案 t() 的 key 都在词典里', () => {
  const js = fs.readFileSync(path.join(root, 'src/renderer/app.js'), 'utf8');
  const keys = [...js.matchAll(/\bt\('([^']+)'/g)].map((m) => m[1]);
  assert.ok(keys.length > 80, `动态文案 t() 太少: ${keys.length}`);
  for (const key of keys) assert.ok(key in I18N.DICTS.zh, `app.js key 不在词典: ${key}`);
});

function makeStore(savedSettings) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'reelsstudio-i18n-'));
  if (savedSettings !== undefined) {
    fs.writeFileSync(path.join(dir, 'settings.json'), JSON.stringify(savedSettings), 'utf8');
  }
  return { dir, store: createStore({ userDataDir: dir, documentsDir: dir, safeStorage: null }) };
}

test('store language 默认中文、合法值持久化、非法值拒绝/回退', () => {
  assert.equal(makeStore().store.getSettings().language, 'zh');
  assert.equal(makeStore({ language: 'fil' }).store.getSettings().language, 'fil');
  assert.equal(makeStore({ language: 'xx' }).store.getSettings().language, 'zh');
  assert.equal(makeStore({ language: 42 }).store.getSettings().language, 'zh');

  const { dir, store } = makeStore();
  assert.equal(store.saveSettings({ language: 'en' }).language, 'en');
  // 重启（新 store 读同一目录）后保留
  const reopened = createStore({ userDataDir: dir, documentsDir: dir, safeStorage: null });
  assert.equal(reopened.getSettings().language, 'en');
  assert.throws(() => store.saveSettings({ language: 'fr' }), /zh \/ en \/ fil/);
  assert.equal(store.getSettings().language, 'en', '非法保存不应改掉已存语言');
});

test('app.js 不得声明 const api（与 contextBridge 的 window.api 全局冲突会整脚本 SyntaxError）', () => {
  const js = fs.readFileSync(path.join(root, 'src/renderer/app.js'), 'utf8');
  assert.ok(!/^\s*const api\s*=/m.test(js));
  assert.ok(!/^\s*const I18N\s*=/m.test(js));
  assert.ok(js.includes('const desktopApi = window.api'));
});
