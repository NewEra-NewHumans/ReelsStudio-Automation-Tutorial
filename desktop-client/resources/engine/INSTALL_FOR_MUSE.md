# ReelsStudio · Muse 最简一键安装包 (v2.8.14)

## 1. 一键安装与接入（解压后仅 1 条命令）
1. 将本压缩包完整解压至 `~/reelsstudio_wf/`；
2. 执行下面 **1 条命令**（自动跑 `selftest.py` + 绑定登录 + 上传 `doctor --full` 体检）：
   ```bash
   cd ~/reelsstudio_wf && python3 install.py --token "<你的 mh_agent_... 令牌>"
   ```
   > 若你已将网页下载的 `muse_config.json` 放入 `~/reelsstudio_wf/`，直接运行 `python3 install.py` 即可。

## 2. 后续一键更新（仅 1 条命令，自动保留 `项目/` 目录）
```bash
cd ~/reelsstudio_wf && python3 harness_cli.py update
```
- 自动优先拉取 `<750KB` 增量脚本包并校验 SHA-256（同步更新内置 `harness_cli.py` 与 `scripts/*.py`），最后自动跑通 `selftest.py`。

## 3. 安全与零驻守声明
- **零后台驻守**：不启动任何 `nohup` / `systemd` / `watch --background` 常驻轮询进程。
- **零远程盲执行**：所有脚本与渲染核均内置于本 `.zip` 包内，透明可审计。
- **唯一固定域名白名单**：`https://reelsstudio-muse-harness.mmreels-studio.workers.dev` 及只读官方字幕样式库。
- **收到工作群 `@Muse` 唤醒口令 `处理服务器任务 #<ID>` 时**：`wake-ack --id <ID>` → `run-chain` → `wake-done --id <ID> --summary "..."`。
