# ReelsStudio 合一桌面客户端 v0.1.0 — 内部契约（开发用）

目录：`~/workspace/projects/reelsstudio-desktop-client/`，CommonJS，无构建步骤，Electron 主进程 `src/main/main.js`，渲染进程纯 HTML/CSS/JS。

## IPC 契约（preload 暴露 `window.api`，全部返回 Promise，失败抛 Error 带中文消息）

- `getStatus()` → `{ version, workbenchUrl, tokenBound:boolean, plugin:{folder, online:null, note}, env:{python,ffmpeg,node}, engine:{installed,version,dir}, updateRepo, outputDir, recentTasks:[], wizardDone }`
  - env 每项 `{ok, version|null, path|null}`；plugin.online 恒 null（检测不到，界面标待接入）。
- `checkEnv()` → 同 env 结构（重新检测）
- `openExternal(url)` 仅 https，main 校验
- `bindToken(token)` → `{ok, whoamiSummary}`；token 格式 `mh_agent_...` 校验；safeStorage 加密存 userData/token.bin；随后用 env `MUSE_HARNESS_TOKEN`+`MUSE_HARNESS_URL` 调 harness `whoami --json --no-self-update` 验证（不调 login，避免令牌明文落盘到 harness 配置）；失败不保存并返回真实报错。**绝不把 token 放命令行参数、绝不明文落盘、绝不回传渲染进程。**
- `unbindToken()` → `{ok}`
- `runEngine(cmd, opts)` cmd 白名单：`selftest|doctor|doctor-full|setup-aligner|update|whoami|status`；opts `{mirror?:boolean}`。日志经 `onLog(cb)` 事件 `{source,line}` 实时推送；返回 `{ok, exitCode, tail}`。
- `runTask({taskId, summary})` 顺序 wake-ack --id → run-chain → wake-done --id --summary；任一步失败停并报错（不销单）；日志 onLog source='task'。
- `parseWake(text)` 纯函数在 lib，渲染进程自带一份同逻辑（或经 IPC `parseWake`）。约定 IPC `parseWake(text)` → `{taskId|null}`。
- `extract({files:[absPath], mode:1-7, semitones})` → `{ok, results:[{file, outputs:[paths], error?}]}`；日志 onLog source='extract'。
- `pickFiles()` → `[absPath]`（dialog，媒体扩展名过滤）；`pickFolder()` → path|null
- `listOutputs()` → `[{name,path,isDir,mtime,size}]`（outputDir 下，限 200，按 mtime 倒序）
- `openPath(path)` 仅允许 outputDir/engineDir/pluginFolder 内路径（路径穿越防护）；`revealPath(path)` 同校验
- `getSettings()` / `saveSettings({workbenchUrl, outputDir, updateRepo})`；workbenchUrl 必须 https；updateRepo 格式 `owner/repo` 或空。
- `checkUpdate()` → `{configured:boolean, current, latest|null, hasUpdate, asset|null, note}`；未配置 repo 时 configured=false。
- `downloadUpdate()` → 下载 asset 到 userData/updates，校验 SHA256（Release asset digest 或 .sha256 附件），校验通过才返回 `{ok,path}`，不自动执行安装（标待真机验证）；无更新/未配置抛错。
- `completeWizard()` → `{ok}` 存 wizardDone=true
- `onLog(cb)` 订阅，返回取消函数。

## lib 纯函数（src/lib/，CommonJS，node --test 可测，不依赖 electron）

- `modes.js`: `EXTRACT_MODES` 1-7 定义 `{id,label,outputs:{intake,report,originalMp3,shiftedMp3,valleyCsv}}`；`modeOutputs(id)`；`pitchRatio(semitones)`；`ffmpegPitchArgs(...)` 变音保持时长：asetrate+aresample+atempo 组合或 rubberband（不可用时回退），给出 filter 字符串生成函数。
- `wake.js`: `parseWakeId(text)` 支持「处理服务器任务 #123」、纯数字、「#123」；非法返回 null。
- `version.js`: `compareVersions(a,b)` semver 比较（容忍 v 前缀）；`isNewer(latest,current)`。
- `paths.js`: `isPathInside(child,parent)` 防穿越（含 ..、符号链接由调用方 realpath）；`safeJoin(base, name)` 拒绝绝对路径与 ..。
- `intake.js`: `buildIntake({file, probe, valleys, outputs})` 对齐 intake_probe.py 字段：segment_index, original_filename, local_dir, local_path, file_size_bytes, container, video_codec, width, height, duration_seconds, frame_rate, audio{codec,sample_rate,channels}, valley{method:'rms_v1',count,items:[{start,end,duration,category}]} 等；`buildManifest(items)`；`buildReport(items)` 文本报告；`detectValleysFromPcm(samples, sampleRate, opts)` RMS 气口检测纯函数（16k mono s16 或 float 数组）。
- `token.js`: `isValidTokenFormat(t)`；`createTokenStore({encrypt,decrypt,readFile,writeFile,removeFile})` 接口注入便于测试（main 注入 safeStorage+fs）。
- `update.js`: `parseRepo(str)`、`pickAsset(assets, platform, arch)`、`verifySha256(buffer, expectedHex)`、`parseSha256File(text, filename)`。

## 提取真实实现（main 侧调用 lib + ffmpeg/ffprobe 子进程，参数数组、不用 shell）

- ffprobe 取 probe JSON；ffmpeg 抽原声 MP3（libmp3lame 192k）；变音 MP3（默认 +3.6 半音，时长不变）；ffmpeg 解码 16k mono s16le PCM → lib detectValleys → intake JSON；报告 txt；mode7 另产 valley CSV。
- 输出到源文件同目录 `气口波谷提取结果/`；原片只读不改名不删除；同名输出覆盖前先备份？约定：直接覆盖同名产物（产物非原片），报告注明。
- intake 文件名 `<原名>_intake.json`，manifest `intake_manifest.json`，报告 `入库检查报告.txt`，原声 `<原名>_原声.mp3`，变音 `<原名>_变音.mp3`，CSV `<原名>_气口.csv`。

## 引擎

- `resources/engine/` 为部署包副本（extraResources 打包）；首次运行复制到 `userData/engine/`，已存在则不覆盖 `项目/`，其余文件仅在缺失时补齐（不覆盖用户改动，版本升级靠 harness update）。
- python 探测：`python3`→`python`→`py -3`（win）；ffmpeg/ffprobe PATH 探测 + 常见目录。
- 所有子进程 spawn 参数数组、shell:false、env 注入 token、日志脱敏（token 出现替换为 ***）。

## 界面（renderer，中文，自己版面）

侧栏导航：首页 / 首次向导 / 本地提取 / 剪辑任务 / 成片管理 / 设置。未接入项（插件在线状态、自动更新未配置、达芬奇自动导入）明确标「待接入/待配置/需手动」。日志面板全局底部可展开。拖拽文件到提取页（用 webUtils.getPathForFile，经 preload 暴露 `getPathForFile(file)`）。
