'use strict';
// 递归对 src/ 与 test/ 下所有 .js 做 node --check
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');

const root = path.join(__dirname, '..');
let failed = 0;
let checked = 0;

function walk(dir) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(p);
    else if (entry.name.endsWith('.js')) {
      checked += 1;
      try {
        execFileSync(process.execPath, ['--check', p], { stdio: 'pipe' });
      } catch (err) {
        failed += 1;
        console.error('SYNTAX FAIL', path.relative(root, p));
        console.error(String(err.stderr || err.message));
      }
    }
  }
}

for (const d of ['src', 'test', 'scripts']) {
  const dir = path.join(root, d);
  if (fs.existsSync(dir)) walk(dir);
}
console.log(`checked=${checked} failed=${failed}`);
process.exit(failed ? 1 : 0);
