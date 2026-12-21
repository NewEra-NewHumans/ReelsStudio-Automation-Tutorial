# R-001 · 温柔祷告 / 信仰抚慰基准模板

> Schema：`rhythm_template/2.0` ｜ 状态：默认基准（`default_template`）

## 1. 一句话定位
保留呼吸感与情绪停顿、克制点缀运镜闪白、以温柔抚慰与敬虔祷告为主基调的默认全流程节奏基准模板。

## 2. 适用片型
- 祷告、信仰抚慰、基督教劝勉、牧养见证类竖屏短视频（`1080×1920@30fps`）。
- 兼容自媒体真人线（七轨 + 单件）与 Flow AI 口播线（合成成片），未在需求表 L 列指定模板时默认采用 `R-001`。

## 3. 对标视频
- 固化自 **视频 1（`1127学珍`）** 实测修订版参数（人脸坐标、实测电平、音画同点及 8 秒密度窗口）。

## 4. 禁忌
- **祷告段禁区**：`section_type=祷告` 时严格**零特效、零闪白、零音效、零重点字**（允许 BGM 温柔抬升 `+3dB`）。
- **禁用音效角色**：严禁使用 `laugh`、`cash_register`、`game_error`、`explosion`、`tank_gun` 等违和娱乐/爆炸音效。
- **密度宁缺勿撞**：常规相邻焦点特效必须满足 `>= 8s` 密度窗口，发生冲突时优先让位（经文卡 > 金句 > 钩子 > 重点 > 普通）。
- **人脸坐标防倒置（E7）**：Fusion 原点为左下角（`Y_Fusion = 1 - Y_图像`），`y_fusion < 0.45` 触发护栏拦截。
- **禁曲与占位禁令（E4）**：严禁使用 `粉色/感恩与喜乐 Version 2.mp3` 及任何占位音视频文件。

## 5. 参数速查表

### 5.1 A1 气口粗剪（`rhythm.a1_rough_cut`）
| 参数 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `pause_min_sec` | `0.5` | 停顿 `>= 0.5s` 才列为候选气口（严禁沿用旧 `0.8s`） |
| `max_cuts_per_60s` | `10` | 任意 60 秒滚动窗口最多剪 10 刀（优先丢弃最短气口） |
| `keep_emotional_pauses` | `true` | D 类情绪/祷告/庄严/哽咽/劝勉停顿永不剪 |
| `leave_behind_table` | 阶梯留白 | `0.5–0.8s → 0.28s`；`0.8–1.2s → 0.45s`；`1.2–1.5s → 0.50s`；`>=1.5s → 0.60s` |

### 5.2 B6 密度仲裁（`rhythm.b6_density`）
| 参数 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `fx_window_sec` / `fx_max_per_window` | `8s` / `1` | 常规区间每 8 秒最多 1 个焦点特效 |
| `hook_window_sec` / `hook_max_fx` | `3s` / `2` | 开场 3 秒钩子窗口最多 2 个焦点特效 |
| `sfx_min_gap_sec` / `sfx_avg_interval_sec` | `3s` / `6s` | 音效最小间距 `3s`，平均间隔目标约 `6s` |
| `hit_big_max_count` / `hit_epic_max_count` | `3` / `1` | 全片重击上限：`hit_big <= 3`、`hit_epic <= 1` |
| `scripture_min_gap_sec` | `30s` | 相邻两张经文卡起始最小间距 `30s` |

### 5.3 B3 运镜、闪白、人脸坐标与实测电平
- **人脸坐标（`face_pivot_defaults`，Fusion 左下原点）**：盲选默认 `(0.50, 0.64)`，常规核心 Y `0.614~0.675`，常规上限 `0.708`（半身偏高构图可实测略超）。
- **运镜预设与配比（`zoom_presets` / `rhythm.b3_motion_mix`）**：
  - `关键帧缓推`：`[1.0, 1.12]`，占比 `0.35`
  - `跳切变景`：`[1.15, 1.22]`，占比 `0.25`
  - `静止定帧`：`[1.0, 1.0]`，占比 `0.30`
  - `关键帧缓拉`：`[1.10, 1.0]`，占比 `0.10`
  - `flash_on_sfx_hit`：`true`（叮/铃/重击尽量与闪白或跳切同帧）
- **闪白预设（`flash_presets`）**：
  - `5帧柔和闪白`：`half_frames=2, denom=2.5, gain_amp=0.45, lift_amp=0.12`
  - `7帧暖金闪白`：`half_frames=3, denom=3.5, gain_amp=0.55, lift_amp=0.16`
- **音效参考电平（`sfx_db_defaults`）**：`hit_big -4dB`、`ding_list -5dB`、`bowl / amen_correct -6dB`、`page_flip / whoosh_soft -7dB`、`swish_fast -8dB`。
- **音画同点规则（`audio_visual_sync_rules`）**：
  - `ding_list / bowl` 等叮铃音同帧配 `5帧柔和闪白`（需满足 `>= 8s` 窗口）；
  - `hit_big` 重击同帧配 `5帧柔和/7帧暖金闪白` 或 `跳切变景`；
  - `page_flip` 对齐经文卡入场（自动提前约 `0.5–0.8s` 越过前导静音）。

### 5.4 B2 重点字、BGM、标题与段落覆写
| 模块 | 参数 | 默认值 |
| :--- | :--- | :--- |
| `b2_keywords` | `keyword_ratio` / `max_keywords_per_cue` | `0.6` / `1` |
| `bgm` | `relative_db` / `lift_in_prayer_or_card_db` | `-10dB` / `+3dB` |
| `bgm` | `preferred_moods` / `banned_tracks` | `["神圣抚慰", "祝福与朗读"]` / `[]` |
| `title_sec` | 片头透明标题持续时长 | `5s` |
| `section_overrides` | `祷告` / `开场钩子` | `祷告` 关闭 FX/SFX/关键词；`开场钩子` `hook_max_fx=2` |

## 6. 反馈记录
| 日期 / 版本 | 来源 / 样例 | 结论与调整 |
| :--- | :--- | :--- |
| v1.0 | 视频 1（`1127学珍`） | 固化盲选人脸默认 `(0.50, 0.64)`、实测电平 `-4~-8dB`、8s 焦点窗口与祷告段零特效规范。 |
| v2.0 | W12 模板结构化升级 | 保留全部 `R-001` 实测 B3 参数不变，补齐 `rhythm_template/2.0` 全链路配置块（A1/B6/B3/B2/BGM/Title/段落覆写）。 |
