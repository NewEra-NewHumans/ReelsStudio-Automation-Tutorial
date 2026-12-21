#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate 自动剪辑工作流_表技一体工作表.xlsx (23 sheets, v2.5.2) using Python stdlib only.

Sheets:
  01. 00A_需求表_真人线 (A-K from user's new sheet + optional L 特效节奏模板, 视频1..58)
  02. 00B_需求表_FlowAI线 (A-E from user's new sheet, 视频1..58)
  03-23. 00_工作说明与一键开机 .. 20_变更记录
"""
import argparse
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

TASK_HEADERS = ["字段", "内容（唯一真源 · 每次仅执行一张卡）"]

VIDEO1_SCRIPT = (
    "🌹 ဘုရားသခင် သင့်ကို ဝမ်းနည်းနာကျင်မှုထဲကနေ လွတ်မြောက်စေပြီး ခွန်အားသစ် ပြန်လည် ရရှိစေပါစေ။\n\n"
    "🙏 အို သခင်ဘုရား၊ ကျွန်ုပ် ခံစားခဲ့ရတဲ့ မတရားမှုနဲ့ ဝမ်းနည်းစရာတွေကို ကိုယ်တော် သိတော်မူသလို၊ "
    "ကျွန်ုပ် ဖုံးကွယ်ထားတဲ့ မျက်ရည်တွေကိုလည်း ကိုယ်တော် မြင်တော်မူပါတယ်။\n"
    "📖 ဟေဗြဲ ၃:၁၅ မှာ သတိပေးထားတယ်၊ \"ယနေ့တွင် သင်တို့သည် ဗျာဒိတ်တော်အသံကို ကြားလျက် ရှိသည်ဖြစ်၍၊ "
    "ခိုင်မာသော စိတ်နှလုံးမရှိကြနှင့်။\" (ဟေဗြဲ ၃:၁၅)\n"
    "ထိခိုက်နာကျင်မှုတွေကြောင့် ကျွန်ုပ် စိတ်နှလုံး မခိုင်မာသွားစေဘဲ၊ ကျရှုံးမှုတွေကြောင့်လည်း မျှော်လင့်ချက် မမဲ့သွားပါစေနဲ့။\n"
    "ကျွန်ုပ်အတွက် လမ်းသစ်ကို ဖွင့်ပေးတော်မူပြီး၊ အရင်က ကျွန်ုပ်ကို မျက်ရည်ကျစေခဲ့တဲ့ အတွေ့အကြုံတွေက ယုံကြည်ခြင်းရဲ့ သက်သေခံချက် ဖြစ်လာပါစေ။\n"
    "သခင်ယေရှု၏ နာမ၌ ဆုတောင်းပါ၏၊ အာမင်။\n"
    "❤️ သင်လည်း ပြန်လည် မတ်တပ်ရပ်ဖို့ မျှော်လင့်တယ်ဆိုရင် မှတ်ချက်ရေးခဲ့ပေးပါ၊\n"
    "👉 \"အို သခင်ဘုရား၊ ကျွန်ုပ်၏ စိတ်နှလုံးကို ခိုင်မာစေတော်မူပါ\"\n"
    "ဘုရားသခင် သင့်ကို မျှော်လင့်ချက်အသစ် ပေးသနားပါစေ။"
)


def col_letter(idx: int) -> str:
    res = ""
    while idx > 0:
        idx, rem = divmod(idx - 1, 26)
        res = chr(65 + rem) + res
    return res


def build_styles_xml() -> str:
    return """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <fonts count="4">
    <font><sz val="10"/><name val="Microsoft YaHei"/></font>
    <font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Microsoft YaHei"/></font>
    <font><b/><sz val="10"/><color rgb="FF1F4E78"/><name val="Microsoft YaHei"/></font>
    <font><b/><sz val="10"/><color rgb="FF7F2F00"/><name val="Microsoft YaHei"/></font>
  </fonts>
  <fills count="6">
    <fill><patternFill patternType="none"/></fill>
    <fill><patternFill patternType="gray125"/></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FF1F4E78"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFD9E1F2"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFFFF2CC"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFFCE4D6"/></patternFill></fill>
  </fills>
  <borders count="2">
    <border><left/><right/><top/><bottom/><diagonal/></border>
    <border>
      <left style="thin"><color rgb="FFD0D7DE"/></left>
      <right style="thin"><color rgb="FFD0D7DE"/></right>
      <top style="thin"><color rgb="FFD0D7DE"/></top>
      <bottom style="thin"><color rgb="FFD0D7DE"/></bottom>
    </border>
  </borders>
  <cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
  <cellXfs count="6">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" applyBorder="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="1" fillId="2" borderId="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="2" fillId="3" borderId="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="0" fillId="3" borderId="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="3" fillId="4" borderId="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="3" fillId="5" borderId="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
  </cellXfs>
  <cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>
"""


def build_sheet_xml(col_widths: list[int], rows: list[tuple[list[str], int]]) -> str:
    cols_xml = "".join(
        f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>'
        for i, w in enumerate(col_widths, 1)
    )
    row_xml_parts = []
    for r_idx, (vals, style_id) in enumerate(rows, 1):
        max_lines = max((str(v).count("\n") + 1 for v in vals), default=1)
        ht = 28 if r_idx == 1 else max(22, min(420, 16 * max_lines + 10))
        cells = []
        for c_idx, val in enumerate(vals, 1):
            ref = f"{col_letter(c_idx)}{r_idx}"
            s_val = escape(str(val))
            c_style = 2 if (r_idx > 1 and c_idx == 1 and style_id == 0) else style_id
            cells.append(
                f'<c r="{ref}" t="inlineStr" s="{c_style}">'
                f'<is><t xml:space="preserve">{s_val}</t></is></c>'
            )
        row_xml_parts.append(
            f'<row r="{r_idx}" ht="{ht}" customHeight="1">{"".join(cells)}</row>'
        )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetViews><sheetView workbookViewId="0">'
        '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
        '</sheetView></sheetViews>'
        '<sheetFormatPr defaultRowHeight="22"/>'
        f'<cols>{cols_xml}</cols>'
        f'<sheetData>{"".join(row_xml_parts)}</sheetData>'
        '</worksheet>'
    )


def make_task_rows(card: dict) -> list[tuple[list[str], int]]:
    fields = [
        ("目标", card["goal"], 0),
        ("输入", card["inputs"], 0),
        ("前置检查命令", card["precheck"], 4),
        ("执行步骤", card["steps"], 0),
        ("禁止事项", card["forbidden"], 5),
        ("输出文件及格式", card["outputs"], 0),
        ("自检命令", card["selftest"], 4),
        ("完成回报模板", card["report"], 3),
        ("失败怎么处理", card["on_fail"], 0),
    ]
    rows = [(TASK_HEADERS, 1)]
    for k, v, st in fields:
        rows.append(([k, v], st))
    return rows


def get_all_sheets() -> list[tuple[str, list[int], list[tuple[list[str], int]]]]:
    sheets = []

    # 1. 00A_需求表_真人线 (12 cols: A-K + optional L 特效节奏模板)
    live_rows = [
        ([
            "视频编号",
            "气口波谷文件（_波谷明细.csv 链接）",
            "初始字幕文件（原片 .srt 链接）",
            "降噪音频文件名（含后缀，如 视频1_降噪.wav）",
            "原文案（缅文定稿正文）",
            "速度备注（如 110%，空=原速）",
            "成品链接（云端交付文件夹）",
            "字幕编号（字幕库 S 编号，如 S-801；空=按段落策略选）",
            "经文卡片背景链接（背景图 Drive 链接；空=定版 #23 星空圣经图）",
            "经文卡片字幕编号（覆层 O 编号，如 O-250；空=默认 O-250）",
            "原片视频链接（Drive 链接，B3 实测人脸坐标必需）",
            "特效节奏模板（templates/rhythm_fx 编号，如 R-001；空=默认）",
        ], 1),
        ([
            "视频1",
            "https://drive.google.com/file/d/1QLLuLf5Em-YpgVRZ-0u7y3ZN7Sa9KwZs/view?usp=drive_link",
            "https://drive.google.com/file/d/1HoUsslQZtWbLFzMg-_EakSpZEh6oFsaB/view?usp=drive_link",
            "愿神使你走出委屈，重新得力！_sjw_FF-1125-100345-JVY0-enhanced-v2.mp3",
            VIDEO1_SCRIPT,
            "",
            "https://drive.google.com/drive/folders/1KW4850EnJEIpuTgdmCM5IJPzhMyIbXc6",
            "S-801",
            "https://drive.google.com/file/d/11-R8SJJVty3uAfnPmZhs3VWnv4LSXjcA/view",
            "O-250",
            "",
            "R-001",
        ], 0),
    ]
    for i in range(2, 59):
        live_rows.append(([f"视频{i}"] + [""] * 11, 0))
    sheets.append(("00A_需求表_真人线", [12, 34, 34, 32, 48, 16, 34, 18, 34, 18, 34, 20], live_rows))

    # 2. 00B_需求表_FlowAI线 (5 cols: A-E)
    flow_rows = [
        (["视频编号", "口播圖（Google Drive 連結）", "原文案", "Flow生成視頻文件夾", "成品链接"], 1),
    ]
    for i in range(1, 59):
        flow_rows.append(([f"视频{i}", "", "", "", ""], 0))
    sheets.append(("00B_需求表_FlowAI线", [12, 36, 48, 36, 36], flow_rows))

    # 3. 00_工作说明与一键开机
    sheets.append((
        "00_工作说明与一键开机",
        [26, 98, 34],
        [
            (["模块 / 环节", "自动剪辑工作流 v2.5.2 · 操作总览（双线分流：真人自媒体线 7 轨 + Flow AI 口播线 成片）", "备注 / 路径"], 1),
            (["开机自检与 W11 预检",
              "1) 开机必跑：scripts/selftest.py（检查 42 个脚本 + 23 页表 + VERSION.json 基线 + 7 份 Schema + templates/rhythm_fx + render_engine）\n"
              "2) W11 立项预检：scripts/preflight.py --project-dir 项目/<视频名> --video-id <视频编号> --line <zimeiti|koubo> "
              "--demand-sheet 自动剪辑工作流_表技一体工作表.xlsx ...（输出 00_预检报告.md；检查原片规格/E4占位/E33线别/23码位&闭眼/只读Drive）",
              "SELFTEST + PREFLIGHT PASS"], 4),
            (["双线分流总图 (E33)",
              "【自媒体线 · 真人实拍 → 7 轨 XML + 散件分开交付】\n"
              "00A立项 ─▶ a1_rough_cut.py(--template R-xxx) + make_fcp7_xml.py + a2_build_srt.py(--max-chars 23)\n"
              "─▶ [⏸ 达芬奇人工核对] + srt_lock.py(--max-chars 23) ─▶ B1–B5 只填 b_table.tsv+b_meta.json 经 build_b_from_table.py 编译\n"
              "─▶ b6_merge.py(--template R-xxx) ─▶ run_stage_c.py 并行 C1/C2/C3 ─▶ C4(7轨XML + 质检 + 编辑分镜表 + 打包交付)\n\n"
              "【口播线 · Flow AI 切片 → W6→W7→W8 合成成片 + 附带 7 轨 XML（不出绿幕 C2 套件）】\n"
              "00B立项 ─▶ W6 kb_assemble.py(实测帧数/RMS/母版_音频.mp3 + 停等确认序 + --reuse-existing) ─▶ W7 kb_a2.py(--max-chars 23 切分并经 #/review 网页听审母版_音频.mp3 核对后经 srt_lock.py --keeps/--clips 自动读原生fps锁 SRT_LOCKED)\n"
              "─▶ B1–B5 只填 b_table.tsv+b_meta.json 经 build_b_from_table.py 编译 ─▶ b6_merge.py(--template R-xxx)\n"
              "─▶ W8 compose_final.py(原生分辨率单次烧录运镜/闪白/右下角缅语AI水印/BGM+SFX/官方引擎胸前字幕 S-889 + 质检拼图 + 附带 7 轨时间线 XML；顶部标题已永久取消)",
              "scripts/ + rules/ + templates/"], 3),
            (["执行节奏与耗时约定",
              "同批阶段（如 B1~B6、C1~C4）内部连续全自动执行，不再逐卡询问确认；\n"
              "仅在必须由你操作的关卡停等（W11/W6 多片段排序确认、自媒体线达芬奇人工核对字幕、缺原片 K 列定人脸、经文出处不明）。\n"
              "所有执行阶段须经 scripts/stage_timer.py 自动追加耗时记录至 项目/<视频名>/交接状态.md。",
              "stage_timer.py 全程耗时留痕"], 4),
            (["特效节奏模板扩展",
              "目录：templates/rhythm_fx/（默认基准 R-001，含 _template_skeleton 骨架；W12 由 rhythm_template.py --check-all 与 schemas/rhythm_template.schema.json 校验）。\n"
              "需求表 L 列或 CLI --template <R-xxx> 统一透传 A1 / build_b_from_table / b6_merge / C3 / C4 / compose_final（缺省字段自动回落 R-001）。",
              "templates/rhythm_fx/registry.json"], 2),
            (["Zip 解压与一键自检",
              "unzip -q 自动剪辑工作流_Muse部署包.zip -d ~/reelsstudio_wf\n"
              "cd ~/reelsstudio_wf && python3 install.py --token \"<mh_agent_...>\"\n"
              "（Windows 便携版：C:\\Users\\Clara\\.cache\\codex-runtimes\\codex-primary-runtime\\dependencies\\python\\python.exe -X utf8 scripts/selftest.py）",
              "0 失败即具备上岗条件"], 0),
        ],
    ))

    # 4. 01_AI执行铁律
    sheets.append((
        "01_AI执行铁律",
        [26, 98],
        [
            (["铁律编号", "内容（AI 与 Muse 必须 100% 遵守）"], 1),
            (["铁律 0 · 开机自检与耗时", "每次开工必先跑 scripts/selftest.py（检查 42 个脚本 + 23 页表 + VERSION.json 基线 + 7 份 Schema，确认无 version drift）与 W11 scripts/preflight.py 立项预检；每步经 scripts/stage_timer.py 自动把耗时写入 交接状态.md。"], 5),
            (["铁律 1 · 标准CLI与W9填表", "每步优先调用 scripts/ 下标准 CLI；B1–B5 严禁手写 Python 生成 JSON，必须先用 make_b_table_template.py 建表，只填 b_table.tsv + b_meta.json，再经 build_b_from_table.py 编译校验；未通过对应自检严禁宣称完成。"], 5),
            (["铁律 2 · 字幕 ≤23 码位豁免", "burmese_linebreak.py / a2_build_srt.py / kb_a2.py / srt_lock.py 强制每条单行 <=23 码位（含组合符与尾部空格逐码位计）；仅单个不可拆长单词触发「长单词豁免」整词独占一格；严格按 空格/၊/။ 切分，禁止词内硬切或 Unicode 归一化（大语种可设 --max-chars 0）。"], 5),
            (["铁律 3 · 双线分流与引擎", "遵循 E33 严禁混线：自媒体线走 A1/A2→达芬奇核对→B1-B6→run_stage_c.py 并行 C1/C2/C3→C4 七轨 XML+散件+分镜表+打包；口播线走 W6 kb_assemble.py（抽 母版_音频.mp3）→W7 kb_a2.py→#/review 网页听审核对→srt_lock.py（自动读原生fps）→B1-B6→W8 compose_final.py 一键合成原生分辨率成片+右下角AI水印+附带 7 轨 XML（不出绿幕 C2；双线永久取消顶部标题）。C2 强制走内置 render_engine/vn_sub_cli.py（render_subs.py / render_c2_green_subs.py + 校验 render_cues.json），严禁 PIL 手绘字幕。"], 5),
            (["铁律 4 · 经文卡自然时长", "经文卡不设固定时长上限（auto_by_verse_length），覆层根据经文文案长度自然跑（完整包住整段经文朗读），禁止拦腰截断。"], 4),
            (["铁律 5 · P0 防缩与坐标系", "compile_setting_from_b3.py 必须用双向区间 f>=s_f and f<=e_f 且全帧 Size>=base_scale；写 pivot 前必核 Fusion 坐标系（Y_Fusion = 1 - Y_图像，支持 --pivot-space image，禁止直接写 <0.45 图像坐标）。"], 5),
            (["铁律 6 · 禁占位素材与闭眼", "必须使用正式音乐库/音效合集/经文背景图；preflight.py 与 verify_multitrack.py 拦截 placeholder/standin/synth_/dummy、禁用曲、#18 水印底图及口播闭眼原图描述词冲突（E26/E27/E31）。"], 5),
            (["铁律 7 · 固定路径与命名", "立项询问并校验本机素材固定存放路径（绝对路径 E5），XML 写绝对 pathurl（另附裸名备用）；C1/C2/W8 统一 -preset veryfast -crf 18；交付文件以 <原视频名>_<标准名> 命名并按线别齐备上传。"], 4),
        ],
    ))

    # 5. 02_交接状态模板
    sheets.append((
        "02_交接状态模板",
        [28, 12, 48, 28, 18],
        [
            (["阶段 / 任务卡", "状态", "产物路径", "校验结果", "更新时间"], 1),
            (["开机自检 & W11 立项预检", "PENDING", "00_预检报告.md (preflight.py)", "SELFTEST & PREFLIGHT PASS", "-"], 4),
            (["立项建档 (含H/I/J/K/L与路径)", "PENDING", "项目/<视频名>/交接状态.md (含 ## 耗时记录)", "stage_timer.py 自动追加", "-"], 0),
            (["A1 粗剪/拼接 (自媒体 / 口播W6)", "PENDING", "01_A粗剪/keeps.json; 粗剪.xml 或 母版.mp4+clips.json", "A1/MAKE_FCP7 或 KB_ASSEMBLE", "-"], 0),
            (["A2 缅语字幕 (≤23码位+长单词豁免)", "PENDING", "02_A字幕/字幕_待核对.srt (口播W7 kb_a2直锁)", "A2_BUILD / KB_A2_PASS", "-"], 0),
            (["⏸ 达芬奇核对与 srt_lock (自媒体)", "PENDING", "03_人工核对/SRT_LOCKED.srt; SRT_LOCKED.sha256", "VERIFY_LOCK PASS", "-"], 4),
            (["B1–B5 填表与编译 (W9)", "PENDING", "04_B语义/b_table.tsv; b_meta.json; b1~b5_*.json", "B_TABLE_BUILD", "-"], 0),
            (["B6 语义总表汇总 (--template R-xxx)", "PENDING", "04_B语义/srt_master.json; 语义总表.csv; Muse任务单", "B6_MERGE PASS", "-"], 0),
            (["C1–C3 并发素材与特效 (口播跳过)", "PENDING", "05_C素材/*; render_cues.json; assets_manifest.json", "RUN_STAGE_C / SETTING_PASS", "-"], 0),
            (["C4 / W8 终局交付 (7轨包 / 合成成片)", "PENDING", "06_合成/*; 07_成品交付/* (按E33分流交付)", "VERIFY_MULTITRACK / COMPOSE_PASS", "-"], 4),
        ],
    ))

    # 6. 03_规则_段落策略矩阵
    sheets.append((
        "03_规则_段落策略矩阵",
        [18, 22, 22, 20, 20, 18],
        [
            (["段落类型", "特效密度", "音效", "经文卡", "BGM情绪", "重点字"], 1),
            (["开场钩子", "高（前3秒内最多2个）", "有", "不放", "紧张/期待", "必标"], 0),
            (["痛点共鸣", "中", "少", "不放", "低沉", "标"], 0),
            (["经文引入", "低", "只在卡片出现时", "优先放", "庄重", "标出处"], 0),
            (["讲解阐释", "低", "少", "可以放", "平稳", "标"], 0),
            (["故事见证", "中", "情绪点", "不放", "叙事", "标"], 0),
            (["转折亮点", "高", "有", "可以放", "上扬", "必标"], 0),
            (["应用劝勉", "中", "少", "可以放", "温暖", "标"], 0),
            (["祷告", "无", "无", "不放", "安静，音量抬高", "不标"], 4),
            (["呼召互动CTA", "中", "1个", "不放", "温暖", "必标"], 0),
            (["结尾祝福", "低", "无", "可以放", "舒缓收尾", "可标"], 0),
        ],
    ))

    # 7. 04_规则_密度与冲突
    sheets.append((
        "04_规则_密度与冲突",
        [28, 26, 64],
        [
            (["规则键", "设定值", "说明与裁决机制（sheet_to_rules.py 直读）"], 1),
            (["fx_window_sec", "8", "重点特效最小分布窗口（秒）：常规每 8 秒最多 1 个重点特效"], 0),
            (["fx_max_per_window", "1", "常规窗口内重点特效最大数量"], 0),
            (["hook_window_sec", "3", "开场钩子特区时间（秒）：0~3 秒内允许最多 2 个重点特效"], 0),
            (["hook_max_fx", "2", "开场钩子特区内允许的最大重点特效数"], 0),
            (["sfx_min_gap_sec", "3", "任意两条音效之间的最小起始间隔（秒）"], 0),
            (["sfx_avg_interval_sec", "6", "全片平均音效间隔下限（平均每 6 秒最多 1 个音效）"], 0),
            (["scripture_min_gap_sec", "30", "经文卡最小间隔（秒）：每 30 秒最多 1 张"], 0),
            (["scripture_duration_mode", "auto_by_verse_length", "经文卡不设固定时长限制，由覆层根据经文文案长度自然跑"], 4),
            (["scripture_hides_subs_and_fx", "true", "经文卡显示期间自动切空 V2 绿背字幕，并裁掉同区间重点特效与非转场音效"], 0),
            (["max_keywords_per_cue", "1", "每句台词最多标注 1 个关键词（全片重点字不设总量上限）"], 0),
            (["bgm_relative_db", "-10", "BGM 相对人声参考音量（dB）"], 0),
            (["bgm_lift_in_prayer_or_card_db", "3", "祷告段与经文卡时段 BGM 相对抬升量（dB）"], 0),
            (["priority_order", "经文卡>金句>钩子>重点>普通", "冲突裁决优先级顺序（高优先级保留，低优先级裁掉并写明 dropped_reason）"], 5),
            (["hit_epic_max_count", "1", "全片史诗级大重击（hit_epic）最多 1 次"], 0),
            (["hit_big_max_count", "3", "全片常规大鼓重击（hit_big）最多 3 次"], 0),
        ],
    ))

    # 8. 05_规则_轨道规范
    sheets.append((
        "05_规则_轨道规范",
        [10, 10, 22, 26, 56],
        [
            (["轨道", "类型", "内容定位", "规格要求", "时间与排布规则"], 1),
            (["V1", "video", "粗剪原片", "原生分辨率与帧率（自媒体 1080x1920@30fps；口播原生 720x1280@24fps）, mp4", "复用 keeps.json 帧量化切点无缝拼接，与 A1 建立 linked clipitem"], 0),
            (["V2", "video", "绿背字幕视频", "1080x1920, 30fps, #00FF00", "覆盖 0..total_f，但凡 V3 经文卡时段自动切空；导入达芬奇加一次 3D Keyer"], 4),
            (["V3", "video", "经文卡 / 滚动片段", "1080x1920, 30fps, 无音轨mp4", "盖在画面上方对应 [start_f, end_f]（随经文长度自然跑），不打断 A1 原声"], 0),
            (["V4", "video", "AI 水印透明PNG（已永久取消顶部标题）", "原生分辨率, 透明底png（可选 ai_watermark_my.png，严禁 title.png）", "顶部标题已永久取消（title_png_duration_sec=0）；V4 保持空轨或仅放右下角缅语 AI 水印（0..total_f）"], 0),
            (["A1", "audio", "原声口播", "48kHz 16bit", "按 keeps.json 与 V1 一一链接同步"], 0),
            (["A2", "audio", "BGM配乐", "48kHz 16bit, 相对-10dB", "0..total_f 铺底（若音乐开头有2s静音头跳过），使用正式音乐库曲目"], 0),
            (["A3", "audio", "音效SFX", "48kHz 16bit, -4~-8dB", "按 sfx_catalog 真实时长+峰值/提前量对齐，单轨零重叠，含 Zapsplat 署名检查"], 0),
        ],
    ))

    # 9..21: Task Cards 06..18
    cards = [
        ("06_任务卡_总控", {
            "goal": "开机必跑 selftest.py + W11 立项预检 preflight.py，按双线分流（E33：自媒体7轨+单件 / 口播 W6→W7→W8 成片+伴随XML）串联 A→B→C，全程 stage_timer.py 记时并完成分镜表与 Drive 交付。",
            "inputs": "视频编号（00A A–L / 00B A–E 列）、本机固定素材存放路径（绝对路径）、原片素材/Flow切片目录与定稿文案。",
            "precheck": "python3 scripts/selftest.py && python3 scripts/sheet_to_rules.py 自动剪辑工作流_表技一体工作表.xlsx rules && python3 scripts/preflight.py --project-dir 项目/<视频名> --video-id <视频编号> --line <zimeiti|koubo> --demand-sheet 自动剪辑工作流_表技一体工作表.xlsx --media <原片/目录> --bgm <正式BGM> --sfx-dir <音效目录> [--scripture-bg <底图>] --fixed-media-dir \"<固定路径>\" --drive-target \"<Drive链接>\" --stage-timer-dir 项目/<视频名>",
            "steps": "1. 开机先过 selftest.py（检查 42 个脚本 + 23 页表 + VERSION.json 基线 + 7 份 Schema）与 W11 preflight.py（产出 00_预检报告.md，只查不建 Drive 夹）\n2. 建 项目/<视频名>/ 目录并初始化 交接状态.md（记住固定路径，各阶段用 stage_timer.py 记录耗时），读取 H/I/J/K/L(--template R-xxx)\n3. 双线分流执行（同批阶段全自动连跑，仅在排序确认/达芬奇核对/缺K列/经文不明时停等）：\n   - 自媒体线：a0_denoise_check.py + a1_rough_cut.py --template R-xxx + make_fcp7_xml.py + a2_build_srt.py --max-chars 23 ─▶ [⏸ #/review 人工核对] + srt_lock.py ─▶ B1–B5 只填 b_table.tsv+b_meta.json 经 build_b_from_table.py 编译 ─▶ b6_merge.py --template R-xxx ─▶ run_stage_c.py 并发 C1/C2/C3 -> C4\n   - 口播线(W6→W7→W8)：kb_assemble.py(实测帧数+停等确认序) ─▶ kb_a2.py(--max-chars 23 免核对直锁) ─▶ B1–B5 填表 + b6_merge.py --template R-xxx ─▶ compose_final.py(一键成片+伴随7轨XML，不出绿幕C2)",
            "forbidden": "严禁跳过 selftest.py / preflight.py；严禁手写 Python 生成 B1–B5 JSON；严禁 PIL 手绘 C2 字幕；严禁口播线误交绿幕套件或自媒体线混用烧录成片(E33)；严禁交付占位素材。",
            "outputs": "项目/<视频名>/00_预检报告.md；交接状态.md（含 ## 耗时记录）；自媒体 06_合成/*+07_成品交付/* 或 口播 成片.mp4+多轨时间线.xml+质检拼图.png",
            "selftest": "python3 scripts/selftest.py && python3 scripts/verify_lock.py 项目/<视频名>/03_人工核对 项目/<视频名>/04_B语义/srt_master.json",
            "report": "[总控完成] 线别: <自媒体|口播> | 视频: <视频名> | 模板: R-xxx | 预检: PASS | 交付: 07_成品交付/ + Drive 链接",
            "on_fail": "立即记录 FAILED 到 交接状态.md（保留 stage_timer 耗时）并停止等待修复。",
        }),
        ("07_任务卡_A1气口粗剪", {
            "goal": "自媒体线用 a1_rough_cut.py(--template R-xxx) + make_fcp7_xml.py 生成帧量化 keeps.json 与粗剪.xml；口播线走 W6 kb_assemble.py 实测帧数+停等确认序生成 母版.mp4/clips.json/keeps.json。",
            "inputs": "自媒体线：00_原片/*_波谷明细.csv、原片文件名与 L 列模板 R-xxx；口播线：Flow 切片目录/zip（经 preflight 核查规格）。",
            "precheck": "python3 scripts/a1_rough_cut.py --help && python3 scripts/kb_assemble.py --help",
            "steps": "【自媒体线】\n1. python3 scripts/stage_timer.py --stage A1 --project . -- python3 scripts/a1_rough_cut.py --valley <波谷.csv> --out-dir 01_A粗剪 [--speed 1.1] [--template <R-xxx>]\n2. python3 scripts/make_fcp7_xml.py --keeps 01_A粗剪/keeps.json --out 01_A粗剪/粗剪.xml [--media-dir \"<固定路径>\"]\n【口播线 W6】\n1. 先不带 --yes 跑 python3 scripts/kb_assemble.py --input-dir <Flow切片目录> --out-dir 01_A粗剪 --project-dir . 列出排序依据停等用户确认\n2. 用户确认顺序后带 --order <顺序清单> 或 --yes 重跑，实测每段帧数/RMS 并无损拼接输出 01_A粗剪/母版.mp4 + clips.json + keeps.json",
            "forbidden": "严禁沿用旧 0.8s 阈值；严禁用 Time Remap 或重复 <file id=\"file-1\">；口播线未获用户确认排序严禁直接带 --yes 硬拼(E15/E30/E32)。",
            "outputs": "01_A粗剪/keeps.json；a1_stats.json + 粗剪.xml（自媒体）或 母版.mp4 + clips.json（口播）",
            "selftest": "python3 -c \"import json; d=json.load(open('01_A粗剪/keeps.json',encoding='utf-8')); assert d['keeps']; print('A1_PASS', len(d['keeps']))\"",
            "report": "[A1/W6 完成] 线别: <自媒体|口播> | 模板: R-xxx | keeps段数: N | 自检: A1_PASS",
            "on_fail": "检查波谷 CSV 编码或口播多片段分辨率/帧率一致性（E18）与排序清单后重跑。",
        }),
        ("08_任务卡_A2缅语字幕与锁定", {
            "goal": "按 <=23 码位单行 + 长单词豁免生成缅语字幕（burmese_linebreak.py）：自媒体线走 a2_build_srt.py 经达芬奇核对后 srt_lock.py 锁定；口播线走 W7 kb_a2.py 免核对直接锁定 SRT_LOCKED.*。",
            "inputs": "自媒体线：01_A粗剪/keeps.json、文案.txt、初始 ASR .srt；口播线：文案.txt、01_A粗剪/clips.json（及可选 --segments）。",
            "precheck": "python3 scripts/burmese_linebreak.py --help && python3 scripts/a2_build_srt.py --help && python3 scripts/kb_a2.py --help",
            "steps": "【自媒体线】\n1. python3 scripts/a2_build_srt.py --script 00_原片/文案.txt --asr-srt 00_原片/初始.srt --keeps 01_A粗剪/keeps.json --out 02_A字幕/字幕_待核对.srt --max-chars 23\n2. ⏸ 达芬奇人工核对导出至 03_人工核对/\n3. python3 scripts/srt_lock.py 03_人工核对/<核对.srt> 03_人工核对 --max-chars 23 [--audio-dur-sec <总秒数>]\n【口播线 W7（免达芬奇核对直接锁定）】\n1. python3 scripts/kb_a2.py --script 00_原片/文案.txt --clips 01_A粗剪/clips.json --out-dir 03_人工核对 [--segments <分段.txt>] --max-chars 23 --project-dir .",
            "forbidden": "严禁可拆条超过 23 码位（含组合符与尾部空格）或出现双行字幕；仅单个不可拆长单词触发长单词豁免独占一行、严禁词内硬切；严禁 Unicode 归一化。",
            "outputs": "02_A字幕/字幕_待核对.srt（或口播直出）；03_人工核对/SRT_LOCKED.srt；03_人工核对/SRT_LOCKED.sha256",
            "selftest": "python3 scripts/verify_lock.py 03_人工核对 03_人工核对/SRT_LOCKED.srt",
            "report": "[A2/W7 锁定完成] 字幕数: N | 门禁: <=23码位+长单词豁免 | 偏移剥离: XXXXms | 自检: VERIFY_LOCK PASS",
            "on_fail": "若报可拆条超 23 码位或双行，用 burmese_linebreak.py / a2_build_srt.py / kb_a2.py 重切（大语种可设 --max-chars 0）后重锁。",
        }),
        ("09_任务卡_B1文案结构分类", {
            "goal": "W9 表格化初始化并完成 B1：用 make_b_table_template.py 建表，只填 b_table.tsv（段落类型/句子角色）与 b_meta.json（sections/structure_advice），经 build_b_from_table.py 编译输出 b1_structure.json。",
            "inputs": "03_人工核对/SRT_LOCKED.*；rules/段落策略矩阵.json；templates/rhythm_fx/<R-xxx>/template.json；schemas/b1_structure.schema.json",
            "precheck": "python3 scripts/verify_lock.py 03_人工核对 03_人工核对/SRT_LOCKED.srt && python3 scripts/make_b_table_template.py --help",
            "steps": "1. 初始化 W9 统一填表骨架：python3 scripts/make_b_table_template.py --locked-dir 03_人工核对 --out-dir 04_B语义 --video-id <视频名> --main-s-code <S-xxx> --template <R-xxx>\n2. 在 04_B语义/b_table.tsv 填写每行「段落类型」(10类枚举)与「句子角色」(6类枚举)，并在 b_meta.json 填写 structure_advice（相邻同类型需拆分时补 sections）\n3. 填完 B1–B5 全部列后统一运行：python3 scripts/build_b_from_table.py --locked-dir 03_人工核对 --out-dir 04_B语义 --template <R-xxx> --stage-timer-dir 项目/<视频名>",
            "forbidden": "严禁手写 Python 脚本生成 B1–B5 JSON；严禁修改 b_table.tsv「序号/原文（只读）」或 SRT_LOCKED 原文与时间戳；严禁使用枚举外的段落/角色名。",
            "outputs": "04_B语义/b_table.tsv；04_B语义/b_meta.json；04_B语义/b1_structure.json（经 build_b_from_table.py 编译）",
            "selftest": "python3 scripts/verify_lock.py 03_人工核对 04_B语义/b1_structure.json",
            "report": "[B1 完成(W9填表)] 段落数: M | 句数: N | 模板: R-xxx | 自检: VERIFY_LOCK PASS",
            "on_fail": "核对 b_table.tsv 的「原文（只读）」、10类/6类枚举及 sections 连续覆盖范围后重跑 build_b_from_table.py。",
        }),
        ("10_任务卡_B2字幕样式与重点字", {
            "goal": "读取需求表 H 列 S 编号（空=按策略选），在 W9 b_table.tsv 填「S编号/重点字/重点字效果」与 b_meta.json 的 style，经 build_b_from_table.py（--template <R-xxx>）编译输出 b2_style.json。",
            "inputs": "04_B语义/b_table.tsv；b_meta.json；templates/rhythm_fx/<R-xxx>/template.json；assets_catalog/01_字幕与覆层资源表_S_O.csv",
            "precheck": "python3 scripts/verify_lock.py 03_人工核对 03_人工核对/SRT_LOCKED.srt",
            "steps": "1. 在 b_meta.json 的 style 填入 main_s_code（需求表 H 列优先，如 S-801）、可选 quote_s_code / cta_s_code\n2. 在 b_table.tsv 填写每行「S编号」「重点字」（每句<=1个精确子串，祷告段留空不标）与「重点字效果」\n3. 同批填完 B1–B5 后由 build_b_from_table.py --locked-dir 03_人工核对 --out-dir 04_B语义 --template <R-xxx> 编译产出 b2_style.json",
            "forbidden": "严禁手写 Python 生成 B1–B5 JSON；严禁给原文加引号/括号或重新断行；严禁祷告段标重点字。",
            "outputs": "04_B语义/b_table.tsv；b_meta.json；04_B语义/b2_style.json",
            "selftest": "python3 scripts/verify_lock.py 03_人工核对 04_B语义/b2_style.json",
            "report": "[B2 完成(W9填表)] 主样式: S-xxx | 重点句数: K/N | 模板: R-xxx | 自检: VERIFY_LOCK PASS",
            "on_fail": "核对关键词为对应原句精确子串且祷告段无重点字后重跑 build_b_from_table.py。",
        }),
        ("11_任务卡_B3特效音效点位", {
            "goal": "按 W12 rhythm_template.py 校验的节奏模板 --template <R-xxx>，在 W9 b_table.tsv 与 b_meta.json 规划运镜、音画同点闪白、新版电平(-4~-8dB)音效与 Fusion 人脸坐标，经 build_b_from_table.py 编译 b3_fx.json。",
            "inputs": "04_B语义/b_table.tsv；b_meta.json；templates/rhythm_fx/<R-xxx>/template.json；assets_catalog/sfx_catalog.json；原片K列/实测分辨率",
            "precheck": "python3 scripts/rhythm_template.py --check-all && python3 scripts/verify_lock.py 03_人工核对 03_人工核对/SRT_LOCKED.srt",
            "steps": "1. 在 b_meta.json 的 fx 填实测 source_size（自动读取 01_A粗剪/clips.json 或 keeps.json，如 720x1280 / 1080x1920）、pivot_space（image 或 fusion）与 face_pivot（有原片量人脸 Y_Fusion=1-Y_图像；默认安全防裁头 {0.50, 0.85}，核心区间 [0.78, 0.88]，上限 0.90）\n2. 参照 templates/rhythm_fx/<R-xxx>/template.json，在 b_table.tsv 填「运镜」「缩放起/止」「闪白」「音效角色」（叮/铃/重击同帧配闪白，祷告段全留空）\n3. 由 build_b_from_table.py --locked-dir 03_人工核对 --out-dir 04_B语义 --template <R-xxx> 自动换算坐标、按 sfx_catalog 匹配音效与电平并编译 b3_fx.json",
            "forbidden": "严禁手写 Python 生成 B1–B5 JSON；严禁将自上而下图像坐标(<0.45)直接当 Fusion Y 坐标；严禁在祷告段放特效/闪白/音效或用 forbidden_sfx_roles。",
            "outputs": "04_B语义/b_table.tsv；b_meta.json；04_B语义/b3_fx.json",
            "selftest": "python3 scripts/verify_lock.py 03_人工核对 04_B语义/b3_fx.json",
            "report": "[B3 完成(W9填表)] 模板: R-xxx | Pivot: (x,y) | 闪白: F | 音效: S | 自检: VERIFY_LOCK PASS",
            "on_fail": "检查 pivot_space / Y_Fusion 是否 <0.45、枚举拼写及模板 R-xxx 后重跑 build_b_from_table.py。",
        }),
        ("12_任务卡_B4经文卡点位", {
            "goal": "识别完整经文引用段（auto_by_verse_length 不设时长上限），在 W9 b_table.tsv 填「经文卡ID」与 b_meta.json 填 scripture_cards（需求表 I/J 列底图与 O 编号），经 build_b_from_table.py 编译 b4_scripture.json。",
            "inputs": "04_B语义/b_table.tsv；b_meta.json；需求表 I/J 列；assets_catalog/scripture_bg_catalog.md",
            "precheck": "python3 scripts/verify_lock.py 03_人工核对 03_人工核对/SRT_LOCKED.srt",
            "steps": "1. 找出完整经文朗读句段与出处（不明立即停下问用户，不自创），在 b_table.tsv 对应连续行填同一「经文卡ID」（如 SC-01），**不限制 4-7s 上限**\n2. 在 b_meta.json 的 scripture_cards 填入 card_id / o_code（J列，空=O-250）/ bg_id（I列，空=#23，禁#18水印图）/ reference / verse_text / mode（长段可选 Muse_C）\n3. 由 build_b_from_table.py --locked-dir 03_人工核对 --out-dir 04_B语义 --template <R-xxx> 校验连续性与出处并编译 b4_scripture.json",
            "forbidden": "严禁手写 Python 生成 B1–B5 JSON；严禁因固定秒数上限拦腰截断经文朗读；严禁自创经文出处或选用 #18 Dreamina 水印底图。",
            "outputs": "04_B语义/b_table.tsv；b_meta.json；04_B语义/b4_scripture.json",
            "selftest": "python3 scripts/verify_lock.py 03_人工核对 04_B语义/b4_scripture.json",
            "report": "[B4 完成(W9填表)] 经文卡数: K (auto_by_verse_length) | 自检: VERIFY_LOCK PASS",
            "on_fail": "检查 b_table.tsv 经文卡ID 连续性、card_id 一致性或向用户确认经文出处后重跑 build_b_from_table.py。",
        }),
        ("13_任务卡_B5标题与配乐", {
            "goal": "顶部标题 PNG 已永久取消（show_end_sec=0）；在 W9 b_meta.json 保持 title 空置并填 bgm（music_catalog.json 正式曲目，按 --template <R-xxx> 设电平），经 build_b_from_table.py 一次编译 b1~b5_*.json。",
            "inputs": "04_B语义/b_meta.json；templates/rhythm_fx/<R-xxx>/template.json；assets_catalog/music_catalog.json",
            "precheck": "python3 scripts/verify_lock.py 03_人工核对 03_人工核对/SRT_LOCKED.srt",
            "steps": "1. b_meta.json 的 title 固定保留永久取消状态（title_text=\"\"、gpt_prompt=\"\"、show_start_sec=0、show_end_sec=0；禁止再规划顶部标题 PNG）\n2. 从 music_catalog.json 196 首选 1 首正式曲目填入 b_meta.json 的 bgm（绝对排除 粉色/感恩与喜乐 Version 2.mp3，relative_db 按模板 R-xxx，默认 -10，banned_checked=true）\n3. 运行 python3 scripts/build_b_from_table.py --locked-dir 03_人工核对 --out-dir 04_B语义 --template <R-xxx> --stage-timer-dir 项目/<视频名> 统一编译产出 b1~b5_*.json",
            "forbidden": "严禁手写 Python 生成 B1–B5 JSON；严禁启用顶部标题 PNG；严禁选中 banned 禁用曲或使用合成占位 BGM。",
            "outputs": "04_B语义/b_meta.json；04_B语义/b5_title_bgm.json（与 b1~b4 同批产出）",
            "selftest": "python3 scripts/verify_lock.py 03_人工核对 04_B语义/b5_title_bgm.json",
            "report": "[B5 完成(W9填表)] 顶部标题: 永久取消(0s) | 正式配乐: <曲名> (-10dB) | 模板: R-xxx | 自检: VERIFY_LOCK PASS",
            "on_fail": "更换同色系正式曲目、确认 banned_checked=true 后重跑 build_b_from_table.py。",
        }),
        ("14_任务卡_B6总表汇总", {
            "goal": "确认 b1~b5 已由 build_b_from_table.py 编译完成，按 --template <R-xxx> 运行 b6_merge.py 汇总、保留完整经文卡与重点字、裁决特效音效窗口并导出 语义总表.csv 与 C1-C4 任务单。",
            "inputs": "SRT_LOCKED.*；04_B语义/b_table.tsv+b_meta.json；b1~b5_*.json；rules/*.json；templates/rhythm_fx/<R-xxx>/template.json",
            "precheck": "python3 scripts/verify_lock.py 03_人工核对 04_B语义/b1_structure.json && python3 scripts/build_b_from_table.py --help",
            "steps": "1. 若尚未编译 B1–B5，先跑 python3 scripts/build_b_from_table.py --locked-dir 03_人工核对 --out-dir 04_B语义 --template <R-xxx> --stage-timer-dir 项目/<视频名>\n2. python3 scripts/stage_timer.py --stage B6 --project 项目/<视频名> -- python3 scripts/b6_merge.py --locked-dir 03_人工核对 --b-dir 04_B语义 --rules-dir rules --out-dir 04_B语义 --template <R-xxx>\n3. 自媒体线续跑：python3 scripts/make_muse_tasks.py --master 04_B语义/srt_master.json --out-dir 04_B语义/Muse任务单 --media-dir \"<固定路径>\" --video-name <视频名>（口播线直转 W8 compose_final.py）",
            "forbidden": "严禁手写 Python 生成 B1–B5 JSON 绕过 build_b_from_table.py；严禁手工拼表绕过 b6_merge.py；严禁在 B6 按固定秒数截断经文卡。",
            "outputs": "04_B语义/srt_master.json；04_B语义/语义总表.csv；04_B语义/Muse任务单/C1~C4.md（自媒体）",
            "selftest": "python3 scripts/verify_lock.py 03_人工核对 04_B语义/srt_master.json",
            "report": "[B6 完成] 模板: R-xxx | 句数: N | 经文卡: Z | 裁掉: D | 自检: VERIFY_LOCK PASS",
            "on_fail": "回改 b_table.tsv / b_meta.json 后重跑 build_b_from_table.py 与 b6_merge.py。",
        }),
        ("15_任务卡_C1经文卡与片段", {
            "goal": "优先调用内置 render_engine/vn_sub_cli.py 渲染官方 O-250/O-045/C-O288 经文卡/滚动片段；离线兜底用 W10 提速版 render_c1_card.py（单张 2x 静帧 + ffmpeg zoompan + -preset veryfast -crf 18）。",
            "inputs": "04_B语义/Muse任务单/C1_经文卡任务单.md；b4_scripture.json；正式经文背景图（严禁#18水印图）",
            "precheck": "python3 -c \"import json; d=json.load(open('04_B语义/srt_master.json',encoding='utf-8')); print('C1_CARDS', len(d['scripture_cards']))\"",
            "steps": "1. 优先用 render_engine/vn_sub_cli.py render --code <O-xxx> 渲染真实样式并由覆层随文案长度自然定长（建议由 run_stage_c.py 与 C2/C3 并发提速）\n2. 离线或兜底时调用 scripts/render_c1_card.py --b4 04_B语义/b4_scripture.json --bg <正式底图> --out-dir 05_C素材/经文卡 --preset veryfast --crf 18 --stage-timer-dir 项目/<视频名>（W10 单张 2x 静帧+ffmpeg zoompan 提速且保 cmap 分段无方框）\n3. 统一输出 1080x1920@30fps 无音轨 MP4 至 05_C素材/经文卡/",
            "forbidden": "严禁出现 ▯ 方框缺字或缅文塑形圆圈；严禁输出 720p/24fps 或带音轨 MP4；严禁手写逐帧 PIL 循环替代 W10 静帧+zoompan。",
            "outputs": "05_C素材/经文卡/<card_id>.mp4",
            "selftest": "python3 -c \"from pathlib import Path; print('C1_PASS', len(list(Path('05_C素材/经文卡').glob('*.mp4'))))\"",
            "report": "[C1 完成] 产出经文卡 MP4: K 个 (1080x1920@30fps 无音轨, -preset veryfast -crf 18)",
            "on_fail": "检查字体 cmap 分流、正式底图路径或 ffmpeg zoompan 参数后重跑。",
        }),
        ("16_任务卡_C2绿背字幕视频", {
            "goal": "【仅自媒体线】强制走内置 render_engine/vn_sub_cli.py（经 render_subs.py / render_c2_green_subs.py 生成 #00FF00 1080x1920@30fps 绿幕并校验 render_cues.json），严禁 PIL 手绘字幕；口播线不出绿幕 C2、改由 compose_final.py 烧录。",
            "inputs": "03_人工核对/SRT_LOCKED.srt；SRT_LOCKED.sha256；04_B语义/srt_master.json；01_A粗剪/keeps.json",
            "precheck": "python3 scripts/verify_lock.py 03_人工核对 03_人工核对/SRT_LOCKED.srt && python3 scripts/render_c2_green_subs.py --help",
            "steps": "【自媒体线】\n1. python3 scripts/stage_timer.py --stage C2 --project 项目/<视频名> -- python3 scripts/render_c2_green_subs.py --locked-sha 03_人工核对/SRT_LOCKED.sha256 --master 04_B语义/srt_master.json --keeps 01_A粗剪/keeps.json --out 05_C素材/绿背字幕/subs_green.mp4 [--offline]（内部自动调 render_subs.py + render_engine/vn_sub_cli.py）\n2. 亦可直接调用 scripts/render_subs.py --code <S-xxx> --locked-dir 03_人工核对 --keeps 01_A粗剪/keeps.json --out 05_C素材/绿背字幕/subs_green.mp4；自动校验 render_cues.json 与 SRT_LOCKED.sha256 完全一致\n【口播线（E33）】\n无需单独生成绿幕 C2 套件；跳过本卡并在 W8 compose_final.py 中由 render_subs.py 引擎烧录成片。",
            "forbidden": "严禁 PIL 手绘字幕；严禁改动 SRT_LOCKED.srt 或跳过 render_cues.json 校验；严禁口播线按自媒体绿幕套件交付(E33)。",
            "outputs": "自媒体线：05_C素材/绿背字幕/subs_green.mp4 + render_cues.json（口播线跳过本卡）",
            "selftest": "python3 scripts/verify_lock.py 03_人工核对 03_人工核对/SRT_LOCKED.srt",
            "report": "[C2 完成(自媒体)] 引擎: render_engine/vn_sub_cli.py | S编号: S-xxx | render_cues_verified=PASS | 自检: VERIFY_LOCK PASS",
            "on_fail": "核对总帧数、render_cues.json 一致性与字体/网络（离线加 --offline）后重渲。",
        }),
        ("17_任务卡_C3特效与标题素材", {
            "goal": "调用 compile_setting_from_b3.py（含 P0 防缩、头顶留白保护与 E7 坐标系拦截 + --template-id <R-xxx>）编译 .setting，归集右下角缅语 AI 水印（ai_watermark_my.png）、正式 BGM 与 SFX（顶部标题 PNG 已永久取消；自媒体线推荐 run_stage_c.py 并发 C1/C2/C3 -> 串联 C4）。",
            "inputs": "04_B语义/srt_master.json；04_B语义/b3_fx.json；templates/rhythm_fx/<R-xxx>/template.json；assets_catalog/ai_watermark_my.png；正式音乐库/音效合集",
            "precheck": "python3 scripts/verify_lock.py 03_人工核对 04_B语义/srt_master.json",
            "steps": "1. python3 scripts/compile_setting_from_b3.py --b3 04_B语义/b3_fx.json --master 04_B语义/srt_master.json --name <视频名> --source-size <WxH> --pivot-space <fusion|image> --template-id <R-xxx> --out-dir 05_C素材/特效\n2. 顶部标题 PNG 已永久取消（严禁制作 05_C素材/标题/title.png）；归集 assets_catalog/ai_watermark_my.png -> 05_C素材/水印/ai_watermark_my.png\n3. 从正式库拷贝选定 BGM 与 SFX 并写 05_C素材/assets_manifest.json（禁止 placeholder）；自媒体线推荐一键跑 python3 scripts/run_stage_c.py --project-dir 项目/<视频名> --media-dir \"<固定路径>\" --scripture-bg <底图> --music-dir <音乐库> --sfx-dir <音效库> --template-id <R-xxx> 并发 C1/C2/C3 并串联 C4",
            "forbidden": "严禁制作或叠加顶部标题 title.png；严禁放入合成占位音频；严禁绕过逐帧防缩与 Y_Fusion<0.45 检查。",
            "outputs": "05_C素材/特效/*_一键运镜特效.setting；水印/ai_watermark_my.png；BGM/*；音效/*；assets_manifest.json",
            "selftest": "python3 -c \"from pathlib import Path; s=list(Path('05_C素材/特效').glob('*.setting')); assert s and 'math.min(1.0' in s[0].read_text(encoding='utf-8'); print('C3_PASS', s[0].name)\"",
            "report": "[C3 完成] 模板: R-xxx | 特效: *.setting (已过P0全帧防缩+E7检查) | AI水印+正式素材归集完成（无顶部标题）",
            "on_fail": "若报 P0/E7 拦截，核对 b3_fx.json 的 start_f/end_f、source_size 或切换 --pivot-space image 重编。",
        }),
        ("18_任务卡_C4多轨合成与质检", {
            "goal": "按双线分流收口（E33）：自媒体线经 run_stage_c.py 或串联跑 build_multitrack_xml.py(--media-dir --template R-xxx)、verify_multitrack.py(--template R-xxx)、make_storyboard.py 与 pack_delivery.py；口播线走 W8 compose_final.py(--template R-xxx --media-dir) 一键输出原生分辨率成片+右下角AI水印+质检拼图+伴随7轨XML（顶部标题永久取消）。",
            "inputs": "01_A粗剪/keeps.json（及口播母版.mp4）；03_人工核对/*；04_B语义/*；05_C素材/*（自媒体）；固定路径 --media-dir；模板 --template <R-xxx>",
            "precheck": "python3 scripts/verify_lock.py 03_人工核对 04_B语义/srt_master.json",
            "steps": "【自媒体线（推荐由 run_stage_c.py 并发 C1/C2/C3 后自动串联 C4）】\n1. python3 scripts/build_multitrack_xml.py --keeps 01_A粗剪/keeps.json --master 04_B语义/srt_master.json --assets 05_C素材/assets_manifest.json --media-dir \"<固定路径>\" --template <R-xxx> --out 06_合成/成片_多轨.xml\n2. python3 scripts/verify_multitrack.py 06_合成/成片_多轨.xml --master 04_B语义/srt_master.json --locked-dir 03_人工核对 --template <R-xxx> --out 06_合成/质检单.md\n3. python3 scripts/make_storyboard.py --master 04_B语义/srt_master.json --b1 04_B语义/b1_structure.json --b3 04_B语义/b3_fx.json --prefix <原视频名> --out-dir 06_合成\n4. python3 scripts/pack_delivery.py --project-dir . --prefix <原视频名>\n【口播线 W8 收口（不出绿幕 C2，一键合成原生分辨率成片 + 附带 7 轨 XML）】\npython3 scripts/compose_final.py --master-video 01_A粗剪/母版.mp4 --master 04_B语义/srt_master.json --locked-dir 03_人工核对 --keeps 01_A粗剪/keeps.json --out 06_合成/成片.mp4 --template <R-xxx> --media-dir \"<固定路径>\" [--zoom-ss 2] --bgm <正式BGM> --sfx-dir <音效库> [--pivot-space image] --project-dir .",
            "forbidden": "严禁叠加已永久取消的顶部标题 title.png（V4 仅允许空轨或右下角 AI 水印）；严禁口播成片放大高于母版原生分辨率；严禁交付含 placeholder 文件名的 XML；严禁口播线交绿幕空壳或自媒体线混用烧录成片(E33)。",
            "outputs": "自媒体：06_合成/成片_多轨.xml（+裸名备用）；质检单.md；编辑分镜表.md/.csv；07_成品交付/*；口播：06_合成/成片.mp4 + 成片_多轨时间线.xml + 质检拼图.png + render_cues.json",
            "selftest": "python3 scripts/verify_multitrack.py 06_合成/成片_多轨.xml --master 04_B语义/srt_master.json --locked-dir 03_人工核对 --template <R-xxx> --out 06_合成/质检单.md",
            "report": "[C4/W8 完成] 线别: <自媒体|口播> | 模板: R-xxx | 质检 PASS | 交付包/成片已就绪",
            "on_fail": "按 质检单.md 或 质检拼图.png 提示修正占位名、重叠、V2 挖空或 TITLE_FORBIDDEN 后重跑。",
        }),
    ]
    for name, c in cards:
        sheets.append((name, [20, 98], make_task_rows(c)))

    # 22. 19_素材索引
    sheets.append((
        "19_素材索引",
        [20, 28, 48, 38],
        [
            (["库类别", "常用编号 / 角色", "本地目录与 Drive 文件夹 ID", "使用约束"], 1),
            (["官方渲染引擎", "vn_sub_cli.py / vn_sub_render.mjs / vk-kernel", "包内 render_engine/（C2 强制走本引擎；C1 优先调用）", "C2 严禁 PIL 手绘字幕（经 render_subs.py 校验 render_cues.json）；C1 离线兜底用 render_c1_card.py (单张2x静帧+zoompan -preset veryfast -crf 18)"], 2),
            (["特效节奏模板库", "R-001 (默认温柔祷告) / _template_skeleton", "包内 templates/rhythm_fx/（registry.json + schemas/rhythm_template.schema.json）", "W12 新增 scripts/rhythm_template.py（--check-all 校验）与全链路 --template <R-xxx> 透传（A1/build_b_from_table/b6_merge/C3/C4/compose_final，缺省回落 R-001）；需求表 L 列指定"], 2),
            (["音效合集 (89个/26角色)", "hit_big(-4) / ding_list(-5) / bowl(-6) / page_flip(-7) / whoosh_soft(-7) / swish_fast(-8)", "包内 assets_catalog/sfx_catalog.json；本机 C:\\Users\\Clara\\reels-studio\\音效合集；Drive ID 1C8vkVfxtKI1Un-VvbNBxG0QzFF4YBCCS", "含 WAV 峰值与提前帧偏移；带 _需署名Zapsplat 必写署名"], 0),
            (["音乐库 (196首)", "16色系情绪选曲（金色/蓝色/粉色/橙色/独奏等）", "包内 assets_catalog/music_catalog.json；本机 C:\\Users\\Clara\\reels-studio\\音乐库；Drive ID 1Aj1NPzhnAhTTqL7Xw_nO8hho1urj1abV", "⛔ 严禁粉色/感恩与喜乐 Version 2.mp3；BGM -10dB"], 5),
            (["字幕库与覆层/底图", "S-801/S-778/S-884；O-250/O-045/O-351/C-O288；28张经文图(#23)", "包内 assets_catalog/01_字幕与覆层资源表_S_O.csv & scripture_bg_catalog.md；Drive ID 1C8vkVfxtKI1Un-VvbNBxG0QzFF4YBCCS", "需求表 H/I/J 列优先，留空走默认；严禁 #18 Dreamina 水印底图"], 0),
        ],
    ))

    # 23. 20_变更记录
    sheets.append((
        "20_变更记录",
        [14, 10, 92],
        [
            (["日期", "版本", "变更内容"], 1),
            (["2026-11-27", "v1.0", "首次定版发布：1总控 + 阶段A + 阶段B + 阶段C + 7轨FCP7 XML。"], 0),
            (["2026-11-27", "v1.1", "需求表新增 H/I/J/K 列（S编号/背景/O编号/原片视频链接）；立项记录固定存放路径写绝对 pathurl。"], 0),
            (["2026-11-28", "v2.0",
              "1) 新增 00A_需求表_真人线(含L列节奏模板) 与 00B_需求表_FlowAI线 共23页；\n"
              "2) 修复 P0 .setting 漏下界致空档帧缩成黑框Bug，加入全帧数值自检与 --source-size/--pivot-space E7防呆拦截；\n"
              "3) 预留 templates/rhythm_fx/ 节奏模板扩展体系（含 R-001 实测电平 -4~-8dB 与 _template_skeleton）；\n"
              "4) 内置 render_engine/ 与 assets_catalog/，补全 a1_rough_cut/make_fcp7_xml/a2_build_srt/make_storyboard/pack_delivery/cmap兜底渲染；\n"
              "5) 强制字幕单行硬门禁（初版 29 字，v2.1 升级为 23 码位 + 长单词豁免）；取消经文卡 4-7s 时长限制（随经文覆层自然跑）；重点字不限总量。"], 0),
            (["2026-11-30", "v2.1.1",
              "1) W0–W2：新增 VERSION.json 漂移门禁（generate_version.py）、33 脚本自检 selftest.py、stage_timer.py 自动耗时记录、W1 双向区间 P0 防缩与 recompile_delivered_settings.py、W2 经文卡自然时长（auto_by_verse_length）；\n"
              "2) W3–W5：统一缅语字幕 <=23 码位 + 长单词豁免（burmese_linebreak.py / a2_build_srt.py / srt_lock.py），新增 cmap 分段渲染（mm_text_render.py）与 C2 强制官方引擎（render_subs.py / render_c2_green_subs.py + render_cues.json 校验，严禁 PIL 手绘字幕）；\n"
              "3) W6–W8（口播线）：补齐 kb_assemble.py（实测帧数/RMS + 停等确认序）→ kb_a2.py（免达芬奇核对直锁）→ compose_final.py（单次烧录成片 + 质检拼图 + 附带 7 轨时间线 XML，不出绿幕 C2）；\n"
              "4) W9–W12：B1–B5 表格化（make_b_table_template.py + b_table.tsv/b_meta.json + build_b_from_table.py，严禁手写 B 脚本）、C1 单张 2x 静帧+ffmpeg zoompan 提速与 run_stage_c.py 并发 C1/C2/C3->C4（-preset veryfast -crf 18）、W11 立项预检 preflight.py（5 大门禁+E33分流+只读Drive）、W12 rhythm_template.py 与全链路 --template 参数化（默认回落 R-001）；\n"
              "5) W13（v2.1.1）：全量同步 23 页表技一体工作表、13 份 Skill、上岗指南、CHANGELOG_2026-11-30.md（E1–E33 闭环）与 Muse 部署包（pack_muse_bundle.py）。"], 0),
            (["2026-12-03", "v2.1.2",
              "1) compose_final.py 合入 Muse 实战修复（视频1/视频3）并优化：新增 --zoom-ss 3 动态缩放超采样抗抖动（静态缩放自动直通 eff_ss=1）；\n"
              "2) 质检抽帧改为单趟平衡二叉树 select + 滤镜内联 270x480 Lanczos 缩放（AST 深度 O(log N) 防 100+ 帧表达式内存溢出），异常时自动回退 25 帧分批抽取，跳过拼图重复 PIL 缩放。"], 0),
            (["2026-12-06", "v2.3.0",
              "1) 口播字幕视觉与防遮脸升级：默认 S-889 胸前白字酒红边（pos_y=0.72 无底框），锁定模式统一 [0.68,0.85]->0.72 护栏、零豆腐块 emoji 清洗与 ROI/稳态帧复用提速；\n"
              "2) 原生分辨率与防裁头保护：口播保留 720x1280 原生分辨率与 24fps，face_pivot.y 默认 0.85 并叠加 headroom clamp <=3.5%，zoom_ss=2 bicubic 提速，自动叠加右下角缅语 AI 水印（assets_catalog/ai_watermark_my.png）；\n"
              "3) 永久取消顶部标题（show_end_sec=0，V4 永久空轨），kb_assemble 自动抽取 母版_音频.mp3 供审查播音并支持 --reuse-existing 零重拼复用。"], 0),
            (["2026-12-06", "v2.3.1",
              "1) 缅语声学强制对齐升级（Silero VAD + Meta MMS-FA INT8 ONNX）：新增纯标准库双轨文本预处理 scripts/burmese_text_align.py（Google Sheet 多行引号剥离、Zawgyi 兜底转换、读音词典、数字/经文展开、uroman 罗马化与音节计数）与 scripts/burmese_align.py（Silero VAD v5 + MMS-FA 30s滑窗 CTC 维特比强制对齐 + BoundaryRefiner 四指标声学质检，离线自动降级 20ms p15 自适应滞回 RMS 孤岛分配）；\n"
              "2) 全链路 A2 升级：kb_assemble.py 升级 20ms p15 自适应滞回语音孤岛（speech_islands/noise_floor）；kb_a2.py 接入 Silero VAD + MMS-FA 全局/分片强制对齐与多孤岛音节加权兜底（输出 a2_meta.json 置信度与 cues_qa）；a2_build_srt.py 升级双轨比对与山谷护栏边界精修；\n"
              "3) 同步更新 40 支标准脚本 VERSION.json 基线、Muse CLI v1.8.1 setup-aligner/doctor[14] 与 #/review 声学 QA 徽章。"], 0),
            (["2026-12-07", "v2.4.0",
              "1) 自媒体线免初始字幕 3 项输入（源音频 + 原文案 + 波谷 CSV）与 A0_DENOISE 音频降噪节点：新增 scripts/a0_denoise_check.py 与 docs/Adobe-Podcast-Enhance降噪流程.md（<stem>-enhanced-v2.mp3 时长/体积核验与非ASCII清洗修复，自动回传 #/review）；\n"
              "2) A2_BUILD 降噪音频直接提取时间轴 + Gemini & MMS-FA 双检：新增 scripts/burmese_asr_check.py（4 类硬错阻断输出 02_A字幕/文案音频核对报告.md，轻微口语微差以 minor_text_diff 黄色提示放行至 #/review）；\n"
              "3) 同步更新 42 支标准脚本 VERSION.json 基线、Muse CLI v1.9.0 与 G_DENOISE_AUDIO / G_SCRIPT_AUDIO_MATCH 门禁。"], 0),
            (["2026-12-07", "v2.5.0",
              "1) 口播线 W6 自动气口粗剪（kb_assemble.py BREATH_CUT_VERSION=2.5.0）：默认自动剪除 >=0.60s 气口静音（片头片尾 >0.25s 留 0.12s 防吞字，跨片段与片内气口保留 0.30s~0.40s 自然呼吸余量 + 12ms afade 消咔嗒音，支持 --pause-min-sec 与 --no-breath-cut，保留原生分辨率/帧率且 G_FRAMES 零漂移）；\n"
              "2) 阶段 B 极速语义简报（make_b_table_template.py）：自动生成单文件 04_B语义/b_agent_brief.md（含锁定字幕、14 列合法枚举、硬红线与已过滤正式曲库/音效速查表）并默认幂等保护已填 b_table.tsv / b_meta.json；\n"
              "3) 协同升级 Muse CLI v2.0.0（autopilot --compact 零 Token 纯 Python 自动巡航 + Exit 10/11/12/13 智能断点与待命轮询，节省 80%~90% Token）并同步 42 支标准脚本 VERSION.json v2.5.0 基线。"], 0),
            (["2026-12-07", "v2.5.1",
              "1) 经文卡防跨任务撞车前缀铁律（render_c1_card.py --prefix / run_stage_c.py / build_multitrack_xml.py / compose_final.py / pack_delivery.py / verify_multitrack.py SC_PREFIX_REQUIRED）：V3 经文卡统一命名为 <任务名>_SC-01.mp4、<任务名>_SC-02.mp4，拦截裸 SC-01.mp4，彻底杜绝达芬奇媒体池跨视频重链错乱；\n"
              "2) 锁定字幕模式 100% 保留自定义 S-xxx 视觉设计（vk-burmese-lock.js / vn_sub_render.mjs / render_subs.py / make_b_table_template.py & build_b_from_table.py --main-s-code）：锁定条模式仅锁单行与绿幕抠像安全，完整保留如 S-633 奶油云朵撕纸贴纸底框、红字紫词卡拉OK缩放高亮、字号字体与入场动画（严禁传 --resegment 绕过锁定条）；\n"
              "3) 协同升级 Muse CLI v2.0.1（autopilot 全链路透传 --main-s-code 与 --template）及 G_SUBTITLE_LAYOUT 门禁（核验 code==main_s_code、自定义带框样式放行与 V3 <任务名>_SC-01.mp4 前缀），同步 42 支标准脚本 VERSION.json v2.5.1 基线。"], 0),
            (["2026-12-07", "v2.5.2",
              "1) 修复跨平台 CRLF/LF 规则哈希漂移（scripts/sheet_to_rules.py _write_utf8_lf）：导出 6 份 rules/*.json 时强制使用 write_bytes 输出 UTF-8 纯 LF (\\n)，彻底消除 Windows 打包 CRLF 与 Linux/macOS Muse PREFLIGHT 导出 LF 导致的 VERSION.json SHA-256 漂移；\n"
              "2) selftest.py 新增 rules/*.json 零 CRLF 与 export_rules 跨平台字节一致性回归门禁，同步更新 42 支标准脚本 VERSION.json v2.5.2 基线与 Muse-Harness engine_version=2.5.2。"], 4),
        ],
    ))

    return sheets


def build_workbook(out_path: Path) -> Path:
    sheets = get_all_sheets()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    content_types = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
        '<Default Extension="xml" ContentType="application/xml"/>',
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>',
    ]
    wb_sheets, wb_rels = [], []
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("_rels/.rels", (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            '</Relationships>'
        ))
        zf.writestr("xl/styles.xml", build_styles_xml())
        for idx, (name, widths, rows) in enumerate(sheets, 1):
            content_types.append(
                f'<Override PartName="/xl/worksheets/sheet{idx}.xml" '
                'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            )
            wb_sheets.append(f'<sheet name="{escape(name)}" sheetId="{idx}" r:id="rId{idx}"/>')
            wb_rels.append(
                f'<Relationship Id="rId{idx}" '
                'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
                f'Target="worksheets/sheet{idx}.xml"/>'
            )
            zf.writestr(f"xl/worksheets/sheet{idx}.xml", build_sheet_xml(widths, rows))
        wb_rels.append(
            f'<Relationship Id="rId{len(sheets) + 1}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
            'Target="styles.xml"/>'
        )
        content_types.append("</Types>")
        zf.writestr("[Content_Types].xml", "".join(content_types))
        zf.writestr("xl/workbook.xml", (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f'<sheets>{"".join(wb_sheets)}</sheets></workbook>'
        ))
        zf.writestr("xl/_rels/workbook.xml.rels", (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'{"".join(wb_rels)}</Relationships>'
        ))
    return out_path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build 23-sheet 自动剪辑工作流_表技一体工作表.xlsx (v2.5.2)")
    ap.add_argument(
        "--out",
        default=str(Path(__file__).resolve().parent.parent / "自动剪辑工作流_表技一体工作表.xlsx"),
    )
    args = ap.parse_args(argv)
    out_p = build_workbook(Path(args.out))
    print(f"WORKBOOK_PASS: 23 sheets written -> {out_p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
