# 自动剪辑工作流 更新日志 · v2.1.1 (2026-11-30)

> 本次版本将 `v2.1.0` 全链路工程升级（W0–W12）与全量文档/任务卡/23 页工作簿/单包同步（W13）正式封板为 **`v2.1.1 (2026-11-30)`**，实现从立项预检到成片交付的全流程门禁化、双线分流与 33 个实战日志问题（E1–E33）100% 闭环。

---

## 一、核心升级总览（W0–W13）

| 编号 | 升级模块 | 核心能力与变更内容 | 对应脚本 / 配置 / 测试 |
| :--- | :--- | :--- | :--- |
| **W0** | 开机版本基线与阶段计时门禁 | 建立 `VERSION.json` SHA-256 基线防漂移（936+ 追踪文件）；`selftest.py` 开工必跑并核验 `WORKFLOW_VERSION`、`33` 个脚本、23 页表、7 份 Schema、6 份规则 JSON 与回归冒烟；`stage_timer.py` 自动追加 `## 耗时记录` 到 `交接状态.md`。 | `scripts/generate_version.py`<br>`scripts/selftest.py`<br>`scripts/stage_timer.py`<br>`VERSION.json`<br>`tests/test_w0_version_and_timer.py` |
| **W1** | P0 特效黑框防缩与 E7 坐标系修复 | `.setting` 编译改用严格双向区间 `f >= s_f and f <= e_f` + `math.min(1.0, math.max(0.0, ...))`，逐帧自检确保全片 `Size >= base_scale`；支持 `--source-size` 计算满画幅底率、`--pivot-space image` 换算 `Y_fusion = 1 - Y_img` 并拦截 `y < 0.45` 错误图像坐标；新增存量工程批量重编工具生成 `*_v2.setting`。 | `scripts/compile_setting_from_b3.py`<br>`scripts/recompile_delivered_settings.py`<br>`tests/test_w1_p0_setting.py` |
| **W2** | 经文卡自然时长与重点字无上限 | 取消旧版 4–7s 经文卡上限，规则默认 `scripture_duration_mode: auto_by_verse_length`（范围模式缺省回退 `0/999` 永不拦腰截断）；重点字不设全片数量上限，按段落策略每句最多标 1 个关键词。 | `rules/密度规则.json`<br>`scripts/b6_merge.py` |
| **W3** | 缅语 `23` 码位统一断行与长单词豁免 | 从早期 `29` 统一收紧为 `23` 码位（含组合符与尾随空格按 `len()` 计），Python 与前端 JS `vk-burmese-engine.js` 1:1 同步；仅允许在空格/`၊`/`။` 断行，句末 `>=10` 独立成条防碎条；**长单词豁免**允许不可拆单原子 `>23` 独占一条不硬拆；支持 CSV 外层引号剥离、零 Unicode 归一化与无损拼接强制校验。 | `scripts/burmese_linebreak.py`<br>`scripts/a2_build_srt.py`<br>`scripts/srt_lock.py`<br>`scripts/verify_lock.py`<br>`tests/burmese_linebreak_golden.json`<br>`tests/test_linebreak.py` |
| **W4** | 共享缅文与 Emoji 无损文本渲染 | 抽取统一纯 Python TTF/OTF `cmap` 解析与字体路由模块，整词不拆组合符，内置 `Zawgyi` 黑名单拦截与独立 Emoji 贴图，兼容 Windows/Linux 跨平台字体查找，彻底消灭方框豆腐块与 `◌` 虚线圆圈。 | `scripts/mm_text_render.py`<br>`assets_catalog/fonts_config.json`<br>`tests/test_mm_text_render.py` |
| **W5** | 内置官网 VideoKit 渲染引擎与强校验 | 内置官网同源渲染引擎（`vn_sub_cli.py` + `vn_sub_render.mjs` + `vk-kernel.bundle.min.js` + 40+ 字体）；`render_subs.py` 与 `render_c2_green_subs.py` 强制走锁定条模式并逐条对比 `render_cues.json` 与 `SRT_LOCKED.sha256`，彻底禁止自写 PIL 手绘字幕。 | `render_engine/`<br>`scripts/render_subs.py`<br>`scripts/render_c2_green_subs.py`<br>`tests/test_w5_render_subs.py` |
| **W6** | 口播 Flow 切片自动拼装与顺序门禁 | 自动解压 `.zip` 并汇总散片，生成 `排序依据报告.md`，未传 `--order`/`--yes` 返回 `exit 2` 停等用户确认顺序；逐片 `ffprobe` 实测帧数/分辨率/fps（不一致即阻断），50ms RMS 探测语音活跃区间，合成 `母版.mp4`、`keeps.json`、`clips.json`。 | `scripts/kb_assemble.py`<br>`tests/test_w6_kb_assemble.py` |
| **W7** | 口播免核对字幕切分与直接锁定 | 结合 `clips.json` 语音区间与 `--segments`（或原子边界比例分配），调用 W3 `burmese_linebreak.py` 切分，强制 `"".join(cues) == flat_script` 无损校验，免达芬奇人工核对直接锁定产出 `SRT_LOCKED.srt`、`SRT_LOCKED.sha256` 与 `a2_meta.json`。 | `scripts/kb_a2.py`<br>`tests/test_w7_kb_a2.py` |
| **W8** | 口播一线到底合成成片与伴随 XML | 单次 FFmpeg 完成双向区间缩放、`face_pivot` 换算、模板 `flash_presets` 闪白、前 `title_sec` 秒标题叠加、BGM `-10dB`（祷告/经文段 `+3dB` 抬升）与 SFX 混音（`-preset veryfast -crf 18`），调用 `render_subs.py` 烧录字幕并输出 `质检拼图.png` 与伴随 7 轨 `<out.stem>_多轨时间线.xml`。 | `scripts/compose_final.py`<br>`tests/test_w8_compose_final.py` |
| **W9** | 阶段 B 表格化防呆与禁写 Python | `make_b_table_template.py` 生成 14 列 `b_table.tsv` + `b_meta.json`，严禁 AI 自写 Python 一次性脚本生成 B1–B5 JSON；`build_b_from_table.py` 强校验锁定原文、枚举值、关键词子串、祷告段零特效/音效/重点字、连续 `经文卡ID` 与 E7 坐标后编译产出 `b1..b5_*.json`。 | `scripts/make_b_table_template.py`<br>`scripts/build_b_from_table.py`<br>`tests/test_w9_b_table.py` |
| **W10** | 阶段 C 并行提速与 C1 `zoompan` 加速 | `render_c1_card.py` 改为每卡渲染 1 张 `2x` 超采样静帧（`still_2x.png`）+ FFmpeg `zoompan`（`-preset veryfast -crf 18`），告别 Python 逐帧绘图；`run_stage_c.py` 并发跑 C1/C2/C3 后阻断门禁串行 C4，并自动向 `交接状态.md` 写入阶段及总墙钟耗时。 | `scripts/render_c1_card.py`<br>`scripts/run_stage_c.py`<br>`tests/test_w10_stage_c.py` |
| **W11** | 立项五道只读预检门禁 | 建档后必跑 `preflight.py` 产出 `00_预检报告.md`：① `ffprobe` 尺寸/`base_scale`/多片段顺序列出（待确认返回 `exit 2`）；② 正式资产+字体校验（禁 `placeholder`/禁用曲/`#18`水印底图）；③ E33 双线交付形态核验；④ `VERSION.json` / `23` 码位 / 口播闭眼原图提示词矛盾扫描 / E5 绝对路径；⑤ 只读查验 Drive 夹（绝不新建）。 | `scripts/preflight.py`<br>`tests/test_w11_preflight.py` |
| **W12** | 节奏模板引擎化与全链路透传 | 抽离共享加载与 Schema 校验器 `rhythm_template.py`，`--template` / `--templates-dir` 透传至 `a1_rough_cut.py`、`build_b_from_table.py`、`b6_merge.py`、`compile_setting_from_b3.py`、`build_multitrack_xml.py`、`verify_multitrack.py`、`compose_final.py` 与 `run_stage_c.py`（未传或缺失字段自动回退 `R-001` 默认值）。 | `scripts/rhythm_template.py`<br>`schemas/rhythm_template.schema.json`<br>`templates/rhythm_fx/registry.json`<br>`templates/rhythm_fx/R-001_prayer_gentle/template.json`<br>`tests/test_w12_rhythm_template.py` |
| **W13** | 全量文档/工作簿/Muse 包同步封板 | 统一同步 `README_上岗指南.md`、13 份 `skills/*/SKILL.md`、`CHANGELOG_2026-11-30.md`、23 页工作簿生成脚本 `build_workbook.py` + `rules/*.json`、`pack_muse_bundle.py`（全合一 Markdown 与部署包 zip）及 `VERSION.json` (`2.1.1`)。 | `README_上岗指南.md`<br>`skills/*/SKILL.md`<br>`CHANGELOG_2026-11-30.md`<br>`scripts/build_workbook.py`<br>`scripts/pack_muse_bundle.py` |

---

## 二、E1–E33 实战日志问题闭环对照表

| 编号 | 历史日志问题 | 根治方案与对应模块 | 闭环落点（W 编号 / 文件） |
| :--- | :--- | :--- | :--- |
| **E1** | 初期缺少 A1/C4 等标准 CLI 脚本，导致每次做片手写逻辑易漂移 | 补齐 33 个标准 CLI 脚本并建立 `VERSION.json` SHA-256 基线，`selftest.py` 开工必验且严禁绕过重写 | **W0** (`selftest.py`, `generate_version.py`, `a1_rough_cut.py`, `build_multitrack_xml.py`) |
| **E2** | 初版单行 ≤29 字符门禁仍有偶发过长折行或未计组合符 | 初版建立逐码位单行校验，并在后续 W3 统一收紧升级为 **≤23 码位** + `burmese_linebreak.py` | **W3** (`burmese_linebreak.py`, `a2_build_srt.py`, `srt_lock.py`) |
| **E3** | C1/C2 早期渲染出现标点方框 `▯`、虚线圆 `◌` 与缅文塑形破坏 | 抽取 `mm_text_render.py`（`cmap` 分段路由 + Zawgyi 拦截）并全面强制 C2 走内置官网 `render_engine` | **W4 / W5** (`mm_text_render.py`, `render_engine/`, `render_subs.py`, `render_c2_green_subs.py`) |
| **E4** | 交付中混入占位音频/背景、禁用 BGM（`感恩与喜乐 Version 2`）或 `#18` 带水印底图 | 随包内置 `assets_catalog/`（196 曲 + 89 音效 + 28 底图），`verify_multitrack.py` 与 `preflight.py` 硬拦截 | **W11** (`assets_catalog/`, `verify_multitrack.py`, `run_stage_c.py`, `preflight.py`) |
| **E5** | FCP7 XML 使用裸文件名导致达芬奇导入脱机找不到素材 | `make_fcp7_xml.py` 与 `build_multitrack_xml.py` 支持 `--media-dir` 输出固定绝对 `pathurl`（另附 `_裸名备用.xml`），`pack_delivery.py` 全量归集，`preflight.py` 校验绝对路径 | **W11** (`build_multitrack_xml.py`, `pack_delivery.py`, `preflight.py`) |
| **E6** | `.setting` 缺 `--base-scale` 且单边条件令空档帧外推缩成黑框 | `compile_setting_from_b3.py` 改用双向区间 `f >= s_f and f <= e_f` + 全帧 `Size >= base_scale` 自检 + `--source-size` 底率计算，并提供 `recompile_delivered_settings.py` 批修存量 | **W1** (`compile_setting_from_b3.py`, `recompile_delivered_settings.py`, `tests/test_w1_p0_setting.py`) |
| **E7** | 把自上而下图像 Y 坐标当 Fusion 自下而上 Y 坐标导致人脸中心上下颠倒 | 强制支持 `--pivot-space image` 自动换算 `Y_fusion = 1 - Y_img`，并对 `fusion` 空间 `y < 0.45` 触发硬拦截 | **W1 / W9** (`compile_setting_from_b3.py`, `build_b_from_table.py`, `C3`) |
| **E8** | 音效偏闷且与闪白帧脱节、节奏失衡 | 模板化 `-4/-5/-6/-7/-8dB` 实测电平与 `audio_visual_sync_rules` 音画同点规则，`build_b_from_table.py` 与 `templates/rhythm_fx/` 统一约束 | **W9 / W12** (`build_b_from_table.py`, `templates/rhythm_fx/R-001_prayer_gentle/template.json`) |
| **E9** | 编辑分镜表秒数未进位出现 `00:63.33` 非法时间 | `make_storyboard.py` 改用 `divmod(total_cs, 6000)` 精确进位格式化 `MM:SS.xx`，并纳入 `selftest.py` 回归 | **W0** (`make_storyboard.py`, `selftest.py`) |
| **E10** | `a1_rough_cut.py` 遇到非整数 fps 时 `int()` 截断导致时长与帧数漂移 | `a1_rough_cut.py` 改用真实总帧数 `total_frames / fps` 与 `math.floor(sec * fps + 0.5)` 帧域量化 | **W12** (`a1_rough_cut.py`) |
| **E11** | 人工在达芬奇校准后的时间线与旧粗剪稿不一致产生漂移 | 确立 `SRT_LOCKED.srt` + `SRT_LOCKED.sha256` 为唯一时间准绳，`srt_lock.py --audio-dur-sec` 超限即预警 | **W3** (`srt_lock.py`, `verify_lock.py`) |
| **E12** | `hatch_gws_cli` 带 `--params`/`--json` 误建空文件或 Drive 文件夹 | 留档人工规程约束并在 `preflight.py` 强制只读 Drive 核验模式，绝不自动创建目标文件夹 | **W11** (`preflight.py` Gate 5 `check_drive_target`) |
| **E13** | 标题透明 PNG 顶字触顶被屏幕或 UI 裁切 | B5/C3 提示词规范基线下移并限定顶部 `18%~25%` 安全区避让头顶 | **W13** (`skills/B5-标题与配乐`, `skills/C3-特效与标题素材`) |
| **E14** | 片尾「阿们」起音落入或擦边被剪气口区间 | `a2_build_srt.py` 通过 `map_source_sec` 将字幕起止时间钳制对齐至 `keeps` 区间内并校验非负正时长 | **W3** (`a2_build_srt.py`) |
| **E15** | 两片段编号/文件名与实际内容顺序倒序 | `kb_assemble.py` 与 `preflight.py` 明确列出每片段排序依据（zip 内序/mtime），未传 `--order`/`--yes`/`--order-confirmed` 时强制返回 `exit 2` 停等用户确认 | **W6 / W11** (`kb_assemble.py`, `preflight.py`) |
| **E16** | 字幕行宽从 29 收紧至 23 码位时脚本与文档存在口径不一 | 全脚本、测试、工作簿、Skill 任务卡与前端引擎统一为 **`23` 码位**（`MAX_BURMESE_CODEPOINTS = 23`） | **W3 / W7 / W11 / W13** (`burmese_linebreak.py`, `a2_build_srt.py`, `kb_a2.py`, `srt_lock.py`, `preflight.py`) |
| **E17** | 超长连续缅文单词在无边界处被硬劈开 | W3/W7 引入「长单词豁免」：单个无 ` `/`၊`/`။` 边界的原子 `>23` 时整词独占一条，严禁词内硬拆 | **W3 / W7** (`burmese_linebreak.py`, `kb_a2.py`, `srt_lock.py`, `selftest.py`) |
| **E18** | 多片段口播切片分辨率或帧率不一致导致拼接花屏或音画不同步 | `kb_assemble.py` 与 `preflight.py` 逐段 `ffprobe` 校尺寸/fps（口播不一致直接阻断报错）并输出每片 `base_scale` | **W6 / W11** (`kb_assemble.py`, `preflight.py`) |
| **E19** | 双经文片段受旧版 4–7s/30s 刚性冲突裁剩 1 张 | W2/W9 取消 4–7s 上限，W12 将 `scripture_min_gap_sec` 纳入可配节奏模板参数 | **W2 / W9 / W12** (`b6_merge.py`, `rhythm_template.py`, `templates/rhythm_fx/`) |
| **E20** | 切出 0.27s 极短碎条字幕影响观感 | W3 统一合法断行边界与句末 `cur.rstrip() >= 10` 才主动断条的合并策略，消除零碎短句 | **W3** (`burmese_linebreak.py`) |
| **E21** | AI 擅自修改原文中看似可疑的标点或字符 | `srt_lock.py` SHA-256 逐字锁定，W9 `build_b_from_table.py` 强制核对 `原文（只读）` 严格一致 | **W3 / W9** (`srt_lock.py`, `build_b_from_table.py`) |
| **E22** | ASR 识别漏段导致字幕整段缺失 | W3 `a2_build_srt.py` 启用 `difflib >= 50%` 相似度门禁 + 人工核对；W7 `kb_a2.py` 改由文案原文按片段逐字分配 | **W3 / W7** (`a2_build_srt.py`, `kb_a2.py`) |
| **E23** | 尾随空格被误修剪或 CSV 表格复制带出外层引号/`""` 转义破坏字幕 | `burmese_linebreak.py` 原样保留尾随空格且仅剥除整段外层 CSV 包裹引号与 `""` 转义，全流程严格按锁定 SRT 推进 | **W3 / W5** (`burmese_linebreak.py`, `render_subs.py`) |
| **E24** | 16.4s 长经文被旧 4–7s 上限拦腰截断 | W2 确立 `auto_by_verse_length` 自然跑，W10 `render_c1_card.py` 按实际起止帧数生成 `zoompan` 长经文卡 MP4 | **W2 / W10** (`b6_merge.py`, `render_c1_card.py`) |
| **E25** | B6 经文卡或特效冲突被静默裁剪、无从溯源 | `b6_merge.py` 全量写入 `dropped_items` 与 `语义总表.csv`「被裁掉的项目及原因」列，窗口参数由 W12 模板管理 | **W2 / W12** (`b6_merge.py`, `rhythm_template.py`) |
| **E26** | 口播 Flow 描述词出现睁眼/看镜头描述，与闭眼原图冲突 | W11 `preflight.py` 内置 `EYES_CLOSED_CONTRADICTIONS` 与否定词前瞻正则扫描，命中即 FAIL 阻断 | **W11** (`preflight.py` `check_eye_state_prompt`) |
| **E27** | 描述词、规则或脚本更新后漏同步多处副本产生版本漂移 | W0 `VERSION.json` SHA-256 基线校验 + W13 `pack_muse_bundle.py` 单源生成全合一文档与 Muse 部署包 | **W0 / W13** (`generate_version.py`, `pack_muse_bundle.py`) |
| **E28** | Flow 多段切片需要按台词分段精准对位到每一片 | W7 `kb_a2.py` 原生支持 `--segments`（`.json` 或 `.txt` 换行/`===`/`---` 分隔）按片精确对位并校拼接一致 | **W7** (`kb_a2.py` `parse_segments_file`) |
| **E29** | A2 初稿漏字却仍输出 PASS 造成隐患 | W3/W4/W7 强制校验 `"".join(cues) == flat_script`（无换行拼接逐码位一致），任一字符差异立即抛出错误阻断 | **W3 / W4 / W7** (`burmese_linebreak.py`, `mm_text_render.py`, `kb_a2.py`) |
| **E30** | Flow 切片未经人工核对顺序即直接拼装交付 | W6 `kb_assemble.py` 未确认顺序直接返回 `exit 2` 停等；W11 `preflight.py` 立项前同步列出排序依据并拦截 | **W6 / W11** (`kb_assemble.py`, `preflight.py`) |
| **E31** | 生成出睁眼成片与闭眼口播人设不符而被迫重剪 | W11 `preflight.py` 在建档期即联动 `--eye-state` 与 `--prompt-file` 拦截睁眼矛盾词，问题不过夜 | **W11** (`preflight.py`) |
| **E32** | zip 压缩包与散片混合下载时难以辨别末段排列顺序 | W6 `kb_assemble.py` 自动解压 `.zip` 并按「zip 内序优先 → 散片 mtime」生成 `排序依据报告.md`，支持 `--order` 清单及实测帧数 `clips.json` | **W6** (`kb_assemble.py`) |
| **E33** | 口播线误按自媒体线交付绿幕 C2 套件而非一体合成成片 | W8 `compose_final.py` 一键合成成片 + 伴随 7 轨 XML；W11 `preflight.py` 硬拦截线别与交付形态冲突；W13 全量文档与任务卡彻底厘清双线交付边界 | **W8 / W11 / W13** (`compose_final.py`, `preflight.py`, `README_上岗指南.md`, `skills/*`) |
