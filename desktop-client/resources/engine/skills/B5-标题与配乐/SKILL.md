---
name: B5-标题与配乐
description: 阶段 B 第 5 步（独立 Skill）。结合原片头顶安全区写 0-5s 透明标题 PNG GPT 提示词，并从内置正式 assets_catalog/music_catalog.json 选曲（排除禁用曲，严禁占位曲），输出 04_B语义/b5_title_bgm.json。
---

# 任务卡 B5 · 标题字提示词、正式 BGM 选曲与全表编译（W9 表格化）

## 1. 目标
产出片头 `0–5s` 透明标题 PNG 的 GPT 提示词（避让人物头顶安全区）与正式库配乐方案并写入 `04_B语义/b_meta.json`，随后调用 `scripts/build_b_from_table.py` 将 `b_table.tsv` 与 `b_meta.json` 编译为全套 `04_B语义/b1..b5_*.json`（含 `b5_title_bgm.json`）并逐一锁定校验。

## 2. 输入
- `03_人工核对/SRT_LOCKED.*`、`04_B语义/b_table.tsv`（已完成 B1–B4）、`04_B语义/b_meta.json`
- `assets_catalog/music_catalog.json`（196 首，含禁用标记）
- K 列原片截图（如有，用于核查人物头顶安全区）、`schemas/b5_title_bgm.schema.json`

## 3. 前置检查命令
1. 锁定校验：`python3 scripts/verify_lock.py 03_人工核对 03_人工核对/SRT_LOCKED.srt`
2. 确认 `04_B语义/b_table.tsv` 与 `04_B语义/b_meta.json` 已存在且已完成 B1–B4 对应列与字段。

## 4. 执行步骤
1. **填写 `04_B语义/b_meta.json` 的 `title` 对象**（B5 不改动 `b_table.tsv` 表格列）：
   - 取 `开场钩子` 原文核心词写 `title_text` 与 `gpt_prompt`（`1080x1920` 透明底 PNG，默认 `0–5s`：`show_start_sec: 0`、`show_end_sec: 5`、`size: "1080x1920"`、`transparent_bg: true`；**W12 模板联动**：若选用的节奏模板 `rhythm.title_sec` 为其他秒数如 `3`，可同步对齐 `show_end_sec` 并透传给 `b6_merge.py` / `build_multitrack_xml.py` / `compose_final.py --title-sec`）；
   - 若原片人物头顶偏高接近屏幕顶边，提示词须明确将文字压缩至画面最上方 `18%~25%` 安全区避免挡脸。
2. **填写 `04_B语义/b_meta.json` 的 `bgm` 对象**：
   - 从 `assets_catalog/music_catalog.json` 按主导情绪选 1 首正式曲目写入 `track_path` 与 `mood`（**绝对排除 `粉色/感恩与喜乐 Version 2.mp3`**，严禁选禁用曲或占位曲；可参考模板 `rhythm.bgm.preferred_moods` 与 `banned_tracks`）；
   - 保持 `relative_db: -10`（或模板 `rhythm.bgm.relative_db`）、`duck_note`（说明祷告/经文卡时段音量抬升策略，模板默认 `+3dB`）、`banned_checked: true`。
3. **编译并校验全套 B1–B5 JSON**：
   - 运行 `python3 scripts/build_b_from_table.py --locked-dir 03_人工核对 --out-dir 04_B语义 [--template R-xxx] --stage-timer-dir .`（自动由 `stage_timer.py` 追加耗时到 `交接状态.md`），从 `b_table.tsv` + `b_meta.json` 一次性生成 `b1_structure.json`、`b2_style.json`、`b3_fx.json`、`b4_scripture.json`、`b5_title_bgm.json`；
   - 逐一运行 `verify_lock.py` 校验 `b1..b5_*.json`（含 `04_B语义/b5_title_bgm.json`）。

## 5. 禁止事项
- **严禁编写 Python 脚本（如 build_b.py 等一次性脚本）生成 B1–B5 JSON；LLM 只允许填写 b_table.tsv 与 b_meta.json 并调用 scripts/build_b_from_table.py。**
- 严禁选用 `粉色/感恩与喜乐 Version 2.mp3`；严禁写占位、合成或未入库音乐文件（如含 `placeholder` / `dummy` / `synth_`）；
- 严禁修改 `b_table.tsv` 中的锁定原文或破坏 B1–B4 已填列。

## 6. 输出文件及格式
- 填写更新：`04_B语义/b_meta.json`（`title`、`bgm`）
- 编译产物：`04_B语义/b5_title_bgm.json`（以及同批生成的 `b1_structure.json` ~ `b4_scripture.json`）

## 7. 自检命令
```bash
python3 scripts/build_b_from_table.py --locked-dir 03_人工核对 --out-dir 04_B语义
python3 scripts/verify_lock.py 03_人工核对 04_B语义/b1_structure.json
python3 scripts/verify_lock.py 03_人工核对 04_B语义/b2_style.json
python3 scripts/verify_lock.py 03_人工核对 04_B语义/b3_fx.json
python3 scripts/verify_lock.py 03_人工核对 04_B语义/b4_scripture.json
python3 scripts/verify_lock.py 03_人工核对 04_B语义/b5_title_bgm.json
```

## 8. 完成回报模板
```text
[B5 完成] 标题: <文案> | 正式配乐: <曲名> (-10dB, 非禁用) | 产物: 04_B语义/b5_title_bgm.json (含 B1-B5 全套转换) | 自检: VERIFY_LOCK PASS
```

## 9. 失败处理
若选中禁用曲/占位曲或 `build_b_from_table.py` 报前置表格校验错，回退 `music_catalog.json` 同色系次选或修正对应表列后重跑转换与校验。
