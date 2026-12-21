---
name: C1-经文卡与经文片段
description: 阶段 C 第 1 步（自媒体线，支持 run_stage_c.py 与 C2/C3 并发）。强制通过内置 render_engine/vn_sub_cli.py（由 render_c1_card.py 默认调用）按 b4_scripture.json 的 o_code（如 C-O333-DYN18-VH1440 / O-250 / O-045 / C-O288）渲染官方经文覆层，有网走云端、断网自动读包内 render_engine/r2/json/O-*.json，严禁用 PIL 画深蓝框兜底。
---

# 任务卡 C1 · 经文卡与经文滚动片段制作

## 1. 目标
产出 `1080×1920`、`30fps`、无音频轨的官方覆层经文卡 / 滚动片段 MP4 存入 `05_C素材/经文卡/`（不设时长上限，覆层按文案长度自然运行）。

## 2. 输入
- `04_B语义/Muse任务单/C1_经文卡任务单.md`、`04_B语义/b4_scripture.json`、`03_人工核对/SRT_LOCKED.srt`
- 官方渲染器：`scripts/render_c1_card.py`（默认 `--engine official` → 强制调用内置 `render_engine/vn_sub_cli.py render --code <o_code>`；有网走云端，断网加 `--offline` 自动读包内 `render_engine/r2/json/O-*.json` 与 `render_engine/fonts/`，**全链路皆按官方编号本尊渲染**）

## 3. 前置检查命令
`python3 -c "import json; d=json.load(open('04_B语义/srt_master.json',encoding='utf-8')); print('C1_CARDS', len(d['scripture_cards']))"`

## 4. 执行步骤
> **W10 并发推荐**：自媒体线可直接运行 `python3 scripts/run_stage_c.py --project-dir . ...`，自动以 `--engine official` 与 C2/C3 并发执行，写入 `05_C素材/经文卡/c1_render_report.json` 与 `05_C素材/assets_manifest.json`（含 `c1_render.engine == "vn_sub_cli"`），并在 `交接状态.md` 记录 `C1_SCRIPTURE_CARDS` 耗时。单独执行如下：
1. 若无经文卡（或口播线按标准流程不单独交付经文卡散件），直接跳过并回报 0 个；
2. 统一调用 `render_c1_card.py`（默认 `--engine official`，自动按每张卡的 `o_code` 如 `C-O333-DYN18-VH1440` / `O-250` 走 `render_engine/vn_sub_cli.py render`，切出 `SRT_LOCKED.srt` 对应行并做底图 2x 无拉伸缓推，有网走云端，无网加 `--offline` 仍走包内官方 JSON）：
   `python3 scripts/render_c1_card.py --b4 04_B语义/b4_scripture.json --bg <正式背景图> --locked-srt 03_人工核对/SRT_LOCKED.srt --out-dir 05_C素材/经文卡 --preset veryfast --crf 18 --stage-timer-dir .`
3. 统一校验分辨率 `1080×1920`、`30fps`、无音轨、实测帧数精确匹配 `round(duration * fps)`，且 `05_C素材/经文卡/c1_render_report.json` 必须显示 `"engine": "vn_sub_cli"` 与 `"official": true`。

## 5. 禁止事项
- **严禁使用 PIL 离线兜底（`--engine pil_fallback` / 画深蓝半透圆角框+黄色十字架）替代官方 `O-*` / `C-O*` 覆层编号！** Harness 门禁 `G_PLACEHOLDER` 会直接硬拒 `pil_fallback` / `C1_FALLBACK_PASS`；
- 严禁出现 `▯` 方框缺字或缅文塑形破坏；
- 严禁使用占位背景或带水印的 `#18` Dreamina 底图；严禁带音频轨或非 30fps。

## 6. 输出文件及格式
- `05_C素材/经文卡/<card_id>.mp4`
- `05_C素材/经文卡/c1_render_report.json`（记录 `engine=vn_sub_cli`、`official=true` 与每张卡 `o_code`）

## 7. 自检命令
`python3 -c "import json; r=json.load(open('05_C素材/经文卡/c1_render_report.json',encoding='utf-8')); assert r.get('official') and r.get('engine')=='vn_sub_cli'; print('C1_OFFICIAL_PASS', len(r['cards']), r.get('o_codes'))"`

## 8. 完成回报模板
```text
[C1 完成] 经文卡 MP4: K 个 (1080x1920@30fps 无音轨 | 官方通道 vn_sub_cli | o_code=...) | 目录: 05_C素材/经文卡/
```

## 9. 失败处理
若 `vn_sub_cli.py` 报错，检查 Node.js / `@napi-rs/canvas`、网络连通性（无网可加 `--offline` 走包内官方 `r2/json/O-*.json`）及 `b4_scripture.json` 的 `o_code` 是否有效；**绝不允许退回 PIL 画蓝框应付交付**。
