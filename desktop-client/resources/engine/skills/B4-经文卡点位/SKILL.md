---
name: B4-经文卡点位
description: 阶段 B 第 4 步（独立 Skill）。识别完整经文引用段（不设时长上限，随覆层与文案长度自然跑），读取需求表 I 列背景与 J 列 O 编号（默认 O-250 / #23），输出 04_B语义/b4_scripture.json。
---

# 任务卡 B4 · 经文卡点位（不限时长 · 完整覆盖 · W9 表格化）

## 1. 目标
识别口播中的经文引用句段，在 `04_B语义/b_table.tsv` 中标注连续 `经文卡ID` 列并在 `04_B语义/b_meta.json` 中填写 `scripture_cards`（不设时长上限，由 `scripts/build_b_from_table.py` 根据表格行自动计算 `cue_start`/`cue_end`/`start_sec`/`end_sec`），编译产出 `04_B语义/b4_scripture.json`。

## 2. 输入
- `03_人工核对/SRT_LOCKED.*`、`04_B语义/b_table.tsv`、`04_B语义/b_meta.json`
- 需求表 I 列（背景链接，空=`#23`）与 J 列（O 编号，空=`O-250`）
- `assets_catalog/scripture_bg_catalog.md`、`assets_catalog/01_字幕与覆层资源表_S_O.csv`、`schemas/b4_scripture.schema.json`

## 3. 前置检查命令
1. 锁定校验：`python3 scripts/verify_lock.py 03_人工核对 03_人工核对/SRT_LOCKED.srt`
2. 确认或初始化语义表（若 `04_B语义/b_table.tsv` 与 `b_meta.json` 已存在则直接复用，勿覆盖）：
   `python3 scripts/make_b_table_template.py --locked-dir 03_人工核对 --out-dir 04_B语义`

## 4. 执行步骤
1. 识别经文引入与引文句段，核实书卷章节出处与正文（若出处或正文不明确立即停下问用户，绝不自创）。
2. **仅填写 B4 负责的 `04_B语义/b_table.tsv` 一列——`经文卡ID`**：
   - 将整段经文朗读与出处覆盖的**连续行**填入同一 `经文卡ID`（如 `SC-01`、`SC-02`）；
   - **不设固定 4–7 秒时长上限**，由字幕库覆层随经文文案长度自然跑；同一 `经文卡ID` 必须连续无间断，脚本会自动按表格起止行计算 `cue_start`、`cue_end`、`start_sec`、`end_sec`。
3. **填写 `04_B语义/b_meta.json` 的 `scripture_cards` 数组**（确认 `scripture_duration_mode: "auto_by_verse_length"`，编译时写入 `duration_mode: "auto_by_verse_length"`）：
   - 每张卡填写：`card_id`（与表格 `经文卡ID` 一一对应）、`mode`（`Muse_B_静态卡` 或 `Muse_C_滚动片段`）、`o_code`（优先需求表 J 列，空=`O-250`；较长经文段可选 `Muse_C_滚动片段` 如 `O-045` / `O-332~O-337` 等覆层编号）、`bg_id`（优先 I 列，空=`#23`）、`reference`（书卷章节出处）；
   - `verse_text` 可选：填写经文正文，若省略或留空由 `build_b_from_table.py` 自动拼接对应行锁定句原文。
4. 运行转换与校验（可在 B5 全部填表后统一执行，或各必填前置字段齐备后按阶段验证；推荐传 `--stage-timer-dir .` 或套 `scripts/stage_timer.py` 记录耗时至 `交接状态.md`）：
   `python3 scripts/build_b_from_table.py --locked-dir 03_人工核对 --out-dir 04_B语义 [--template R-xxx] --stage-timer-dir .`
   > **W12 模板参考**：经文卡最小间隔 `scripture_min_gap_sec`（`R-001` 默认 `30s`）支持随 `templates/rhythm_fx/<R-xxx>/template.json` 中的 `rhythm.b6_density` 模板化调整，而 `scripture_duration_mode: "auto_by_verse_length"` 始终保底不截断。

## 5. 禁止事项
- **严禁编写 Python 脚本（如 build_b.py 等一次性脚本）生成 B1–B5 JSON；LLM 只允许填写 b_table.tsv 与 b_meta.json 并调用 scripts/build_b_from_table.py。**
- 严禁因固定秒数上限拦腰截断经文朗读或漏掉下半句引文；严禁在同一 `经文卡ID` 中间跳行断档；
- 严禁篡改经文原文或自创出处；严禁改动非 B4 负责的表格列。

## 6. 输出文件及格式
- 填写更新：`04_B语义/b_table.tsv`（`经文卡ID` 列）、`04_B语义/b_meta.json`（`scripture_cards`、`scripture_duration_mode`）
- 编译产物：`04_B语义/b4_scripture.json`（由 `scripts/build_b_from_table.py` 生成）

## 7. 自检命令
```bash
python3 scripts/build_b_from_table.py --locked-dir 03_人工核对 --out-dir 04_B语义
python3 scripts/verify_lock.py 03_人工核对 04_B语义/b4_scripture.json
```

## 8. 完成回报模板
```text
[B4 完成] 经文卡: K 张 (不限时长，完整覆盖朗读) | 填表: 04_B语义/b_table.tsv + b_meta.json | 产物: 04_B语义/b4_scripture.json | 自检: VERIFY_LOCK PASS
```

## 9. 失败处理
经文出处模糊时停等人工确认；若报表格 `经文卡ID` 不连续或与 `b_meta.json` 的 `scripture_cards` 不一致，对齐后重跑转换与校验。
