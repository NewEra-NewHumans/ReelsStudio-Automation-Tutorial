'use strict';
// 把部署包引擎复制到 resources/engine（打包前运行）。
// 来源：环境变量 ENGINE_SRC，或默认的本机分析副本路径。
const fs = require('fs');
const path = require('path');

const dest = path.join(__dirname, '..', 'resources', 'engine');
const src =
  process.env.ENGINE_SRC ||
  path.join(process.env.HOME || '', 'workspace/projects/automation-website-analysis/deployment');

if (!fs.existsSync(path.join(src, 'harness_cli.py'))) {
  console.error(`找不到引擎源目录（缺 harness_cli.py）：${src}`);
  console.error('请设置 ENGINE_SRC 指向部署包解压目录后重试。');
  process.exit(1);
}

fs.cpSync(src, dest, {
  recursive: true,
  filter: (p) => !p.includes('__pycache__') && !p.endsWith('.pyc') && path.basename(p) !== '项目',
});
console.log(`engine copied: ${src} -> ${dest}`);
