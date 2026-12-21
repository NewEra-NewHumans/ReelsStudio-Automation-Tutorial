---
name: C4-多轨合成与质检
description: 阶段 C 第 4 步（终局合成与交付）。自媒体线支持 run_stage_c.py 并行编排 C1/C2/C3 后串行 C4（build_multitrack_xml.py/verify_multitrack.py 支持 --template R-xxx 透传 + make_storyboard.py + pack_delivery.py）；口播线走 W8 compose_final.py 一键合成成片 + 质检拼图 + 伴随 7 轨时间线 XML（不出绿幕 C2 套件）。
---

# 任务卡 C4 · 多轨合成、质检、分镜表与双线终局交付

## 1. 目标
按线别完成终局成片或达芬奇多轨交付（统一支持 W12 `--template <R-xxx>` 透传，未传/缺字段回退 `R-001`，并用 `stage_timer.py` 记录耗时至 `交接状态.md`）：
- **自媒体真人线**：生成带本机固定路径的 7 轨 FCP7 XML（另附 `_裸名备用.xml`）、全量质检单、5 列《编辑分镜表》与 `<原视频名>_<标准名>` 全套成品交付包。
- **口播 Flow AI 线（W8）**：一键合成 `06_合成/成片.mp4`（`-preset veryfast -crf 18`，单次 FFmpeg 完成缩放/pivot/模板闪白/标题/BGM+SFX混音 + `render_subs.py` 直接烧录字幕）+ `质检拼图.png` + 伴随 7 轨 `<out.stem>_多轨时间线.xml`。

## 2. 输入
- **自媒体线**：`01_A粗剪/keeps.json`、`03_人工核对/SRT_LOCKED.sha256`、`04_B语义/*`、`05_C素材/assets_manifest.json`、立项记录的固定存放路径（`--media-dir`）、模板 ID（`--template R-xxx`）。
- **口播线（W8）**：`01_A粗剪/母版.mp4`、`01_A粗剪/keeps.json`、`03_人工核对/SRT_LOCKED.*`、`04_B语义/srt_master.json`、正式 BGM/SFX/标题 PNG、固定存放路径。

## 3. 前置检查命令
`python3 scripts/verify_lock.py 03_人工核对 04_B语义/srt_master.json`

## 4. 执行步骤

### 分支 A · 自媒体真人线（W10 并发推荐 + C4 分步）
- **推荐一键并发编排（C1/C2/C3 并行 + C4 门禁串行 + 自动写 `交接状态.md` 耗时）**：
  `python3 scripts/run_stage_c.py --project-dir . --prefix <原视频名> --media-dir "<固定路径>" --scripture-bg <正式底图> --title-png <title.png> --bgm-file <正式BGM> --sfx-dir <音效目录> --source-size <WxH> --pivot-space <fusion|image> --template-id <R-xxx> [--offline]`
- **或分步手动执行 C4**：
  1. 生成 7 轨 XML（含 WAV/MP3/AIFF 时长探测、`sfx_catalog` 峰值/提前量对齐及 `--template R-xxx` 的 `title_sec` / `bgm.lift_in_prayer_or_card_db`，同时自动导出 `_裸名备用.xml`）：
     `python3 scripts/stage_timer.py --stage C4_XML --project . -- python3 scripts/build_multitrack_xml.py --keeps 01_A粗剪/keeps.json --master 04_B语义/srt_master.json --assets 05_C素材/assets_manifest.json --media-dir "<固定路径>" --template <R-xxx> --out 06_合成/成片_多轨.xml`
  2. 运行全量质检（含 E4 禁止占位文件名校验与 `--template R-xxx` `title_sec` 校验）：
     `python3 scripts/verify_multitrack.py 06_合成/成片_多轨.xml --master 04_B语义/srt_master.json --locked-dir 03_人工核对 --template <R-xxx> --out 06_合成/质检单.md`
  3. 生成标准 5 列《编辑分镜表》（Markdown + UTF-8 BOM CSV，`MM:SS.xx` 进位）：
     `python3 scripts/make_storyboard.py --master 04_B语义/srt_master.json --b1 04_B语义/b1_structure.json --b3 04_B语义/b3_fx.json --prefix <原视频名> --out-dir 06_合成`
  4. 一键整理 `<原视频名>_<标准名>` 散件全套与 `达芬奇素材包.zip`：
     `python3 scripts/pack_delivery.py --project-dir . --prefix <原视频名>`

### 分支 B · 口播 Flow AI 线（W8 一键合成成片，不出绿幕 C2 套件）
1. 一键合成成片 + `质检拼图.png` + 伴随 7 轨 `<out.stem>_多轨时间线.xml`（`-preset veryfast -crf 18`，默认 `--zoom-ss 3` 动态缩放超采样抗抖动+单趟平衡二叉树 QC 抽帧，内置记录 `COMPOSE_*` 耗时到 `交接状态.md`）：
   `python3 scripts/compose_final.py --master-video 01_A粗剪/母版.mp4 --master 04_B语义/srt_master.json --locked-dir 03_人工核对 --keeps 01_A粗剪/keeps.json --out 06_合成/成片.mp4 --template <R-xxx> --media-dir "<固定路径>" [--zoom-ss 3] [--bgm <正式BGM> --sfx-dir <音效目录> --title-png <title.png> --source-size <WxH> --pivot-space <fusion|image> --offline --project-dir .]`
2. 生成《编辑分镜表》（可选按需补充交付说明）并将 `06_合成/成片.mp4`、`质检拼图.png`、伴随 XML 及锁定字幕/总表交付至 `07_成品交付/` 与 Drive 成品夹（**严禁交付绿幕 C2 套件作为口播线成片**）。

## 5. 禁止事项
- 严禁交付含 `placeholder`/`standin`/`synth_`/`dummy` 文件名的 XML 或音频；
- 严禁口播线错交绿幕 C2 套件而非 `compose_final.py` 合成成片（E33）；
- 自媒体线严禁省略分镜表与散件/素材包齐备打包。

## 6. 输出文件及格式
- **自媒体线**：`06_合成/成片_多轨.xml`、`成片_多轨_裸名备用.xml`、`质检单.md`、`编辑分镜表.md/.csv`、`07_成品交付/<原视频名>_*` 与 `<原视频名>_达芬奇素材包.zip`
- **口播线（W8）**：`06_合成/成片.mp4`、`06_合成/质检拼图.png`、`06_合成/成片_多轨时间线.xml`、`06_合成/render_cues.json`

## 7. 自检命令
- 自媒体线：`python3 scripts/verify_multitrack.py 06_合成/成片_多轨.xml --master 04_B语义/srt_master.json --locked-dir 03_人工核对 --template <R-xxx> --out 06_合成/质检单.md`
- 口播线：`python3 -c "from pathlib import Path; assert Path('06_合成/成片.mp4').stat().st_size>0 and Path('06_合成/质检拼图.png').stat().st_size>0 and Path('06_合成/成片_多轨时间线.xml').is_file(); print('W8_COMPOSE_PASS')"`

## 8. 完成回报模板
```text
[C4 完成] 线别: <自媒体|口播> | 模板: R-xxx | 质检: PASS | 交付: 07_成品交付/ 或 06_合成/成片.mp4
```

## 9. 失败处理
自媒体线按 `质检单.md` 报错修正 manifest 或模板参数后重跑；口播线检查 `render_cues.json` 校验或查看 `质检拼图.png` 后修正 `b3_fx.json` / 音频路径重跑 `compose_final.py`。
