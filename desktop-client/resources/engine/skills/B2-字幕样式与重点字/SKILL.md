---
name: B2-字幕样式与重点字
description: 阶段 B 第 2 步（独立 Skill）。优先读取需求表 H 列 S 编号（留空按段落策略选），按段落策略标出每句最多 1 个关键词（不设全片重点字高亮占比上限），输出 04_B语义/b2_style.json。
---

# 任务卡 B2 · 字幕样式与重点字选定（W9 表格化）

## 1. 目标
结合需求表 H 列（或字幕库）与 `b_table.tsv` 段落分类，在 `04_B语义/b_table.tsv` 中填写 `S编号`、`重点字`、`重点字效果` 三列，并在 `04_B语义/b_meta.json` 中填写 `style`，通过 `scripts/build_b_from_table.py` 编译产出 `04_B语义/b2_style.json`。

## 2. 输入
- `03_人工核对/SRT_LOCKED.*`、`04_B语义/b_table.tsv`（已含 B1 `段落类型`/`句子角色`）、`04_B语义/b_meta.json`
- 需求表 H 列指定 S 编号（如有）、`assets_catalog/01_字幕与覆层资源表_S_O.csv`
- `rules/段落策略矩阵.json`、`rules/密度规则.json`、`schemas/b2_style.schema.json`

## 3. 前置检查命令
1. 锁定校验：`python3 scripts/verify_lock.py 03_人工核对 03_人工核对/SRT_LOCKED.srt`
2. 确认或初始化语义表（若 `04_B语义/b_table.tsv` 与 `b_meta.json` 已存在则直接复用，勿覆盖）：
   `python3 scripts/make_b_table_template.py --locked-dir 03_人工核对 --out-dir 04_B语义`

## 4. 执行步骤
1. 读取需求表 H 列 S 编号（若已填如 `S-801` 则直接使用，留空默认 `S-801` 或从字幕库选取），写入 `04_B语义/b_meta.json` 的 `style` 对象：
   - `main_s_code`（必填，格式 `^S-[0-9]+$`）；
   - `quote_s_code`（可选，金句样式）、`cta_s_code`（可选，CTA 样式），无则留空 `""`。
2. **仅填写 B2 负责的 `04_B语义/b_table.tsv` 三列**（14 列表头中 `序号 | 原文（只读） | ... | 重点字 | 重点字效果 | S编号 | ...`）：
   - `S编号`：主句填 `main_s_code`（模板默认已预填 `S-801`，若需求表 H 列有指定或金句/CTA 换套则逐行填写对应 `S-xxx`；留空回落至 `style.main_s_code`）；
   - `重点字`：对照该行 `段落类型` 策略标出每句最多 1 个关键词（**`祷告` 段严格不标**；其余段落按策略标注，**不设全片高亮总数/占比上限**；非空值**必须为该行 `原文（只读）` 的精确逐字子串**）；
   - `重点字效果`：有 `重点字` 时填效果名（如 `高亮放大`、`高亮`，留空由脚本默认 `高亮放大`）；无 `重点字` 时留空或填 `无`。
3. 运行转换与校验（可在 B5 全部填表后统一执行，或各必填前置字段齐备后按阶段验证；推荐传 `--stage-timer-dir .` 或套 `scripts/stage_timer.py` 记录耗时至 `交接状态.md`）：
   `python3 scripts/build_b_from_table.py --locked-dir 03_人工核对 --out-dir 04_B语义 [--template R-xxx] --stage-timer-dir .`
   > **W12 节奏模板参考**：标注密度与风格可参考所选模板（`templates/rhythm_fx/<R-xxx>/template.json`）中的 `rhythm.b2_keywords`（如 `R-001` 默认 `keyword_ratio=0.6`、`max_keywords_per_cue=1`）及 `section_overrides`（`祷告` 段 `keyword_enabled=false`）；缺失字段自动回退 `R-001`。

## 5. 禁止事项
- **严禁编写 Python 脚本（如 build_b.py 等一次性脚本）生成 B1–B5 JSON；LLM 只允许填写 b_table.tsv 与 b_meta.json 并调用 scripts/build_b_from_table.py。**
- 严禁修改 `原文（只读）`、在原文中插入符号或重断行（`重点字` 须为原句精确子串）；
- 严禁在 `祷告` 段标注重点字；严禁新制字体套装或改动非 B2 列。

## 6. 输出文件及格式
- 填写更新：`04_B语义/b_table.tsv`（`S编号`、`重点字`、`重点字效果` 列）、`04_B语义/b_meta.json`（`style`）
- 编译产物：`04_B语义/b2_style.json`（由 `scripts/build_b_from_table.py` 生成）

## 7. 自检命令
```bash
python3 scripts/build_b_from_table.py --locked-dir 03_人工核对 --out-dir 04_B语义
python3 scripts/verify_lock.py 03_人工核对 04_B语义/b2_style.json
```

## 8. 完成回报模板
```text
[B2 完成] 主样式: S-xxx | 重点句数: K/N | 填表: 04_B语义/b_table.tsv + b_meta.json | 产物: 04_B语义/b2_style.json | 自检: VERIFY_LOCK PASS
```

## 9. 失败处理
核对 `重点字` 为对应行 `原文（只读）` 精确子串、`祷告` 段 `重点字` 为空且 `S编号` 符合 `^S-[0-9]+$` 后重跑转换与校验。
