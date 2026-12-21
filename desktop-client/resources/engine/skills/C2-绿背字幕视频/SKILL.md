---
name: C2-绿背字幕视频
description: 阶段 C 第 2 步（仅自媒体真人线；支持 run_stage_c.py 与 C1/C3 并发）。强制通过 scripts/render_subs.py 调用内置新版 render_engine/vn_sub_cli.py（锁定条模式，-preset veryfast -crf 18）渲染纯绿(#00FF00)字幕视频并强校验 render_cues.json；严禁 PIL 手绘字幕；口播线不出绿幕 C2 套件（改由 W8 compose_final.py 直接烧录）。
---

# 任务卡 C2 · 绿背字幕视频渲染（仅自媒体真人线）

## 1. 目标
仅针对**自媒体真人线**：用只读 `SRT_LOCKED.srt`、`SRT_LOCKED.sha256` 与选定 `S` 编号，通过内置新版 `render_engine/vn_sub_cli.py`（锁定条模式）渲染高饱和纯绿（`#00FF00`）字幕视频（`1080×1920@30fps`，`-preset veryfast -crf 18`），并强制校验 `render_cues.json` 逐条无损一致。

> **E33 双线分流铁律**：**口播线（Flow AI 切片）严禁走本卡单独交付绿幕字幕套件！** 口播线字幕由 W8 `scripts/compose_final.py` 内部调用 `render_subs.py`（`--mode burn`）直接无损烧录进 `06_合成/成片.mp4` 并校验 `render_cues.json`。

## 2. 输入
- `03_人工核对/SRT_LOCKED.srt`、`03_人工核对/SRT_LOCKED.sha256`
- `04_B语义/srt_master.json`、`01_A粗剪/keeps.json`

## 3. 前置检查命令
`python3 scripts/verify_lock.py 03_人工核对 03_人工核对/SRT_LOCKED.srt`

## 4. 执行步骤
> **W10 并发推荐**：自媒体线可直接运行 `python3 scripts/run_stage_c.py --project-dir . ...`，自动并发调度 C2 并记录 `C2_GREEN_SUBS` 耗时至 `交接状态.md`。单独执行如下：
1. 执行统一封装脚本（自动以 `-preset veryfast -crf 18` 生成精确帧数纯绿底片 + 调用 `render_engine/vn_sub_cli.py render` + 强校验 `render_cues.json`；可用 `stage_timer.py` 记录耗时）：
   - `python3 scripts/stage_timer.py --stage C2 --project . -- python3 scripts/render_c2_green_subs.py --locked-sha 03_人工核对/SRT_LOCKED.sha256 --master 04_B语义/srt_master.json --keeps 01_A粗剪/keeps.json --out 05_C素材/绿背字幕/subs_green.mp4`
   - 或直接调用：`python3 scripts/render_subs.py --code <S-xxx> --locked-dir 03_人工核对 --keeps 01_A粗剪/keeps.json --out 05_C素材/绿背字幕/subs_green.mp4 [--offline]`
2. 抽帧核查单行不折行、无方框缺字、无塑形破坏、总帧数与 `keeps.json` 一致。

## 5. 禁止事项
- **严禁再用 PIL 手绘字幕**（禁止自写 PIL 字幕帧脚本，彻底杜绝方框缺字与断行破坏；无网环境请加 `--offline` 使用引擎内置样式库与字体）。
- **严禁口播线出绿幕 C2 套件**（口播线统一走 W8 `compose_final.py` 成片烧录）。
- **严禁擅改 `SRT_LOCKED.srt` 任何字符或时间戳**；严禁忽略 `render_cues.json` 校验失败；严禁改出透明 `.mov`。

## 6. 输出文件及格式
- `05_C素材/绿背字幕/subs_green.mp4`
- `05_C素材/绿背字幕/render_cues.json`（与 `SRT_LOCKED.sha256` 条数、文字、时间逐条一致）

## 7. 自检命令
`python3 scripts/verify_lock.py 03_人工核对 03_人工核对/SRT_LOCKED.srt`

## 8. 完成回报模板
```text
[C2 完成] S编号: S-xxx | 规格: 1080x1920@30fps #00FF00 | 校验: render_cues.json + VERIFY_LOCK PASS
```

## 9. 失败处理
若 `render_cues.json` 与 `SRT_LOCKED.sha256` 条数/文字/时间不一致，立即中止排查样式或锁定清单，严禁跳过校验交付。
