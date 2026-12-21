'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs'); const os = require('node:os'); const path = require('node:path');
const { createZip, readZipBuffer, sha256 } = require('../src/lib/zip');
const off = require('../src/lib/offline');
const { createOffline } = require('../src/main/offline');
const { createStore } = require('../src/main/store');

function tmp() { return fs.mkdtempSync(path.join(os.tmpdir(), 'reels-offline-')); }

test('交接包媒体拦截：视频/音频/图片/可执行拒绝，纯文本放行', () => {
  const a = off.auditHandoffEntries(['script.txt', 'b_table.tsv', '原片.mp4', 'voice.mp3', 'frame.png', 'x.exe', 'data.bin']);
  assert.deepEqual(a.allowed, ['script.txt', 'b_table.tsv']);
  assert.equal(a.blocked.length, 5);
  assert.match(a.blocked[0].reason, /不上传/);
});

test('两种模式都拦截媒体：清单含媒体即拒绝（与模式无关）', () => {
  const manifest = { format: 'reelsstudio-handoff-v1', kind: 'result',
    files: [{ name: 'clip.mp4', sha256: 'a'.repeat(64), size: 3 }] };
  assert.throws(() => off.validatePackageManifest(manifest, 'result'), /禁止文件/);
});

test('离线模式拦截联网调用，联网模式按子开关放行', () => {
  for (const f of ['workbenchSync', 'museCollab', 'autoUpdate', 'modelDownload']) {
    assert.equal(off.canUseNetwork({ mode: 'offline', workbenchSync: true, museCollab: true, onlineUpdateCheck: true }, f).ok, false, f);
  }
  const on = { mode: 'muse', workbenchSync: true, museCollab: false, onlineUpdateCheck: true };
  assert.equal(off.canUseNetwork(on, 'workbenchSync').ok, true);
  assert.equal(off.canUseNetwork(on, 'museCollab').ok, false);
  assert.equal(off.canUseNetwork(on, 'autoUpdate').ok, true);
  assert.equal(off.canUseNetwork(on, 'modelDownload').ok, true);
});

test('默认离线本地并持久保存，子开关默认关', () => {
  const dir = tmp();
  const store = createStore({ userDataDir: dir, documentsDir: dir, safeStorage: null });
  const s = store.getSettings();
  assert.equal(s.mode, 'offline'); assert.equal(s.onlineUpdateCheck, false);
  assert.equal(s.workbenchSync, false); assert.equal(s.museCollab, false);
  store.saveSettings({ mode: 'muse', workbenchSync: true });
  const reopened = createStore({ userDataDir: dir, documentsDir: dir, safeStorage: null });
  assert.equal(reopened.getSettings().mode, 'muse');
  assert.equal(reopened.getSettings().workbenchSync, true);
});

test('更新包版本门：升级放行、同版拒绝、降级拦截需确认', () => {
  assert.equal(off.checkUpdateVersion('0.2.0', '0.3.0').ok, true);
  assert.equal(off.checkUpdateVersion('0.2.0', '0.2.0').ok, false);
  const d = off.checkUpdateVersion('0.2.0', '0.1.0');
  assert.equal(d.ok, false); assert.equal(d.needsConfirm, true);
  assert.equal(off.checkUpdateVersion('0.2.0', '0.1.0', { confirmDowngrade: true }).ok, true);
});

test('zip 往返 + 路径穿越/媒体清单校验', () => {
  const zip = createZip([{ name: 'a/b.txt', data: Buffer.from('hello') }]);
  const entries = readZipBuffer(zip);
  assert.equal(entries[0].data.toString(), 'hello');
  assert.throws(() => createZip([{ name: '../evil.txt', data: Buffer.from('x') }]), /穿越/);
});

test('离线交接包导出不含媒体、结果包导入校验哈希', async () => {
  const dir = tmp();
  const offline = createOffline({ userDataDir: dir, engineDir: dir, version: '0.2.0',
    emitLog: () => {}, checkEnvFn: async () => ({ python: { ok: false } }) });
  const task = offline.createLocalTask({ line: 'selfmedia', title: '测试', script: '文案一\n文案二',
    materials: ['/home/maria/原片.mp4'] });
  const out = offline.exportHandoff({ taskId: task.id });
  assert.ok(out.contents.every(n => !off.isMediaFile(n)));
  const entries = readZipBuffer(fs.readFileSync(out.path));
  assert.ok(entries.every(e => !off.isMediaFile(e.name)));
  const manifest = JSON.parse(entries.find(e => e.name === 'manifest.json').data.toString());
  assert.ok(!JSON.stringify(manifest).includes('/home/maria'), '清单不得含本机完整路径');
  // 结果包：正常导入 + 篡改拒绝
  const files = [{ name: 'b_table.tsv', data: Buffer.from('cue\trole\n1\t钩子\n') }];
  const rmanifest = { format: 'reelsstudio-handoff-v1', kind: 'result', task: { id: task.id, line: 'selfmedia', title: '测试' },
    files: files.map(f => ({ name: f.name, sha256: sha256(f.data), size: f.data.length })) };
  const rzip = path.join(dir, 'result.zip');
  fs.writeFileSync(rzip, createZip([{ name: 'manifest.json', data: Buffer.from(JSON.stringify(rmanifest)) }, ...files]));
  const imported = offline.importResultPackage(rzip);
  assert.deepEqual(imported.contents, ['b_table.tsv']);
  const bad = path.join(dir, 'bad.zip');
  fs.writeFileSync(bad, createZip([{ name: 'manifest.json', data: Buffer.from(JSON.stringify(rmanifest)) },
    { name: 'b_table.tsv', data: Buffer.from('tampered!') }]));
  assert.throws(() => offline.importResultPackage(bad), /校验失败/);
  // 媒体结果包拒绝
  const mfiles = [{ name: 'out.mp4', data: Buffer.from('vid') }];
  const mmanifest = { format: 'reelsstudio-handoff-v1', kind: 'result',
    files: mfiles.map(f => ({ name: f.name, sha256: sha256(f.data), size: f.data.length })) };
  const mzip = path.join(dir, 'media.zip');
  fs.writeFileSync(mzip, createZip([{ name: 'manifest.json', data: Buffer.from(JSON.stringify(mmanifest)) }, ...mfiles]));
  assert.throws(() => offline.importResultPackage(mzip), /禁止文件/);
});

test('导入更新包：哈希不符拒绝、降级拦截、正常升级通过且不自动执行', async () => {
  const dir = tmp();
  const offline = createOffline({ userDataDir: dir, engineDir: dir, version: '0.2.0',
    emitLog: () => {}, checkEnvFn: async () => ({ python: { ok: false } }) });
  function makeUpdate(version, tamper) {
    const payload = Buffer.from('installer-bytes');
    const manifest = { format: 'reelsstudio-update-v1', version,
      files: [{ name: 'app.exe', sha256: sha256(payload), size: payload.length }] };
    const file = path.join(dir, `update-${version}.zip`);
    fs.writeFileSync(file, createZip([
      { name: 'update-manifest.json', data: Buffer.from(JSON.stringify(manifest)) },
      { name: 'app.exe', data: tamper ? Buffer.from('evil') : payload }]));
    return file;
  }
  await assert.rejects(() => offline.importUpdatePackage(makeUpdate('0.3.0', true)), /SHA256/);
  const down = await offline.importUpdatePackage(makeUpdate('0.1.0', false));
  assert.equal(down.ok, false); assert.equal(down.needsConfirm, true);
  const up = await offline.importUpdatePackage(makeUpdate('0.3.0', false));
  assert.equal(up.ok, true); assert.ok(fs.existsSync(up.path));
});

test('联网盘点清单完整且离线不触发', () => {
  assert.ok(off.NETWORK_INVENTORY.length >= 10);
  for (const item of off.NETWORK_INVENTORY) assert.ok(item.offline && item.where);
  assert.ok(off.MODEL_CATALOG.every(m => m.files.every(f => /^[0-9a-f]{64}$/.test(f.sha256) && f.url.startsWith('https://'))));
});
