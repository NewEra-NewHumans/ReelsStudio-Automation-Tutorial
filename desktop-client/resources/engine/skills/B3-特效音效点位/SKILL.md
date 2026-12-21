---
name: B3-特效音效点位
description: 阶段 B 第 3 步（独立 Skill）。结合 templates/rhythm_fx 模板、Fusion 坐标系换算铁律（Y_Fusion = 1 - Y_图像）、音画同点闪白与新版电平(-4~-8dB)，输出 04_B语义/b3_fx.json。
---

# 任务卡 B3 · 特效、人脸坐标与音效点位规划（W9 表格化）

## 1. 目标
结合选定特效节奏模板（如 `R-001`）与原片分辨率/人脸 Fusion 坐标，在 `04_B语义/b_table.tsv` 中填写特效音效六列，并在 `04_B语义/b_meta.json` 中填写 `template_id` 与 `fx`，通过 `scripts/build_b_from_table.py` 编译产出 `04_B语义/b3_fx.json`。

## 2. 输入
- `03_人工核对/SRT_LOCKED.*`、`04_B语义/b_table.tsv`（已含 B1 `段落类型`/`句子角色`）、`04_B语义/b_meta.json`
- `templates/rhythm_fx/registry.json` 与对应 `<template_id>/template.json`
- `assets_catalog/sfx_catalog.json`、需求表 K 列原片链接（如有）与 L 列模板编号
- `rules/段落策略矩阵.json`、`rules/密度规则.json`、`rules/人脸坐标与运镜规范.json`、`schemas/b3_fx.schema.json`

## 3. 前置检查命令
1. 锁定校验：`python3 scripts/verify_lock.py 03_人工核对 03_人工核对/SRT_LOCKED.srt`
2. 确认或初始化语义表（若 `04_B语义/b_table.tsv` 与 `b_meta.json` 已存在则直接复用，勿覆盖）：
   `python3 scripts/make_b_table_template.py --locked-dir 03_人工核对 --out-dir 04_B语义`

## 4. 执行步骤
1. **填写 `04_B语义/b_meta.json` 的 `template_id` 与 `fx`（E6/E7 分辨率与人脸坐标铁律）**：
   - `template_id`：优先读取需求表 L 列，留空默认 `R-001`；
   - `fx.source_size`：记录原片规格（如 `1080x1632` 或 `1080x1920`），设置 `fx.base_scale`（`>=1.0`，不填由脚本按 `source_size` 自动计算）；
   - `fx.pivot_space` 与 `fx.face_pivot`：
     - 有 K 列原片时必抽帧实测人脸中心：若量取自上而下图像坐标，标 `pivot_space: "image"`（或手动换算 `Y_Fusion = 1.0 - Y_图像` 后标 `pivot_space: "fusion"`）；
     - 无原片时采用盲选默认 `pivot_space: "fusion"`、`face_pivot: {"x": 0.50, "y": 0.64}`（核心区间 `0.614~0.675`，常规上限 `0.708`；`fusion` 空间 `y < 0.45` 会触发 `E7 GUARDRAIL` 拦截）；
   - 可选 `fx.event_overrides`：按句序号键（如 `"1"`）配置跨句 `end_cue`、`end_f`、`end_f_offset`、`flash_center_f`、`sfx_frame`、`sfx_db`、`sfx_file`、`priority_role`、`requires_zapsplat_attribution` 等精细覆写。
2. **仅填写 B3 负责的 `04_B语义/b_table.tsv` 六列**（`运镜 | 缩放起 | 缩放止 | 闪白 | 音效角色 | 备注`）：
   - `运镜`：`静止定帧`、`跳切变景`、`关键帧缓推`、`关键帧缓拉`（无事件行留空；若仅配闪白/音效而 `运镜` 留空，脚本自动按 `静止定帧` 生成事件）；
   - `缩放起`、`缩放止`：**留空则自动读取模板 `zoom_presets`**（如 `R-001`：`静止定帧 [1.0, 1.0]`、`关键帧缓推 [1.0, 1.12]`、`跳切变景 [1.15, 1.22]`、`关键帧缓拉 [1.10, 1.0]`），需微调时填浮点数；
   - `闪白`：仅限 `5帧柔和闪白`、`7帧暖金闪白` 或留空；
   - `音效角色`：填 `assets_catalog/sfx_catalog.json` 中的 `roles` 键名（或留空），默认采用模板实测电平：`hit_big -4dB`、`ding_list -5dB`、`bowl / amen_correct -6dB`、`page_flip / whoosh_soft -7dB`、`swish_fast -8dB`；
   - `备注`：记录点位动机、跨句缓推或 Zapsplat 署名提示等备注信息。
   - **节奏与音画同点（E8）**：`ding_list`/`bowl` 与 `hit_big` 尽量同帧配 `5帧柔和闪白`（常规相邻焦点特效 `>=8s`，开场 3s 内最多 2 个，冲突时宁缺勿撞）；`page_flip` 对齐经文卡入场；**`祷告` 段严格零特效、零闪白、零音效**。
3. 运行转换与校验（可在 B5 全部填表后统一执行，或各必填前置字段齐备后按阶段验证；支持 `--template R-xxx` 覆盖 `template_id` 且推荐传 `--stage-timer-dir .` 或套 `scripts/stage_timer.py` 记录耗时至 `交接状态.md`）：
   `python3 scripts/build_b_from_table.py --locked-dir 03_人工核对 --out-dir 04_B语义 [--template R-xxx] [--templates-dir templates/rhythm_fx] --stage-timer-dir .`
   > **W12 模板透传**：`rhythm_template.py` 支持从 `templates/rhythm_fx/` 校验与解析 `zoom_presets`、`flash_presets`、`sfx_db_defaults`、`forbidden_sfx_roles`、`b3_motion_mix` 与 `section_overrides`，缺省或缺失字段均自动回退 `R-001` 默认值。

## 5. 禁止事项
- **严禁编写 Python 脚本（如 build_b.py 等一次性脚本）生成 B1–B5 JSON；LLM 只允许填写 b_table.tsv 与 b_meta.json 并调用 scripts/build_b_from_table.py。**
- **严禁把图像自上而下坐标直接当 Fusion 坐标写入**（如把 `0.288` 直接标为 `fusion` 会触发 `y < 0.45` 护栏拦截）；
- 严禁在 `祷告` 段放任何特效（非 `静止定帧` 运镜或缩放变化）、闪白或音效；严禁使用模板禁用音效角色（`laugh`、`cash_register`、`game_error`、`explosion`、`tank_gun`）及 `sfx_catalog.json` 之外的未知角色。

## 6. 输出文件及格式
- 填写更新：`04_B语义/b_table.tsv`（`运镜`、`缩放起`、`缩放止`、`闪白`、`音效角色`、`备注` 列）、`04_B语义/b_meta.json`（`template_id`、`fx`）
- 编译产物：`04_B语义/b3_fx.json`（由 `scripts/build_b_from_table.py` 生成）

## 7. 自检命令
```bash
python3 scripts/build_b_from_table.py --locked-dir 03_人工核对 --out-dir 04_B语义
python3 scripts/verify_lock.py 03_人工核对 04_B语义/b3_fx.json
```

## 8. 完成回报模板
```text
[B3 完成] 模板: R-xxx | Pivot: (x,y)[space] | 闪白: F | 音效: S | 填表: 04_B语义/b_table.tsv + b_meta.json | 产物: 04_B语义/b3_fx.json | 自检: VERIFY_LOCK PASS
```

## 9. 失败处理
若报 `E7 GUARDRAIL`（`y < 0.45`），核对并切换 `pivot_space: "image"` 或正确换算 `1 - Y_图像`；若报祷告段违规或禁用音效角色，修正 `b_table.tsv` 对应单元格后重测。
