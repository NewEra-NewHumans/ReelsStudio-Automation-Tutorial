'use strict';
// 安全审核回归：防已修复问题复发（静态断言，不依赖 Electron）
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const path = require('path');
const root = path.join(__dirname, '..');
const read = (p) => fs.readFileSync(path.join(root, p), 'utf8');

test('hidden 属性压过 display:flex（遮罩/提示条不常驻）', () => {
  assert.match(read('src/renderer/styles.css'), /\[hidden\]\{display:none!important\}/);
});

test('ffmpeg/ffprobe 限协议 file,pipe', () => {
  const src = read('src/main/extract.js');
  assert.ok((src.match(/protocol_whitelist/g) || []).length >= 3);
});

test('引擎 env 禁自动 watch 与静默自更新', () => {
  const src = read('src/main/engine.js');
  assert.match(src, /MUSE_NO_AUTO_WATCH: '1'/);
  assert.match(src, /HARNESS_NO_SELF_UPDATE/);
});

test('harness 同步不落盘令牌、watch 不拼 --token', () => {
  const src = read('resources/engine/harness_cli.py');
  assert.doesNotMatch(src, /existing_cfg\["token"\] = cfg\.token/);
  assert.doesNotMatch(src, /child_cmd\.extend\(\["--token"/);
  assert.match(src, /existing_cfg\.pop\("token", None\)/);
});

test('插件按 origin 匹配且不覆盖草稿', () => {
  const src = read('resources/plugin/background.js');
  assert.match(src, /got\.origin !== want\.origin/);
  assert.match(src, /composer_not_empty/);
  assert.doesNotMatch(src, /\.startsWith\(cleanPrefix\)/);
});

test('.gitignore 覆盖令牌文件', () => {
  const src = read('.gitignore');
  for (const pat of ['.env', 'muse_config.json', 'token.bin']) assert.ok(src.includes(pat), pat);
});
