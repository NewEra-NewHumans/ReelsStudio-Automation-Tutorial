#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Shared resolver for extensible K-* combo subtitle packs."""
from __future__ import annotations

import json
import re
import urllib.parse
import os
import urllib.request
from functools import lru_cache
from pathlib import Path

ROOT_WF = Path(__file__).resolve().parent.parent
COMBO_CATALOG_PATH = ROOT_WF / "assets_catalog" / "combo_packs.json"

COMBO_CODE_RE = re.compile(r"^K-[0-9]+$", re.IGNORECASE)
S_OR_COMBO_CODE_RE = re.compile(r"^(?:S-[0-9]+|K-[0-9]+|C-[A-Z0-9-]+)$")


def is_combo_code(raw: str | None) -> bool:
    clean = str(raw or "").strip().upper()
    if not clean:
        return False
    if COMBO_CODE_RE.match(clean):
        return True
    return clean in ("AUTO-PACK", "AUTOPACK", "自动包装字幕")


@lru_cache(maxsize=2)
def _load_local_combo_catalog(path_str: str = str(COMBO_CATALOG_PATH)) -> dict[str, dict]:
    p = Path(path_str)
    if not p.is_file():
        return {}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    packs = raw.get("packs") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
    index: dict[str, dict] = {}
    for pack in packs or []:
        if not isinstance(pack, dict):
            continue
        pid = str(pack.get("id") or "").strip().upper()
        if not pid:
            continue
        index[pid] = pack
        for alias in pack.get("aliases") or []:
            ac = str(alias or "").strip().upper()
            if ac:
                index[ac] = pack
    return index


def resolve_combo_pack(
    code: str | None,
    *,
    base_url: str = "",
    offline: bool = True,
) -> dict | None:
    clean = str(code or "").strip().upper()
    if not clean:
        return None
    local = _load_local_combo_catalog()
    if clean in local:
        return local[clean]
    if (os.environ.get("REELS_OFFLINE") or "") in ("1", "true", "yes"):
        offline = True  # v0.2.0 离线守卫：云端素材包查询停用
    if COMBO_CODE_RE.match(clean) and (not offline) and base_url:
        try:
            url = f"{base_url.rstrip('/')}/api/v1/items/{urllib.parse.quote(clean)}"
            req = urllib.request.Request(url, headers={"User-Agent": "reels-workflow-combo/1.0"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            item = data.get("item") if isinstance(data.get("item"), dict) else data
            if isinstance(item, dict) and item.get("member_ids"):
                return item
        except Exception:
            pass
    return None


def resolve_effective_default_s_code(main_s_code: str, fallback: str = "S-889") -> str:
    clean = str(main_s_code or "").strip().upper()
    pack = resolve_combo_pack(clean)
    if pack:
        return str(pack.get("default_member_id") or fallback).strip()
    return str(main_s_code or fallback).strip()


def normalize_cue_s_code(
    raw_cue_code: str | None,
    *,
    main_s_code: str,
    lang_def_s: str = "S-889",
    upgrade_template_default_rows: bool = False,
) -> str:
    raw = str(raw_cue_code or "").strip()
    pack = resolve_combo_pack(main_s_code)
    if pack:
        default_member = str(pack.get("default_member_id") or "").strip()
        if not raw or raw.upper() == str(pack.get("id") or "").upper() or raw in ("S-889", lang_def_s):
            return default_member
        return raw
    if not raw or (upgrade_template_default_rows and raw in ("S-889", lang_def_s)):
        return main_s_code
    return raw


def format_combo_brief_section(pack: dict) -> list[str]:
    pid = str(pack.get("id") or "").strip()
    name = str(pack.get("name") or pid).strip()
    def_id = str(pack.get("default_member_id") or "").strip()
    members = [str(m).strip() for m in (pack.get("member_ids") or []) if str(m).strip()]
    spec = pack.get("spec") if isinstance(pack.get("spec"), dict) else {}
    overview = str(spec.get("overview") or "").strip()
    sel_order = str(spec.get("selection_order") or "").strip()
    styles = spec.get("styles") if isinstance(spec.get("styles"), list) else []

    lines = [
        f"## 组合字幕套装语义指南 (`{pid}` · {name})",
        f"- **主样式留空默认成员**: `{def_id}`（允许填入 TSV `S编号` 列的成员集合：`{', '.join(members)}`；`b_meta.json style.main_s_code` 必须保持 `{pid}` 勿改！）。",
    ]
    if overview:
        lines.append(f"- **总纲与占比**：{overview}")
    if sel_order:
        lines.append(f"- **逐句语义选择顺序**：{sel_order}")
    for st in styles:
        sid = str(st.get("id") or "").strip()
        sname = str(st.get("name") or "").strip()
        pct = st.get("percent")
        when = str(st.get("when") or "").strip()
        hints = "、".join(st.get("section_hints") or [])
        avoid = str(st.get("avoid") or "").strip()
        pct_lbl = f" ({pct}%)" if pct is not None else ""
        hint_lbl = f" [常见段落: {hints}]" if hints else ""
        avoid_lbl = f" | 避坑: {avoid}" if avoid else ""
        lines.append(f"  - `{sid}` **{sname}**{pct_lbl}{hint_lbl}: {when}{avoid_lbl}")
    return lines
