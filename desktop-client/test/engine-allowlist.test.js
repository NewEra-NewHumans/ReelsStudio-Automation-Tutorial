'use strict';
// 引擎命令白名单（C-01/M-07/M-08）：跑 Python 单测 + 静态断言 shell=True 不复发
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');
const root = path.join(__dirname, '..');

test('harness_cli 无 shell=True，任务命令走白名单参数数组', () => {
  const src = fs.readFileSync(path.join(root, 'resources/engine/harness_cli.py'), 'utf8');
  assert.doesNotMatch(src, /shell\s*=\s*True/);
  assert.match(src, /_run_task_command/);
  assert.match(src, /allowlist_rejected/);
  assert.ok(fs.existsSync(path.join(root, 'resources/engine/command_allowlist.py')));
});

test('command_allowlist Python 单测全过', () => {
  const py = process.platform === 'win32' ? 'python' : 'python3';
  const out = execFileSync(
    py,
    ['-m', 'unittest', 'discover', '-s', path.join(root, 'resources/engine/tests')],
    { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] },
  );
  assert.ok(out !== undefined);
});
