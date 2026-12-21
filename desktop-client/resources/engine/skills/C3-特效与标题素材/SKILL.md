---
name: C3-特效与标题素材
description: 阶段 C 第 3 步（支持 run_stage_c.py 与 C1/C2 并发）。运行 compile_setting_from_b3.py（含 P0 防缩、E7 坐标系拦截与 W12 --template-id 透传）编译 .setting，调用 make_title_png.py（基于 mm_text_render）生成 1080x1920 透明缅语标题 PNG，并归集正式库 BGM 与 SFX（严禁占位素材）。
---

# 任务卡 C3 · 特效 .setting、标题 PNG 与正式音频素材归集

## 1. 目标
产出通过 P0 全帧防缩校验与 E7 坐标系防呆的 `.setting` 文件（自媒体线；口播线可直接复用 `b3_fx.json` 与标题/音频由 W8 `compose_final.py` 一键合成）、基于 `mm_text_render` 渲染的 `1080×1920` 透明缅语标题 PNG（默认 `0–5s` 或按模板 `title_sec`）、正式库 BGM 与 SFX，以及 `05_C素材/assets_manifest.json`。

## 2. 输入
- `04_B语义/srt_master.json`、`04_B语义/b3_fx.json`、`templates/rhythm_fx/`
- 正式 `音乐库` 与 `音效合集`

## 3. 前置检查命令
`python3 scripts/verify_lock.py 03_人工核对 04_B语义/srt_master.json`
`python3 scripts/make_title_png.py --help`

## 4. 执行步骤
> **W10 并发推荐**：自媒体线可直接运行 `python3 scripts/run_stage_c.py --project-dir . --title-png ... --bgm-file ... --sfx-dir ... --template-id R-xxx`，自动并发执行 C3（含归集与写 `assets_manifest.json`）并记录 `C3_FX_ASSETS` 耗时至 `交接状态.md`。单独执行如下：
1. 编译达芬奇 `.setting`（强制传入 `--source-size` 或 `--base-scale`、正确的 `--pivot-space` 及 W12 `--template-id`，未传或模板缺字段回退 `R-001`；用 `stage_timer.py` 记录耗时）：
   `python3 scripts/stage_timer.py --stage C3 --project . -- python3 scripts/compile_setting_from_b3.py --b3 04_B语义/b3_fx.json --master 04_B语义/srt_master.json --name <视频名> --source-size <WxH> --pivot-space <fusion|image> --template-id <R-xxx> --out-dir 05_C素材/特效`
   （存量旧 `.setting` 批修复可运行 `scripts/recompile_delivered_settings.py` 生成 `*_v2.setting`）。
2. 调用标准脚本渲染 `1080×1920` 透明缅语标题 PNG（`mm_text_render` 零错字零断笔，避让人物头顶安全区 `--top-y`，显示时长按模板 `rhythm.title_sec`，默认 `0~5s`）保存至 `05_C素材/标题/title.png`：
   `python3 scripts/make_title_png.py --text "<缅语主标题>" [--subtitle "<副标题>"] --font-size 60 --top-y 260 --out 05_C素材/标题/title.png`
3. 将正式库 BGM 与 SFX 拷贝至 `05_C素材/BGM/` 与 `05_C素材/音效/`（禁止任何 placeholder/合成音），写入 `05_C素材/assets_manifest.json`。

## 5. 禁止事项
- **严禁使用 AI 生图生成带缅语文字的标题图**（易断笔错字且耗时）；缅语文字标题必须使用 `scripts/make_title_png.py` 渲染；
- 严禁使用合成/占位音频或禁用曲 `感恩与喜乐 Version 2`；
- 严禁绕过 `compile_setting_from_b3.py` 手拼无下界的 Size Lua 表达式；严禁数字开头的算子名。

## 6. 输出文件及格式
- `05_C素材/特效/*_一键运镜特效.setting`、`05_C素材/标题/title.png`、`05_C素材/assets_manifest.json`

## 7. 自检命令
`python3 -c "from pathlib import Path; s=list(Path('05_C素材/特效').glob('*.setting')); assert s and 'math.min(1.0' in s[0].read_text(encoding='utf-8'); print('C3_PASS', s[0].name)"`

## 8. 完成回报模板
```text
[C3 完成] 模板: R-xxx | 特效: *.setting (已过P0+E7校验) | 正式素材清单就绪 | 自检: C3_PASS
```

## 9. 失败处理
若报 `P0 SHRINKAGE` 或 `E7 GUARDRAIL`，修正 `b3_fx.json` 帧区间或 `pivot_space` 后重编。
