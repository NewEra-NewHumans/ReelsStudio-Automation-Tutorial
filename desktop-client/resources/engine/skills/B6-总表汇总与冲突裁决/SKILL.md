---
name: B6-总表汇总与冲突裁决
description: 阶段 B 第 6 步。运行 scripts/b6_merge.py（支持 --template R-xxx 透传节奏模板，缺省回退 R-001）汇总 B1-B5、完整保留经文卡与重点字、执行特效音效窗口裁决并留痕 dropped_reason，导出 srt_master.json 与 语义总表.csv，并分流至自媒体阶段 C（make_muse_tasks/run_stage_c）或口播 W8（compose_final）。
---

# 任务卡 B6 · 总表汇总、冲突裁决与双线分流

## 1. 目标
汇总 B1–B5 为唯一 `04_B语义/srt_master.json` 与 `04_B语义/语义总表.csv`（含裁剪留痕 `dropped_items` / `dropped_reason`），并按线别分流至下一阶段：
- **自媒体真人线**：调用 `make_muse_tasks.py` 派生 C1–C4 任务单，随后全自动运行 `run_stage_c.py` 并发生产阶段 C；
- **口播 Flow AI 线（W8）**：直接调用 `compose_final.py` 一键合成成片 + 伴随 7 轨时间线 XML（不出绿幕 C2 套件）。

## 2. 输入
- `03_人工核对/SRT_LOCKED.*`、`04_B语义/b1~b5_*.json`、`rules/*.json`、`templates/rhythm_fx/`

## 3. 前置检查命令
`python3 scripts/verify_lock.py 03_人工核对 04_B语义/b1_structure.json`

## 4. 执行步骤
1. 运行汇总与裁决（支持 `--template <R-xxx>` 与 `--templates-dir templates/rhythm_fx`；未传 `--template` 时自动读取 `b3_fx.json` 的 `template_id` 或回退 `R-001`，模板缺字段按 `rhythm_template.py` 回退 `R-001` 默认值；用 `stage_timer.py` 记录耗时）：
   `python3 scripts/stage_timer.py --stage B6 --project . -- python3 scripts/b6_merge.py --locked-dir 03_人工核对 --b-dir 04_B语义 --rules-dir rules --out-dir 04_B语义 [--template R-xxx]`
2. **双线分流执行**：
   - **自媒体真人线**：派生 C1–C4 任务单后直接进入阶段 C 并发编排（`run_stage_c.py`）：
     `python3 scripts/make_muse_tasks.py --master 04_B语义/srt_master.json --out-dir 04_B语义/Muse任务单 --video-name <视频名> [--media-dir "<固定路径>"]`
   - **口播 Flow AI 线（W8）**：跳过绿幕 C2 套件与独立 C1/C3 任务，直接进入 `C4` 任务卡中的 **W8 `compose_final.py`** 一键合成成片 + 伴随 7 轨 XML。

## 5. 禁止事项
- 严禁在 B6 按固定秒数截断经文卡（`scripture_duration_mode=auto_by_verse_length`）；
- 严禁手改 `语义总表.csv` 绕过锁定哈希校验或删除被裁项目的 `dropped_reason` 留痕。

## 6. 输出文件及格式
- `04_B语义/srt_master.json`、`04_B语义/语义总表.csv`
- 自媒体线附加：`04_B语义/Muse任务单/C1~C4.md`

## 7. 自检命令
`python3 scripts/verify_lock.py 03_人工核对 04_B语义/srt_master.json`

## 8. 完成回报模板
```text
[B6 完成] 模板: R-xxx | 句数: N | 经文卡: Z | 音效: S | 裁掉: D | 自检: VERIFY_LOCK PASS
```

## 9. 失败处理
重跑对应失败的 B 卡（修正 `b_table.tsv` / `b_meta.json` 后重跑 `build_b_from_table.py`）再重新执行 `b6_merge.py`。
