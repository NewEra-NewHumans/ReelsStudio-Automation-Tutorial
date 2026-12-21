---
name: A1-气口粗剪
description: 阶段 A 第 1 步（双线入口）。自媒体真人线调用 a1_rough_cut.py（支持 --template R-xxx、0.5s 阈值、D 类祷告保护、60s<=10剪、变速换算）与 make_fcp7_xml.py；口播 Flow AI 切片线调用 kb_assemble.py（W6 自动解压、ffprobe 实测帧数/尺寸/fps、RMS 语音区间与停等确认排序 exit 2）生成 母版.mp4/keeps.json/clips.json。
---

# 任务卡 A1 · 气口粗剪（自媒体线） / Flow 切片拼装（口播线 W6）

## 1. 目标
按双线分流生成帧量化（`1080×1920@30fps`、`00:00:00:00`）的 `01_A粗剪/keeps.json` 与粗剪介质：
- **自媒体真人线**：输出 `01_A粗剪/keeps.json`、`a1_stats.json` 与 `粗剪.xml`（单定义 `<file id="file-1">`）。
- **口播 Flow AI 线（W6）**：输出 `01_A粗剪/排序依据报告.md`、`母版.mp4`、`keeps.json` 与 `clips.json`。

## 2. 输入
- **自媒体线（严禁索要原片 `.mp4`，免 `初始.srt`）**：`00_原片/*_波谷明细.csv`（内含关联原视频文件名、总时长、总帧数与 30fps）、`00_原片/<stem>-enhanced-v2.mp3`（由 `A0_DENOISE` 经 `a0_denoise_check.py` 校验产出的降噪音频，回退兼容源音频；及可选变速备注、需求表 L 列 `--template R-xxx`）。
- **口播线（W6）**：`00_原片/`（Flow 下载的散片视频与/或 `.zip` 压缩包，以及可选 `--order <order.txt|.json>`）。

## 3. 前置检查命令
- 自媒体线：`python3 scripts/a1_rough_cut.py --help`
- 口播线：`python3 scripts/kb_assemble.py --help`

## 4. 执行步骤

### 分支 A · 自媒体真人线（依据音频 + 波谷 CSV + 初始字幕，免原片）
1. 运行气口粗剪（支持 `--audio` 核对音频时长与波谷一致性、`--template R-xxx` 读取 `templates/rhythm_fx/` 的 `a1_rough_cut` 节奏参数，并用 `stage_timer.py` 记录耗时）：
   `python3 scripts/stage_timer.py --stage A1 --project . -- python3 scripts/a1_rough_cut.py --valley <波谷.csv> --audio <音频文件> --out-dir 01_A粗剪 [--speed 1.1] [--template R-001]`
2. 生成单引用 FCP7 XML：
   `python3 scripts/make_fcp7_xml.py --keeps 01_A粗剪/keeps.json --out 01_A粗剪/粗剪.xml [--media-dir <固定路径>]`
3. 整理 `01_A粗剪/粗剪报告.md`（写明候选数、实剪数、60s 最大剪数、D 类情绪保护点及选用模板）。

### 分支 B · 口播 Flow AI 切片线（W6）
1. **素材批量拉取与完整性校验（禁浏览器逐个慢点击）**：从 Google Drive 或链接拉取 Flow 切片/.zip 时，优先使用 CLI 批量下载（`gdown` / `curl`），下载后核验文件非空、`.zip` 完整性（`python3 -m zipfile -t <zip>`）及 `ffprobe` 可读性；若 `00_原片/` 内同时存在 `.zip` 与同名散片，`kb_assemble.py` 会自动保留 zip 条目并去重计数（`dedup_count`）。
2. 探测片段并停等确认排序（自动解压 `.zip`、去重同名散片、`ffprobe` 实测每段帧数/分辨率与优先 `avg_frame_rate` 的真实 fps、50ms RMS 探测语音活跃区间并生成 `排序依据报告.md`；**未传 `--order` 或 `--yes` 时返回 `exit 2` 停等用户确认顺序，E15/E30/E32**）：
   `python3 scripts/kb_assemble.py --input-dir <Flow文件夹> --out-dir 01_A粗剪 --project-dir .`
3. 收到用户确认顺序（写入 `order.txt` 或显式允许 `--yes`）后正式气口粗剪与 CFR 拼装（默认自动剪除 `>=0.60s` 跨片段及片内气口静音，保留 `0.30s~0.40s` 自然呼吸余量、片头片尾留 `0.12s` 防吞字、`12ms` `afade` 消咔嗒音，保持原生分辨率与真实 fps；支持 `--pause-min-sec 0.60` 与 `--no-breath-cut` 关闭气口粗剪，产出 `母版.mp4`、`母版_音频.mp3`、`keeps.json` 与 `clips.json`）：
   `python3 scripts/kb_assemble.py --input-dir <Flow文件夹> --out-dir 01_A粗剪 [--order <order.txt> | --yes] [--pause-min-sec 0.60] [--no-breath-cut] --project-dir .`

## 5. 禁止事项
- **自媒体线**：严禁沿用旧 0.8s 阈值或将 `Time Remap` 写入 XML；严禁重复输出多个完整 `<file id="file-1">` 定义。
- **口播线**：严禁跳过排序依据展示直接静默拼片交付；严禁忽略下载完整性校验或使用含 `240/1` 虚高 `r_frame_rate` 的 VFR/PTS 漂移母版；若 `ffprobe` 检测到各片段分辨率或 fps 不一致（E18）必须停下重导或统一规格后再拼。

## 6. 输出文件及格式
- **自媒体线**：`01_A粗剪/keeps.json`、`01_A粗剪/a1_stats.json`、`01_A粗剪/粗剪.xml`
- **口播线**：`01_A粗剪/母版.mp4`、`01_A粗剪/keeps.json`、`01_A粗剪/clips.json`、`01_A粗剪/排序依据报告.md`

## 7. 自检命令
`python3 -c "import json,xml.etree.ElementTree as ET; from pathlib import Path; d=json.loads(Path('01_A粗剪/keeps.json').read_text(encoding='utf-8')); assert d['keeps']; x=Path('01_A粗剪/粗剪.xml'); c=Path('01_A粗剪/clips.json'); assert (x.exists() and ET.parse(x)) or (c.exists() and json.loads(c.read_text(encoding='utf-8'))['clips']); print('A1_PASS', len(d['keeps']))"`

## 8. 完成回报模板
```text
[A1 完成] 线别: <自媒体|口播> | keeps段数: N | 模板/模式: <R-xxx|kb_assemble> | 自检: A1_PASS
```

## 9. 失败处理
自媒体线检查波谷 CSV 编码或 keeps 是否有重叠区间后重跑；口播线若返回 `exit 2` 请把 `排序依据报告.md` 发用户确认后再加 `--order` 或 `--yes` 重跑；若报分辨率/fps 不一致先统一片段规格。
