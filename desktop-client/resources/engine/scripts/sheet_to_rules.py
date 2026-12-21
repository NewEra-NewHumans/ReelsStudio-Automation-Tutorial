#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Export rules/*.json from 自动剪辑工作流_表技一体工作表.xlsx (23 sheets, stdlib only)."""
import argparse
import json
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def read_shared_strings(zf: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in zf.namelist():
        return []
    root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
    return ["".join(t.text or "" for t in si.findall(".//m:t", NS)) for si in root.findall("m:si", NS)]


def _col_letters_to_idx(cell_ref: str) -> int:
    letters = "".join(ch for ch in str(cell_ref) if ch.isalpha()).upper()
    if not letters:
        return -1
    idx = 0
    for ch in letters:
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


def read_sheet_rows(zf: zipfile.ZipFile, target_path: str, sst: list[str]) -> list[list[str]]:
    xml_path = target_path if target_path.startswith("xl/") else f"xl/{target_path}"
    root = ET.fromstring(zf.read(xml_path))
    rows = []
    for row_el in root.findall(".//m:sheetData/m:row", NS):
        cells_map: dict[int, str] = {}
        next_col = 0
        for c_el in row_el.findall("m:c", NS):
            ref = c_el.attrib.get("r", "")
            col_i = _col_letters_to_idx(ref) if ref else next_col
            if col_i < 0:
                col_i = next_col
            next_col = col_i + 1
            t_attr = c_el.attrib.get("t", "")
            if t_attr == "inlineStr":
                txt = "".join(t.text or "" for t in c_el.findall(".//m:t", NS))
            elif t_attr == "s":
                v = c_el.findtext("m:v", default="", namespaces=NS)
                txt = sst[int(v)] if v.isdigit() and int(v) < len(sst) else v
            else:
                txt = c_el.findtext("m:v", default="", namespaces=NS)
            cells_map[col_i] = txt
        if cells_map and any(x.strip() for x in cells_map.values()):
            max_c = max(cells_map)
            rows.append([cells_map.get(ci, "") for ci in range(max_c + 1)])
    return rows


def load_workbook_sheets(xlsx_path: Path) -> dict[str, list[list[str]]]:
    with zipfile.ZipFile(xlsx_path, "r") as zf:
        sst = read_shared_strings(zf)
        wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
        rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        rel_map = {r.attrib["Id"]: r.attrib["Target"] for r in rels_root}
        sheets = {}
        for sh in wb_root.findall(".//m:sheets/m:sheet", NS):
            name = sh.attrib["name"]
            rid = next((v for k, v in sh.attrib.items() if k.endswith("}id") or k == "r:id"), None)
            if rid and rid in rel_map:
                sheets[name] = read_sheet_rows(zf, rel_map[rid], sst)
        return sheets


def coerce_val(val: str):
    v = val.strip()
    if v.lower() == "true":
        return True
    if v.lower() == "false":
        return False
    if v.lstrip("-").isdigit():
        return int(v)
    try:
        return float(v)
    except ValueError:
        return v


def _write_utf8_lf(path: Path, text: str) -> None:
    path.write_bytes(text.replace("\r\n", "\n").encode("utf-8"))


def export_rules(xlsx_path: Path, rules_dir: Path) -> dict:
    sheets = load_workbook_sheets(xlsx_path)
    rules_dir.mkdir(parents=True, exist_ok=True)

    # 1. 段落策略矩阵
    s_matrix = sheets.get("03_规则_段落策略矩阵", [])
    if len(s_matrix) < 2:
        raise ValueError("Missing or empty sheet: 03_规则_段落策略矩阵")
    headers = s_matrix[0]
    matrix = {}
    for row in s_matrix[1:]:
        row_dict = {headers[i]: row[i] if i < len(row) else "" for i in range(len(headers))}
        sec_type = row_dict["段落类型"].strip()
        if sec_type:
            matrix[sec_type] = {
                "fx_density": row_dict.get("特效密度", ""),
                "sfx_policy": row_dict.get("音效", ""),
                "scripture_policy": row_dict.get("经文卡", ""),
                "bgm_mood": row_dict.get("BGM情绪", ""),
                "keyword_policy": row_dict.get("重点字", ""),
            }
    _write_utf8_lf(
        rules_dir / "段落策略矩阵.json",
        json.dumps({"source": xlsx_path.name, "sections": matrix}, ensure_ascii=False, indent=2),
    )

    # 2. 密度规则
    s_density = sheets.get("04_规则_密度与冲突", [])
    if len(s_density) < 2:
        raise ValueError("Missing or empty sheet: 04_规则_密度与冲突")
    density = {}
    for row in s_density[1:]:
        if len(row) >= 2 and row[0].strip():
            k = row[0].strip()
            v = coerce_val(row[1])
            density[k] = [p.strip() for p in v.split(">") if p.strip()] if (k == "priority_order" and isinstance(v, str)) else v
    _write_utf8_lf(
        rules_dir / "密度规则.json",
        json.dumps({"source": xlsx_path.name, "rules": density}, ensure_ascii=False, indent=2),
    )

    # 3. 轨道规范
    s_tracks = sheets.get("05_规则_轨道规范", [])
    if len(s_tracks) < 2:
        raise ValueError("Missing or empty sheet: 05_规则_轨道规范")
    tracks = [
        {
            "track": row[0].strip(),
            "type": row[1].strip() if len(row) > 1 else "",
            "role": row[2].strip() if len(row) > 2 else "",
            "spec": row[3].strip() if len(row) > 3 else "",
            "rule": row[4].strip() if len(row) > 4 else "",
        }
        for row in s_tracks[1:] if row and row[0].strip()
    ]
    for tr in tracks:
        if tr["track"] == "V4":
            tr["role"] = "AI 水印透明PNG（已永久取消顶部标题）"
            tr["spec"] = "原生分辨率, 透明底png（可选 ai_watermark_my.png，严禁 title.png）"
            tr["rule"] = "顶部标题已永久取消（title_png_duration_sec=0）；V4 保持空轨或仅放右下角缅语 AI 水印（0..total_f）"
    _write_utf8_lf(
        rules_dir / "轨道规范.json",
        json.dumps(
            {
                "source": xlsx_path.name,
                "width": 1080,
                "height": 1920,
                "fps": 30,
                "start_tc": "00:00:00:00",
                "title_png_duration_sec": 0,
                "tracks": tracks,
            },
            ensure_ascii=False,
            indent=2,
        ),
    )

    # 4. 绿幕规范
    _write_utf8_lf(
        rules_dir / "绿幕规范.json",
        json.dumps(
            {
                "source": xlsx_path.name,
                "enabled": True,
                "bg_hex": "#00FF00",
                "track": "V2",
                "keying_note": "导入达芬奇后对 V2 绿背字幕轨加一次 3D Keyer 抠像；不考虑字幕颜色撞绿幕问题。",
                "cut_on_scripture_card": True,
            },
            ensure_ascii=False,
            indent=2,
        ),
    )

    # 5. 人脸坐标与运镜规范.json
    _write_utf8_lf(
        rules_dir / "人脸坐标与运镜规范.json",
        json.dumps(
            {
                "source": xlsx_path.name,
                "coordinate_system": "Fusion_BottomLeft (Y_fusion = 1.0 - Y_image_top_down)",
                "x_blind_default": 0.50,
                "y_blind_default": 0.85,
                "y_core_range": [0.78, 0.88],
                "y_max_limit": 0.90,
                "low_pivot_guardrail": 0.45,
                "require_two_sided_frame_bounds": True,
                "templates_dir": "templates/rhythm_fx",
                "default_template_id": "R-001",
            },
            ensure_ascii=False,
            indent=2,
        ),
    )

    # 6. 素材来源.json
    _write_utf8_lf(
        rules_dir / "素材来源.json",
        json.dumps(
            {
                "source": xlsx_path.name,
                "render_engine_dir": "render_engine",
                "assets_catalog_dir": "assets_catalog",
                "drive_music_folder_id": "1Aj1NPzhnAhTTqL7Xw_nO8hho1urj1abV",
                "drive_muse_assets_folder_id": "1C8vkVfxtKI1Un-VvbNBxG0QzFF4YBCCS",
                "forbid_placeholder_delivery": True,
            },
            ensure_ascii=False,
            indent=2,
        ),
    )

    return {"sheets": len(sheets), "sections": len(matrix), "density_keys": len(density), "tracks": len(tracks)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Export rules/*.json from workbook .xlsx")
    ap.add_argument(
        "xlsx",
        nargs="?",
        default=str(Path(__file__).resolve().parent.parent / "自动剪辑工作流_表技一体工作表.xlsx"),
    )
    ap.add_argument(
        "rules_dir",
        nargs="?",
        default=str(Path(__file__).resolve().parent.parent / "rules"),
    )
    args = ap.parse_args(argv)
    stats = export_rules(Path(args.xlsx), Path(args.rules_dir))
    print(f"RULES_EXPORT_PASS: {stats}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
