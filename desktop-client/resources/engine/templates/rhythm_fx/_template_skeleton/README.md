# 特效节奏模板骨架 · `R-XXX`（复制即用）

> Schema：`rhythm_template/2.0` ｜ 校验规范：`schemas/rhythm_template.schema.json`

## 1. 新增模板 3 步走
1. **复制目录**：复制本文件夹 `_template_skeleton` 并重命名（例如 `R-002_social_fast`）；
2. **修改配置与文档**：
   - 编辑 `template.json`：填写 `template_id`（如 `"R-002"`）、`name`、`version`，按风格调整 `zoom_presets`、`flash_presets`、`sfx_db_defaults`、`forbidden_sfx_roles` 与 `rhythm` 全链路参数（删除或更新 `_说明` 注释均可）；
   - 按本文末 6 段结构更新该模板的 `README.md`；
3. **注册并校验**：
   - 在上一级 [registry.json](../registry.json) 的 `templates` 数组中追加一项（`id` 必须与 `template_id` 一致，`enabled: true`）；
   - 运行校验命令确认通过：
     ```bash
     python3 scripts/rhythm_template.py --check-all
     ```
   之后需求表 L 列、B3/C3 与全流程脚本即可直接按编号调用。

## 2. Schema 2.0 兼容说明
- 顶层必填字段：`template_id`、`name`、`version`、`face_pivot_defaults`、`zoom_presets`、`flash_presets`、`sfx_db_defaults`、`forbidden_sfx_roles`、`rhythm`。
- `rhythm` 块同时支持标准键名与别名键名：
  - `a1_rough_cut`（别名 `a1`）
  - `b6_density`（别名 `b6_overrides`）
  - `b2_keywords`（别名 `b2`）
- 任一 `rhythm` 子字段省略时，由 `scripts/rhythm_template.py`（`resolve_rhythm_config`）自动回退至 `R-001` 默认基准（`DEFAULT_RHYTHM`）。

## 3. 参数速查表

### 3.1 `rhythm.a1_rough_cut`（A1 气口粗剪）
| 字段 | 默认值 | 约束 | 作用 |
| :--- | :--- | :--- | :--- |
| `pause_min_sec` | `0.5` | `> 0` | 最小剪气口停顿阈值（秒） |
| `leave_behind_table` | 4 档阶梯 | `pause_from >= 0`, `pause_to > pause_from`, `leave_sec >= 0`，区间不可重叠 | 按气口时长 `[pause_from, pause_to)` 决定保留呼吸时长 `leave_sec` |
| `max_cuts_per_60s` | `10` | `>= 1` 整数 | 60 秒滚动窗口最大剪刀数 |
| `keep_emotional_pauses` | `true` | 布尔值 | 是否无条件保护 D 类情绪/祷告长停顿 |

### 3.2 `rhythm.b6_density`（B6 密度与间隔仲裁）
| 字段 | 默认值 | 约束 | 作用 |
| :--- | :--- | :--- | :--- |
| `fx_window_sec` | `8` | `>= 0` | 常规焦点特效滑动窗口（秒） |
| `fx_max_per_window` | `1` | `>= 0` 整数 | 常规窗口内最多焦点特效数 |
| `hook_window_sec` | `3` | `>= 0` | 开场钩子检测窗口（秒） |
| `hook_max_fx` | `2` | `>= 0` 整数 | 开场钩子窗口最多焦点特效数 |
| `sfx_min_gap_sec` | `3` | `>= 0` | 相邻音效最小时间间距（秒） |
| `sfx_avg_interval_sec` | `6` | `> 0` | 目标音效平均间隔（秒） |
| `hit_big_max_count` | `3` | `>= 0` 整数 | 全片 `hit_big` 音效最大次数 |
| `hit_epic_max_count` | `1` | `>= 0` 整数 | 全片 `hit_epic` 音效最大次数 |
| `scripture_min_gap_sec` | `30` | `>= 0` | 经文卡起始最小间距（秒） |

### 3.3 `rhythm.b3_motion_mix` / `b2_keywords` / `bgm` / `title_sec` / `section_overrides`
| 分组 | 字段 | 默认值 | 约束 | 说明 |
| :--- | :--- | :--- | :--- | :--- |
| `b3_motion_mix` | `关键帧缓推` / `跳切变景` / `静止定帧` / `关键帧缓拉` | `0.35 / 0.25 / 0.30 / 0.10` | `0.0 ~ 1.0` | 四类运镜推荐比例 |
| `b3_motion_mix` | `flash_on_sfx_hit` | `true` | 布尔值 | 重击/叮铃音效是否默认联动闪白 |
| `b2_keywords` | `keyword_ratio` | `0.6` | `0.0 ~ 1.0` | 重点字覆盖参考比例 |
| `b2_keywords` | `max_keywords_per_cue` | `1` | `>= 0` 整数 | 单句最多关键词数 |
| `bgm` | `relative_db` | `-10` | `<= 0` | BGM 相对人声默认音量（dB） |
| `bgm` | `lift_in_prayer_or_card_db` | `3` | `>= 0` | 祷告/经文卡时段 BGM 抬升（dB） |
| `bgm` | `preferred_moods` | `["神圣抚慰", "祝福与朗读"]` | 字符串数组 | 优先选曲情绪倾向 |
| `bgm` | `banned_tracks` | `[]` | 字符串数组 | 本模板额外禁用的 BGM 曲目 |
| 顶层字段 | `title_sec` | `5` | `>= 0` | 片头透明标题显示时长（秒） |
| `section_overrides` | 按段落键名（如 `祷告`、`开场钩子`） | 见 `template.json` | 对象映射 | 段落级开关与窗口上限覆写 |

## 4. 新模板 README 推荐目录
新建模板时建议沿用与 `R-001` 一致的 6 段结构：
1. 一句话定位
2. 适用片型
3. 对标视频
4. 禁忌
5. 参数速查表
6. 反馈记录
