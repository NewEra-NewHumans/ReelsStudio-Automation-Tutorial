#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Reels Studio v5.0 — Burmese Subtitle & Five-Library CLI Tool (vn_sub_cli.py)
- Default service URL: https://mmreels-studio.mmreels-studio.workers.dev
- Subcommands:
  1) render      : Render subtitles (S-*), overlays (O-*), or adjustment codes (C-XXXXXXXX) onto video via Node.js + @napi-rs/canvas
  2) fetch       : Download transparent WebM element assets (E-*)
  3) muse-bundle : Resolve multi-library configuration bundle (P-* / M-* / R-* / S-* / O-* / E-*)
"""
import argparse
import csv
import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_BASE_URL = "https://mmreels-studio.mmreels-studio.workers.dev"
TL_BASE_URL = "https://tl-subtitle-cloud.wheeler2026.workers.dev"
LATIN_STUDIO_LANGS = {"tl", "vi", "en", "es", "pt", "fr"}
PENDING_STUDIO_LANGS = {"ne", "km", "lo", "hi"}
CACHE_ROOT = Path.home() / ".cache" / "mm-subtitle-cloud"
LEGACY_CACHE_ROOT = Path.home() / ".cache" / "vn-subtitle-cloud"
HERE_DIR = Path(__file__).resolve().parent


def normalize_lang_code(raw_lang: str | None = "") -> str:
    s = str(raw_lang or "").strip().lower()
    if not s or s in ("my", "my-mm", "burmese"):
        return "my"
    if s in ("tl", "fil", "tl-ph", "fil-ph", "tagalog", "filipino"):
        return "tl"
    if s in ("vi", "vi-vn", "vietnamese"):
        return "vi"
    if s in ("en", "en-us", "en-gb", "english"):
        return "en"
    if s in ("es", "es-es", "es-mx", "spanish"):
        return "es"
    if s in ("pt", "pt-br", "pt-pt", "portuguese"):
        return "pt"
    if s in ("fr", "fr-fr", "fr-ca", "french"):
        return "fr"
    if s in ("ne", "ne-np", "nepali"):
        return "ne"
    if s in ("km", "km-kh", "khmer"):
        return "km"
    if s in ("lo", "lo-la", "lao"):
        return "lo"
    if s in ("hi", "hi-in", "hindi"):
        return "hi"
    return s


def resolve_default_base_url(raw_lang: str | None = "") -> str:
    env_url = (os.environ.get("STUDIO_WORKER_URL") or os.environ.get("VN_SUB_BASE_URL") or "").strip()
    if env_url:
        return env_url.rstrip("/")
    eff_lang = normalize_lang_code(raw_lang or os.environ.get("REELS_LANG", ""))
    if eff_lang == "my":
        return DEFAULT_BASE_URL
    if eff_lang in LATIN_STUDIO_LANGS:
        return TL_BASE_URL
    if eff_lang in PENDING_STUDIO_LANGS:
        return ""
    return DEFAULT_BASE_URL


def require_studio_base_url(raw_url: str | None, eff_lang: str) -> str:
    clean = str(raw_url or "").strip()
    if not clean:
        raise SystemExit(
            f"该语种字幕库待补（lang={eff_lang} 尚未绑定独立字幕库 subtitle_studio_url，禁止静默输出空片或豆腐块；请先在后台配置或传入 --base-url）。"
        )
    return clean


def is_burmese_studio_context(base_url: str, raw_lang: str | None = "") -> bool:
    eff_lang = normalize_lang_code(raw_lang or os.environ.get("REELS_LANG", ""))
    if eff_lang != "my":
        return False
    clean = str(base_url or "").strip().rstrip("/")
    return (not clean) or clean == DEFAULT_BASE_URL


def validate_base_url(raw_url: str) -> str:
    parsed = urllib.parse.urlparse(raw_url)
    is_loopback = parsed.hostname in ("127.0.0.1", "localhost", "::1")
    if parsed.scheme != "https" and not (parsed.scheme == "http" and is_loopback):
        raise SystemExit(f"Unsafe --base-url scheme ({parsed.scheme}): HTTPS is required for non-local hosts.")
    return raw_url.rstrip("/")


def download_fresh(url: str, dest: Path) -> Path:
    """Download media/JSON file via curl or urllib."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    sep = "&" if "?" in url else "?"
    fresh_url = f"{url}{sep}_t={int(time.time() * 1000)}"
    curl_bin = shutil.which("curl")
    if curl_bin:
        cmd = [
            curl_bin,
            "-fsSL",
            "--retry", "3",
            "--retry-delay", "1",
            "--connect-timeout", "20",
            "--max-time", "180",
            "-H", "Cache-Control: no-cache",
            "-o", str(dest),
            fresh_url,
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode == 0 and dest.exists() and dest.stat().st_size > 0:
            return dest

    req = urllib.request.Request(
        fresh_url,
        headers={
            "User-Agent": "vn-sub-cli/5.0",
            "Cache-Control": "no-cache",
        },
    )
    if (os.environ.get("REELS_OFFLINE") or "") in ("1","true","yes"):
        raise RuntimeError("离线模式：字幕云服务已停用")
    with urllib.request.urlopen(req, timeout=90) as resp:
        chunks = []
        while True:
            block = resp.read(65536)
            if not block:
                break
            chunks.append(block)
        dest.write_bytes(b"".join(chunks))
    return dest


def resolve_local_renderer_script(base_url: str = "", offline: bool = False) -> Path:
    here_mjs = HERE_DIR / "vn_sub_render.mjs"
    if here_mjs.exists():
        return here_mjs
    cached_mjs = CACHE_ROOT / "vn_sub_render.mjs"
    if not offline and base_url:
        try:
            return download_fresh(f"{base_url.rstrip('/')}/vn_sub_render.mjs", cached_mjs)
        except Exception:
            if cached_mjs.exists():
                return cached_mjs
            raise
    for root in (CACHE_ROOT, LEGACY_CACHE_ROOT):
        cand = root / "vn_sub_render.mjs"
        if cand.exists():
            return cand
    raise SystemExit(f"Local renderer script not found: {here_mjs}")


def fetch_json_fresh(url: str, method: str = "GET", payload: dict = None, bust_cache: bool = False) -> dict:
    """优先使用 curl 发送 GET/POST JSON 请求（默认允许 CDN 边缘缓存命中，仅显式 bust_cache 时绕过缓存）。"""
    is_get = method.upper() == "GET" and payload is None
    if bust_cache:
        sep = "&" if "?" in url else "?"
        target_url = f"{url}{sep}_t={int(time.time() * 1000)}"
    else:
        target_url = url
    curl_bin = shutil.which("curl")
    if curl_bin:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_file = Path(tmpdir) / "resp.json"
            cmd = [
                curl_bin,
                "-fsSL",
                "--retry", "3",
                "--retry-delay", "1",
                "--connect-timeout", "20",
                "--max-time", "120",
                "-X", method.upper(),
                "-A", "vn-sub-cli/5.0",
            ]
            if bust_cache or not is_get:
                cmd.extend(["-H", "Cache-Control: no-cache, no-store", "-H", "Pragma: no-cache"])
            if payload is not None:
                body_file = Path(tmpdir) / "payload.json"
                body_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
                cmd.extend(["-H", "Content-Type: application/json; charset=utf-8", "--data-binary", f"@{body_file}"])
            cmd.extend(["-o", str(out_file), target_url])
            proc = subprocess.run(cmd, capture_output=True, text=True)
            if proc.returncode == 0 and out_file.exists() and out_file.stat().st_size > 0:
                return json.loads(out_file.read_text(encoding="utf-8"))

    headers = {"User-Agent": "vn-sub-cli/5.0"}
    if bust_cache or not is_get:
        headers["Cache-Control"] = "no-cache, no-store"
        headers["Pragma"] = "no-cache"
    data_bytes = None
    if payload is not None:
        headers["Content-Type"] = "application/json; charset=utf-8"
        data_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(target_url, data=data_bytes, headers=headers, method=method)
    if (os.environ.get("REELS_OFFLINE") or "") in ("1","true","yes"):
        raise RuntimeError("离线模式：字幕云服务已停用")
    with urllib.request.urlopen(req, timeout=90) as resp:
        return json.loads(resp.read().decode("utf-8"))


def cmd_fetch(args):
    """直接下载透明通道动画小元素 (E-*) 的 VP9 Alpha .webm 文件，供 Muse 自由缩放/定位/循环合成。"""
    eff_lang = normalize_lang_code(getattr(args, "lang", "") or os.environ.get("REELS_LANG", ""))
    raw_url = require_studio_base_url(
        args.base_url or getattr(args, "api_base", None) or resolve_default_base_url(eff_lang),
        eff_lang,
    )
    base_url = validate_base_url(raw_url)
    code = args.code.strip().upper()
    if eff_lang in LATIN_STUDIO_LANGS and code.startswith("E-") and (os.environ.get("REELS_ALLOW_E_ELEMENTS") or "0").strip() in ("0", "false", "False"):
        # Attempt strictly against tl-subtitle-cloud only if explicitly requested; note tl library currently has 0 E-* items.
        pass

    item = None
    if is_burmese_studio_context(base_url, eff_lang) and not getattr(args, "prefer_cloud", False):
        local_json = HERE_DIR / "r2" / "json" / f"{code}.json"
        if local_json.is_file():
            try:
                cand = json.loads(local_json.read_text(encoding="utf-8"))
                if isinstance(cand, dict) and (cand.get("assets") or {}).get("webm_alpha_url"):
                    item = cand
            except Exception:
                item = None
    if item is None:
        resp_data = fetch_json_fresh(f"{base_url}/api/v1/items/{urllib.parse.quote(code)}")
        if not resp_data or resp_data.get("error"):
            raise SystemExit(f"Item not found: {code}")
        item = resp_data.get("item") if isinstance(resp_data.get("item"), dict) else resp_data

    webm_url = (item.get("assets") or {}).get("webm_alpha_url") or ""
    if not webm_url:
        raise SystemExit(
            f"Item {code} (kind={item.get('kind')}) does not have a direct transparent .webm asset. "
            f"For subtitles/overlays (S-*/O-*/C-*), use `vn_sub_cli.py render` instead."
        )
    if webm_url.startswith("/"):
        webm_url = f"{base_url}{webm_url}"

    out_dir_arg = getattr(args, "out_dir", "") or ""
    if args.out:
        out_candidate = Path(args.out)
        if out_candidate.suffix.lower() == ".webm":
            out_path = out_candidate.resolve()
        else:
            out_path = (out_candidate / f"{code}.webm").resolve()
    elif out_dir_arg:
        out_path = (Path(out_dir_arg) / f"{code}.webm").resolve()
    else:
        out_path = Path(f"./{code}.webm").resolve()

    download_fresh(webm_url, out_path)
    size_bytes = out_path.stat().st_size if out_path.exists() else 0
    print(json.dumps({
        "ok": True,
        "code": item.get("id") or code,
        "title": item.get("title") or "",
        "kind": item.get("kind") or "element",
        "usage_mode": "direct_alpha_asset",
        "alpha_format": item.get("alpha_format") or "webm_vp9_yuva420p",
        "file": str(out_path),
        "bytes": size_bytes,
        "ffmpeg_overlay_filter": item.get("ffmpeg_overlay_filter") or "",
        "ffmpeg_decode_hint": f"ffmpeg -y -i input.mp4 -c:v libvpx-vp9 -stream_loop -1 -i \"{out_path}\" -filter_complex \"{item.get('ffmpeg_overlay_filter') or '[1:v]scale=320:-1[el];[0:v][el]overlay=W-w-40:80:shortest=1'}\" -c:a copy output.mp4",
    }, ensure_ascii=False))


def cmd_render(args):
    offline = bool(getattr(args, "offline", False))
    eff_lang = normalize_lang_code(getattr(args, "lang", "") or os.environ.get("REELS_LANG", ""))
    raw_base_url = require_studio_base_url(
        args.base_url or getattr(args, "api_base", None) or resolve_default_base_url(eff_lang),
        eff_lang,
    )
    base_url = raw_base_url.rstrip("/") if offline else validate_base_url(raw_base_url)
    burmese_ctx = is_burmese_studio_context(base_url, eff_lang)
    prefer_cloud = bool(getattr(args, "prefer_cloud", False)) or (not burmese_ctx)
    if args.code.strip().upper().startswith("E-"):
        raise SystemExit(
            f"{args.code.strip()} 是透明通道动画小元素，请改用 `fetch` 下载 .webm 素材：\n"
            f"  python3 vn_sub_cli.py fetch --code {args.code.strip()} --out ./{args.code.strip().upper()}.webm"
        )
    node_bin = shutil.which("node")
    if not node_bin:
        raise SystemExit("Error: `node` (Node.js >= 18) is required for lossless rendering.")

    render_mjs = resolve_local_renderer_script(base_url=base_url, offline=offline)
    out_mp4 = Path(args.out).resolve()
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        node_bin,
        str(render_mjs),
        "--lang", eff_lang,
        "--code", args.code.strip(),
        "--video", str(Path(args.video).resolve()),
        "--out", str(out_mp4),
    ]
    if offline:
        cmd.append("--offline")
        cmd.extend(["--base-url", base_url])
    else:
        cmd.extend(["--base-url", base_url])
        if prefer_cloud:
            cmd.append("--prefer-cloud")
    if args.srt:
        cmd.extend(["--srt", str(Path(args.srt).resolve())])
    if getattr(args, "cues_json", ""):
        cmd.extend(["--cues-json", str(Path(args.cues_json).resolve())])
    if getattr(args, "green_clean", False):
        cmd.append("--green-clean")
    for opt_name, cli_flag in [
        ("scale", "--scale"),
        ("dy", "--dy"),
        ("lh", "--lh"),
        ("ls", "--ls"),
        ("font", "--font"),
        ("anim", "--anim"),
    ]:
        val = getattr(args, opt_name, None)
        if val is not None and str(val) != "":
            cmd.extend([cli_flag, str(val)])

    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise SystemExit(f"vn_sub_render.mjs failed (exit {proc.returncode}):\n{proc.stderr}\n{proc.stdout}")

    stdout_lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
    print(stdout_lines[-1] if stdout_lines else json.dumps({"ok": True, "code": args.code, "output": str(out_mp4)}, ensure_ascii=False))


def decode_preset_short_code(raw_code: str):
    upper = (raw_code or "").strip().upper()
    if not upper.startswith("C-"):
        return None
    legacy_map = {
        "C-TXLS2BYE": {"base_id": "S-468", "overrides": {"dy": 22}},
        "C-5ED2N5BM": {"base_id": "O-009", "overrides": {"scale": 1.05}},
        "C-009887Z5": {"base_id": "S-235", "overrides": {"scale": 1.05}},
        "C-91F782E9": {"base_id": "S-235", "overrides": {"font": "Samsung Myanmar", "scale": 1.05}},
        "C-P3I5H606": {"base_id": "S-026", "overrides": {"scale": 1.15, "dy": -8, "box": 1, "bc": "FFD700", "bo": 85, "anim": "pop"}},
        "C-46981R2I": {"base_id": "S-026", "overrides": {"scale": 1.12, "dy": -6}},
        "C-5Z0M7P85": {"base_id": "S-015", "overrides": {"scale": 1.18, "dy": -8, "box": 1, "bc": "123456", "bo": 85, "br": 16}},
        "C-PNSJ5SDO": {"base_id": "S-001", "overrides": {"scale": 1.15, "dy": -5, "box": 1, "bc": "220000"}},
        "C-Z577W0DO": {"base_id": "O-039", "overrides": {"dy": -18}},
    }
    if upper in legacy_map:
        return legacy_map[upper]
    import re
    m = re.match(r"^C-([SOE])-?(\d{1,6})(?:-(.+))?$", upper)
    if not m:
        return None
    base_id = f"{m.group(1)}-{m.group(2).zfill(3)}"
    tokens_str = m.group(3) or ""
    overrides = {}
    for tk in tokens_str.split("-"):
        if not tk:
            continue
        tm = re.match(r"^DY([PN])(\d{1,2})$", tk)
        if tm:
            overrides["dy"] = (-1 if tm.group(1) == "N" else 1) * int(tm.group(2))
            continue
        tm = re.match(r"^DX([PN])(\d{1,2})$", tk)
        if tm:
            overrides["dx"] = (-1 if tm.group(1) == "N" else 1) * int(tm.group(2))
            continue
        tm = re.match(r"^S(\d{2,3})$", tk)
        if tm:
            overrides["scale"] = int(tm.group(1)) / 100.0
            continue
        tm = re.match(r"^BPX(\d{1,3})$", tk)
        if tm:
            overrides["box_px"] = int(tm.group(1))
            continue
        tm = re.match(r"^BPY(\d{1,3})$", tk)
        if tm:
            overrides["box_py"] = int(tm.group(1))
            continue
        tm = re.match(r"^VW(\d{2,4})$", tk)
        if tm:
            overrides["ov_w"] = int(tm.group(1))
            continue
        tm = re.match(r"^VH(\d{2,4})$", tk)
        if tm:
            overrides["ov_h"] = int(tm.group(1))
            continue
        tm = re.match(r"^LH(\d{2,3})$", tk)
        if tm:
            overrides["lh"] = int(tm.group(1)) / 100.0
            continue
    return {"base_id": base_id, "overrides": overrides}


def resolve_local_bundle_fallback(codes, base_url, allow_burmese_style_json: bool = True):
    data_dir = HERE_DIR.parent / "04_五库核心JSON配置与示例数据"
    csv_dir = HERE_DIR.parent / "03_五库全量后台资源表格_CSV"
    p_list, m_list, r_list = [], [], []
    if (data_dir / "1_视频写词模板_P.json").exists():
        p_obj = json.loads((data_dir / "1_视频写词模板_P.json").read_text(encoding="utf-8"))
        p_list = p_obj.get("templates") or (p_obj if isinstance(p_obj, list) else [])
    if (data_dir / "2_智能音乐库_M.json").exists():
        m_obj = json.loads((data_dir / "2_智能音乐库_M.json").read_text(encoding="utf-8"))
        m_list = m_obj.get("tracks") or (m_obj if isinstance(m_obj, list) else [])
    if (data_dir / "3_节奏特效模板_R.json").exists():
        r_obj = json.loads((data_dir / "3_节奏特效模板_R.json").read_text(encoding="utf-8"))
        r_list = r_obj.get("templates") or (r_obj if isinstance(r_obj, list) else [])

    e_map = {}
    if allow_burmese_style_json and (csv_dir / "02_动画小元素资源表_E.csv").exists():
        with open(csv_dir / "02_动画小元素资源表_E.csv", "r", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                cid = (row.get("资源编号") or row.get("id") or "").strip().upper()
                if cid:
                    e_map[cid] = row

    expanded_codes = []
    combo_packs = []
    combo_catalog_p = HERE_DIR.parent / "assets_catalog" / "combo_packs.json"
    combo_index = {}
    if combo_catalog_p.exists():
        try:
            cp_raw = json.loads(combo_catalog_p.read_text(encoding="utf-8"))
            for p in (cp_raw.get("packs") if isinstance(cp_raw, dict) else []):
                if not isinstance(p, dict):
                    continue
                pid = str(p.get("id") or "").strip().upper()
                if pid:
                    combo_index[pid] = p
                for al in (p.get("aliases") or []):
                    alc = str(al or "").strip().upper()
                    if alc:
                        combo_index[alc] = p
        except Exception:
            pass
    for c in codes:
        if c in combo_index:
            pack = combo_index[c]
            combo_packs.append(pack)
            for mid in (pack.get("member_ids") or []):
                m_up = str(mid).strip().upper()
                if m_up and m_up not in expanded_codes:
                    expanded_codes.append(m_up)
        elif c not in expanded_codes:
            expanded_codes.append(c)

    out = {
        "ok": True,
        "mode": "local_bundle_fallback",
        "codes": codes,
        "combo_pack": combo_packs[0] if combo_packs else None,
        "combo_packs": combo_packs,
        "prompt_compile": None,
        "music_track": None,
        "rhythm_output": None,
        "subtitles_and_overlays": [],
        "alpha_elements": [],
    }
    for c in expanded_codes:
        if c.startswith("P-"):
            for t in p_list:
                if str(t.get("id") or "").upper() == c:
                    out["prompt_compile"] = {"ok": True, "template_id": c, "template": t}
                    break
        elif c.startswith("M-"):
            for t in m_list:
                if str(t.get("id") or "").upper() == c:
                    out["music_track"] = t
                    break
        elif c.startswith("R-"):
            for t in r_list:
                if str(t.get("id") or "").upper() == c:
                    out["rhythm_output"] = {"ok": True, "template_id": c, "template": t}
                    break
        elif c.startswith("S-") or c.startswith("O-") or c.startswith("C-"):
            base_id = c
            overrides = {}
            if c.startswith("C-"):
                decoded = decode_preset_short_code(c)
                if decoded and decoded.get("base_id"):
                    base_id = decoded["base_id"]
                    overrides = decoded.get("overrides") or {}
            style_obj = {}
            if allow_burmese_style_json:
                for cand in (
                    HERE_DIR / "r2" / "json" / f"{base_id}.json",
                    HERE_DIR / "styles_json" / f"{base_id}.json",
                    data_dir / "styles_json" / f"{base_id}.json",
                ):
                    if cand.exists():
                        style_obj = json.loads(cand.read_text(encoding="utf-8"))
                        break
            out["subtitles_and_overlays"].append({
                "id": base_id,
                "preset_code": c if c != base_id else None,
                "kind": "overlay" if base_id.startswith("O-") else "subtitle",
                "adjustments": overrides if overrides else None,
                "style": style_obj,
                "cli_render_cmd": f"python3 vn_sub_cli.py render --code {c} --video input.mp4 --srt input.srt --out output.mp4",
            })
        elif c.startswith("E-"):
            erow = e_map.get(c, {})
            out["alpha_elements"].append({
                "id": c,
                "kind": "element",
                "title": erow.get("中文名称") or c,
                "webm_alpha_url": erow.get("透明WebM下载地址") or f"{base_url}/r2/webm/{c}.webm",
                "cli_fetch_cmd": f"python3 vn_sub_cli.py fetch --code {c} --out ./{c}.webm",
            })
    return out


def _local_bundle_covers_codes(bundle: dict, codes: list[str]) -> bool:
    if not codes:
        return True
    s_o_by_code = {}
    for entry in bundle.get("subtitles_and_overlays") or []:
        if entry.get("preset_code"):
            s_o_by_code[str(entry["preset_code"]).upper()] = entry
        if entry.get("id"):
            s_o_by_code[str(entry["id"]).upper()] = entry
    for c in codes:
        if c.startswith("P-") and not bundle.get("prompt_compile"):
            return False
        if c.startswith("M-") and not bundle.get("music_track"):
            return False
        if c.startswith("R-") and not bundle.get("rhythm_output"):
            return False
        if c.startswith(("S-", "O-", "C-")):
            entry = s_o_by_code.get(c)
            if not entry or not entry.get("style"):
                return False
        if c.startswith("E-"):
            return False
    return True


def cmd_muse_bundle(args):
    """解析五库协同配置包（P-* 写词 + M-* 音乐 + R-* 节奏特效 + S-*/O-* 字幕覆层 + E-* 动画小元素）"""
    offline = bool(getattr(args, "offline", False))
    eff_lang = normalize_lang_code(getattr(args, "lang", "") or os.environ.get("REELS_LANG", ""))
    raw_base_url = require_studio_base_url(
        args.base_url or getattr(args, "api_base", None) or resolve_default_base_url(eff_lang),
        eff_lang,
    )
    base_url = raw_base_url.rstrip("/") if offline else validate_base_url(raw_base_url)
    burmese_ctx = is_burmese_studio_context(base_url, eff_lang)
    prefer_cloud = bool(getattr(args, "prefer_cloud", False)) or (not burmese_ctx)
    codes = [c.strip().upper() for c in (args.codes or "").split(",") if c.strip()]
    srt_text = Path(args.srt).read_text(encoding="utf-8") if args.srt and Path(args.srt).exists() else ""
    face_json_raw = Path(args.face_json).read_text(encoding="utf-8") if args.face_json and Path(args.face_json).exists() else ""
    face_json_val = None
    if face_json_raw.strip():
        try:
            face_json_val = json.loads(face_json_raw)
        except Exception:
            face_json_val = face_json_raw

    local_resp = resolve_local_bundle_fallback(codes, base_url, allow_burmese_style_json=burmese_ctx)
    if offline or (not prefer_cloud and _local_bundle_covers_codes(local_resp, codes)):
        resp = local_resp
    else:
        try:
            resp = fetch_json_fresh(
                f"{base_url}/api/v1/muse/resolve-bundle",
                method="POST",
                payload={
                    "codes": codes,
                    "script_text": args.script or "",
                    "srt_text": srt_text,
                    "face_json": face_json_val,
                },
            )
        except Exception:
            resp = local_resp
    out_target = args.out or (str(Path(args.out_dir) / "muse_bundle.json") if getattr(args, "out_dir", "") else "")
    if out_target:
        out_p = Path(out_target).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(resp, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(resp, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Reels 工作室 v5.0 & Muse 100% 无损压制与五库协同命令行工具")
    ap.add_argument("--base-url", default="", help="服务域名 (默认 my 走 https://mmreels-studio.mmreels-studio.workers.dev；tl 走 https://tl-subtitle-cloud.wheeler2026.workers.dev)")
    ap.add_argument("--api-base", default=None, help="兼容别名，同 --base-url")
    ap.add_argument("--lang", default="", help="语种代码 (my / tl)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_render = sub.add_parser("render", help="本地优先加载参数并 100%% 无损压制字幕/覆层到视频")
    p_render.add_argument("--base-url", default=None)
    p_render.add_argument("--api-base", default=None)
    p_render.add_argument("--lang", default=None)
    p_render.add_argument("--offline", action="store_true", help="纯离线模式：仅使用本地 render_engine/r2/json 与内置字体，跳过云端请求与上报")
    p_render.add_argument("--prefer-cloud", action="store_true", help="优先拉取云端最新参数（默认本地 render_engine/r2/json 优先）")
    p_render.add_argument("--code", required=True)
    p_render.add_argument("--video", required=True)
    p_render.add_argument("--srt", default="")
    p_render.add_argument("--cues-json", default="", help="Optional per-cue style JSON (srt_master.json or b2_style.json)")
    p_render.add_argument("--green-clean", action="store_true", help="Keep chroma-key background clean (skip full-canvas dark dim)")
    p_render.add_argument("--out", required=True)
    p_render.add_argument("--scale", default="")
    p_render.add_argument("--dy", default="")
    p_render.add_argument("--lh", default="")
    p_render.add_argument("--ls", default="")
    p_render.add_argument("--font", default="")
    p_render.add_argument("--anim", default="")
    p_render.set_defaults(func=cmd_render)

    p_fetch = sub.add_parser("fetch", help="直接下载透明通道动画小元素 (E-*) 的 VP9 Alpha .webm 素材")
    p_fetch.add_argument("--base-url", default=None)
    p_fetch.add_argument("--api-base", default=None)
    p_fetch.add_argument("--lang", default=None)
    p_fetch.add_argument("--code", required=True)
    p_fetch.add_argument("--out", default="")
    p_fetch.add_argument("--out-dir", default="")
    p_fetch.set_defaults(func=cmd_fetch)

    p_bundle = sub.add_parser("muse-bundle", help="一键解析五库联产指令包 (P-*/M-*/R-*/S-*/O-*/E-*/C-*)")
    p_bundle.add_argument("--base-url", default=None)
    p_bundle.add_argument("--api-base", default=None)
    p_bundle.add_argument("--lang", default=None)
    p_bundle.add_argument("--offline", action="store_true", help="纯离线模式：仅解析本地五库与 render_engine/r2/json")
    p_bundle.add_argument("--prefer-cloud", action="store_true", help="优先请求云端 resolve-bundle 接口")
    p_bundle.add_argument("--codes", required=True, help="逗号分隔的五库编号，如 P-001,M-001,R-002,S-856,E-222")
    p_bundle.add_argument("--script", default="", help="可选缅甸语文案")
    p_bundle.add_argument("--srt", default="", help="可选 .srt 时间轴字幕文件路径")
    p_bundle.add_argument("--face-json", default="", help="可选人脸坐标 .json 文件路径")
    p_bundle.add_argument("--out", default="", help="输出 JSON 路径")
    p_bundle.add_argument("--out-dir", default="", help="兼容输出目录路径")
    p_bundle.set_defaults(func=cmd_muse_bundle)

    ns = ap.parse_args()
    ns.func(ns)
