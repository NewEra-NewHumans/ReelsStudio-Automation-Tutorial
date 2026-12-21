---
name: 自动剪辑工作流-总控
description: 自媒体（真人实拍 7轨+单件）与口播（Flow AI 切片 W6→W7→W8 全合成成片）双线自动剪辑工作流 v2.5.2 总控。负责执行 W0 自检与 W11 预检、读取 00A/00B 需求表（含 H/I/J/K/L 列）、守卫 <=23 码位+长单词豁免/W9 填表禁写脚本/W10 并发 C/W12 模板透传/P0防缩/E7坐标系/E33双线交付门禁。
---

# 自动剪辑工作流 v2.5.2 · 总控（Coordinator）

> **核心定位**：规则来自 23 页工作簿，共有 **42 个标准 CLI 脚本**（严禁每做 1 条视频重写一次性脚本）；同批阶段（B1–B6、C1–C4）连续全自动跑完，**不再逐卡打断确认**，仅在 `A0_DENOISE` 遇到登录墙/验证码/卡死、立项预检多片段排序确认（`exit 2`）、`A2_REVIEW` 人工听审核对字幕或经文出处不明确时停等。**自媒体真人线严禁向用户索要原片 `.mp4` 视频或 `初始.srt`——仅需 3 项输入（源音频 + 原文案 `文案.txt` + `_波谷明细.csv`），经 `A0_DENOISE`（Adobe Podcast Enhance v2 产出 `<stem>-enhanced-v2.mp3`）与 `A2_BUILD`（直接从降噪音频提取时间轴 + Gemini & MMS-FA 双检）完成全流程剪辑。**

## 一、全局规格与 v2.5.2 硬红线

0. **开机自检 + 版本校验 + 已有脚本优先 + 阶段计时铁律（W0）**：
   - **每次开工必须先运行 `python3 scripts/selftest.py`，亲眼看到 `WORKFLOW_VERSION` 版本号（`2.5.2`）与 `SELFTEST PASS` 才能继续**；若出现 `SELFTEST FAIL: version drift <文件>` 必须立即停止并核对部署包版本。
   - **包内已有标准 CLI 脚本（`scripts/*.py`）必须优先调用，严禁绕过重写；确需自写临时脚本时，必须先在汇报中说明原因。**
   - 每个执行阶段通过 `scripts/stage_timer.py`（或脚本 `--project-dir` / `--stage-timer-dir`）在项目 `交接状态.md` 末尾自动追加「耗时记录」行。
1. **立项五道只读预检（W11）与 `A0_DENOISE` 降噪规范**：
   - 任何项目开工前必须执行 `python3 scripts/preflight.py --project-dir 项目/<视频名> --video-id <视频编号> --line <zimeiti|koubo> --demand-sheet 自动剪辑工作流_表技一体工作表.xlsx ...`，产出 `00_预检报告.md`。
   - 5 道只读门禁：① 媒体与素材核验（**自媒体真人线严禁索要原片 `.mp4`，无需 `初始.srt`**，只核验**源音频文件 + `_波谷明细.csv` + 原文案** 并交叉比对音频与波谷总时长；口播线则 `ffprobe` 探测 Flow 视频片段尺寸/`base_scale`/多片段排序依据，未确认返回 `exit 2` 停等）；② 正式资产+字体校验（禁 `placeholder/standin/synth_/dummy`、禁禁用曲、`#18` Dreamina 水印底图）；③ **E33 交付形态校验**（`zimeiti`=七轨+单件 vs `koubo`=合成成片）；④ `VERSION.json` / `23` 码位规则 / 口播闭眼原图与提示词矛盾词扫描 / E5 本机固定绝对路径；⑤ 只读检查 Drive 目标夹存在性（绝不自建空夹）。
   - **自媒体 `A0_DENOISE`**（详阅 `docs/Adobe-Podcast-Enhance降噪流程.md`）：打开 `https://podcast.adobe.com/en/enhance` 按 **1 文件 = 1 新会话**（Enhance v2 默认 Speech 50% / Music 10% / Background 10%）下载 `00_原片/<stem>-enhanced-v2.mp3`，运行 `scripts/a0_denoise_check.py` 核验时长与体积并产出 `a0_denoise_report.json`；遇登录墙/验证码/上传卡死立即停止并通知用户，严禁死循环重试或拿原音频顶替。
2. **统一规格与规则唯一真源**：`1080×1920`（9:16 竖屏）、`30fps`、起始 `00:00:00:00`（NDF）；规则来自 `自动剪辑工作流_表技一体工作表.xlsx`（23 页，经 `sheet_to_rules.py` 导出 6 份 `rules/*.json`），结构约束由 7 份 `schemas/*.json` 校验。
3. **字幕 ≤23 码位单行锁定 + 长单词豁免（W3/E16/E17）**：A2、`kb_a2.py` 与 `srt_lock.py` 统一调用 `burmese_linebreak.py`（与前端 JS 1:1 同步），按 `len()` 逐码位计（含组合符与尾随空格）强制单行 `<=23` 码位，合法断行边界仅限空格/`၊`/`။`；单个不可拆原子 `>23` 启用**长单词豁免**独占一条，严禁词内硬拆（大语种可传 `--max-chars 0`）；`srt_lock.py` 后 100% 只读。
4. **阶段 B 表格化（W9）与模板化（W12）**：B1–B5 **只允许填写 `04_B语义/b_table.tsv`（14 列）与 `b_meta.json`** 后调用 `scripts/build_b_from_table.py`，**严禁自写 Python 一次性脚本生成 B1–B5 JSON**。节奏模板 ID（需求表 L 列，默认 `R-001`）通过 `--template` 透传至 A1/B3/B6/C3/C4/`compose_final.py`。
5. **经文卡自然时长 & 重点字无上限（W2）**：经文卡遵循 `auto_by_verse_length`，不设固定 4–7s 上限，完全随经文文案与覆层自然跑；重点字不设全片数量上限。
6. **P0 防缩 & E7 坐标系（W1）**：`.setting` 编译与 `compose_final.py` 必用双向区间 `f >= s_f and f <= e_f` 且全帧 `Size >= base_scale`；写 pivot 前必核 Fusion 坐标（`Y_Fusion = 1 - Y_图像`）。
7. **双线清晰分流（E33）+ 固定路径与命名**：
   - **自媒体线（真人实拍）**：7 轨 XML + 单件分开交付（阶段 C 用 `run_stage_c.py` 并发跑 C1/C2/C3 后串行 C4，C2 强制走内置 `render_engine` 严禁 PIL 手绘字幕）；
   - **口播线（Flow AI 切片）**：**W6 `kb_assemble.py` → W7 `kb_a2.py`（免达芬奇核对）→ B1–B6 → W8 `compose_final.py` 一键合成成片 + 质检拼图 + 伴随 7 轨时间线 XML，严禁再出绿幕 C2 套件**。
   - 立项记录本机素材固定存放路径（`--media-dir`），禁用占位/合成音频；交付文件统一以 `<原视频名>_<标准名>` 命名上传 Drive 成品夹并回填需求表 G 列。

---

## 二、标准项目目录结构

```text
项目/<视频名>/
├─ 00_预检报告.md    # W11 preflight.py 五道只读门禁报告
├─ 00_原片/          # 原片 MP4 / 波谷 CSV / 初始 SRT / 文案 / Flow 切片与 zip
├─ 01_A粗剪/         # keeps.json + a1_stats.json + 粗剪.xml（自媒体）或 母版.mp4 + clips.json + keeps.json + 排序依据报告.md（口播）
├─ 02_A字幕/         # 字幕_待核对.srt (<=23 码位单行 + 长单词豁免，仅自媒体线)
├─ 03_人工核对/      # 达芬奇回导核对版（自媒体）或 kb_a2 直接产出（口播）+ SRT_LOCKED.srt + SRT_LOCKED.sha256
├─ 04_B语义/         # b_table.tsv + b_meta.json + b1~b5_*.json + srt_master.json + 语义总表.csv + Muse任务单/
├─ 05_C素材/         # 经文卡/ + 绿背字幕/ + 标题/ + 特效/ + BGM/ + 音效/ + assets_manifest.json（自媒体线）
├─ 06_合成/          # 自媒体: 成片_多轨.xml + _裸名备用.xml + 质检单.md + 编辑分镜表.md/.csv | 口播: 成片.mp4 + 质检拼图.png + 成片_多轨时间线.xml
├─ 07_成品交付/      # <原视频名>_<标准名> 散件全套 + <原视频名>_达芬奇素材包.zip
└─ 交接状态.md       # 含 ## 耗时记录（stage_timer.py 自动追加）
```

---

## 三、总控执行流程（双线分流）

1. **前置检查命令**（开工必跑，见 `WORKFLOW_VERSION: 2.5.2` + PASS 才可继续）：
   - `python3 scripts/selftest.py`
   - `python3 scripts/sheet_to_rules.py 自动剪辑工作流_表技一体工作表.xlsx rules`
   - `python3 scripts/preflight.py --project-dir 项目/<视频名> --video-id <视频编号> --line <zimeiti|koubo> --demand-sheet 自动剪辑工作流_表技一体工作表.xlsx ... --stage-timer-dir 项目/<视频名>`
2. **执行步骤**（按 `stage_timer.py` 记录每步耗时到 `交接状态.md`）：
   - **公共立项**：建 `项目/<视频名>/` 目录并初始化 `交接状态.md`，记住本机素材固定存放路径（`--media-dir`），读取需求表 `音频` / `波谷CSV` / `原文案` / `H(S编号)` / `I(经文背景)` / `J(O编号)` / `L(节奏模板R-xxx)`（自媒体真人线严禁索要原片视频与 `初始.srt`）。
   - **分支 A（自媒体真人线 · 源音频+原文案+波谷CSV，免原片与免初始字幕）**：
     1. 跑 `a0_denoise_check.py` 校验 `00_原片/<stem>-enhanced-v2.mp3` → `a1_rough_cut.py --valley <波谷.csv> --audio <降噪音频> --template R-xxx` + `make_fcp7_xml.py` → `a2_build_srt.py --script 00_原片/文案.txt --keeps 01_A粗剪/keeps.json --valleys <波谷.csv> --audio <降噪音频> --max-chars 23`（Gemini + MMS-FA 双检，硬错写 `02_A字幕/文案音频核对报告.md` 阻断，轻微口语微差黄色提示放行），经 `#/review` 人工听审核对后执行 `srt_lock.py ... --max-chars 23`；
     2. **全自动连跑 B1–B6**：`make_b_table_template.py`（产出单文件精简简报 `04_B语义/b_agent_brief.md`）→ 读 `b_agent_brief.md` 填 `b_table.tsv` + `b_meta.json` → `build_b_from_table.py --template R-xxx` → `b6_merge.py --template R-xxx` → `make_muse_tasks.py`；
     3. **全自动连跑阶段 C**：运行 `python3 scripts/run_stage_c.py --project-dir 项目/<视频名> --prefix <原视频名> --media-dir "<固定路径>" --template-id R-xxx ...`（并行 C1/C2/C3 后自动串行 C4 生成 7 轨 XML、质检单、5 列《编辑分镜表》与交付包）。
   - **分支 B（口播 Flow AI 切片线，W6→W7→W8）**：
     1. 跑 `kb_assemble.py` 解压探测多片段并停等确认排序（`--order` 或 `--yes`），默认自动剪除 `>=0.60s` 气口静音（保留 `0.30s~0.40s` 自然呼吸余量、片头片尾留 `0.12s` 防吞字、`12ms` `afade` 消咔嗒音，支持 `--pause-min-sec` 与 `--no-breath-cut`），产出 `母版.mp4`、`母版_音频.mp3`、`keeps.json`、`clips.json`；
     2. 跑 `kb_a2.py --script ... --clips 01_A粗剪/clips.json --out-dir 03_人工核对 [--segments ...] --max-chars 23`（免达芬奇核对直接锁定 `SRT_LOCKED.*`）；
     3. **全自动连跑 B1–B6**（同上表格化 + `b6_merge.py --template R-xxx`）；
     4. 跑 `compose_final.py` 一键合成 `06_合成/成片.mp4` + `质检拼图.png` + 伴随 7 轨时间线 XML（**不出绿幕 C2 套件**），随后打包交付上传 Drive 成品夹并回填需求表 G 列。
3. **自检命令**：`python3 scripts/verify_lock.py 项目/<视频名>/03_人工核对 项目/<视频名>/04_B语义/srt_master.json`
4. **失败处理**：任何门禁失败立即停下并在 `交接状态.md` 标为 `FAILED`，报告错误细节。
