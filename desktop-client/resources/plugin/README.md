# ReelsStudio · Muse 零驻守唤醒助手 (Chrome MV3 v2.0.0)

本插件结合了 Chrome MV3 后台长效探活（即使标签页关闭/登录失效也能实时上报工作台告警）与智能 DOM 唤醒注入（忙碌排队、多任务合并、多编辑器写值与发送清空校验）。

## 一、安装与配置（1 分钟完成）

1. 在电脑解压 `muse-wake-extension.zip`（或定位到 `extensions/muse-wake-extension/`）。
2. 打开 Chrome 访问 `chrome://extensions` → 打开右上角 **「开发者模式」** → 点击 **「加载已解压的扩展程序」** → 选择该文件夹。
3. 在 Chrome 中正常登录一次 **ReelsStudio 工作台** 以及 **Muse 对话网页**。
4. 点击浏览器右上角插件图标，弹出配置面板：
   - 填入你的工作台网址（例如 `https://your-harness.workers.dev`），点击 **保存配置**；
   - 在 Muse 对话页点 **用当前标签页**，填入对应的 Muse Token 名称（如 `muse-alpha`）并点击 **+ 添加绑定**；
   - 点击 **立即探活检查**，看到绿色 `就绪空闲` 即完成上线！

## 二、相比纯 Content-Script 方案的核心优势

| 能力 | 纯页面脚本（Content Script） | 本最终版（MV3 Service Worker + Popup UI v2.0） |
|---|---|---|
| 标签页关闭 / 登录失效 | 脚本随之销毁，无法主动告警 | 后台每隔 15s 主动检查所有绑定标签页并上报工作台告警 |
| 密钥安全性 | 需把 `wakeToken` 明文写进 `config.js` | 直接复用工作台浏览器 Cookie，无需额外分发静态令牌 |
| 多 Muse 支持 | 仅支持单个页面 | 原生支持按 `agent_name` 路由多个不同网址/标签页 |
| 正在生成中不打断 | Stop 按钮检测，但标签页挂起易丢 | 检测到 `Stop / 停止生成` 时排队不动手、不浪费唤醒次数，空闲立即发 |
| 发送成功校验 | 输入框清空验证 + 重试 | 输入框清空 + 进入生成态双重验证（`not_cleared` 自动重试 1 次） |
| 多单合并 | 合并多 ID | 将同一 Muse 到期任务合并为 `处理服务器任务 #12 #13`，严格仅限数字 ID |
| 零代码配置 | 需手动改 `config.js` 和 `manifest.json` | 图形化 Popup 一键绑定当前标签页并实时看状态灯 |
