#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""One-click self-test (v2.5.2): checks VERSION.json SHA-256 baseline first, compiles all scripts,
imports stdlib modules, checks 23 xlsx sheets, rules/schemas/templates/catalogs/render_engine,
and runs stage_timer + P0+E1-E9+W9+W10+W11+W12+S6+A1-A11+v2.3.1+v2.4.0+v2.5.0+v2.5.1+v2.5.2 regression smoke tests.
"""
import argparse
import ast
import copy
import csv
import importlib
import importlib.util
import json
import py_compile
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

DEFAULT_ROOT = Path(__file__).resolve().parent.parent

STDLIB_MODULES = [
    "generate_version",
    "stage_timer",
    "a0_denoise_check",
    "burmese_linebreak",
    "burmese_text_align",
    "burmese_align",
    "burmese_asr_check",
    "mm_text_render",
    "make_title_png",
    "render_subs",
    "render_c2_green_subs",
    "kb_assemble",
    "kb_a2",
    "compose_final",
    "a1_rough_cut",
    "make_fcp7_xml",
    "a2_build_srt",
    "srt_lock",
    "verify_lock",
    "combo_packs",
    "make_b_table_template",
    "build_b_from_table",
    "b6_merge",
    "make_muse_tasks",
    "compile_setting_from_b3",
    "recompile_delivered_settings",
    "build_multitrack_xml",
    "verify_multitrack",
    "make_storyboard",
    "pack_delivery",
    "build_sfx_catalog",
    "build_workbook",
    "sheet_to_rules",
    "pack_muse_bundle",
    "run_stage_c",
    "preflight",
    "rhythm_template",
    "prayer_intake",
    "prayer_assets",
    "prayer_line_srt",
    "prayer_bg_loop",
    "prayer_render",
    "prayer_qc",
    "selftest",
]


def run_selftest(root: Path) -> int:
    import os
    os.environ.setdefault("BURMESE_ASR_NO_AUTO_GEMINI", "1")
    root = root.resolve()
    scripts_dir = root / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))

    # 0. Version baseline & SHA-256 drift gate (must run before anything else)
    from generate_version import verify_version_manifest

    ver_ok, ver_str, drifts = verify_version_manifest(root)
    print(f"WORKFLOW_VERSION: {ver_str}")
    if not ver_ok:
        for line in drifts:
            print(line)
        return 1

    # 1. Compile all scripts and import stdlib modules (+ PIL fallback module when PIL is installed)
    py_files = sorted(scripts_dir.glob("*.py"))
    assert len(py_files) >= 42, f"Expected >=42 scripts in scripts/, got {len(py_files)}: {[p.name for p in py_files]}"
    for fp in py_files:
        py_compile.compile(str(fp), doraise=True)

    for mod in STDLIB_MODULES:
        importlib.import_module(mod)

    pil_loaded = False
    if importlib.util.find_spec("PIL") is not None:
        from PIL import Image
        import mm_text_render
        importlib.import_module("render_c1_card")
        fonts = mm_text_render.resolve_fonts("sans_bold", wf_root=root)
        torture = 'သင်္ကြန်မိုး ရွှေမြို့တော် ဣန္ဒြေ သန္ဓေ ဘုရားသခင် ကောင်းချီးပေးပါစေ၊ "အာမင်" လို့'
        runs = mm_text_render.runs_of(torture, main_font=fonts["main"], keyword="အာမင်")
        assert "\u25CC" not in "".join(r[0] for r in runs) and "".join(r[0] for r in runs) == torture
        probe_img = Image.new("RGBA", (1280, 180), (0, 0, 0, 0))
        tw = mm_text_render.draw_mixed(
            probe_img, (640, 90), torture, fonts["main"], fonts["fallback"], 40,
            keyword="အာမင်", align="center", anchor="lm", emoji_font=fonts["emoji"],
        )
        assert tw > 0 and probe_img.getbbox() is not None, "mm_text_render smoke draw produced empty image"
        pil_loaded = True

    # 2. Check rules/*.json, schemas/*.json, templates/rhythm_fx/, assets_catalog/, render_engine/
    expected_rules = [
        "段落策略矩阵.json",
        "密度规则.json",
        "轨道规范.json",
        "绿幕规范.json",
        "人脸坐标与运镜规范.json",
        "素材来源.json",
    ]
    for fn in expected_rules:
        p = root / "rules" / fn
        assert p.exists(), f"Missing rules file: {p}"
        raw_rule_bytes = p.read_bytes()
        assert b"\r\n" not in raw_rule_bytes, f"CRLF forbidden in rules file: {p}"
        data = json.loads(raw_rule_bytes.decode("utf-8"))
        if fn == "密度规则.json":
            assert data["rules"].get("scripture_duration_mode") == "auto_by_verse_length"

    expected_schemas = [
        "b1_structure.schema.json",
        "b2_style.schema.json",
        "b3_fx.schema.json",
        "b4_scripture.schema.json",
        "b5_title_bgm.schema.json",
        "srt_master.schema.json",
        "rhythm_template.schema.json",
    ]
    for fn in expected_schemas:
        p = root / "schemas" / fn
        assert p.exists(), f"Missing schema file: {p}"
        json.loads(p.read_text(encoding="utf-8"))

    reg_path = root / "templates" / "rhythm_fx" / "registry.json"
    assert reg_path.exists(), f"Missing rhythm_fx registry: {reg_path}"
    reg = json.loads(reg_path.read_text(encoding="utf-8"))
    assert reg.get("default_template") == "R-001"
    for tpl_rel in ("R-001_prayer_gentle/template.json", "_template_skeleton/template.json"):
        tp = root / "templates" / "rhythm_fx" / tpl_rel
        assert tp.exists(), f"Missing template json: {tp}"
        json.loads(tp.read_text(encoding="utf-8"))

    from rhythm_template import validate_all_templates
    tpl_ok, tpl_errs, tpl_checked = validate_all_templates(
        root / "templates" / "rhythm_fx",
        root / "schemas" / "rhythm_template.schema.json",
    )
    assert tpl_ok and not tpl_errs, f"rhythm_fx template validation failed: {tpl_errs}"
    for tpl_item in ("registry.json", "R-001 (R-001_prayer_gentle)", "_template_skeleton"):
        assert tpl_item in tpl_checked, f"Missing {tpl_item} in validate_all_templates checked={tpl_checked}"

    cat_dir = root / "assets_catalog"
    for fn in ("music_catalog.json", "sfx_catalog.json", "scripture_bg_catalog.md", "01_字幕与覆层资源表_S_O.csv", "ai_watermark_my.png"):
        assert (cat_dir / fn).exists(), f"Missing catalog file: {cat_dir / fn}"
    wm_png = cat_dir / "ai_watermark_my.png"
    wm_bytes = wm_png.read_bytes()
    assert len(wm_bytes) > 5000 and wm_bytes.startswith(b"\x89PNG\r\n\x1a\n"), (
        f"Invalid AI watermark PNG {wm_png}: size={len(wm_bytes)}"
    )
    json.loads((cat_dir / "music_catalog.json").read_text(encoding="utf-8"))
    sfx_cat = json.loads((cat_dir / "sfx_catalog.json").read_text(encoding="utf-8"))
    assert sfx_cat.get("total_files", 0) > 0 and len(sfx_cat.get("roles", {})) >= 20

    re_dir = root / "render_engine"
    for rel in (
        "vn_sub_cli.py",
        "vn_sub_render.mjs",
        "vk-burmese-lock.js",
        "make_ai_watermark.mjs",
        "r2/fonts_registry.json",
        "r2/json/S-801.json",
        "r2/json/S-889.json",
    ):
        assert (re_dir / rel).is_file(), f"Missing render_engine file: {rel}"
    s889 = json.loads((re_dir / "r2" / "json" / "S-889.json").read_text(encoding="utf-8"))
    s889_raw = s889.get("raw_style_params") or {}
    s889_layout = s889.get("layout") or {}
    assert s889_raw.get("pos_y") == 0.72 and s889_layout.get("pos_y_norm") == 0.72, (
        f"Expected S-889 pos_y == 0.72, got raw={s889_raw.get('pos_y')} layout={s889_layout.get('pos_y_norm')}"
    )
    assert s889_raw.get("use_box") is False, f"Expected S-889 use_box == False, got {s889_raw.get('use_box')!r}"
    vn_render_src = (re_dir / "vn_sub_render.mjs").read_text(encoding="utf-8")
    assert "resolveStyleItem" in vn_render_src and "--offline" in vn_render_src and "--prefer-cloud" in vn_render_src, (
        "vn_sub_render.mjs must expose local-first resolveStyleItem with --offline/--prefer-cloud"
    )
    if shutil.which("node"):
        vn_url = (re_dir / "vn_sub_render.mjs").resolve().as_uri()
        node_probe = (
            f"import({json.dumps(vn_url)}).then(async m => {{"
            " const r = await m.resolveStyleItem('S-889', { lang: 'my', baseUrl: '', offline: false, preferCloud: false }, {}, async () => { throw new Error('cloud_called'); });"
            " const rsp = r.item?.style?.raw_style_params || {};"
            " if (r.styleSource !== 'local' || rsp.pos_y !== 0.72 || rsp.use_box !== false) process.exit(2);"
            " let tlCloudCalled = false;"
            " const rtl = await m.resolveStyleItem('S-889', { lang: 'tl', baseUrl: 'https://tl-subtitle-cloud.wheeler2026.workers.dev', offline: false, preferCloud: false }, {}, async () => { tlCloudCalled = true; return { item: { id: 'S-889', kind: 'subtitle_style', style: {} } }; });"
            " if (!tlCloudCalled || rtl.styleSource !== 'cloud') process.exit(3);"
            " console.log('LOCAL_FIRST_OK');"
            "}).catch(e => { console.error(e); process.exit(1); });"
        )
        np = subprocess.run(["node", "-e", node_probe], cwd=str(root), capture_output=True, text=True, encoding="utf-8")
        assert np.returncode == 0 and "LOCAL_FIRST_OK" in np.stdout, f"vn_sub_render.mjs local-first check failed: {np.stdout}\n{np.stderr}"
    assert (re_dir / "vk-kernel" / "vk-kernel.bundle.min.js").is_file()
    assert len(list((re_dir / "fonts").glob("*"))) >= 30, "render_engine/fonts must include bundled Burmese fonts"

    # 3. Check 23 non-empty sheets in workbook
    from sheet_to_rules import load_workbook_sheets
    xlsx_path = root / "自动剪辑工作流_表技一体工作表.xlsx"
    assert xlsx_path.exists(), f"Missing workbook: {xlsx_path}"
    sheets = load_workbook_sheets(xlsx_path)
    assert len(sheets) == 23, f"Expected 23 sheets, got {len(sheets)}"
    assert "00A_需求表_真人线" in sheets and "00B_需求表_FlowAI线" in sheets
    for name, rows in sheets.items():
        assert len(rows) >= 2, f"Sheet {name} has <2 rows"

    # 4. End-to-end & stage_timer + P0/E1-E9 regression smoke tests
    from srt_lock import lock_srt
    from verify_lock import verify_against_lock
    from b6_merge import merge_b_outputs
    from compile_setting_from_b3 import compile_setting
    from build_multitrack_xml import build_multitrack
    from verify_multitrack import verify_xml
    from make_storyboard import fmt_mmss, build_storyboard
    from stage_timer import stage

    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        with stage("W0_SMOKE_1", td):
            pass
        with stage("W0_SMOKE_2", td):
            pass
        handoff_txt = (td / "交接状态.md").read_text(encoding="utf-8")
        assert "## 耗时记录" in handoff_txt and "W0_SMOKE_1" in handoff_txt and "W0_SMOKE_2" in handoff_txt

        # E2 pass: +1h offset + bold tag + <=23 single-line cues (including 16.0s verse cue)
        sample_srt = td / "in_1h.srt"
        sample_srt.write_bytes(
            (
                "\ufeff1\r\n01:00:00,000 --> 01:00:04,000\r\n<b>သင် သိပါသလား။</b> ဘုရားသခင်\r\n\r\n"
                "2\r\n01:00:04,000 --> 01:00:20,000\r\nငါသည် သင်နှင့်အတူ ရှိ၏\r\n\r\n"
                "3\r\n01:00:20,000 --> 01:00:22,000\r\nရေးခဲ့ပါ၊ \"အာမင်\"\r\n\r\n"
            ).encode("utf-8")
        )
        lock_dir = td / "03_lock"
        manifest = lock_srt(sample_srt, lock_dir, fps=30, max_chars=23)
        assert manifest["offset_removed_ms"] == 3600000
        sha = manifest["file_sha256"]
        ok, errs = verify_against_lock(lock_dir, lock_dir / "SRT_LOCKED.srt")
        assert ok, errs

        # E2 exempt: single unbreakable Burmese atom >23 code points + trailing space must PASS with exemption
        exempt_srt = td / "exempt_longword.srt"
        exempt_text = "သေမင်း၏အရိပ်လွှမ်းမိုးသော "
        exempt_srt.write_bytes(
            f"\ufeff1\r\n00:00:00,000 --> 00:00:03,000\r\n{exempt_text}\r\n\r\n".encode("utf-8")
        )
        ex_dir = td / "03_exempt"
        ex_manifest = lock_srt(exempt_srt, ex_dir, fps=30, max_chars=23)
        assert len(ex_manifest["exempt_cues"]) == 1, "Expected long-word exemption on unbreakable >23 cue"
        assert ex_manifest["cues"][0]["text"] == exempt_text, "Trailing space on exempt cue must be preserved"

        # E2 auto-FPS: srt_lock resolves 24fps from --keeps when --fps omitted
        auto_fps_dir = td / "03_autofps"
        auto_keeps = td / "keeps_24.json"
        auto_keeps.write_text(json.dumps({"fps": 24, "width": 720, "height": 1280, "keeps": [[0.0, 22.0]]}), encoding="utf-8")
        af_manifest = lock_srt(sample_srt, auto_fps_dir, fps=None, keeps_path=auto_keeps, max_chars=23)
        assert af_manifest["fps"] == 24 and str(af_manifest.get("fps_source", "")).startswith("keeps"), af_manifest

        # E2 fail: splittable >23 Burmese chars must be rejected
        bad_srt = td / "bad_over23.srt"
        bad_srt.write_text(
            "1\n00:00:00,000 --> 00:00:04,000\n"
            "သင် သိပါသလား။ ဘုရားသခင်သည် သင်၏ ဆုတောင်းသံကို အစဉ်နားညောင်းတော်မူ၏။\n",
            encoding="utf-8",
        )
        e2_rejected = False
        try:
            lock_srt(bad_srt, td / "bad_lock", fps=30, max_chars=23)
        except ValueError:
            e2_rejected = True
        assert e2_rejected, "Expected splittable >23 char Burmese cue to be rejected by srt_lock"

        b_dir = td / "04_b"
        b_dir.mkdir()
        (b_dir / "b1_structure.json").write_text(json.dumps({
            "video_id": "smoke", "srt_sha256": sha,
            "sections": [
                {"section_id": 1, "section_type": "开场钩子", "start_cue": 1, "end_cue": 1, "summary": "h"},
                {"section_id": 2, "section_type": "经文引入", "start_cue": 2, "end_cue": 2, "summary": "s"},
                {"section_id": 3, "section_type": "呼召互动CTA", "start_cue": 3, "end_cue": 3, "summary": "c"},
            ],
            "cues": [
                {"index": 1, "section_type": "开场钩子", "sentence_role": "钩子"},
                {"index": 2, "section_type": "经文引入", "sentence_role": "经文"},
                {"index": 3, "section_type": "呼召互动CTA", "sentence_role": "CTA"},
            ],
            "structure_advice": {"hook_strength": "ok", "cta_completeness": "ok", "scripture_timing": "ok", "pacing_review": "ok", "suggestions": []}
        }, ensure_ascii=False), encoding="utf-8")
        (b_dir / "b2_style.json").write_text(json.dumps({
            "video_id": "smoke", "srt_sha256": sha, "main_s_code": "S-801",
            "cues": [
                {"index": 1, "s_code": "S-801", "keyword": "ဘုရားသခင်", "keyword_effect": "高亮"},
                {"index": 2, "s_code": "S-801", "keyword": "အတူ ရှိ၏", "keyword_effect": "高亮"},
                {"index": 3, "s_code": "S-883", "keyword": "အာမင်", "keyword_effect": "高亮"},
            ]
        }, ensure_ascii=False), encoding="utf-8")
        (b_dir / "b3_fx.json").write_text(json.dumps({
            "video_id": "smoke", "srt_sha256": sha, "fps": 30, "total_frames": 660,
            "template_id": "R-001", "source_size": "1080x1632", "pivot_space": "image",
            "face_pivot": {"x": 0.5, "y": 0.288},
            "events": [
                {"cue_index": 1, "start_f": 0, "end_f": 120, "motion_type": "跳切变景", "zoom_from": 1.0, "zoom_to": 1.16, "flash_type": None, "flash_center_f": None, "sfx_role": "hit_big", "sfx_file": "【重击震撼】深沉电影大鼓低频轰鸣.mp3", "sfx_frame": 0, "sfx_db": -12, "requires_zapsplat_attribution": False, "priority_role": "钩子"},
                {"cue_index": 2, "start_f": 120, "end_f": 600, "motion_type": "关键帧缓推", "zoom_from": 1.0, "zoom_to": 1.12, "flash_type": None, "flash_center_f": None, "sfx_role": "page_flip", "sfx_file": "【生活拟音】连续自然翻书翻圣经纸页声.wav", "sfx_frame": 120, "sfx_db": -20, "requires_zapsplat_attribution": False, "priority_role": "经文卡"},
                {"cue_index": 3, "start_f": 600, "end_f": 660, "motion_type": "关键帧缓拉", "zoom_from": 1.12, "zoom_to": 1.0, "flash_type": None, "flash_center_f": None, "sfx_role": "amen_correct", "sfx_file": "【叮声提示】温暖双音正确互动提示音.mp3", "sfx_frame": 600, "sfx_db": -18, "requires_zapsplat_attribution": False, "priority_role": "重点"},
            ]
        }, ensure_ascii=False), encoding="utf-8")
        # Natural 16.0s scripture card (NO 4-7s cap)
        (b_dir / "b4_scripture.json").write_text(json.dumps({
            "video_id": "smoke", "srt_sha256": sha, "duration_mode": "auto_by_verse_length",
            "cards": [{"card_id": "sc_01", "cue_start": 2, "cue_end": 2, "start_sec": 4.0, "end_sec": 20.0, "mode": "Muse_B_静态卡", "o_code": "O-250", "bg_id": "#23", "reference": "约书亚记1:9", "verse_text": "ငါသည် သင်နှင့်အတူ ရှိ၏"}]
        }, ensure_ascii=False), encoding="utf-8")
        (b_dir / "b5_title_bgm.json").write_text(json.dumps({
            "video_id": "smoke", "srt_sha256": sha,
            "title": {"title_text": "T", "gpt_prompt": "P", "show_start_sec": 0, "show_end_sec": 5, "size": "1080x1920", "transparent_bg": True},
            "bgm": {"track_path": "橙色/温暖陪伴 (Warm Companion).mp3", "mood": "温暖", "relative_db": -10, "duck_note": "ok", "banned_checked": True}
        }, ensure_ascii=False), encoding="utf-8")

        master = merge_b_outputs(lock_dir, b_dir, root / "rules", b_dir)
        assert len(master["scripture_cards"]) == 1, "16s scripture card must not be dropped"
        sc0 = master["scripture_cards"][0]
        assert abs((sc0["end_sec"] - sc0["start_sec"]) - 16.0) < 1e-6, "16s scripture card must not be truncated"
        assert not any(d.get("type") == "scripture" for d in master.get("dropped_items", [])), "16s scripture card must not appear in dropped_items"

        # Verify range-mode fallback defaults stay 0/999 (never old 4/7s cap)
        rules_fb = td / "rules_fallback"
        rules_fb.mkdir(parents=True, exist_ok=True)
        fb_density = json.loads((root / "rules" / "密度规则.json").read_text(encoding="utf-8"))
        fb_density["rules"]["scripture_duration_mode"] = "range"
        fb_density["rules"].pop("scripture_min_dur_sec", None)
        fb_density["rules"].pop("scripture_max_dur_sec", None)
        (rules_fb / "密度规则.json").write_text(json.dumps(fb_density, ensure_ascii=False), encoding="utf-8")
        out_fb = td / "out_fallback"
        out_fb.mkdir(parents=True, exist_ok=True)
        master_fb = merge_b_outputs(lock_dir, b_dir, rules_fb, out_fb)
        assert len(master_fb["scripture_cards"]) == 1 and abs((master_fb["scripture_cards"][0]["end_sec"] - master_fb["scripture_cards"][0]["start_sec"]) - 16.0) < 1e-6, "Default 0/999 bounds must preserve 16s card"

        # P0 + E7 image->fusion conversion & aspect-ratio compute_base_scale (720x1280->1.0, 1080x1632->1.1765)
        from compile_setting_from_b3 import build_size_expression, compute_base_scale, evaluate_size_at_frame
        assert compute_base_scale("720x1280", None) == 1.0, "9:16 720x1280 must keep base_scale=1.0"
        assert compute_base_scale("1080x1632", None) == 1.1765, "1080x1632 fill scale must stay 1.1765"
        gap_events = [
            {"start_f": 0, "end_f": 60, "motion_type": "关键帧缓推", "zoom_from": 1.0, "zoom_to": 1.12},
            {"start_f": 180, "end_f": 240, "motion_type": "跳切变景", "zoom_from": 1.15, "zoom_to": 1.15},
        ]
        _, gap_norm = build_size_expression(gap_events, base_scale=1.1765)
        for gf in range(60, 180):
            assert abs(evaluate_size_at_frame(gf, gap_norm, 1.1765) - 1.1765) < 1e-6, f"Gap frame {gf} drifted!"

        b3_loaded = json.loads((b_dir / "b3_fx.json").read_text(encoding="utf-8"))
        op_name, lua = compile_setting(
            b3_loaded, "01_smoke", master,
            source_size="1080x1632", pivot_space="image",
            template_dir=root / "templates" / "rhythm_fx", template_id="R-001",
        )
        assert op_name.startswith("Clip") and "0.712" in lua and "1.1765" in lua

        # E7 fusion low pivot y=0.288 must fail unless allow_low_pivot=True
        e7_rejected = False
        try:
            compile_setting(b3_loaded, "01_smoke", master, source_size="1080x1632", pivot_space="fusion", template_id="R-001")
        except ValueError:
            e7_rejected = True
        assert e7_rejected, "Expected y_fusion=0.288 (<0.45) to be rejected"

        # E9 storyboard timestamp rollover (>60s)
        assert fmt_mmss(63.33) == "01:03.33"
        assert fmt_mmss(59.999) == "01:00.00"
        sb_md, sb_csv = build_storyboard(b_dir / "srt_master.json", b_dir / "b1_structure.json", b_dir / "b3_fx.json", td / "sb", prefix="smoke")
        assert sb_md.exists() and sb_csv.exists()

        # E5 fixed media-dir + E4 placeholder rejection + v2.7 optional V4 title PNG / V5 watermark
        real_assets = {
            "sequence_name": "smoke",
            "media_name": "smoke_roughcut.mp4",
            "subs_green_name": "smoke_subs_green.mp4",
            "bgm_name": "温暖陪伴 (Warm Companion).mp3",
            "scripture_cards": {"sc_01": "smoke_sc_01_O-250.mp4"},
        }
        tree, _ = build_multitrack(
            {"fps": 30, "keeps": [[0.0, 22.0]]},
            master,
            real_assets,
            media_dir=r"C:\FixedMedia\smoke",
            sfx_catalog_path=cat_dir / "sfx_catalog.json",
        )
        xml_p = td / "out.xml"
        tree.write(xml_p, encoding="utf-8", xml_declaration=True)
        assert "file://localhost/C:/FixedMedia/smoke/" in xml_p.read_text(encoding="utf-8")
        v_tracks = tree.getroot().findall("./sequence/media/video/track")
        assert len(v_tracks) == 4 and len(v_tracks[3].findall("clipitem")) == 0, (
            f"Expected 0 V4 clips when title PNG omitted, got {len(v_tracks[3].findall('clipitem')) if len(v_tracks) >= 4 else 'missing V4'}"
        )
        ok_xml, xml_errs, _ = verify_xml(xml_p, b_dir / "srt_master.json", lock_dir, td / "qc.md", allow_placeholder=False)
        assert ok_xml, xml_errs

        # AI watermark (ai_watermark_my.png) is permanently cancelled -> V4 stays empty even if legacy ai_watermark_name is passed
        wm_assets = dict(real_assets, ai_watermark_name="ai_watermark_my.png")
        wm_tree, _ = build_multitrack(
            {"fps": 30, "keeps": [[0.0, 22.0]]},
            master,
            wm_assets,
            media_dir=r"C:\FixedMedia\smoke",
            sfx_catalog_path=cat_dir / "sfx_catalog.json",
        )
        wm_v4_clips = wm_tree.getroot().findall("./sequence/media/video/track")[3].findall("clipitem")
        assert len(wm_v4_clips) == 0, f"Expected AI watermark clip to be omitted on V4, got {wm_v4_clips}"
        wm_xml_p = td / "out_wm.xml"
        wm_tree.write(wm_xml_p, encoding="utf-8", xml_declaration=True)
        ok_wm_xml, wm_xml_errs, _ = verify_xml(wm_xml_p, b_dir / "srt_master.json", lock_dir, allow_placeholder=False)
        assert ok_wm_xml, wm_xml_errs

        # Optional title PNG -> V4 holds title PNG only (4 video tracks, no V5 watermark track)
        both_assets = dict(wm_assets, title_png_name="smoke_title.png", title_duration_sec=4.0)
        both_tree, _ = build_multitrack(
            {"fps": 30, "keeps": [[0.0, 22.0]]},
            master,
            both_assets,
            media_dir=r"C:\FixedMedia\smoke",
            sfx_catalog_path=cat_dir / "sfx_catalog.json",
        )
        both_tracks = both_tree.getroot().findall("./sequence/media/video/track")
        assert len(both_tracks) == 4, f"Expected 4 video tracks when title exists and watermark is cancelled, got {len(both_tracks)}"
        assert both_tracks[3].findall("clipitem")[0].attrib.get("id") == "v4-title-1"
        both_xml_p = td / "out_both.xml"
        both_tree.write(both_xml_p, encoding="utf-8", xml_declaration=True)
        ok_both_xml, both_xml_errs, _ = verify_xml(both_xml_p, b_dir / "srt_master.json", lock_dir, allow_placeholder=False)
        assert ok_both_xml, both_xml_errs

        bad_assets = dict(real_assets, bgm_name="placeholder_bgm.mp3")
        bad_tree, _ = build_multitrack(
            {"fps": 30, "keeps": [[0.0, 22.0]]},
            master,
            bad_assets,
            media_dir=r"C:\FixedMedia\smoke",
            sfx_catalog_path=cat_dir / "sfx_catalog.json",
        )
        bad_xml_p = td / "bad.xml"
        bad_tree.write(bad_xml_p, encoding="utf-8", xml_declaration=True)
        ok_bad, bad_errs, _ = verify_xml(bad_xml_p, b_dir / "srt_master.json", lock_dir, allow_placeholder=False)
        assert (not ok_bad) and any("E4 PLACEHOLDER" in e for e in bad_errs), f"Expected placeholder failure, got: {bad_errs}"

        # W5 verify_render_cues smoke test (match passes; count/text/timestamp mismatch fails)
        from render_subs import verify_render_cues
        rc_ok_p = td / "render_cues.json"
        rc_ok_p.write_text(json.dumps({
            "code": "S-889",
            "mode": "locked",
            "pos_y": 0.72,
            "use_box": False,
            "visual_tofu_count": 0,
            "count": len(manifest["cues"]),
            "cues": [
                {"index": c["index"], "start": c["start_sec"], "end": c["end_sec"], "text": c["text"]}
                for c in manifest["cues"]
            ],
        }, ensure_ascii=False), encoding="utf-8")
        ok_rc, errs_rc, _ = verify_render_cues(rc_ok_p, lock_dir / "SRT_LOCKED.sha256")
        assert ok_rc, errs_rc
        rc_bad_p = td / "render_cues_bad.json"
        rc_bad_p.write_text(rc_ok_p.read_text(encoding="utf-8").replace(manifest["cues"][0]["text"], "TAMPERED"), encoding="utf-8")
        ok_rc_bad, errs_rc_bad, _ = verify_render_cues(rc_bad_p, lock_dir / "SRT_LOCKED.sha256")
        assert (not ok_rc_bad) and any("text mismatch" in e for e in errs_rc_bad)

        # W6 kb_assemble smoke test (zip-before-loose sort & RMS speech span on synthetic PCM)
        import array as _array
        import math as _math
        from kb_assemble import compute_rms_spans, sort_discovered_clips
        ordered_smoke, src_smoke = sort_discovered_clips([
            {"filename": "loose.mp4", "origin": "loose", "sort_key": (1, 10.0, "", 0, "loose.mp4"), "reason": "l"},
            {"filename": "z2.mp4", "origin": "zip:z.zip#1", "sort_key": (0, 20.0, "z.zip", 1, "z2.mp4"), "reason": "z2"},
            {"filename": "z1.mp4", "origin": "zip:z.zip#0", "sort_key": (0, 20.0, "z.zip", 0, "z1.mp4"), "reason": "z1"},
        ])
        assert src_smoke == "auto_mtime_zip" and [c["filename"] for c in ordered_smoke] == ["z1.mp4", "z2.mp4", "loose.mp4"]
        pcm_smoke = _array.array("f", [
            (0.25 * _math.sin(2 * _math.pi * 440 * i / 16000.0) if 8000 <= i < 24000 else 0.0)
            for i in range(32000)
        ]).tobytes()
        rms_smoke = compute_rms_spans(pcm_smoke, duration_sec=2.0, fps=30.0)
        assert abs(rms_smoke["speech_start_sec"] - 0.5) <= 0.06 and abs(rms_smoke["speech_end_sec"] - 1.5) <= 0.06

        # W7 kb_a2 smoke test (temp dir clips.json + Burmese script -> SRT_LOCKED.* & concat == flat_script)
        from kb_a2 import build_kb_a2
        w7_dir = td / "w7_kb_a2"
        w7_dir.mkdir(parents=True, exist_ok=True)
        w7_segs = [
            "သင် သိပါသလား။ ဘုရားသခင်သည် သင့်ကို ချစ်တော်မူ၏။ ",
            "ကိုယ်တော်က ငါသည် သင်နှင့်အတူ အစဉ်ရှိ၏ လို့ ကတိပေးခဲ့ပါတယ်။",
        ]
        w7_flat = "".join(w7_segs)
        w7_script = w7_dir / "script.txt"
        w7_script.write_text("\n".join(w7_segs), encoding="utf-8")
        w7_segs_p = w7_dir / "segments.json"
        w7_segs_p.write_text(json.dumps(w7_segs, ensure_ascii=False), encoding="utf-8")
        w7_clips_p = w7_dir / "clips.json"
        w7_clips_p.write_text(json.dumps({
            "schema_version": "1.0",
            "fps": 30,
            "total_frames": 270,
            "total_duration_sec": 9.0,
            "clips": [
                {
                    "index": 1, "frames": 120, "fps": 30.0, "duration_sec": 4.0,
                    "speech_start_sec": 0.2, "speech_end_sec": 3.6, "active_dur_sec": 3.4,
                    "start_frame": 0, "end_frame": 120,
                    "timeline_speech_start_f": 6, "timeline_speech_end_f": 108,
                },
                {
                    "index": 2, "frames": 150, "fps": 30.0, "duration_sec": 5.0,
                    "speech_start_sec": 0.3, "speech_end_sec": 4.5, "active_dur_sec": 4.2,
                    "start_frame": 120, "end_frame": 270,
                    "timeline_speech_start_f": 129, "timeline_speech_end_f": 255,
                },
            ],
        }, ensure_ascii=False), encoding="utf-8")
        w7_out = w7_dir / "03_人工核对"
        w7_meta = build_kb_a2(w7_script, w7_clips_p, w7_out, segments_path=w7_segs_p)
        assert (w7_out / "SRT_LOCKED.srt").is_file() and (w7_out / "SRT_LOCKED.sha256").is_file()
        assert (w7_out / "a2_meta.json").is_file()
        ok_w7, errs_w7 = verify_against_lock(w7_out, w7_out / "SRT_LOCKED.srt", max_chars=23)
        assert ok_w7, errs_w7
        w7_locked = json.loads((w7_out / "SRT_LOCKED.sha256").read_text(encoding="utf-8"))
        assert "".join(c["text"] for c in w7_locked["cues"]) == w7_flat
        assert w7_meta["total_frames"] == 270 and w7_meta["allocation_mode"] == "segments_manifest"

        # W8 compose_final stdlib smoke test (zoom, flash eq, BGM/audio filtergraph & pass1 graph)
        from compose_final import (
            build_audio_filtergraph,
            build_bgm_volume_expr,
            build_flash_eq_exprs,
            build_pass1_filtergraph,
            build_zoom_filter_expr,
        )
        w8_tpl = json.loads((root / "templates" / "rhythm_fx" / "R-001_prayer_gentle" / "template.json").read_text(encoding="utf-8"))
        w8_events = [
            {"start_f": 10, "end_f": 40, "motion_type": "关键帧缓推", "zoom_from": 1.0, "zoom_to": 1.12, "flash_type": "5帧柔和闪白", "flash_center_f": 10, "sfx_role": "hit_big", "sfx_frame": 10},
            {"start_f": 90, "end_f": 120, "motion_type": "跳切变景", "zoom_from": 1.12, "zoom_to": 1.18, "flash_type": "7帧暖金闪白", "flash_center_f": 90, "sfx_role": "bowl", "sfx_frame": 90},
        ]
        w8_zoom = build_zoom_filter_expr(w8_events, base_scale=1.0, total_frames=180)
        assert "between(n,10,39)" in w8_zoom and "between(n,90,119)" in w8_zoom and "clip(" in w8_zoom
        w8_c, w8_b = build_flash_eq_exprs(w8_events, tpl=w8_tpl)
        assert "between(n,8,12)" in w8_c and "between(n,87,93)" in w8_c and "0.45" in w8_c and "0.16" in w8_b
        w8_master = {
            "total_duration_sec": 12.0,
            "bgm": {"relative_db": -10},
            "cues": [
                {"index": 1, "section_type": "开场钩子", "start_sec": 0.0, "end_sec": 3.0},
                {"index": 2, "section_type": "祷告", "start_sec": 4.0, "end_sec": 8.0},
            ],
            "scripture_cards": [{"card_id": "sc_01", "start_sec": 9.0, "end_sec": 11.0}],
        }
        w8_vol, w8_lift_spans = build_bgm_volume_expr(w8_master)
        assert w8_lift_spans == [(4.0, 8.0), (9.0, 11.0)] and "between(t,4.000,8.000)" in w8_vol and "between(t,9.000,11.000)" in w8_vol
        w8_afg, w8_apad = build_audio_filtergraph(
            w8_master, fps=30, bgm_input_idx=1,
            sfx_entries=[(2, w8_events[0]), (3, w8_events[1])], tpl=w8_tpl,
        )
        assert w8_apad == "[aout]" and "amix=inputs=4:duration=first:dropout_transition=0:normalize=0[aout]" in w8_afg
        assert "adelay=333|333,volume=-4dB[sfx0]" in w8_afg and "adelay=3000|3000,volume=-6dB[sfx1]" in w8_afg
        w8_p1_notitle = build_pass1_filtergraph(
            zoom_expr=w8_zoom, contrast_expr=w8_c, brightness_expr=w8_b,
            px=0.5, py_img=0.15, audio_fg=w8_afg,
            target_w=720, target_h=1280,
            title_input_idx=None, title_sec=0.0,
            watermark_input_idx=5, fps=24.0,
        )
        assert "eq=contrast=" in w8_p1_notitle, w8_p1_notitle
        assert "scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280" in w8_p1_notitle, w8_p1_notitle
        assert "crop=w=1440:h=2560:" in w8_p1_notitle and "scale=720:1280:flags=bicubic" in w8_p1_notitle, w8_p1_notitle
        assert "[vtitle]" not in w8_p1_notitle, w8_p1_notitle
        assert "min((" in w8_p1_notitle and "*0.150000,2560*0.035000)" in w8_p1_notitle, w8_p1_notitle
        assert "[5:v]scale=w='max(2,trunc(iw*720/1080/2)*2)':h=-1[wm]" in w8_p1_notitle and "[vfx][wm]overlay=W-w-" in w8_p1_notitle, w8_p1_notitle

        w8_p1 = build_pass1_filtergraph(
            zoom_expr=w8_zoom, contrast_expr=w8_c, brightness_expr=w8_b,
            px=0.5, py_img=0.15, audio_fg=w8_afg,
            target_w=720, target_h=1280,
            title_input_idx=4, title_sec=5.0,
            watermark_input_idx=5, fps=24.0,
        )
        assert "[4:v]scale=" in w8_p1 and "enable='between(t,0,5.0000)'" in w8_p1, w8_p1
        assert "[5:v]scale=w='max(2,trunc(iw*720/1080/2)*2)':h=-1[wm]" in w8_p1 and "[vtitled][wm]overlay=W-w-" in w8_p1, w8_p1

        # W9 B-table stdlib smoke test (make_b_table_template + build_b_from_table + invalid keyword rejection)
        from make_b_table_template import make_b_table_template
        from build_b_from_table import build_b_from_table

        w9_dir = td / "w9_b_table"
        w9_tsv, w9_meta_p = make_b_table_template(lock_dir, w9_dir, video_id="w9_smoke")
        assert w9_tsv.is_file() and w9_meta_p.is_file()
        with open(w9_tsv, "r", encoding="utf-8", newline="") as fh:
            w9_rows = list(csv.reader(fh, delimiter="\t"))
        assert len(w9_rows) == 4 and len(w9_rows[0]) == 14
        w9_filled = [
            w9_rows[0],
            ["1", w9_rows[1][1], "开场钩子", "钩子", "ဘုရားသခင်", "暖金高亮", "S-801", "跳切变景", "1.0", "1.16", "", "hit_big", "", "hook"],
            ["2", w9_rows[2][1], "经文引入", "经文", "အတူ ရှိ၏", "高亮", "S-801", "关键帧缓推", "1.0", "1.12", "", "page_flip", "sc_01", "card"],
            ["3", w9_rows[3][1], "呼召互动CTA", "CTA", "အာမင်", "高亮", "S-883", "关键帧缓拉", "1.12", "1.0", "", "amen_correct", "", "cta"],
        ]
        with open(w9_tsv, "w", encoding="utf-8", newline="") as fh:
            csv.writer(fh, delimiter="\t", lineterminator="\n").writerows(w9_filled)
        w9_meta = json.loads(w9_meta_p.read_text(encoding="utf-8"))
        w9_meta["scripture_cards"] = [
            {"card_id": "sc_01", "mode": "Muse_B_静态卡", "o_code": "O-250", "bg_id": "#23", "reference": "约书亚记1:9"}
        ]
        w9_meta["title"]["title_text"] = "T"
        w9_meta["title"]["gpt_prompt"] = "P"
        w9_meta["bgm"]["track_path"] = "橙色/温暖陪伴 (Warm Companion).mp3"
        w9_meta["bgm"]["mood"] = "温暖"
        w9_meta["bgm"]["duck_note"] = "ok"
        w9_meta_p.write_text(json.dumps(w9_meta, ensure_ascii=False, indent=2), encoding="utf-8")

        w9_written = build_b_from_table(lock_dir, w9_dir, templates_dir=root / "templates" / "rhythm_fx", sfx_catalog_path=cat_dir / "sfx_catalog.json")
        assert len(w9_written) == 5
        w9_b1 = json.loads(w9_written["b1_structure.json"].read_text(encoding="utf-8"))
        w9_b4 = json.loads(w9_written["b4_scripture.json"].read_text(encoding="utf-8"))
        w9_b5 = json.loads(w9_written["b5_title_bgm.json"].read_text(encoding="utf-8"))
        assert len(w9_b1["sections"]) == 3 and w9_b4["cards"][0]["cue_start"] == 2
        assert w9_b5["title"]["show_end_sec"] == 0, f"Expected show_end_sec normalized to 0, got {w9_b5['title']}"

        # v2.3.0 W9 24fps + 720x1280 + legacy show_end_sec=5 -> 0 normalization smoke check
        w9_24_lock = td / "03_lock_24"
        lock_srt(sample_srt, w9_24_lock, fps=24, max_chars=23)
        w9_24_dir = td / "w9_b_table_24"
        w9_24_tsv, w9_24_meta_p = make_b_table_template(w9_24_lock, w9_24_dir, video_id="w9_smoke_24")
        with open(w9_24_tsv, "r", encoding="utf-8", newline="") as fh:
            w9_24_rows = list(csv.reader(fh, delimiter="\t"))
        w9_24_filled = [
            w9_24_rows[0],
            ["1", w9_24_rows[1][1], "开场钩子", "钩子", "ဘုရားသခင်", "暖金高亮", "S-889", "跳切变景", "1.08", "1.12", "", "hit_big", "", "hook"],
            ["2", w9_24_rows[2][1], "经文引入", "经文", "အတူ ရှိ၏", "高亮", "S-889", "关键帧缓推", "1.0", "1.10", "", "page_flip", "", "verse"],
            ["3", w9_24_rows[3][1], "呼召互动CTA", "CTA", "အာမင်", "高亮", "S-889", "关键帧缓拉", "1.08", "1.0", "", "amen_correct", "", "cta"],
        ]
        with open(w9_24_tsv, "w", encoding="utf-8", newline="") as fh:
            csv.writer(fh, delimiter="\t", lineterminator="\n").writerows(w9_24_filled)
        w9_24_meta = json.loads(w9_24_meta_p.read_text(encoding="utf-8"))
        w9_24_meta["fx"]["source_size"] = "720x1280"
        w9_24_meta["title"]["show_end_sec"] = 5
        w9_24_meta["bgm"]["track_path"] = "橙色/温暖陪伴 (Warm Companion).mp3"
        w9_24_meta["bgm"]["mood"] = "温暖"
        w9_24_meta["bgm"]["duck_note"] = "ok"
        w9_24_meta_p.write_text(json.dumps(w9_24_meta, ensure_ascii=False, indent=2), encoding="utf-8")
        w9_24_written = build_b_from_table(w9_24_lock, w9_24_dir, templates_dir=root / "templates" / "rhythm_fx", sfx_catalog_path=cat_dir / "sfx_catalog.json")
        w9_24_b3 = json.loads(w9_24_written["b3_fx.json"].read_text(encoding="utf-8"))
        w9_24_b5 = json.loads(w9_24_written["b5_title_bgm.json"].read_text(encoding="utf-8"))
        assert w9_24_b3["fps"] == 24 and w9_24_b3["source_size"] == "720x1280" and w9_24_b3["face_pivot"]["y"] == 0.85, w9_24_b3
        assert w9_24_b5["title"]["show_end_sec"] == 0, w9_24_b5["title"]

        w9_bad_rows = [list(r) for r in w9_filled]
        w9_bad_rows[1][4] = "不存在的词"
        with open(w9_tsv, "w", encoding="utf-8", newline="") as fh:
            csv.writer(fh, delimiter="\t", lineterminator="\n").writerows(w9_bad_rows)
        w9_kw_rejected = False
        try:
            build_b_from_table(lock_dir, w9_dir, templates_dir=root / "templates" / "rhythm_fx", sfx_catalog_path=cat_dir / "sfx_catalog.json")
        except ValueError:
            w9_kw_rejected = True
        assert w9_kw_rejected, "Expected W9 build_b_from_table to reject non-substring keyword"

        # W10 Stage C stdlib smoke test (official C1 overlay cmd + zoompan filter + parallel orchestration & C4/failure gates)
        import inspect as _inspect
        import time as _time
        from render_c1_card import (
            build_bg_base_ffmpeg_cmd,
            build_card_srt_text,
            build_vn_overlay_cmd,
            build_zoompan_filter,
            normalize_o_code,
            render_c1_cards,
            resolve_card_o_code,
        )
        from run_stage_c import execute_stage_c_plan

        assert _inspect.signature(render_c1_cards).parameters["engine"].default == "official"
        assert normalize_o_code("C-O333-DYN18-VH1440（滚动卡）") == "C-O333-DYN18-VH1440"
        assert resolve_card_o_code({"o_code": "c-o333-dyn18-vh1440"}, {}) == "C-O333-DYN18-VH1440"
        c1_srt_sample = build_card_srt_text(
            {
                "card_id": "SC-01",
                "start_sec": 10.0,
                "end_sec": 15.0,
                "reference": "ယောဟန် ၁၄:၆",
                "verse_text": "“ငါသည် လမ်းခရီးဖြစ်၏။” (ယောဟန် ၁၄:၆)",
            }
        )
        assert c1_srt_sample.startswith("\ufeff1\r\n") and c1_srt_sample.count("ယောဟန် ၁၄:၆") == 1
        c1_bg_cmd = build_bg_base_ffmpeg_cmd(td / "bg.png", td / "base.mp4", 150, fps=30, preset="veryfast", crf=18)
        assert "-an" in c1_bg_cmd and "-preset" in c1_bg_cmd and "veryfast" in c1_bg_cmd
        c1_vn_cmd = build_vn_overlay_cmd(
            root / "render_engine" / "vn_sub_cli.py",
            "C-O333-DYN18-VH1440",
            td / "base.mp4",
            td / "card.srt",
            td / "SC-01.mp4",
            offline=True,
        )
        assert "--code" in c1_vn_cmd and c1_vn_cmd[c1_vn_cmd.index("--code") + 1] == "C-O333-DYN18-VH1440"
        assert "--offline" in c1_vn_cmd and "--base-url" not in c1_vn_cmd

        w10_zp = build_zoompan_filter(157)
        assert "z='1+0.047*min(1,on/156)'" in w10_zp and ":d=157:s=1080x1920:fps=30" in w10_zp
        assert ":d=1:" in build_zoompan_filter(1)

        w10_par_dir = td / "w10_par"
        w10_par_dir.mkdir(parents=True, exist_ok=True)
        (w10_par_dir / "交接状态.md").write_text("# 交接状态\n\n| A1 | DONE |\n", encoding="utf-8")
        w10_ts: dict[str, tuple[float, float]] = {}

        def _w10_timed(key: str, delay_s: float):
            def _run() -> str:
                s = _time.perf_counter()
                _time.sleep(delay_s)
                e = _time.perf_counter()
                w10_ts[key] = (s, e)
                return key
            return _run

        w10_res = execute_stage_c_plan(
            _w10_timed("c1", 0.15),
            _w10_timed("c2", 0.15),
            _w10_timed("c3", 0.15),
            _w10_timed("c4", 0.01),
            project_dir=w10_par_dir,
        )
        assert w10_res["wall_sec"] < w10_res["serial_sum_sec"], w10_res
        assert w10_ts["c4"][0] > max(w10_ts["c1"][1], w10_ts["c2"][1], w10_ts["c3"][1])
        w10_handoff = (w10_par_dir / "交接状态.md").read_text(encoding="utf-8")
        assert "| A1 | DONE |" in w10_handoff
        for w10_row in ("C1_SCRIPTURE_CARDS", "C2_GREEN_SUBS", "C3_FX_ASSETS", "C4_MULTITRACK_PACK", "STAGE_C_TOTAL (parallel)"):
            assert w10_row in w10_handoff, f"Missing {w10_row} in W10 交接状态.md"

        w10_fail_dir = td / "w10_fail"
        w10_fail_dir.mkdir(parents=True, exist_ok=True)
        w10_c4_called = False

        def _w10_bad_c2() -> None:
            raise RuntimeError("w10 simulated c2 error")

        def _w10_c4_guard() -> None:
            nonlocal w10_c4_called
            w10_c4_called = True

        w10_failed = False
        try:
            execute_stage_c_plan(
                lambda: "c1",
                _w10_bad_c2,
                lambda: "c3",
                _w10_c4_guard,
                project_dir=w10_fail_dir,
            )
        except RuntimeError:
            w10_failed = True
        assert w10_failed and (not w10_c4_called), "W10 failure gate must block C4"
        w10_fail_txt = (w10_fail_dir / "交接状态.md").read_text(encoding="utf-8")
        assert "C2_GREEN_SUBS [FAILED]" in w10_fail_txt and "STAGE_C_TOTAL (parallel) [FAILED]" in w10_fail_txt

        # W11 preflight stdlib smoke test (delivery conflict, closed-eye contradiction, E4 placeholder, read-only Drive, zimeiti audio+valley+srt no-raw-video)
        import wave as _wave
        from preflight import (
            check_assets,
            check_delivery_mode,
            check_drive_target,
            check_eye_state_prompt,
            check_media_inputs,
        )

        assert check_delivery_mode("koubo", "七轨绿背")["status"] == "FAIL"
        assert check_delivery_mode("koubo", "合成成片")["status"] == "PASS"
        assert check_eye_state_prompt(line="koubo", eye_state="closed", prompt_text="修女缓缓抬起目光看向镜头")["status"] == "FAIL"
        w11_missing = td / "w11_missing_drive"
        w11_drv = check_drive_target(str(w11_missing))
        assert w11_drv["status"] == "FAIL" and not w11_missing.exists(), "preflight must not create missing Drive folder"
        w11_ph = td / "synth_bgm.wav"
        w11_ph.write_bytes(b"RIFF0000")
        assert check_assets(wf_root=root, line="koubo", bgm_path=w11_ph, sfx_target=str(w11_ph))["status"] == "FAIL"

        # Zimeiti 3-input (audio + valley CSV + script 文案.txt, NO 初始.srt, NO raw .mp4) preflight must PASS
        w11_zm_dir = td / "w11_zimeiti_raw"
        w11_zm_dir.mkdir(parents=True, exist_ok=True)
        w11_wav = w11_zm_dir / "v19-enhanced-v2.wav"
        with _wave.open(str(w11_wav), "wb") as wf_wav:
            wf_wav.setnchannels(1)
            wf_wav.setsampwidth(2)
            wf_wav.setframerate(16000)
            wf_wav.writeframes(b"\x00\x00" * 16000 * 3)  # 3.0s valid PCM WAV
        (w11_zm_dir / "v19_波谷明细.csv").write_bytes(
            (
                "\ufeff序号,原视频文件名,原片总时长(s),原片总帧数,检测帧率(fps),起点秒数(s),终点秒数(s),谷底中心秒数(s),持续时长(s),气口分类\r\n"
                "1,\"04-1_FF-1203.mp4\",3.000,90,30,1.000,1.600,1.300,0.600,中气口\r\n"
            ).encode("utf-8")
        )
        (w11_zm_dir / "文案.txt").write_text("မင်္ဂလာပါ ဘုရားသခင် ကောင်းချီးပေးပါစေ။\n", encoding="utf-8")
        w11_zm_media = check_media_inputs([w11_zm_dir], line="zimeiti")
        assert w11_zm_media["status"] == "PASS" and w11_zm_media["mode"] == "audio_valley_srt", w11_zm_media
        assert w11_zm_media["initial_srt"] is None and w11_zm_media["script_info"] is not None, w11_zm_media
        assert w11_zm_media["total_frames"] == 90 and len(w11_zm_media["audio_files"]) == 1, w11_zm_media
        # Missing audio must fail zimeiti preflight; koubo without .mp4 must still fail
        w11_zm_no_audio = td / "w11_zimeiti_no_audio"
        w11_zm_no_audio.mkdir(parents=True, exist_ok=True)
        shutil.copy2(w11_zm_dir / "v19_波谷明细.csv", w11_zm_no_audio / "v19_波谷明细.csv")
        shutil.copy2(w11_zm_dir / "文案.txt", w11_zm_no_audio / "文案.txt")
        assert check_media_inputs([w11_zm_no_audio], line="zimeiti")["status"] == "FAIL"
        assert check_media_inputs([w11_zm_dir], line="koubo")["status"] == "FAIL"

        # W12 rhythm_template stdlib smoke test (R-001 default parity, missing-field fallback, fx_window_sec=4 vs 8)
        from rhythm_template import (
            DEFAULT_RHYTHM,
            load_template,
            resolve_rhythm_config,
            validate_template_dict,
        )

        w12_r001 = load_template("R-001", root / "templates" / "rhythm_fx", required=True)
        assert w12_r001 is not None
        w12_cfg_default = resolve_rhythm_config(None)
        w12_cfg_r001 = resolve_rhythm_config(w12_r001)
        assert w12_cfg_default["b6_explicit_keys"] == set() and len(w12_cfg_r001["b6_explicit_keys"]) >= 9
        for rk in ("template_id", "a1_rough_cut", "b6_density", "b3_motion_mix", "b2_keywords", "bgm", "title_sec", "section_overrides"):
            assert w12_cfg_default[rk] == w12_cfg_r001[rk], f"resolve_rhythm_config(None) mismatch vs R-001 on {rk}"

        w12_min = copy.deepcopy(w12_r001)
        w12_min["template_id"] = "R-W12MIN"
        w12_min["rhythm"] = {}
        assert validate_template_dict(w12_min, schema_path=root / "schemas" / "rhythm_template.schema.json")[0]
        w12_cfg_min = resolve_rhythm_config(w12_min)
        for rk in ("a1_rough_cut", "b6_density", "b3_motion_mix", "b2_keywords", "bgm", "title_sec", "section_overrides"):
            assert w12_cfg_min[rk] == DEFAULT_RHYTHM[rk], f"W12 missing-field fallback mismatch on {rk}"

        w12_tdir = td / "w12_tpls"
        shutil.copytree(root / "templates" / "rhythm_fx", w12_tdir)
        w12_fast = copy.deepcopy(w12_r001)
        w12_fast["template_id"] = "R-W12FAST"
        w12_fast["rhythm"]["b6_density"]["fx_window_sec"] = 4
        (w12_tdir / "R-W12FAST").mkdir(parents=True, exist_ok=True)
        (w12_tdir / "R-W12FAST" / "template.json").write_text(json.dumps(w12_fast, ensure_ascii=False, indent=2), encoding="utf-8")
        w12_reg = json.loads((w12_tdir / "registry.json").read_text(encoding="utf-8"))
        w12_reg["templates"].append({"id": "R-W12FAST", "name": "W12SmokeFast", "folder": "R-W12FAST", "enabled": True})
        (w12_tdir / "registry.json").write_text(json.dumps(w12_reg, ensure_ascii=False, indent=2), encoding="utf-8")

        w12_srt = td / "w12_smoke.srt"
        w12_srt.write_bytes(
            (
                "\ufeff1\r\n00:00:00,000 --> 00:00:05,000\r\nသင် သိပါသလား။\r\n\r\n"
                "2\r\n00:00:05,000 --> 00:00:10,000\r\nဘုရားသခင်သည် ချစ်၏\r\n\r\n"
                "3\r\n00:00:10,000 --> 00:00:15,000\r\nငါသည် သင်နှင့်အတူ ရှိ၏\r\n\r\n"
                "4\r\n00:00:15,000 --> 00:00:20,000\r\nအာမင်\r\n\r\n"
            ).encode("utf-8")
        )
        w12_lock = td / "w12_lock"
        w12_mf = lock_srt(w12_srt, w12_lock, fps=30, max_chars=23)
        w12_sha = w12_mf["file_sha256"]
        w12_b = td / "w12_b"
        w12_b.mkdir(parents=True, exist_ok=True)
        (w12_b / "b1_structure.json").write_text(json.dumps({
            "video_id": "w12", "srt_sha256": w12_sha,
            "sections": [{"section_id": 1, "section_type": "讲解阐释", "start_cue": 1, "end_cue": 4, "summary": "s"}],
            "cues": [
                {"index": i, "section_type": "讲解阐释", "sentence_role": "重点"}
                for i in range(1, 5)
            ],
            "structure_advice": {"hook_strength": "ok", "cta_completeness": "ok", "scripture_timing": "ok", "pacing_review": "ok", "suggestions": []},
        }, ensure_ascii=False), encoding="utf-8")
        (w12_b / "b2_style.json").write_text(json.dumps({
            "video_id": "w12", "srt_sha256": w12_sha, "main_s_code": "S-801",
            "cues": [{"index": i, "s_code": "S-801", "keyword": "", "keyword_effect": "无"} for i in range(1, 5)],
        }, ensure_ascii=False), encoding="utf-8")
        (w12_b / "b3_fx.json").write_text(json.dumps({
            "video_id": "w12", "srt_sha256": w12_sha, "fps": 30, "total_frames": 600, "template_id": "R-001",
            "events": [
                {"cue_index": 2, "start_f": 150, "end_f": 300, "motion_type": "关键帧缓推", "zoom_from": 1.0, "zoom_to": 1.12, "flash_type": None, "flash_center_f": None, "sfx_role": None, "sfx_file": None, "sfx_frame": None, "sfx_db": None, "requires_zapsplat_attribution": False, "priority_role": "重点"},
                {"cue_index": 3, "start_f": 300, "end_f": 450, "motion_type": "关键帧缓推", "zoom_from": 1.0, "zoom_to": 1.12, "flash_type": None, "flash_center_f": None, "sfx_role": None, "sfx_file": None, "sfx_frame": None, "sfx_db": None, "requires_zapsplat_attribution": False, "priority_role": "重点"},
            ],
        }, ensure_ascii=False), encoding="utf-8")
        (w12_b / "b4_scripture.json").write_text(json.dumps({"video_id": "w12", "srt_sha256": w12_sha, "duration_mode": "auto_by_verse_length", "cards": []}, ensure_ascii=False), encoding="utf-8")
        (w12_b / "b5_title_bgm.json").write_text(json.dumps({
            "video_id": "w12", "srt_sha256": w12_sha,
            "title": {"title_text": "T", "gpt_prompt": "P", "show_start_sec": 0, "show_end_sec": 5, "size": "1080x1920", "transparent_bg": True},
            "bgm": {"track_path": "神圣抚慰.mp3", "mood": "温暖", "relative_db": -10, "duck_note": "ok", "banned_checked": True},
        }, ensure_ascii=False), encoding="utf-8")
        w12_m_r001 = merge_b_outputs(w12_lock, w12_b, root / "rules", td / "w12_out_8", template_id="R-001", templates_dir=w12_tdir)
        w12_m_fast = merge_b_outputs(w12_lock, w12_b, root / "rules", td / "w12_out_4", template_id="R-W12FAST", templates_dir=w12_tdir)
        w12_kept_8 = sum(1 for e in w12_m_r001["fx_events"] if e.get("motion_type") != "静止定帧")
        w12_kept_4 = sum(1 for e in w12_m_fast["fx_events"] if e.get("motion_type") != "静止定帧")
        assert w12_kept_8 == 1 and w12_kept_4 == 2, f"Expected fx_window_sec 8->1 kept, 4->2 kept, got {w12_kept_8} vs {w12_kept_4}"

        # S6 regression smoke tests (a2_build_srt --valleys, prayer_line_srt, prayer_bg_loop, prayer_render, prayer_qc)
        import re as _re
        from a2_build_srt import (
            build_a2_srt,
            parse_valleys_csv,
            quantise_keeps as s6_quantise_keeps,
            remap_valleys_to_timeline,
        )
        from srt_lock import parse_srt
        from prayer_line_srt import build_prayer_line_srt
        from prayer_bg_loop import build_loop_ffmpeg_cmd, compute_mean_frame_diff
        from prayer_render import build_amix_filter, build_vn_render_cmd, validate_styled_ranges
        from prayer_qc import build_preview_ffmpeg_cmd, compute_qc_timestamps

        s6_a2_dir = td / "s6_a2"
        s6_a2_dir.mkdir(parents=True, exist_ok=True)
        s6_script = (
            "သင် သိပါသလား။ ဘုရားသခင်သည် သင်၏ ဆုတောင်းသံကို အစဉ်နားညောင်းတော်မူ၏။\n"
            "ကိုယ်တော်က \"ငါသည် သင်နှင့်အတူ ရှိ၏\" လို့ ကတိပေးတော်မူခဲ့ပါတယ်။\n"
            "ကောင်းကင်ဘုံ၌တည်တော်မူသောအဘ၏ ထံတော်သို့ ကျွန်ုပ်တို့ ဆုတောင်းကြပါစို့။"
        )
        s6_asr_p = s6_a2_dir / "asr.srt"
        s6_asr_p.write_text(
            (
                "1\n00:00:00,200 --> 00:00:05,000\n"
                "သင် သိပါသလား။ ဘုရားသခင်သည် သင်၏ ဆုတောင်းသံကို အစဉ်နားညောင်းတော်မူ၏။\n\n"
                "2\n00:00:06,800 --> 00:00:12,500\n"
                "ကိုယ်တော်က \"ငါသည် သင်နှင့်အတူ ရှိ၏\" လို့ ကတိပေးတော်မူခဲ့ပါတယ်။\n\n"
                "3\n00:00:14,500 --> 00:00:22,800\n"
                "ကောင်းကင်ဘုံ၌တည်တော်မူသောအဘ၏ ထံတော်သို့ ကျွန်ုပ်တို့ ဆုတောင်းကြပါစို့။\n"
            ),
            encoding="utf-8",
        )
        s6_keeps_p = s6_a2_dir / "keeps.json"
        s6_keeps_p.write_text(json.dumps({"fps": 30, "keeps": [[0.0, 5.3], [6.5, 24.0]]}), encoding="utf-8")
        s6_valleys_p = s6_a2_dir / "valleys.csv"
        s6_valleys_p.write_bytes(
            (
                "\ufeff序号,原视频文件名,原片总时长(s),原片总帧数,检测帧率(fps),起点秒数(s),终点秒数(s),谷底中心秒数(s),持续时长(s),气口分类\r\n"
                "1,\"s6.mp4\",24.000,720,30,5.000,6.800,5.900,1.800,大气口\r\n"
                "2,\"s6.mp4\",24.000,720,30,12.500,14.500,13.500,2.000,D类祷告\r\n"
                "3,\"s6.mp4\",24.000,720,30,22.800,23.150,22.975,0.350,小气口\r\n"
            ).encode("utf-8")
        )
        s6_out_srt = s6_a2_dir / "out.srt"
        s6_a2_res = build_a2_srt(
            s6_script, s6_asr_p, s6_keeps_p, s6_out_srt, valleys_path=s6_valleys_p
        )
        assert s6_a2_res["speech_windows"] >= 2, f"Expected multi-window A2 build, got {s6_a2_res}"
        assert s6_a2_res["kept_valleys"] == 2 and s6_a2_res["cues_covering_valley"] == 0, s6_a2_res
        assert s6_a2_res["zero_gap_ratio"] < 1.0, s6_a2_res
        s6_parsed_a2 = parse_srt(s6_out_srt.read_text(encoding="utf-8-sig"))
        s6_prev_end = 0
        for c in s6_parsed_a2:
            assert c["start_ms"] >= s6_prev_end and c["end_ms"] > c["start_ms"], f"Overlap/invalid A2 cue: {c}"
            s6_prev_end = c["end_ms"]
        s6_q_clips, _ = s6_quantise_keeps(json.loads(s6_keeps_p.read_text(encoding="utf-8")), fps=30)
        s6_k_valleys = remap_valleys_to_timeline(parse_valleys_csv(s6_valleys_p), s6_q_clips, fps=30)
        for v in s6_k_valleys:
            vs_ms = int(round(v["tl_start_s"] * 1000))
            ve_ms = int(round(v["tl_end_s"] * 1000))
            win_s = vs_ms + 0.2 * (ve_ms - vs_ms)
            win_e = ve_ms - 0.2 * (ve_ms - vs_ms)
            for c in s6_parsed_a2:
                assert min(c["end_ms"], win_e) - max(c["start_ms"], win_s) <= 0, f"Cue {c} overlaps valley {v}"
        assert _re.sub(r"\s+", "", "".join(c["text"] for c in s6_parsed_a2)) == _re.sub(r"\s+", "", s6_script)

        # S6 prayer_line_srt: multi-paragraph intra-paragraph line split, no cross-paragraph merge, lossless 100%
        s6_p_p1 = "သင် သိပါသလား။ ဘုရားသခင်သည် သင်၏ ဆုတောင်းသံကို"
        s6_p_p2 = "အစဉ်နားညောင်းတော်မူ၏။ ကိုယ်တော်သည် သင့်ကို ချစ်၏။"
        s6_p_script = f"{s6_p_p1}\n{s6_p_p2}"
        s6_p_srt = td / "s6_prayer_lines.srt"
        s6_p_res = build_prayer_line_srt(s6_p_script, 18.0, s6_p_srt)
        assert s6_p_res["paragraphs"] == 2 and all(cnt >= 2 for cnt in s6_p_res["cues_per_paragraph"]), s6_p_res
        p1_cues = [c["text"] for c in s6_p_res["cue_list"] if c["paragraph_index"] == 1]
        p2_cues = [c["text"] for c in s6_p_res["cue_list"] if c["paragraph_index"] == 2]
        assert _re.sub(r"\s+", "", "".join(p1_cues)) == _re.sub(r"\s+", "", s6_p_p1)
        assert _re.sub(r"\s+", "", "".join(p2_cues)) == _re.sub(r"\s+", "", s6_p_p2)
        s6_p_parsed = parse_srt(s6_p_srt.read_text(encoding="utf-8-sig"))
        assert _re.sub(r"\s+", "", "".join(c["text"] for c in s6_p_parsed)) == _re.sub(r"\s+", "", s6_p_script)

        # S6 prayer_bg_loop: static=0.0, motion>=0.5, ffmpeg -stream_loop -1 & -t
        assert compute_mean_frame_diff([b"\x80" * 64, b"\x80" * 64, b"\x80" * 64]) == 0.0
        assert compute_mean_frame_diff([b"\x10" * 64, b"\x30" * 64]) >= 0.5
        s6_loop_cmd = build_loop_ffmpeg_cmd("bg.mp4", "loop.mp4", 42.5)
        assert "-stream_loop" in s6_loop_cmd and s6_loop_cmd[s6_loop_cmd.index("-stream_loop") + 1] == "-1"
        assert "-t" in s6_loop_cmd and s6_loop_cmd[s6_loop_cmd.index("-t") + 1] == "42.500"

        # S6 prayer_render: --anim scroll_tw, amix without duration=first, styled_ranges valid & out-of-bounds
        s6_vn_cmd = build_vn_render_cmd(root / "render_engine" / "vn_sub_cli.py", "O-278", "bg.mp4", "in.srt", "out.mp4")
        assert "--anim" in s6_vn_cmd and s6_vn_cmd[s6_vn_cmd.index("--anim") + 1] == "scroll_tw"
        s6_amix = build_amix_filter(30.0, bgm_db=-18.0)
        assert "duration=first" not in s6_amix and "duration=longest" in s6_amix
        sr_ok, sr_errs, _ = validate_styled_ranges([{"index": 1, "text": "hello world", "styled_ranges": [{"start": 0, "end": 5}]}])
        assert sr_ok and not sr_errs
        sr_bad_ok, sr_bad_errs, _ = validate_styled_ranges([{"index": 1, "text": "hello", "styled_ranges": [{"start": 0, "end": 9}]}])
        assert (not sr_bad_ok) and len(sr_bad_errs) >= 1

        # S6 prayer_qc: timestamps & preview -crf 28
        s6_qc_ts = compute_qc_timestamps(45.0)
        assert 0.0 < s6_qc_ts["head"] < s6_qc_ts["mid"] < s6_qc_ts["tail"] < 45.0
        s6_prev_cmd = build_preview_ffmpeg_cmd("final.mp4", "preview.mp4", crf=28)
        assert "-crf" in s6_prev_cmd and s6_prev_cmd[s6_prev_cmd.index("-crf") + 1] == "28"

        # v2.8.0 prayer_intake + prayer_assets + dual-style + normal/1080p + pingpong loop smoke checks
        from prayer_assets import run_prayer_assets
        from prayer_intake import run_prayer_intake
        from prayer_render import run_prayer_render

        v28_proj = td / "v28_prayer_proj"
        (v28_proj / "00_素材").mkdir(parents=True, exist_ok=True)
        v28_script_txt = "[小孩] ဘုရားသခင် ကောင်းချီးပေးပါစေ။\n[老人] အို သခင်ဘုရား ကယ်မတော်မူပါ။\n"
        (v28_proj / "00_素材" / "文案.txt").write_text(v28_script_txt, encoding="utf-8")
        # Create a valid 1-second 16kHz PCM WAV so prayer_intake probes existing audio with 100% stdlib wave
        import wave as _wave
        v28_wav = v28_proj / "00_素材" / "existing_voice.wav"
        with _wave.open(str(v28_wav), "wb") as _wf:
            _wf.setnchannels(1)
            _wf.setsampwidth(2)
            _wf.setframerate(16000)
            _wf.writeframes(b"\x00\x00" * 16000 * 8)

        v28_intake = run_prayer_intake(
            v28_proj,
            audio_path=str(v28_wav),
            style_code="S-238",
            secondary_style_code="S-633",
            bg_asset="https://example.com/static_bg.png",
            resolution="1080x1920",
            anim_mode="normal",
        )
        assert v28_intake["has_existing_audio"] is True and v28_intake["bg_mode"] == "image_to_video", v28_intake
        assert (v28_proj / "00_素材" / "tts_voice.probe.json").is_file()

        # prayer_assets: empty element_code passes cleanly without calling vn_sub_cli fetch; S-238 in element_code raises ValueError
        v28_assets = run_prayer_assets(
            v28_proj,
            style_code="S-238",
            secondary_style_code="S-633",
            element_code="",
            resolution="1080x1920",
        )
        assert v28_assets["has_element"] is False and v28_assets["official_fetched"] is True
        assert v28_assets["target_width"] == 1080 and v28_assets["font_size_target"] == v28_assets["font_size_1080p"]

        v28_bad_elem_blocked = False
        try:
            run_prayer_assets(v28_proj, style_code="S-238", element_code="S-238")
        except ValueError as _ve:
            v28_bad_elem_blocked = "INVALID_ELEMENT_CODE" in str(_ve)
        assert v28_bad_elem_blocked, "Expected S-238 in element_code to raise INVALID_ELEMENT_CODE"

        # prayer_line_srt dual-role speaker tags + prayer_render dry-run 2-pass normal 1080x1920 without layout_confirmed.json
        v28_srt_p = v28_proj / "_official" / "prayer_lines.srt"
        v28_cs_p = v28_proj / "_official" / "prayer_cue_styles.json"
        v28_srt_res = build_prayer_line_srt(
            v28_script_txt,
            8.0,
            v28_srt_p,
            style_code="S-238",
            secondary_style_code="S-633",
            cue_styles_out=v28_cs_p,
        )
        assert v28_cs_p.is_file() and v28_srt_res["cue_styles"]["dual_style_active"] is True
        assert v28_srt_res["cue_styles"]["styles_used"] == ["S-238", "S-633"], v28_srt_res["cue_styles"]

        v28_render_res = run_prayer_render(
            srt_path=v28_proj / "_official" / "reviewed.srt",  # missing -> falls back to prayer_lines.srt
            layout_path=None,  # no layout_confirmed.json needed!
            bg_video_path=v28_proj / "_official" / "bg_loop.mp4",
            tts_path=v28_proj / "00_素材" / "tts_voice.wav",
            out_path=v28_proj / "05_成品" / "v28_成片.mp4",
            project_dir=v28_proj,
            anim="normal",
            resolution="1080x1920",
            dry_run=True,
        )
        assert v28_render_res["dual_style_passes"] == 2 and len(v28_render_res["vn_render_cmds"]) == 2
        assert "--anim" not in v28_render_res["vn_render_cmds"][0], v28_render_res["vn_render_cmds"]
        assert v28_render_res["width"] == 1080 and v28_render_res["height"] == 1920

        v28_pp_cmd = build_loop_ffmpeg_cmd("bg.mp4", "loop.mp4", 20.0, width=1080, height=1920, seamless_mode="pingpong")
        assert "-filter_complex" in v28_pp_cmd and any("reverse" in tok for tok in v28_pp_cmd)

        # A1-A11 + v2.3.0 smoke checks
        # A1: discover_clips deduplicates zip entries vs loose files with same basename
        from kb_assemble import _select_clean_fps, discover_clips
        a1_in = td / "a1_dedup"
        a1_in.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(a1_in / "batch.zip", "w") as zf:
            zf.writestr("clip_01.mp4", b"zip-1")
            zf.writestr("clip_02.mp4", b"zip-2")
        (a1_in / "clip_01.mp4").write_bytes(b"loose-dup-1")
        (a1_in / "clip_03.mp4").write_bytes(b"loose-3")
        a1_stats: dict = {}
        a1_items = discover_clips(a1_in, extract_root=td / "a1_ext", stats=a1_stats)
        assert a1_stats["dedup_count"] == 1 and len(a1_items) == 3, (a1_stats, a1_items)
        c1_entries = [it for it in a1_items if it["filename"] == "clip_01.mp4"]
        assert len(c1_entries) == 1 and c1_entries[0]["is_zip"] is True

        # A2: _select_clean_fps prefers avg_frame_rate (never inflated 240/1 r_frame_rate)
        assert _select_clean_fps({"avg_frame_rate": "24/1", "r_frame_rate": "240/1"}) == 24.0
        assert _select_clean_fps({"avg_frame_rate": "0/0", "r_frame_rate": "240/1"}, frames=48, dur=2.0) == 24.0

        # A4/A5/A6/A7/A8: compose_final setpts=N/fps/TB, AST check, --segment parser
        from compose_final import _slice_master_for_segment, parse_segment_arg
        fg_24 = build_pass1_filtergraph(
            zoom_expr="1.0000", contrast_expr="1.0", brightness_expr="0.0",
            px=0.5, py_img=0.36, audio_fg=w8_afg, fps=24.0,
        )
        assert "[0:v]setpts=N/24.000000/TB," in fg_24, fg_24
        assert parse_segment_arg("0:20", max_dur_sec=45.0) == (0.0, 20.0)
        seg_sliced = _slice_master_for_segment(w8_master, 3.5, 10.0, 105, 300, 30.0)
        assert seg_sliced["total_frames"] == 195 and len(seg_sliced["cues"]) == 1
        cf_tree = ast.parse((scripts_dir / "compose_final.py").read_text(encoding="utf-8"))
        cf_ast_ok = False
        for node in ast.walk(cf_tree):
            if isinstance(node, ast.FunctionDef) and node.name == "_build_p1_cmd":
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Return) and isinstance(sub.value, ast.List):
                        lits = [e.value for e in sub.value.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
                        has_pre = any(lits[i] == "-preset" and lits[i + 1] == "veryfast" for i in range(len(lits) - 1))
                        has_crf = any(lits[i] == "-crf" and lits[i + 1] == "18" for i in range(len(lits) - 1))
                        has_fps_mode = any(isinstance(e, ast.Starred) and isinstance(e.value, ast.Name) and e.value.id == "fps_mode_args" for e in sub.value.elts)
                        if has_pre and has_crf and has_fps_mode:
                            cf_ast_ok = True
        assert cf_ast_ok, "compose_final._build_p1_cmd missing -preset veryfast / -crf 18 / *fps_mode_args"

        # A9: render_subs.compute_keeps_total_frames matches make_fcp7_xml.build total_f
        from make_fcp7_xml import build as build_fcp7_xml
        from render_subs import compute_keeps_total_frames
        a9_keeps = {"fps": 30, "media_name": "a9.mp4", "keeps": [[i * 1.017, i * 1.017 + 0.517] for i in range(15)]}
        _, a9_xml_frames = build_fcp7_xml(a9_keeps)
        a9_rs_frames = compute_keeps_total_frames(a9_keeps, 30)
        assert a9_rs_frames == a9_xml_frames, f"A9 frame drift: render_subs={a9_rs_frames} != xml={a9_xml_frames}"

        # A10: b6_merge keeps explicit o_code+bg_id or force_keep cards with warning, drops non-explicit
        a10_b = td / "a10_b"
        shutil.copytree(b_dir, a10_b)
        a10_cards_explicit = [
            {"card_id": "sc_01", "cue_start": 1, "cue_end": 1, "start_sec": 0.0, "end_sec": 4.0, "mode": "Muse_B_静态卡", "o_code": "O-250", "bg_id": "#23", "reference": "创1:1", "verse_text": "T1"},
            {"card_id": "sc_02", "cue_start": 3, "cue_end": 3, "start_sec": 20.0, "end_sec": 22.0, "mode": "Muse_B_静态卡", "o_code": "O-045", "bg_id": "#12", "reference": "诗23:1", "verse_text": "T2"},
        ]
        (a10_b / "b4_scripture.json").write_text(json.dumps({
            "video_id": "smoke", "srt_sha256": sha, "duration_mode": "auto_by_verse_length",
            "cards": a10_cards_explicit,
        }, ensure_ascii=False), encoding="utf-8")
        a10_m_exp = merge_b_outputs(lock_dir, a10_b, root / "rules", td / "a10_out_exp")
        assert len(a10_m_exp["scripture_cards"]) == 2
        assert len(a10_m_exp["warnings"]) == 1
        assert any(d.get("type") == "scripture_warning" for d in a10_m_exp["dropped_items"])

        a10_cards_nonexp = [
            a10_cards_explicit[0],
            {"card_id": "sc_02", "cue_start": 3, "cue_end": 3, "start_sec": 20.0, "end_sec": 22.0, "mode": "Muse_B_静态卡", "o_code": "", "bg_id": "", "reference": "诗23:1", "verse_text": "T2"},
        ]
        (a10_b / "b4_scripture.json").write_text(json.dumps({
            "video_id": "smoke", "srt_sha256": sha, "duration_mode": "auto_by_verse_length",
            "cards": a10_cards_nonexp,
        }, ensure_ascii=False), encoding="utf-8")
        a10_m_drop = merge_b_outputs(lock_dir, a10_b, root / "rules", td / "a10_out_drop")
        assert len(a10_m_drop["scripture_cards"]) == 1
        assert any(d.get("type") == "scripture" for d in a10_m_drop["dropped_items"])

        # A11: make_title_png.py lazy-PIL --help (+ PNG render when PIL installed)
        a11_probe = (
            "import sys; sys.modules['PIL']=None; sys.modules['PIL.Image']=None; sys.modules['PIL.ImageDraw']=None; "
            f"sys.path.insert(0, r'{scripts_dir}'); import make_title_png as mtp; "
            "rc=0\n"
            "try:\n  mtp.main(['--help'])\n"
            "except SystemExit as ex:\n  rc=int(ex.code or 0)\n"
            "assert rc==0; print('TITLE_LAZY_PIL_OK')"
        )
        a11_lp = subprocess.run([sys.executable, "-X", "utf8", "-c", a11_probe], cwd=str(root), capture_output=True, text=True, encoding="utf-8", check=True)
        assert "TITLE_LAZY_PIL_OK" in a11_lp.stdout
        if pil_loaded:
            from PIL import Image as _PILImage
            import make_title_png as mtp
            a11_png = td / "a11_title.png"
            a11_res = mtp.render_title_png(
                text="ဘုရားသခင် နားညောင်းတော်မူ၏",
                subtitle="ဆာလံ ၂၃:၄",
                out_png=a11_png,
                wf_root=root,
            )
            assert a11_res["ok"] and a11_png.is_file() and a11_png.stat().st_size > 1000
            with _PILImage.open(a11_png) as _im:
                assert _im.size == (1080, 1920) and _im.mode == "RGBA" and _im.getpixel((0, 0))[3] == 0 and _im.getbbox() is not None

        # v2.3.1 BurmaSub dual-track text & acoustic alignment stdlib-only checks
        bta_probe = (
            "import sys; "
            "sys.modules['numpy']=None; sys.modules['onnxruntime']=None; "
            f"sys.path.insert(0, r'{scripts_dir}'); "
            "import burmese_text_align as bta, burmese_align as ba; "
            "assert len(ba.MODEL_MANIFEST) == 3; "
            "assert callable(ba.forced_align_ctc) and callable(ba.refine_cue_boundaries); "
            "print('ALIGN_STDLIB_IMPORT_OK')"
        )
        bta_lp = subprocess.run([sys.executable, "-X", "utf8", "-c", bta_probe], cwd=str(root), capture_output=True, text=True, encoding="utf-8", check=True)
        assert "ALIGN_STDLIB_IMPORT_OK" in bta_lp.stdout

        from burmese_text_align import (
            count_burmese_syllables,
            normalize_spreadsheet_cell_quotes,
            uroman_myanmar,
        )
        from burmese_align import (
            MODEL_MANIFEST,
            forced_align_ctc,
            refine_cue_boundaries,
        )
        assert normalize_spreadsheet_cell_quotes('"line1\nline2"') == "line1\nline2"
        assert normalize_spreadsheet_cell_quotes('"""line1\nline2"""') == "line1\nline2"
        assert normalize_spreadsheet_cell_quotes('"အာမင်"') == '"အာမင်"'
        assert uroman_myanmar("နှင့်") == "nhang"
        assert uroman_myanmar("ဘုရားသခင်") == "bhuraasakhang"
        assert count_burmese_syllables("မင်္ဂလာပါ") == 4
        assert len(MODEL_MANIFEST) == 3 and {m["relative_path"] for m in MODEL_MANIFEST} == {
            "mms-fa/model_int8.onnx",
            "mms-fa/vocab.json",
            "silero-vad/model.onnx",
        }
        assert callable(forced_align_ctc)
        if importlib.util.find_spec("numpy") is not None:
            import numpy as _np
            _ctc_lp = _np.full((6, 3), -4.0, dtype=_np.float32)
            _ctc_lp[0:3, 1] = -0.1
            _ctc_lp[3:6, 2] = -0.1
            _ctc_aln = forced_align_ctc(_ctc_lp, [1, 2], blank_id=0)
            assert len(_ctc_aln.path) == 6 and int(_ctc_aln.path[0]) == 1 and int(_ctc_aln.path[-1]) == 2
        _ref_rms = [{"time_ms": i * 20, "rms_linear": 0.08 if (15 <= i <= 45 or 65 <= i <= 95) else 0.002} for i in range(110)]
        _ref_res = refine_cue_boundaries(
            [
                {"index": 1, "display_text": "မင်္ဂလာပါ", "raw_start_ms": 340, "raw_end_ms": 900, "score": -0.3},
                {"index": 2, "display_text": "အာမင်", "raw_start_ms": 1340, "raw_end_ms": 1880, "score": -0.3},
            ],
            _ref_rms,
            2200,
        )
        assert _ref_res["qa_summary"]["total_cues"] == 2
        assert _ref_res["cues"][0]["end_ms"] < _ref_res["cues"][1]["start_ms"]

        # v2.4.0 A0 denoise & Burmese ASR check AST stdlib-only + CLI --help + smoke checks
        allowed_top_mods = set(getattr(sys, "stdlib_module_names", ())) | set(sys.builtin_module_names) | set(STDLIB_MODULES) | {"__future__"}
        for v240_script in ("a0_denoise_check.py", "burmese_asr_check.py"):
            v240_fp = scripts_dir / v240_script
            assert v240_fp.is_file(), f"Missing {v240_fp}"
            v240_tree = ast.parse(v240_fp.read_text(encoding="utf-8"), filename=str(v240_fp))
            for top_node in v240_tree.body:
                if isinstance(top_node, ast.Import):
                    for alias in top_node.names:
                        mod_root = alias.name.split(".")[0]
                        assert mod_root in allowed_top_mods, f"{v240_script} non-stdlib top-level import: {alias.name}"
                elif isinstance(top_node, ast.ImportFrom) and top_node.module:
                    mod_root = top_node.module.split(".")[0]
                    assert mod_root in allowed_top_mods, f"{v240_script} non-stdlib top-level from-import: {top_node.module}"
            v240_hp = subprocess.run(
                [sys.executable, "-X", "utf8", str(v240_fp), "--help"],
                cwd=str(root),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            assert v240_hp.returncode == 0 and "usage:" in v240_hp.stdout.lower(), (
                f"{v240_script} --help failed ({v240_hp.returncode}): {v240_hp.stderr}"
            )

        v240_probe = (
            "import sys; "
            "sys.modules['numpy']=None; sys.modules['onnxruntime']=None; "
            f"sys.path.insert(0, r'{scripts_dir}'); "
            "import a0_denoise_check as a0c, burmese_asr_check as bac; "
            "assert callable(a0c.main) and callable(bac.verify_script_against_audio); "
            "print('V240_STDLIB_IMPORT_OK')"
        )
        v240_lp = subprocess.run([sys.executable, "-X", "utf8", "-c", v240_probe], cwd=str(root), capture_output=True, text=True, encoding="utf-8", check=True)
        assert "V240_STDLIB_IMPORT_OK" in v240_lp.stdout
        assert (root / "docs" / "Adobe-Podcast-Enhance降噪流程.md").is_file(), "Missing docs/Adobe-Podcast-Enhance降噪流程.md"

        # v2.5.0 W6 koubo breath-cutting & W9 b_agent_brief.md smoke checks
        from kb_assemble import BREATH_CUT_VERSION, plan_breath_cuts
        from make_b_table_template import make_b_table_template
        assert BREATH_CUT_VERSION == "2.5.0" and callable(plan_breath_cuts)
        v250_b_dir = td / "v250_b_brief"
        make_b_table_template(lock_dir, v250_b_dir, video_id="v250_smoke")
        assert (v250_b_dir / "b_agent_brief.md").is_file(), "Missing 04_B语义/b_agent_brief.md"

        # v2.5.1 <prefix>_SC-01.mp4 anti-collision & S-633 locked-mode box/palette preservation smoke checks
        import run_stage_c as _rsc
        v251_c_empty = td / "v251_c_empty"
        v251_c_empty.mkdir(parents=True, exist_ok=True)
        assert _rsc._resolve_scripture_card_map(
            {"cards": [{"card_id": "SC-01"}, {"card_id": "SC-02"}]},
            v251_c_empty,
            {},
            prefix="视频28",
        ) == {"SC-01": "视频28_SC-01.mp4", "SC-02": "视频28_SC-02.mp4"}

        v251_master = copy.deepcopy(master)
        v251_master["scripture_cards"] = [dict(v251_master["scripture_cards"][0], card_id="SC-01")]
        v251_master_p = td / "v251_master.json"
        v251_master_p.write_text(json.dumps(v251_master, ensure_ascii=False), encoding="utf-8")
        v251_tree, _ = build_multitrack(
            {"fps": 30, "keeps": [[0.0, 22.0]]},
            v251_master,
            {
                "prefix": "视频28",
                "sequence_name": "视频28_7Track",
                "media_name": "视频28_roughcut.mp4",
                "subs_green_name": "视频28_subs_green.mp4",
                "bgm_name": "温暖陪伴 (Warm Companion).mp3",
            },
            media_dir=r"C:\FixedMedia\v28",
            sfx_catalog_path=cat_dir / "sfx_catalog.json",
        )
        v251_xml_p = td / "v251_prefixed.xml"
        v251_tree.write(v251_xml_p, encoding="utf-8", xml_declaration=True)
        assert "视频28_SC-01.mp4" in v251_xml_p.read_text(encoding="utf-8")
        ok_v251_xml, errs_v251_xml, _ = verify_xml(v251_xml_p, v251_master_p, lock_dir, allow_placeholder=False)
        assert ok_v251_xml, errs_v251_xml
        v251_bare_xml_p = td / "v251_bare_sc.xml"
        v251_bare_xml_p.write_text(
            v251_xml_p.read_text(encoding="utf-8").replace("视频28_SC-01.mp4", "SC-01.mp4"),
            encoding="utf-8",
        )
        ok_v251_bare, errs_v251_bare, _ = verify_xml(v251_bare_xml_p, v251_master_p, lock_dir, allow_placeholder=False)
        assert (not ok_v251_bare) and any("SC_PREFIX_REQUIRED" in e for e in errs_v251_bare), errs_v251_bare

        assert (re_dir / "r2" / "json" / "S-633.json").is_file(), "Missing render_engine/r2/json/S-633.json"
        if shutil.which("node"):
            v251_vn_url = (re_dir / "vn_sub_render.mjs").resolve().as_uri()
            v251_lk_url = (re_dir / "vk-burmese-lock.js").resolve().as_uri()
            v251_probe = (
                f"Promise.all([import({json.dumps(v251_vn_url)}), import({json.dumps(v251_lk_url)})]).then(async ([vn, lk]) => {{"
                " const r = await vn.resolveStyleItem('S-633', { offline: true }, {}, async () => { throw new Error('offline'); });"
                " const raw = r.item?.style?.raw_style_params || {};"
                " const locked = lk.neutralizeStyleForLockedCues(raw, {});"
                " if (!locked.use_box || locked.box_brush_style !== 'torn_cream_paper' || locked.color_text !== '#D91627' || locked.color_high !== '#7C3AED' || !locked.karaoke_highlight || locked.fontsize !== 88 || locked.pos_y !== 0.72 || locked.wrap_lines !== 1 || locked.auto_wrap !== false || locked.global_mask_enabled !== false) {"
                "   console.error('S633_MISMATCH', JSON.stringify(locked)); process.exit(2);"
                " }"
                " console.log('S633_LOCKED_PRESERVED_OK');"
                "}).catch(e => { console.error(e); process.exit(1); });"
            )
            v251_np = subprocess.run(["node", "-e", v251_probe], cwd=str(root), capture_output=True, text=True, encoding="utf-8")
            assert v251_np.returncode == 0 and "S633_LOCKED_PRESERVED_OK" in v251_np.stdout, f"S-633 locked preservation check failed: {v251_np.stdout}\n{v251_np.stderr}"

        rc_s633_p = td / "render_cues_s633.json"
        rc_s633_p.write_text(json.dumps({
            "code": "S-633",
            "base_code": "S-633",
            "style_has_box": True,
            "mode": "locked",
            "pos_y": 0.72,
            "use_box": True,
            "visual_tofu_count": 0,
            "count": len(manifest["cues"]),
            "cues": [
                {"index": c["index"], "start": c["start_sec"], "end": c["end_sec"], "text": c["text"]}
                for c in manifest["cues"]
            ],
        }, ensure_ascii=False), encoding="utf-8")
        ok_s633_rc, errs_s633_rc, _ = verify_render_cues(rc_s633_p, lock_dir / "SRT_LOCKED.sha256")
        assert ok_s633_rc, errs_s633_rc

        rc_s889_box_p = td / "render_cues_s889_box.json"
        rc_s889_box_p.write_text(json.dumps({
            "code": "S-889",
            "base_code": "S-889",
            "style_has_box": False,
            "mode": "locked",
            "pos_y": 0.72,
            "use_box": True,
            "visual_tofu_count": 0,
            "count": len(manifest["cues"]),
            "cues": [
                {"index": c["index"], "start": c["start_sec"], "end": c["end_sec"], "text": c["text"]}
                for c in manifest["cues"]
            ],
        }, ensure_ascii=False), encoding="utf-8")
        ok_s889_box, errs_s889_box, _ = verify_render_cues(rc_s889_box_p, lock_dir / "SRT_LOCKED.sha256")
        assert not ok_s889_box and errs_s889_box

        v251_b_dir = td / "v251_b_s633"
        make_b_table_template(lock_dir, v251_b_dir, video_id="v251_smoke", main_s_code="S-633")
        v251_meta_obj = json.loads((v251_b_dir / "b_meta.json").read_text(encoding="utf-8"))
        assert v251_meta_obj.get("style", {}).get("main_s_code") == "S-633", v251_meta_obj
        assert "S-633" in (v251_b_dir / "b_agent_brief.md").read_text(encoding="utf-8")

        # K-001 combo pack semantic brief & mixed cue build smoke check
        combo_b_dir = td / "combo_k001_b"
        make_b_table_template(lock_dir, combo_b_dir, video_id="combo_smoke", main_s_code="K-001")
        combo_brief = (combo_b_dir / "b_agent_brief.md").read_text(encoding="utf-8")
        assert "组合字幕套装语义指南 (`K-001`" in combo_brief and "S-1091" in combo_brief
        combo_tsv_rows = list(csv.reader(open(combo_b_dir / "b_table.tsv", "r", encoding="utf-8"), delimiter="\t"))
        assert combo_tsv_rows[1][6] == "S-1091", combo_tsv_rows[1]
        combo_tsv_rows[1][2] = "开场钩子"
        combo_tsv_rows[1][3] = "钩子"
        combo_tsv_rows[1][6] = "S-1087"
        for rr in combo_tsv_rows[2:]:
            rr[2] = "讲解阐释"
            rr[3] = "普通"
        with open(combo_b_dir / "b_table.tsv", "w", encoding="utf-8", newline="") as cfh:
            csv.writer(cfh, delimiter="\t", lineterminator="\n").writerows(combo_tsv_rows)
        combo_meta_obj = json.loads((combo_b_dir / "b_meta.json").read_text(encoding="utf-8"))
        combo_meta_obj["structure_advice"] = {
            "hook_strength": "ok", "cta_completeness": "ok",
            "scripture_timing": "ok", "pacing_review": "ok", "suggestions": [],
        }
        combo_meta_obj["bgm"] = {
            "track_path": "粉色/温暖.mp3", "mood": "温暖",
            "relative_db": -10, "duck_note": "ok", "banned_checked": True,
        }
        (combo_b_dir / "b_meta.json").write_text(json.dumps(combo_meta_obj, ensure_ascii=False, indent=2), encoding="utf-8")
        combo_written = build_b_from_table(lock_dir, combo_b_dir)
        combo_b2 = json.loads(combo_written["b2_style.json"].read_text(encoding="utf-8"))
        assert combo_b2["main_s_code"] == "K-001"
        assert combo_b2["combo_pack"]["id"] == "K-001"
        assert combo_b2["cues"][0]["s_code"] == "S-1087"
        assert combo_b2["cues"][1]["s_code"] == "S-1091"

        # v2.5.2 cross-OS LF rules/*.json export smoke check (zero CRLF & byte-identical with rules/)
        from sheet_to_rules import export_rules
        v252_rules_dir = td / "v252_rules_lf"
        export_rules(xlsx_path, v252_rules_dir)
        v252_exported = sorted(v252_rules_dir.glob("*.json"))
        assert len(v252_exported) == len(expected_rules), [p.name for p in v252_exported]
        for p in v252_exported:
            rb = p.read_bytes()
            assert b"\r\n" not in rb, f"CRLF found in exported rule {p.name}"
            assert rb == (root / "rules" / p.name).read_bytes(), f"Byte drift in exported rule {p.name}"

    pil_note = " + 1 PIL module" if pil_loaded else " (PIL fallback syntax-checked)"
    print(f"SELFTEST PASS (v{ver_str}): {len(py_files)} scripts ({len(STDLIB_MODULES)} stdlib imported{pil_note}), 23 xlsx sheets, rules/schemas/templates/catalogs/render_engine valid, stage_timer + P0+E1-E9+W9+W10+W11+W12+S6+A1-A11+v2.3.1+v2.4.0+v2.5.0+v2.5.1+v2.5.2 smoke tests OK")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="自动剪辑工作流全量自检（版本基线 SHA-256 + 语法/规则/工作表 + 冒烟测试）")
    ap.add_argument("--root", default=str(DEFAULT_ROOT), help="工作流根目录 (默认自动探测)")
    args = ap.parse_args()
    return run_selftest(Path(args.root))


if __name__ == "__main__":
    raise SystemExit(main())
