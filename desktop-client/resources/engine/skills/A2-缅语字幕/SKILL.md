---
name: A2-缅语字幕
description: 阶段 A 第 2 步（<=23 码位统一规范）。自媒体线调用 a2_build_srt.py 执行相似度门禁、Ripple重映射与 burmese_linebreak.py <=23 码位单行（含组合符与尾随空格+长单词豁免）断行，达芬奇人工核对后用 srt_lock.py 锁定；口播线调用 kb_a2.py（W7 免达芬奇核对）按切片语音区间与原文无损拼接直接锁定 SRT_LOCKED.*。
---

# 任务卡 A2 · 缅语字幕（≤23 码位单行 + 长单词豁免）与锁定

## 1. 目标
统一调用 `burmese_linebreak.py`（与前端 JS 1:1 同步），按 `len()` 逐码位计（含组合符与尾随空格）产出单行、`<=23` 码位（不可拆长单词启用**长单词豁免**整词独占一条）且无损拼接等于原文的 `SRT_LOCKED.srt` 与 `SRT_LOCKED.sha256`：
- **自媒体真人线**：`a2_build_srt.py` → ⏸ 达芬奇人工核对 → `srt_lock.py` 锁定。
- **口播 Flow AI 线（W7，免达芬奇核对）**：`kb_a2.py` 直接按每片语音活跃区间与原文（或 `--segments`）无损分配并锁定。

## 2. 输入
- **自媒体线（免 `初始.srt`、免原片）**：`01_A粗剪/keeps.json`、`00_原片/文案.txt`、`00_原片/*_波谷明细.csv`、`00_原片/<stem>-enhanced-v2.mp3`（`A0_DENOISE` 降噪音频；兼容可选 `--asr-srt` / `--transcript`）
- **口播线（W7）**：`01_A粗剪/clips.json`、`00_原片/文案.txt`（及可选 `--segments <分段.txt|.json>`）

## 3. 前置检查命令
- 自媒体线：`python3 scripts/a2_build_srt.py --help && python3 scripts/burmese_asr_check.py --help`
- 口播线：`python3 scripts/kb_a2.py --help`

## 4. 执行步骤

### 分支 A · 自媒体真人线（降噪音频直接提取时间轴 + Gemini & MMS-FA 双检 + 波谷避让）
1. 调用标准脚本直接从降噪音频生成待核对字幕（自动执行 Silero VAD + MMS-FA 声学对齐、`burmese_asr_check.py` Gemini + MMS-FA 双检、波谷避让与 `burmese_linebreak.py` `<=23` 码位单行断行；若发现少句/多句、实词读错或错配音频则硬阻断并写 `02_A字幕/文案音频核对报告.md`，轻微口语微差标 `minor_text_diff` 黄色提示放行至 `#/review`）：
   `python3 scripts/stage_timer.py --stage A2_BUILD --project . -- python3 scripts/a2_build_srt.py --script 00_原片/文案.txt --keeps 01_A粗剪/keeps.json --valleys <波谷.csv> --audio 00_原片/<stem>-enhanced-v2.mp3 --out 02_A字幕/字幕_待核对.srt --out-meta 02_A字幕/a2_meta.json --out-check-report 02_A字幕/文案音频核对报告.md --max-chars 23`
2. **⏸ 达芬奇人工核对**：用户导入 `粗剪.xml` 与 `字幕_待核对.srt` 校准时间后导出至 `03_人工核对/`。
3. 运行锁定与门禁脚本（自动剥离 `+1h` 偏移与 `<b>` 标签，硬拦双行与可拆超 `23` 码位句子，保留不可拆长单词豁免，可选传 `--audio-dur-sec` 预警时间漂移）：
   `python3 scripts/stage_timer.py --stage A2_LOCK --project . -- python3 scripts/srt_lock.py 03_人工核对/<核对.srt> 03_人工核对 --max-chars 23`

### 分支 B · 口播 Flow AI 线（W7 · 免达芬奇核对）
1. 直接按 `clips.json` 语音区间与 `burmese_linebreak.py`（`<=23` 码位 + 长单词豁免）切分锁定（有分段对照时必传 `--segments` 以精确对齐每片台词；未传 `--segments` 时按各片语音时长比例切分并在合法原子边界落点，且 `a2_meta.json` 会标记 `needs_review=true`）：
   `python3 scripts/kb_a2.py --script 00_原片/文案.txt --clips 01_A粗剪/clips.json --out-dir 03_人工核对 [--segments 00_原片/segments.txt] --max-chars 23 --project-dir .`

## 5. 禁止事项
- **ASR 时间戳与人工试听优先**：以语音识别（ASR）时间戳与人工试听为准（**门禁全过 ≠ 内容对得上，以人工试听为准**）；**严禁凭波形能量（RMS/波峰）推算去推翻或覆盖已有准确对齐的原始字幕**；
- 严禁出现任何双行字幕或超过 `23` 码位且内部含合法边界（空格/`၊`/`။`）的句子；
- 严禁词内硬拆长单词（单个不可拆原子 `>23` 码位须触发长单词豁免独占一条）；
- 严禁 Unicode 归一化、擅改原文标点/尾随空格（CSV 外层仅剥外层包裹引号与 `""` 转义）或改动锁定后的文字/时间戳；
- 严禁漏字放行（`"".join(cues) == flat_script` 不一致立即阻断）。

## 6. 输出文件及格式
- **自媒体线**：`02_A字幕/字幕_待核对.srt`、`03_人工核对/SRT_LOCKED.srt`、`03_人工核对/SRT_LOCKED.sha256`
- **口播线（W7）**：`03_人工核对/字幕_待核对.srt`、`03_人工核对/SRT_LOCKED.srt`、`03_人工核对/SRT_LOCKED.sha256`、`03_人工核对/a2_meta.json`

## 7. 自检命令
`python3 scripts/verify_lock.py 03_人工核对 03_人工核对/SRT_LOCKED.srt`

## 8. 完成回报模板
```text
[A2 锁定完成] 字幕数: N | 最长条: <=23码位(豁免E条) | 偏移剥离: XXXXms | 自检: VERIFY_LOCK PASS
```

## 9. 失败处理
若报超 23 码位（可拆）、孤立组合符或双行，用 `burmese_linebreak.py` 重切或调整后重跑 `srt_lock.py` / `kb_a2.py`；若 `kb_a2.py` 报 `segments` 拼接与 `文案.txt` 不一致，逐字对齐段表再锁定。
