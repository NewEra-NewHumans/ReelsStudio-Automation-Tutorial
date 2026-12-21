---
name: B1-文案结构分类
description: 阶段 B 第 1 步（独立 Skill）。只读读取 SRT_LOCKED.srt，将整篇文案按 10 类段落切分并标注 6 类句子角色，同时输出不改原文的结构诊断建议，写入 04_B语义/b1_structure.json。
---

# 任务卡 B1 · 文案结构分类与诊断建议（W9 表格化）

## 1. 目标
基于只读的 `SRT_LOCKED.srt`，在 `04_B语义/b_table.tsv` 中逐句填写 `段落类型` 与 `句子角色` 两列，并在 `04_B语义/b_meta.json` 中填写 `structure_advice`（及按需填写 `sections`），通过 `scripts/build_b_from_table.py` 生成并校验 `04_B语义/b1_structure.json`（不修改原文或时间戳）。

## 2. 输入
- `03_人工核对/SRT_LOCKED.srt` 与 `03_人工核对/SRT_LOCKED.sha256`
- `rules/段落策略矩阵.json`、`schemas/b1_structure.schema.json`
- `04_B语义/b_table.tsv` 与 `04_B语义/b_meta.json`（若未初始化，先用模板脚本生成）

## 3. 前置检查与建表命令
1. 锁定校验：`python3 scripts/verify_lock.py 03_人工核对 03_人工核对/SRT_LOCKED.srt`
2. 初始化语义表模板（B1 前执行一次；若 `04_B语义/b_table.tsv` 与 `b_meta.json` 已存在则直接复用，勿覆盖；支持 `--template R-xxx` 注入需求表 L 列节奏模板）：
   `python3 scripts/make_b_table_template.py --locked-dir 03_人工核对 --out-dir 04_B语义 [--template R-001]`

## 4. 执行步骤
1. 读取 `04_B语义/b_table.tsv`（UTF-8、Tab 分隔，14 列：`序号 | 原文（只读） | 段落类型 | 句子角色 | 重点字 | 重点字效果 | S编号 | 运镜 | 缩放起 | 缩放止 | 闪白 | 音效角色 | 经文卡ID | 备注`）与 `04_B语义/b_meta.json`。
2. **仅填写 B1 负责的两列**（其余 B2–B5 列留空或保留原值，`序号` 与 `原文（只读）` 严格只读）：
   - `段落类型`（10 类枚举）：`开场钩子`、`痛点共鸣`、`经文引入`、`讲解阐释`、`故事见证`、`转折亮点`、`应用劝勉`、`祷告`、`呼召互动CTA`、`结尾祝福`；
   - `句子角色`（6 类枚举）：`钩子`、`普通`、`重点`、`金句`、`经文`、`CTA`。
3. 更新 `04_B语义/b_meta.json` 中的 B1 字段：
   - `structure_advice`（必填）：`hook_strength`、`cta_completeness`、`scripture_timing`、`pacing_review`、`suggestions`（数组，仅提结构诊断建议，绝不改字）；
   - `sections`（按需）：默认由 `build_b_from_table.py` 按 `b_table.tsv` 相邻相同 `段落类型` 自动合并分段；**仅当相邻两段同属同一 `段落类型` 需手动拆段，或需补充 `summary` 时**，填写含 `section_id`、`section_type`、`start_cue`、`end_cue`、`summary` 的段落数组（须连续覆盖 `1..N`）。
4. 运行转换与校验（可在 B5 全部填表后统一执行，或各必填前置字段齐备后按阶段验证；推荐传 `--stage-timer-dir .` 或套 `scripts/stage_timer.py` 记录耗时至 `交接状态.md`）：
   `python3 scripts/build_b_from_table.py --locked-dir 03_人工核对 --out-dir 04_B语义 [--template R-xxx] --stage-timer-dir .`
   > **W12 节奏模板联动**：若 `b_meta.json` 指定了 `template_id`（如 `R-001`），`rhythm_template.py` 中的 `section_overrides`（如 `祷告` 禁用特效/音效/重点字、`开场钩子` 最多 2 个特效）会自动透传至后续 B3/B6 裁决（缺省或缺失字段均回退 `R-001`）。

## 5. 禁止事项
- **严禁编写 Python 脚本（如 build_b.py 等一次性脚本）生成 B1–B5 JSON；LLM 只允许填写 b_table.tsv 与 b_meta.json 并调用 scripts/build_b_from_table.py。**
- 严禁修改 `b_table.tsv` 中的 `序号`、`原文（只读）` 或修改 `SRT_LOCKED.srt` 原文案与时间戳；
- 严禁使用 10 类 `段落类型` 与 6 类 `句子角色` 枚举之外的名称；严禁改动 B2–B5 负责的列与元数据字段。

## 6. 输出文件及格式
- 填写更新：`04_B语义/b_table.tsv`（`段落类型`、`句子角色` 列）、`04_B语义/b_meta.json`（`structure_advice`、可选 `sections`）
- 编译产物：`04_B语义/b1_structure.json`（由 `scripts/build_b_from_table.py` 生成）

## 7. 自检命令
```bash
python3 scripts/build_b_from_table.py --locked-dir 03_人工核对 --out-dir 04_B语义
python3 scripts/verify_lock.py 03_人工核对 04_B语义/b1_structure.json
```

## 8. 完成回报模板
```text
[B1 完成] 段落数: M | 覆盖句数: N | 填表: 04_B语义/b_table.tsv + b_meta.json | 产物: 04_B语义/b1_structure.json | 自检: VERIFY_LOCK PASS
```

## 9. 失败处理
核对 `b_table.tsv` 行数（须匹配 `1..N`）、`原文（只读）` 未被改写、枚举拼写及 `sections` 的 `start_cue`/`end_cue` 连续覆盖范围后修复重测。
