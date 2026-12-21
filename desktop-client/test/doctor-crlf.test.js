'use strict';
// v0.2.0 真机回归：Windows 打包 CRLF 让 doctor 哈希全不一致；离线体检不得上传；升级须刷新引擎副本。
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs'); const os = require('node:os'); const path = require('node:path');
const { execFileSync } = require('node:child_process');
const { ensureEngineInstalled, buildHarnessEnv } = require('../src/main/engine');

const ENGINE = path.join(__dirname, '..', 'resources', 'engine');
function tmp() { return fs.mkdtempSync(path.join(os.tmpdir(), 'reels-crlf-')); }
function py(args, opts = {}) {
  return execFileSync('python3', args, { encoding: 'utf8', ...opts });
}

function makeFixture() {
  const root = tmp();
  fs.mkdirSync(path.join(root, 'scripts'), { recursive: true });
  fs.copyFileSync(path.join(ENGINE, 'scripts', 'generate_version.py'), path.join(root, 'scripts', 'generate_version.py'));
  fs.writeFileSync(path.join(root, 'scripts', 'demo.py'), 'print("hello")\n# 第二行\n');
  py([path.join(root, 'scripts', 'generate_version.py'), '--root', root, '--version', '9.9.9']);
  return root;
}

test('CRLF 副本体检哈希通过，改一字仍失败', () => {
  const root = makeFixture();
  const demo = path.join(root, 'scripts', 'demo.py');
  // 模拟 Windows autocrlf：全部转 CRLF
  fs.writeFileSync(demo, fs.readFileSync(demo, 'utf8').replace(/\n/g, '\r\n'));
  const gv = path.join(root, 'scripts', 'generate_version.py');
  fs.writeFileSync(gv, fs.readFileSync(gv, 'utf8').replace(/\n/g, '\r\n'));
  const okOut = py([gv, '--root', root, '--check']);
  assert.match(okOut, /VERSION_OK/);
  // 真篡改：改一个字符必须检出
  fs.writeFileSync(demo, fs.readFileSync(demo, 'utf8').replace('hello', 'hellx'));
  assert.throws(() => py([gv, '--root', root, '--check'], { stdio: 'pipe' }));
});

test('doctor 脚本哈希对 CRLF 归一化（harness compute_script_hashes）', () => {
  const root = makeFixture();
  const demo = path.join(root, 'scripts', 'demo.py');
  fs.writeFileSync(demo, fs.readFileSync(demo, 'utf8').replace(/\n/g, '\r\n'));
  const manifest = JSON.parse(fs.readFileSync(path.join(root, 'VERSION.json'), 'utf8'));
  const out = py(['-c',
    `import sys; sys.path.insert(0, ${JSON.stringify(ENGINE)});` +
    `from pathlib import Path; from harness_cli import compute_script_hashes;` +
    `print(compute_script_hashes(Path(${JSON.stringify(root)}))['scripts/demo.py'])`]);
  assert.equal(out.trim(), manifest.files['scripts/demo.py']);
});

test('离线模式 doctor 不联网不上传（源码守卫 + 环境不注入令牌）', () => {
  const src = fs.readFileSync(path.join(ENGINE, 'harness_cli.py'), 'utf8');
  assert.match(src, /_is_offline_mode\(\)/);
  assert.ok(!/sync-workflow 即可|sync-workflow --force 同步/.test(src), '不得再建议 sync-workflow 覆盖内置引擎');
  const env = buildHarnessEnv({ mode: 'offline', workbenchUrl: 'https://example.invalid' }, 'mh_agent_secret');
  assert.equal(env.REELS_OFFLINE, '1');
  assert.equal(env.MUSE_HARNESS_TOKEN, undefined);
  const envOn = buildHarnessEnv({ mode: 'muse', workbenchUrl: 'https://example.invalid' }, 'mh_agent_secret');
  assert.equal(envOn.MUSE_HARNESS_TOKEN, 'mh_agent_secret');
});

test('覆盖升级刷新引擎副本，保留 项目/ 与用户配置', () => {
  const base = tmp();
  const resources = path.join(base, 'resources');
  const engineDir = path.join(base, 'userData', 'engine');
  fs.mkdirSync(path.join(resources, 'engine', 'scripts'), { recursive: true });
  fs.mkdirSync(path.join(engineDir, 'scripts'), { recursive: true });
  fs.mkdirSync(path.join(engineDir, '项目', '任务1'), { recursive: true });
  fs.writeFileSync(path.join(resources, 'engine', 'VERSION.json'), JSON.stringify({ version: '2.8.18' }));
  fs.writeFileSync(path.join(resources, 'engine', 'harness_cli.py'), '# new doctor\n');
  fs.writeFileSync(path.join(resources, 'engine', 'scripts', 'demo.py'), 'print(2)\n');
  fs.writeFileSync(path.join(engineDir, 'VERSION.json'), JSON.stringify({ version: '2.8.17' }));
  fs.writeFileSync(path.join(engineDir, 'harness_cli.py'), '# old CRLF doctor\r\n');
  fs.writeFileSync(path.join(engineDir, 'scripts', 'demo.py'), 'print(1)\r\n');
  fs.writeFileSync(path.join(engineDir, '项目', '任务1', '素材说明.txt'), '用户数据');
  fs.writeFileSync(path.join(engineDir, 'muse_config.json'), '{"keep":true}');
  const stats = ensureEngineInstalled(resources, engineDir, null);
  assert.equal(stats.refreshed, true);
  assert.equal(fs.readFileSync(path.join(engineDir, 'harness_cli.py'), 'utf8'), '# new doctor\n');
  assert.equal(fs.readFileSync(path.join(engineDir, '项目', '任务1', '素材说明.txt'), 'utf8'), '用户数据');
  assert.equal(fs.readFileSync(path.join(engineDir, 'muse_config.json'), 'utf8'), '{"keep":true}');
  // 同版本再跑不刷新、不覆盖
  fs.writeFileSync(path.join(engineDir, 'harness_cli.py'), '# user tweak\n');
  const again = ensureEngineInstalled(resources, engineDir, null);
  assert.equal(again.refreshed, false);
  assert.equal(fs.readFileSync(path.join(engineDir, 'harness_cli.py'), 'utf8'), '# user tweak\n');
});
