# 自动剪辑工作流 v2.5.2 · 上岗指南

> 适用范围：口播 / 布道 / 祷告类视频三线制作——**自媒体线**（真人实拍，**严禁索要原片视频**，依据**音频 + 波谷明细 CSV + 文案**经 `A0_DENOISE` 降噪剪辑并产出 DaVinci Resolve 7 轨 XML + 单件分开交付）、**口播线**（Flow AI 切片 → W6 自动剪气口→W7→W8 全合成成片交付 + 伴随 7 轨时间线 XML）与 **祷告词视频线**（720×1280@30fps 官方滚动渲染）。

## 1. 一键环境自检与立项预检（W0 / W11）

### 1.1 开机环境自检（W0，每次开工必跑）

#### Linux / macOS (Muse)
```bash
unzip -q 自动剪辑工作流_Muse部署包.zip -d ~/auto_edit_wf
cd ~/auto_edit_wf
python3 scripts/selftest.py
```

#### Windows（本机）
```powershell
cd C:\Users\Clara\reels-studio\自动剪辑工作流
C:\Users\Clara\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe -X utf8 scripts/selftest.py
```

看到 `WORKFLOW_VERSION: 2.5.2` 与 `SELFTEST PASS`（0 `version drift`）即代表 **42 个脚本**、**6 份规则 JSON**、**7 份 Schema**、节奏模板库（`templates/rhythm_fx/`）、资产目录（`assets_catalog/`）、内置渲染引擎（`render_engine/`）及 **23 页工作表**全部通过自检并具备上岗条件。

### 1.2 立项五道只读预检（W11，建档后 / 剪辑前必跑）

```bash
python3 scripts/preflight.py \
  --project-dir 项目/<视频名> \
  --video-id <视频编号> \
  --line <zimeiti|koubo> \
  --demand-sheet 自动剪辑工作流_表技一体工作表.xlsx \
  --fixed-media-dir "C:\Users\Clara\Desktop\视频\02_自媒体剪辑\\" \
  [--eye-state closed --prompt-file <Flow提示词.txt>] \
  [--bgm <BGM路径> --sfx-dir <音效目录> --scripture-bg <经文底图>] \
  [--order <order.txt> | --order-confirmed] \
  --stage-timer-dir 项目/<视频名>
```

产出 `项目/<视频名>/00_预检报告.md`，执行 5 道只读门禁：
1. **媒体输入探测**：**自媒体真人线免原片视频**，核验**音频文件（.wav/.mp3/.m4a）+ `_波谷明细.csv` + `初始.srt`**并比对音频与波谷时长；口播线则 `ffprobe` 实测 Flow 视频宽高与 `base_scale`，多片段/zip 列排序依据并停等用户确认（未确认返回 `exit 2`）。
2. **正式资产与字体审计**：校验正式 BGM/SFX/自媒体线经文底图与 `mm_text_render` + `render_engine/fonts/` 字体，硬拦截 `placeholder`/`standin`/`synth_`/`dummy`、禁用曲 `感恩与喜乐 Version 2` 与 `#18` Dreamina 水印底图。
3. **E33 线别与交付形态核验**：`zimeiti` 对应「七轨+单件」，`koubo` 对应「合成成片」，严防线别交付错位。
4. **规则与版本门禁**：核对 `VERSION.json`、`23` 码位断行规范、口播闭眼原图与提示词矛盾词扫描、E5 本机固定绝对路径。
5. **只读 Drive 核验**：仅只读检查目标文件夹存在性，绝不自动创建空文件夹。

> **阶段计时铁律（W0）**：所有执行阶段通过 `python3 scripts/stage_timer.py --stage <阶段名> --project 项目/<视频名> -- <命令>` 或脚本内置 `--project-dir` / `--stage-timer-dir` 将耗时记录追加到 `项目/<视频名>/交接状态.md` 末尾 `## 耗时记录`。

---

## 2. v2.1.2 核心升级与目录结构

- **`自动剪辑工作流_表技一体工作表.xlsx`（23 页）**：
  - `00A_需求表_真人线`（A–L 列：含原片链接、O 编号/底图、字幕 S 编号、原片链接 K、固定存放路径、`L 特效节奏模板`）
  - `00B_需求表_FlowAI线`（A–E 列）
  - `00_工作说明与一键开机` ～ `20_变更记录`
- **`templates/rhythm_fx/`（W12 特效节奏模板库）**：
  - 默认基准：`R-001_prayer_gentle/template.json`（温柔祷告 / 信仰抚慰基准）；共享加载器 `scripts/rhythm_template.py` + `schemas/rhythm_template.schema.json`。
  - 扩展骨架：`_template_skeleton/` —— 复制修改 `template.json` 并登记 `registry.json`（用 `python3 scripts/rhythm_template.py --check-all` 校验），即可通过 `--template R-xxx` 透传给 `a1_rough_cut.py`、`build_b_from_table.py`、`b6_merge.py`、`compile_setting_from_b3.py`、`build_multitrack_xml.py`、`verify_multitrack.py`、`compose_final.py` 与 `run_stage_c.py`（未传或缺失字段自动回退 `R-001` 默认值）。
- **`render_engine/` & `assets_catalog/`（官方渲染引擎与资产目录）**：
  - 内置 `vn_sub_cli.py`、`vn_sub_render.mjs`、`vk-burmese-lock.js`、`vk-kernel/` 及 40+ 缅文字体（彻底消除 PIL 手工绘字导致的标点方框与缅文塑形断笔）。
  - 随包提供 `music_catalog.json`（196 首，禁用曲已标明）、`sfx_catalog.json`（89 条音效 / 26 角色含声学峰值与 Zapsplat 署名标注）、`scripture_bg_catalog.md`（#1–#28 经文底图，默认 #23）、`01_字幕与覆层资源表_S_O.csv`（S/O 编号映射）、`fonts_config.json`。
- **v2.1.2 核心防错规则**：
  - **单行 ≤23 码位缅语铁律（W3/E16/E17）**：`burmese_linebreak.py`（与网站 JS `vk-burmese-engine.js` 1:1 同步）按 `len()` 逐码位计（含组合符与尾随空格），仅允许在空格、`၊`、`။` 断行；**长单词豁免**——单个不可拆原子 `>23` 码位独占一条，严禁词内硬拆；大语种可传 `--max-chars 0` 跳过；`a2_build_srt.py`、`kb_a2.py`、`srt_lock.py`、`verify_lock.py` 全链路严格守护并校验无损拼接。
  - **阶段 B 表格化防呆（W9）**：`make_b_table_template.py` 生成 14 列 `b_table.tsv` + `b_meta.json`，LLM 仅填表后由 `build_b_from_table.py` 校验并编译 `b1..b5_*.json`，**严禁自写 Python 一次性脚本生成 B1–B5 JSON**。
  - **阶段 C 并发加速、经文卡前缀防撞与引擎强制（W5/W10/v2.5.1）**：`run_stage_c.py` 并发执行 C1/C2/C3 后阻断门禁串行跑 C4；`render_c1_card.py --prefix <视频名>` 统一输出 `<视频名>_SC-01.mp4` / `<视频名>_SC-02.mp4`（`verify_multitrack.py` 拦截裸 `SC-01.mp4` 防达芬奇跨项目重链错乱）；C2 强制通过 `render_subs.py` / `render_c2_green_subs.py` 调用内置 `render_engine`（锁定条模式 100% 保留自定义 `S-xxx` 如 `S-633` 奶油撕纸底框、红字紫词卡拉OK高亮与入场动画，严禁传 `--resegment` 或 PIL 手绘字幕）并核验 `render_cues.json`。
  - **经文卡自然时长（W2）**：遵循 `auto_by_verse_length`，按经文文案与朗读段落长度自然跑，不设 4–7s 强制截断。
  - **P0 黑框防缩 & E7 坐标系防反（W1）**：`compile_setting_from_b3.py` 强制双向区间 `f >= s_f and f <= e_f`、全帧 `Size >= base_scale` 数值核验；支持 `--pivot-space image` 自动换算 `Y_fusion = 1 - Y_img` 并拦截 `<0.45` 错误图像坐标；附 `recompile_delivered_settings.py` 批量重编存量 `.setting`。
  - **严禁占位素材与裸路径（E4/E5）**：`verify_multitrack.py` 拦截含 `placeholder/standin/synth_/dummy` 文件名；`build_multitrack_xml.py` 支持 `--media-dir` 输出固定绝对 `<pathurl>`（另附 `_裸名备用.xml`）。
  - **编辑分镜表 & 一键成片打包**：`make_storyboard.py`（5 列 `MM:SS.xx` 精确进位）+ `pack_delivery.py`（全件 `<原视频名>_<标准名>` + 达芬奇素材包 `.zip`）。

---

## 3. 规则修改方式（表格即真源）

修改 `自动剪辑工作流_表技一体工作表.xlsx` 中的规则页（`03_规则_段落策略矩阵`、`04_规则_密度与冲突`、`05_规则_轨道规范`、`19_素材索引`）后，执行：
```bash
python3 scripts/sheet_to_rules.py 自动剪辑工作流_表技一体工作表.xlsx rules
```

---

## 4. 双线执行流程与审核点（E33 严格分流）

### 4.1 自媒体线（真人实拍 → 7 轨 XML + 单件分开交付）

1. **① 立项预检与 A1 粗剪**：`preflight.py --line zimeiti ...` 过门禁后，运行 `a1_rough_cut.py --template R-xxx` + `make_fcp7_xml.py` 生成 `01_A粗剪/粗剪.xml`。
2. **② 人工核对与锁定**：运行 `a2_build_srt.py --max-chars 23` 生成待核对字幕；你在达芬奇核对后导出 SRT，运行 `scripts/srt_lock.py ... --max-chars 23 [--audio-dur-sec <总秒数>]` 生成只读 `SRT_LOCKED.srt`（自动剥离 `+1h` 偏移、校验单行 ≤23 码位+长单词豁免）。
3. **③ 阶段 B 表格化与总表审核**：`make_b_table_template.py` → 填 `b_table.tsv` + `b_meta.json` → `build_b_from_table.py --template R-xxx` → `b6_merge.py --template R-xxx` 输出 `04_B语义/语义总表.csv` 与 `Muse任务单/`。
4. **④ 阶段 C 并行生产与导入达芬奇**：运行 `run_stage_c.py --project-dir . --prefix <原视频名> --media-dir "<固定路径>" --template-id R-xxx ...`（或按 C1→C4 顺序执行 `build_multitrack_xml.py`、`verify_multitrack.py`、`make_storyboard.py`、`pack_delivery.py`）生成交付包，导入后仅需手动两步：
   - 对 **V2** 加一次 `3D Keyer` 抠掉纯绿背景
   - 将 `05_C素材/特效/<视频名>_一键运镜特效.setting` 拖入 **V1**

### 4.2 口播线（Flow AI 切片 → W6→W7→W8 全合成成片交付，不出绿幕 C2 套件）

1. **① 立项预检（含闭眼人设检查）**：`preflight.py --line koubo --eye-state <closed|open> --prompt-file <提示词.txt> ...`。
2. **② W6 切片拼接（停等确认排序）**：
   `python3 scripts/kb_assemble.py --input-dir <Flow文件夹> --out-dir 01_A粗剪 [--order <order.txt>] [--yes] [--project-dir .]`
   自动解压 `.zip`、用 `ffprobe` 实测每段帧数/分辨率/fps、探测 50ms RMS 语音区间并输出 `排序依据报告.md`（未确认排序返回 `exit 2` 停等用户），产出 `01_A粗剪/母版.mp4`、`keeps.json`、`clips.json`。
3. **③ W7 口播字幕（免达芬奇核对直接锁定）**：
   `python3 scripts/kb_a2.py --script <文案.txt> --clips 01_A粗剪/clips.json --out-dir 03_人工核对 [--segments <分段.txt>] [--max-chars 23] [--project-dir .]`
   按各切片语音区间与 `burmese_linebreak.py` 规则无损拼接台词（校验 `"".join(cues) == flat_script`），直接生成并锁定 `03_人工核对/SRT_LOCKED.srt` 与 `SRT_LOCKED.sha256`。
4. **④ 阶段 B 表格化与合并**：同自媒体线执行 `make_b_table_template.py` → 填 `b_table.tsv` + `b_meta.json` → `build_b_from_table.py --template R-xxx` → `b6_merge.py --template R-xxx`。
5. **⑤ W8 一键合成成片 + 伴随 7 轨 XML**：
   `python3 scripts/compose_final.py --master-video 01_A粗剪/母版.mp4 --master 04_B语义/srt_master.json --locked-dir 03_人工核对 --keeps 01_A粗剪/keeps.json --out 06_合成/成片.mp4 --template R-xxx --media-dir "<固定路径>" [--zoom-ss 3] [--bgm ... --sfx-dir ... --title-png ... --source-size ... --pivot-space ... --project-dir .]`
   单次 FFmpeg 完成动态缩放超采样抗抖动（`--zoom-ss 3`，静态镜头自动直通）/pivot/模板闪白/标题叠加/BGM+SFX 混音（`-preset veryfast -crf 18`），调用 `render_subs.py` 烧录锁定字幕，并通过单趟平衡二叉树 QC 抽帧（异常自动分批兜底）生成 `质检拼图.png` 与伴随 7 轨 `<out.stem>_多轨时间线.xml`；**口播线严禁再出 C2 绿背字幕套件**。

---

## 5. 给 Muse 发任务的铁律

- 每次开工必先确认 `selftest.py` 输出 `WORKFLOW_VERSION: 2.5.2` + `SELFTEST PASS`，立项必先运行 `preflight.py` 过 5 道门禁并记下固定存放路径（`--media-dir`）。
- 严格区分 **自媒体线（7 轨+单件）** 与 **口播线（W6→W7→W8 合成成片+伴随 XML，不出绿幕 C2）**；阶段 B 只填 `b_table.tsv` + `b_meta.json`，严禁自写 Python 拼 JSON。
- 必须使用 `stage_timer.py`（或 `--project-dir`）记录阶段耗时到 `项目/<视频名>/交接状态.md`，并看到对应自检命令打印 `PASS` 才算完成。
