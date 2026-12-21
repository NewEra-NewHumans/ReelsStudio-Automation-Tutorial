#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage B 本地语义填表（v0.2.0）：本地量化 LLM（llama-cli+GGUF）优先，
输出按 schemas/b1..b5 严格校验、失败重试一次、再失败标记人工复核；
LLM/运行时缺失时生成规则草稿并明确标注 needs_review（不冒充 Muse/LLM）。
文案只在本机处理，不上传。"""
from __future__ import annotations
import argparse, hashlib, json, re, shutil, subprocess, sys
from pathlib import Path

SECTION_TYPES = ["开场钩子","痛点共鸣","经文引入","讲解阐释","故事见证","转折亮点","应用劝勉","祷告","呼召互动CTA","结尾祝福"]
ROLES = ["钩子","普通","重点","金句","经文","CTA"]

def validate_b1(d, n):
    assert isinstance(d, dict) and isinstance(d.get("sections"), list) and d["sections"]
    for s in d["sections"]:
        assert s["section_type"] in SECTION_TYPES and 1 <= int(s["start_cue"]) <= int(s["end_cue"]) <= max(n,1)
    assert isinstance(d.get("cues"), list)
    for c in d["cues"]:
        assert c["sentence_role"] in ROLES and 1 <= int(c["index"]) <= max(n,1)
def validate_all(out, n):
    validate_b1(out["b1"], n)
    assert re.match(r"^(S-[0-9]+|K-[0-9]+|C-[A-Z0-9-]+)$", str(out["b2"]["main_s_code"]))
    assert isinstance(out["b3"]["events"], list)
    assert isinstance(out["b4"]["cards"], list)
    assert isinstance(out["b5"]["title"]["title_text"], str) and out["b5"]["title"]["title_text"]
    assert out["b5"]["bgm"]["banned_checked"] is True

def rule_draft(cues, video_id, srt_sha):
    n = len(cues)
    def role(i, text):
        if i == 0: return "钩子"
        if any(k in text for k in ["经文","圣经","诗篇","约翰","马太"]): return "经文"
        if i == n - 1: return "CTA"
        return "普通"
    b1 = {"video_id": video_id, "srt_sha256": srt_sha,
          "sections": [{"section_id": 1, "section_type": "开场钩子", "start_cue": 1, "end_cue": max(n,1), "summary": "规则草稿，待人工复核"}],
          "cues": [{"index": c["index"], "section_type": "开场钩子", "sentence_role": role(i, c.get("text",""))} for i,c in enumerate(cues)],
          "structure_advice": {"hook_strength": "待复核", "cta_completeness": "待复核", "scripture_timing": "待复核",
                               "pacing_review": "待复核", "suggestions": ["本地 LLM 未就绪，规则草稿需人工复核"]}}
    b2 = {"video_id": video_id, "srt_sha256": srt_sha, "main_s_code": "S-1",
          "cues": [{"index": c["index"], "s_code": "S-1", "keyword": "", "keyword_effect": ""} for c in cues]}
    total_f = int(max([c.get("end_sec", 3) for c in cues] + [3]) * 30)
    b3 = {"video_id": video_id, "srt_sha256": srt_sha, "fps": 30, "total_frames": total_f,
          "face_pivot": {"x": 0.5, "y": 0.4},
          "events": [{"cue_index": c["index"], "start_f": int(c.get("start_sec",0)*30),
                      "end_f": int(c.get("end_sec",3)*30), "motion_type": "静止定帧",
                      "zoom_from": 1.0, "zoom_to": 1.0, "priority_role": "普通"} for c in cues]}
    b4 = {"video_id": video_id, "srt_sha256": srt_sha, "cards": []}
    title = (cues[0].get("text","")[:30] if cues else "标题待定") or "标题待定"
    b5 = {"video_id": video_id, "srt_sha256": srt_sha,
          "title": {"title_text": title, "gpt_prompt": "", "show_start_sec": 0, "show_end_sec": 5,
                    "size": "1080x1920", "transparent_bg": True},
          "bgm": {"track_path": "", "mood": "待选", "relative_db": -18, "duck_note": "待复核", "banned_checked": True}}
    return {"b1": b1, "b2": b2, "b3": b3, "b4": b4, "b5": b5}

LANG_NAMES = {"fil": "菲律宾语 (Filipino/Taglish)", "my": "缅甸语", "en": "英语"}
def try_llm(cues, video_id, srt_sha, model_dir, runtime_dir="", lang="my"):
    cli = None
    if runtime_dir:
        root = Path(runtime_dir) / "llama-cli"
        if root.is_dir():
            for cand in sorted(root.rglob("llama-cli*")):
                if cand.is_file() and cand.name in ("llama-cli", "llama-cli.exe"):
                    cli = str(cand); break
    if not cli: cli = shutil.which("llama-cli") or shutil.which("llama")
    model = None
    if model_dir:
        cands = sorted(Path(model_dir).glob("qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf"))
        model = cands[0] if cands else None
    if not cli or not model:
        return None, "llama-cli 运行时或 Qwen GGUF 模型待安装"
    lang_name = LANG_NAMES.get(lang, lang)
    prompt = (f"你是本地剪辑语义填表助手。目标语种：{lang_name}（language={lang}）。"
              + ("菲律宾语按 Tagalog/Taglish 理解：拉丁字母、按词断行、小词（ang/ng/sa/na/ay/mga 等）不单独起行、"
                 "标题与经文卡用菲律宾语、数字与经文章节按菲律宾语习惯转写。" if lang == "fil" else "")
              + "只输出一个 JSON 对象，键 b1,b2,b3,b4,b5，并用 <<<JSON>>> 与 <<<END>>> 包裹，不要解释，"
              "结构必须符合给定示例的字段与枚举，不要解释。示例骨架（照此字段与枚举填，内容按 cues 改）："
              + json.dumps(rule_draft(cues, video_id, srt_sha), ensure_ascii=False)[:6000]
              + " video_id=" + video_id +
              " srt_sha256=" + srt_sha + " cues=" + json.dumps(cues, ensure_ascii=False)[:12000])
    for attempt in range(2):
        try:
            cmd = [cli, "-m", str(model), "-sys", "You output only the requested JSON wrapped in <<<JSON>>> and <<<END>>>.",
                   "-p", prompt, "-n", "2048", "--temp", "0.2", "-st", "--no-display-prompt"] \
                if Path(cli).name.startswith("llama-cli") else [cli, "cli", "-m", str(model), "-p", prompt, "-n", "2048"]
            r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=900)
            text = r.stdout or ""
            m = re.search(r"<<<JSON>>>(.*?)<<<END>>>", text, re.S)
            payload = m.group(1) if m else text[text.rfind("\n{") + 1:] if "\n{" in text else ""
            start, end = payload.find("{"), payload.rfind("}")
            if start < 0 or end <= start: raise ValueError("LLM 未输出 JSON")
            out = json.loads(payload[start:end+1])
            validate_all(out, len(cues))
            return out, f"llama.cpp 本地 LLM（第 {attempt+1} 次通过 schema 校验）"
        except Exception as e:
            last = str(e)[:300]
    return None, f"本地 LLM 输出未通过 schema 校验（重试后仍失败）：{last}"

def main() -> int:
    ap = argparse.ArgumentParser(description="Stage B 本地语义填表（离线）")
    ap.add_argument("--cues", required=True, help="cues JSON：[{index,text,start_sec,end_sec}]")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--video-id", default="local")
    ap.add_argument("--model-dir", default="")
    ap.add_argument("--runtime-dir", default="")
    ap.add_argument("--lang", default="my", help="目标语种 fil/my/en…（tl 归一为 fil）")
    args = ap.parse_args()
    lang = "fil" if args.lang.lower() in ("tl", "fil", "tl-ph", "fil-ph", "tagalog", "filipino") else args.lang.lower()
    raw = Path(args.cues).read_bytes()
    cues = json.loads(raw.decode("utf-8"))
    if not isinstance(cues, list) or not cues:
        print("[StageB本地] cues 为空", file=sys.stderr); return 2
    for i, c in enumerate(cues):
        c.setdefault("index", i + 1); c.setdefault("text", ""); c.setdefault("start_sec", i * 3); c.setdefault("end_sec", i * 3 + 3)
    srt_sha = hashlib.sha256(raw).hexdigest()
    out, note = try_llm(cues, args.video_id, srt_sha, args.model_dir, args.runtime_dir, lang)
    engine = "local-llm"
    needs_review = False
    if out is None:
        out = rule_draft(cues, args.video_id, srt_sha)
        engine = "rule-draft"; needs_review = True
        note = note + "；已生成规则草稿并标记人工复核（不冒充 Muse/LLM）"
    try:
        validate_all(out, len(cues))
    except Exception as e:
        print(f"[StageB本地] 输出 schema 校验失败：{e}", file=sys.stderr); return 4
    out_dir = Path(args.out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    names = {"b1": "b1_structure.json", "b2": "b2_style.json", "b3": "b3_fx.json", "b4": "b4_scripture.json", "b5": "b5_title_bgm.json"}
    for k, fn in names.items():
        (out_dir / fn).write_text(json.dumps(out[k], ensure_ascii=False, indent=2), encoding="utf-8")
    # b_table.tsv 简表（供 B6/人工复核）
    rows = ["cue\tsection_type\tsentence_role\ts_code\tkeyword"]
    b2map = {c["index"]: c for c in out["b2"].get("cues", [])}
    for c in out["b1"].get("cues", []):
        b2 = b2map.get(c["index"], {})
        rows.append(f"{c['index']}\t{c.get('section_type','')}\t{c.get('sentence_role','')}\t{b2.get('s_code','')}\t{b2.get('keyword','')}")
    (out_dir / "b_table.tsv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    meta = {"video_id": args.video_id, "srt_sha256": srt_sha, "engine": engine, "language": lang,
            "render_profile": ({"script": "latin", "font": "latin-sans", "tts_lang": "fil-PH", "linebreak": "tagalog-word", "max_chars": 32}
                               if lang == "fil" else {"script": "auto", "font": "default", "tts_lang": lang}),
            "needs_review": needs_review, "uploaded": False, "note": note}
    (out_dir / "b_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[StageB本地] engine={engine} needs_review={needs_review} {note}（未上传）")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
