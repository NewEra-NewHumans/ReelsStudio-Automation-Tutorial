'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs'); const os = require('node:os'); const path = require('node:path');
const { execFileSync } = require('node:child_process');
const off = require('../src/lib/offline');
const rt = require('../src/lib/runtimes');
const { extractArchive } = require('../src/lib/archive');
const { createZip } = require('../src/lib/zip');
const { createRuntimes } = require('../src/main/runtimes');
const { ensurePluginFolder, validateManifest, openFolderWithFallback } = require('../src/main/plugin');
const { assertPathAllowed } = require('../src/main/util');
function tmp() { return fs.mkdtempSync(path.join(os.tmpdir(), 'reels-rt-')); }

test('运行时选择：三平台官方包齐全，whisper macOS 明确待确认', () => {
  for (const id of ['deep-filter', 'llama-cli']) {
    for (const [p, a] of [['win32', 'x64'], ['darwin', 'arm64'], ['darwin', 'x64']]) {
      const sel = rt.selectRuntime(id, p, a);
      assert.ok(sel.pkg && /^[0-9a-f]{64}$/.test(sel.pkg.sha256) && sel.pkg.url.startsWith('https://github.com/'), id + p + a);
    }
  }
  assert.ok(rt.selectRuntime('whisper-cli', 'win32', 'x64').pkg);
  const mac = rt.selectRuntime('whisper-cli', 'darwin', 'arm64');
  assert.equal(mac.pkg, null); assert.match(mac.unavailableNote, /XCFramework|待确认/);
});

test('导入包校验：官方名哈希不符拒绝、未核实需确认', () => {
  const sel = rt.selectRuntime('llama-cli', 'win32', 'x64');
  const bad = rt.checkImportPackage('llama-cli', 'win32', 'x64', sel.pkg.file, 'a'.repeat(64));
  assert.equal(bad.ok, false); assert.equal(bad.reason, 'hash-mismatch');
  const good = rt.checkImportPackage('llama-cli', 'win32', 'x64', sel.pkg.file, sel.pkg.sha256);
  assert.equal(good.ok, true); assert.equal(good.verified, true);
  const un = rt.checkImportPackage('whisper-cli', 'darwin', 'arm64', 'whisper-cli.zip', 'b'.repeat(64));
  assert.equal(un.ok, false); assert.equal(un.needsConfirm, true);
  const un2 = rt.checkImportPackage('whisper-cli', 'darwin', 'arm64', 'whisper-cli.zip', 'b'.repeat(64), { confirmUnverified: true });
  assert.equal(un2.ok, true); assert.equal(un2.verified, false);
});

test('离线模式禁止下载运行时（modelDownload 门）', () => {
  assert.equal(off.canUseNetwork({ mode: 'offline' }, 'modelDownload').ok, false);
  assert.equal(off.canUseNetwork({ mode: 'muse' }, 'modelDownload').ok, true);
});

test('安全解压：zip 穿越拒绝、tar 符号链接外指拒绝、内部链接放行', () => {
  const dir = tmp();
  const evilZip = path.join(dir, 'evil.zip');
  // createZip 本身拒绝穿越，手工构造含 ../ 的 zip 用 python
  execFileSync('python3', ['-c', `import zipfile;z=zipfile.ZipFile(${JSON.stringify(evilZip)},'w');z.writestr('../evil.txt','x');z.close()`]);
  assert.throws(() => extractArchive(evilZip, path.join(dir, 'out1'), 'zip'), /穿越/);
  const mkTar = (name, script) => { const f = path.join(dir, name); execFileSync('python3', ['-c', script.replaceAll('FILE', JSON.stringify(f))]); return f; };
  const evilTar = mkTar('evil.tar.gz', `import tarfile,io
t=tarfile.open(FILE,'w:gz');i=tarfile.TarInfo('link');i.type=tarfile.SYMTYPE;i.linkname='/etc/passwd';t.addfile(i);t.close()`);
  assert.throws(() => extractArchive(evilTar, path.join(dir, 'out2'), 'tar.gz'), /符号链接/);
  const goodTar = mkTar('good.tar.gz', `import tarfile,io
t=tarfile.open(FILE,'w:gz');d=b'bin';i=tarfile.TarInfo('pkg/llama-cli');i.size=len(d);i.mode=0o755;t.addfile(i,io.BytesIO(d))
i=tarfile.TarInfo('pkg/libllama.so');i.type=tarfile.SYMTYPE;i.linkname='llama-cli';t.addfile(i);t.close()`);
  const out3 = path.join(dir, 'out3');
  extractArchive(goodTar, out3, 'tar.gz');
  assert.ok(fs.existsSync(path.join(out3, 'pkg/llama-cli')));
  assert.ok(fs.lstatSync(path.join(out3, 'pkg/libllama.so')).isSymbolicLink());
});

test('运行时离线导入安装/删除（未核实确认后）', async () => {
  const dir = tmp();
  const mgr = createRuntimes({ userDataDir: dir, emitLog: () => {}, platform: 'darwin', arch: 'arm64' });
  const zipFile = path.join(dir, 'whisper-cli.zip');
  fs.writeFileSync(zipFile, createZip([{ name: 'whisper-cli', data: Buffer.from('fake-bin') }]));
  const denied = await mgr.importRuntime('whisper-cli', zipFile, {});
  assert.equal(denied.ok, false); assert.equal(denied.needsConfirm, true);
  const ok = await mgr.importRuntime('whisper-cli', zipFile, { confirmUnverified: true });
  assert.equal(ok.ok, true); assert.equal(ok.verified, false);
  assert.ok(fs.existsSync(ok.runtime.executable));
  assert.equal(mgr.listRuntimes().find(r => r.id === 'whisper-cli').installed, true);
  mgr.deleteRuntime('whisper-cli');
  assert.equal(mgr.listRuntimes().find(r => r.id === 'whisper-cli').installed, false);
});

test('目标语种 12 种含 fil，tl/fil-PH 归一，任务保存 fil', () => {
  assert.equal(off.TARGET_LANGUAGES.length, 12);
  assert.ok(off.TARGET_LANGUAGES.some(l => l.code === 'fil' && /Filipino/.test(l.label)));
  assert.equal(off.normalizeLanguage('tl'), 'fil');
  assert.equal(off.normalizeLanguage('fil-PH'), 'fil');
  assert.equal(off.asrLanguageCode('fil'), 'tl');
  const t = off.validateLocalTask({ line: 'selfmedia', title: 'x', language: 'tl-PH', materials: [] });
  assert.equal(t.language, 'fil');
  assert.equal(off.sanitizeTaskForSync({ id: '1', line: 'selfmedia', title: 'x', language: 'tl', materials: [] }).language, 'fil');
  assert.equal(off.languageRenderProfile('fil').ttsLang, 'fil-PH');
});

test('菲律宾语断行样例：按词断行、经文章节不拆、行长受限', () => {
  const script = path.join(__dirname, '..', 'resources/engine/scripts/burmese_linebreak.py');
  const dir = tmp(); const input = path.join(dir, 'script.txt');
  fs.writeFileSync(input, 'Ang Diyos ay pag-ibig at ang kanyang salita ay totoo. Juan 3:16 ang sabi ng Panginoon sa atin.');
  const out = execFileSync('python3', [script, '--lang', 'fil', '--input', input], { encoding: 'utf8' });
  assert.match(out, /Juan 3:16/);
  for (const line of out.split('\n').filter(Boolean)) assert.ok([...line].length <= 41, line);
});

test('插件目录补齐、保留配置、manifest 校验、openPath fallback、allowedRoots', async () => {
  const dir = tmp();
  const src = path.join(dir, 'resources-plugin'); const dst = path.join(dir, 'userData', 'plugin');
  fs.mkdirSync(src, { recursive: true });
  fs.writeFileSync(path.join(src, 'manifest.json'), JSON.stringify({ manifest_version: 3, name: 'x', version: '2.0.0' }));
  fs.writeFileSync(path.join(src, 'background.js'), 'new');
  fs.mkdirSync(dst, { recursive: true });
  fs.writeFileSync(path.join(dst, 'bridge-config.json'), '{"keep":1}');
  fs.writeFileSync(path.join(dst, 'background.js'), 'old');
  const info = ensurePluginFolder(src, dst);
  assert.equal(info.manifestOk, true); assert.equal(info.version, '2.0.0');
  assert.equal(fs.readFileSync(path.join(dst, 'bridge-config.json'), 'utf8'), '{"keep":1}');
  assert.equal(fs.readFileSync(path.join(dst, 'background.js'), 'utf8'), 'new');
  assert.equal(validateManifest(dst).ok, true);
  // openPath 失败 -> showItemInFolder fallback
  let revealed = null;
  const shell = { openPath: async () => 'Failed to open path', showItemInFolder: (p) => { revealed = p; } };
  const res = await openFolderWithFallback(shell, dst);
  assert.equal(res.via, 'showItemInFolder'); assert.equal(revealed, dst);
  // 两者都失败 -> 错误含实际路径
  const shell2 = { openPath: async () => 'Failed to open path', showItemInFolder: () => { throw new Error('no'); } };
  await assert.rejects(() => openFolderWithFallback(shell2, dst), new RegExp(dst.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')));
  assert.equal(assertPathAllowed(dst, [path.join(dir, 'userData')]), fs.realpathSync(dst));
});
