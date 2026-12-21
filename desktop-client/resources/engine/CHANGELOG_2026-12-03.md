# 自动剪辑工作流 更新日志 · v2.1.2 (2026-12-03)

> 本版本在 `v2.1.1` 基础上合入并工程优化了 Muse 一线实战（视频 1 / 视频 3）反馈的两项 `scripts/compose_final.py` 核心稳定性与画质修复，刷新全量工作簿、文档、`VERSION.json`（936 个追踪文件）与 `自动剪辑工作流_Muse部署包.zip`。

---

## 一、核心改动摘要

1. **动态运镜超采样抗抖动（`--zoom-ss`，合入自 Muse 视频 1 实测修复 + 静态快路径优化）**
   - **背景**：Pass 1 的 `scale`/`crop` 需截断至偶整数宽高与整数裁剪偏移，缓慢推拉镜头在 1080×1920 原分辨率下会以约 `2px` 台阶步进，视觉呈周期性抖动。
   - **实现**：
     - `compose_final.py` 的 `build_pass1_filtergraph()`、`compose_final()` 与 CLI 新增 `--zoom-ss`（默认 `3`，传 `1` 关闭），存在动态时间相关缩放（检测 `zoom_expr` 中的 `n` 变量）时在 `3240×5760`（`target * zoom_ss`）完成缩放裁剪，再经 `scale=1080:1920:flags=lanczos` 缩回目标分辨率，把整数台阶压缩为亚像素平滑运动。
     - **静态快路径**：当全片为静态缩放（`zoom_expr` 不含 `n`，如纯祷告 `1.0000`）时自动按 `eff_ss=1` 直通，免除无意义的 3 倍超采样开销。

2. **单趟平衡二叉树 QC 抽帧 + 滤镜内联缩略图 + 异常自动分批兜底（合入并提速 Muse 视频 3 修复）**
   - **背景**：原线性拼接 `eq(n,f0)+eq(n,f1)+...` 约 100 项时可触发老版本 FFmpeg 表达式解析递归栈深度溢出（`Cannot allocate memory`）；单纯改 `chunk_size=25` 分 4 趟解码整片会成倍拖慢 `COMPOSE_QC_COLLAGE`（100 帧实测约 `4.72s`）。
   - **实现**：
     - 新增 `build_qc_select_expr()`，用平衡二叉树归约构造 `((eq(n,...)+eq(n,...))+...)`，将 AST 递归深度从 `O(N)` 降至 `ceil(log2(N)) + 1`（100 帧深度仅 `<= 8`）。
     - 新增 `build_qc_extract_vf()` 与 `_extract_qc_frames()`：优先在**单趟 FFmpeg 解码**内完成选帧并直接 `scale=270:480:flags=lanczos` 输出拼图所需小图（实测 1500 帧抽 100 帧耗时 **`0.81s`**，较分批全分辨率抽帧 **`4.72s` 提速约 `5.8×`**；若 `vf` 超 3000 字符自动切 `-filter_script:v`）。
     - 保留 `chunk_size=25` 分批逻辑作为极端异常自动兜底（同样内联 `270×480` 缩放），并在 `build_qc_collage()` 中跳过已匹配目标尺寸缩略图的重复 PIL 重采样。

---

## 二、同步更新文件与验收闭环

- 代码与测试：`scripts/compose_final.py`、`tests/test_w8_compose_final.py`、`tests/test_w0_version_and_timer.py`、`tests/test_w13_bundle.py`。
- 文档、工作表与部署包：`README_上岗指南.md`、`skills/00_自动剪辑工作流-总控/SKILL.md`、`skills/C4-多轨合成与质检/SKILL.md`、`scripts/build_workbook.py`、`自动剪辑工作流_表技一体工作表.xlsx`、`scripts/pack_muse_bundle.py`、`muse_bundle/00_自动剪辑工作流_单文件全合一版.md`、`VERSION.json`（`v2.1.2`）与 `自动剪辑工作流_Muse部署包.zip`。
- **与正在进行的自媒体 9 支流水线关系**：自媒体线不调用 `compose_final.py`，可继续无中断跑完；全部完成后同步本 `v2.1.2` 部署包即可消除两处版本漂移并保持 `selftest.py` 全绿通过。
