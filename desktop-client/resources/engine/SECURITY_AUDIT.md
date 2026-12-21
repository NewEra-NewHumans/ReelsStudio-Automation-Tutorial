# SECURITY_AUDIT.md — ReelsStudio 离线包权限边界声明 (v2.8.14)

## 网络访问白名单
- 工作台 API 驿站：`https://reelsstudio-muse-harness.mmreels-studio.workers.dev`（可由 `muse_config.json` 覆盖）
- 官方只读字幕与覆层样式库：
  - `https://mmreels-studio.mmreels-studio.workers.dev`（缅甸语 `my`）
  - `https://tl-subtitle-cloud.wheeler2026.workers.dev`（拉丁系 6 语种 `tl/vi/en/es/pt/fr`）

## 安全红线（100% 强制执行）
1. **禁止常驻守护进程**：不安装 cron/systemd，不后台常驻挂机轮询。
2. **禁止远程代码盲执行**：所有更新经 SHA-256 哈希核验且保留 `项目/` 工作目录。
3. **禁止自媒体原片上云**：自媒体线仅读取脱敏/纯音频与 `_波谷明细.csv`，成品通过免权限 R2 `/d/...` 或达芬奇离线 XML 工程包交付。
