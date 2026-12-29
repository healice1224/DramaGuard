#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
preflight.py — 短剧出海「字幕几何 + 台词规则」预检 v0.1
只依赖 Python 标准库，不需要 pip install。

用法：
  python3 preflight.py --srt ep07_sample.srt --out out/
  python3 preflight.py --srt a.srt --mode clip --width 1080 --height 1920
输出：
  out/findings.json   结构化结果（每条命中带规则ID、时间戳、改法）
  out/report.html     可直接发给别人看的报告
"""
import argparse, json, os, re, sys
from datetime import datetime

# ---------- SRT 解析 ----------
TS = re.compile(r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})")

def to_sec(s):
    m = TS.search(s)
    if not m: return None
    h, mi, se, ms = map(int, m.groups())
    return h*3600 + mi*60 + se + ms/1000.0

def hhmmss(t):
    t = max(0.0, t)
    h = int(t//3600); m = int(t%3600//60); s = t%60
    return f"{h:02d}:{m:02d}:{s:05.2f}" if h else f"{m:02d}:{s:05.2f}"

def load_srt(path):
    raw = open(path, encoding="utf-8-sig").read().replace("\r\n", "\n")
    cues = []
    for block in re.split(r"\n\s*\n", raw.strip()):
        lines = [l for l in block.split("\n") if l.strip() != ""]
        if len(lines) < 2: continue
        if "-->" not in lines[0] and len(lines) >= 3 and "-->" in lines[1]:
            lines = lines[1:]
        if "-->" not in lines[0]: continue
        a, b = lines[0].split("-->")
        st, en = to_sec(a), to_sec(b)
        if st is None or en is None: continue
        text = "\n".join(lines[1:]).strip()
        cues.append({"start": st, "end": en, "text": text})
    return cues

# ---------- 文本度量 ----------
def char_w(ch):
    # 近似：CJK 全宽 1.0，拉丁/数字/标点 0.52
    o = ord(ch)
    if o > 0x2E80 or ch in "，。！？：；、“”‘’（）《》…—":
        return 1.0
    return 0.52

def text_width_px(text, font_size):
    return sum(char_w(c) for c in text) * font_size

def is_cjk(text):
    return sum(1 for c in text if ord(c) > 0x2E80) / max(1, len(text)) > 0.3

# ---------- 规则 ----------
def geometry_checks(cue, cfg, W, H, font, mode):
    out = []
    dur = cue["end"] - cue["start"]
    lines = cue["text"].split("\n")
    cjk = is_cjk(cue["text"])
    n = len(cue["text"].replace("\n", ""))
    cps = n / dur if dur > 0 else 999
    cps_max = cfg["cps_cjk_max"] if cjk else cfg["cps_latin_max"]
    line_max = cfg["max_line_cjk"] if cjk else cfg["max_line_latin"]
    safe_w = W * (1 - 2 * cfg["margin_ratio"]) - W * cfg["side_safe_ratio"]
    widest = max(text_width_px(l, font) for l in lines)
    ts = f"{hhmmss(cue['start'])}–{hhmmss(cue['end'])}"

    if widest > safe_w:
        out.append(dict(id="TK-FULL-LOC-001", level="黄", ts=ts,
            title="字幕宽度超出安全区，右侧会被平台按钮遮挡",
            why=f"最长一行估算宽 {widest:.0f}px，安全区可用宽 {safe_w:.0f}px，超出 {widest-safe_w:.0f}px。",
            fix="拆成两行、字号下调 2–4px，或整条字幕左移并缩短停留后的位移。",
            src="字幕容器与竖屏安全区规范（A 类 · 可查）"))
    if len(lines) > cfg["max_lines"]:
        out.append(dict(id="TK-FULL-LOC-002", level="黄", ts=ts,
            title=f"字幕行数 {len(lines)} 行，超过 {cfg['max_lines']} 行",
            why="手机竖屏两行以上会遮住表演区，完播率通常是掉的。",
            fix="压缩译文、合并短句，保留一行核心信息。",
            src="字幕排版行业共识（B 类）"))
    if max(len(l) for l in lines) > line_max:
        out.append(dict(id="TK-FULL-LOC-002", level="黄", ts=ts,
            title=f"单行 {max(len(l) for l in lines)} 字符，超过 {line_max}",
            why="单行过长会导致换行不可控、字号被迫变小。",
            fix="按语义断句重排，不要用自动换行。",
            src="字幕排版行业共识（B 类）"))
    if cps > cps_max:
        out.append(dict(id="TK-FULL-LOC-002", level="黄", ts=ts,
            title=f"阅读速度 {cps:.1f} 字符/秒，超过 {cps_max}",
            why=f"{n} 个字符只有 {dur:.2f} 秒，观众读不完，等于这条字幕白写。",
            fix="延长停留到 {:.2f} 秒以上，或压缩译文。".format(n / cps_max),
            src="字幕时长规范（A 类 · 可查）"))
    if dur < cfg["min_dur"]:
        out.append(dict(id="TK-FULL-LOC-002", level="黄", ts=ts,
            title=f"字幕仅停留 {dur:.2f} 秒",
            why="短于 0.8 秒的字幕在移动端基本无法被读到。",
            fix="与前一条合并，或延长到 0.8 秒以上。",
            src="字幕时长规范（A 类 · 可查）"))
    return out

def text_checks(cue, rules, mode):
    out = []
    t = cue["text"]
    ts = f"{hhmmss(cue['start'])}–{hhmmss(cue['end'])}"
    for r in rules:
        if r.get("only_mode") and r["only_mode"] != mode:
            continue
        hit = [k for k in r["keywords"] if k in t]
        if not hit: continue
        # 切片模式：只对前 5 秒的高光判定
        if mode == "clip" and r.get("head_only") and cue["start"] > r.get("head_window", 5):
            continue
        out.append(dict(id=r["id"], level=r["level"], ts=ts, title=r["name"],
            why=r["why"] + f"（命中词：{'、'.join(hit)}）",
            fix=r["fix"], src=r["src"]))
    return out

# ---------- 报告 ----------
def render_html(res, meta):
    def card(f):
        cls = "r" if f["level"] == "红" else "y"
        return f"""
      <div class="risk {cls}">
        <div class="body">
          <div class="line1"><span class="lv {cls}">{f['level']}</span>
            <span class="rid">{f['id']}</span><span class="ts">{f['ts']}</span></div>
          <h4>{f['title']}</h4>
          <div class="why">{f['why']}</div>
          <div class="fixline"><b>改法：</b>{f['fix']}</div>
          <div class="src">依据：{f['src']}</div>
        </div>
      </div>"""
    cards = "".join(card(f) for f in res["findings"]) or \
        '<div style="padding:22px;color:#0F7B0F;font-size:14px">未命中任何规则。注意：这只能说明“没踩到已建的规则”，不等于平台一定放行。</div>'
    verdict = ("建议整改后再投" if res["red"] else ("可投，注意黄色项" if res["yellow"] else "未命中规则"))
    return f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>预检报告 · {meta['file']}</title>
<style>
:root{{--live:#E5E7EB;--ink:#111827;--ink3:#6B7280;--red:#B42318;--redbg:#FDECEC;--yel:#B25E09;--yelbg:#FFF7E6;--grn:#0F7B0F}}
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;background:#F7F8FA;color:var(--ink);line-height:1.65}}
.wrap{{max-width:900px;margin:0 auto;padding:26px 18px 60px}}
header{{background:linear-gradient(135deg,#0B2239,#0F4C81);color:#fff;border-radius:12px;padding:22px 24px}}
.eyebrow{{font-size:11px;letter-spacing:.16em;color:#9FC3E0}}
h1{{font-size:20px;font-weight:800;margin:6px 0 4px}}
.sub{{font-size:13px;color:#C4D8E8}}
.meta{{display:flex;flex-wrap:wrap;gap:8px 22px;margin-top:14px;padding-top:12px;border-top:1px solid rgba(255,255,255,.16);font-size:11.5px;color:#9FC3E0}}
.meta b{{color:#fff;font-weight:600}}
h2{{font-size:15px;margin:26px 0 10px;font-weight:700}}
.risks{{background:#fff;border:1px solid var(--live);border-radius:10px;overflow:hidden}}
.risk{{display:flex;padding:14px 16px;border-bottom:1px solid var(--live)}}
.risk:last-child{{border-bottom:none}}
.risk.r{{background:linear-gradient(90deg,var(--redbg),transparent 200px)}}
.risk.y{{background:linear-gradient(90deg,var(--yelbg),transparent 200px)}}
.line1{{display:flex;align-items:center;gap:8px;margin-bottom:3px;flex-wrap:wrap}}
.lv{{font-size:10.5px;font-weight:700;border-radius:3px;padding:1px 6px;color:#fff}}
.lv.r{{background:var(--red)}} .lv.y{{background:#D89A00}}
.rid{{font-size:11px;color:var(--ink3);background:#F3F4F6;border-radius:3px;padding:1px 6px;font-family:ui-monospace,monospace}}
.ts{{font-size:11px;color:var(--ink3);font-family:ui-monospace,monospace}}
h4{{font-size:13.5px;font-weight:700;margin-bottom:2px}}
.why{{font-size:12.5px;color:#374151;margin-bottom:5px}}
.fixline{{font-size:12.5px;color:var(--grn);background:#EAF7EA;border-left:2px solid var(--grn);padding:4px 8px}}
.src{{font-size:11px;color:var(--ink3);margin-top:5px}}
.note{{background:#FFFDF5;border:1px solid #F0E4BE;border-left:3px solid #D89A00;padding:12px 16px;border-radius:0 8px 8px 0;font-size:12.5px;color:#5C4A1A;margin-top:22px}}
footer{{margin-top:26px;padding-top:14px;border-top:1px solid var(--live);font-size:11.5px;color:var(--ink3)}}
</style></head><body><div class="wrap">
<header>
  <div class="eyebrow">PRE-FLIGHT COMPLIANCE CHECK</div>
  <h1>预检报告 · {meta['file']}</h1>
  <div class="sub">结论：{verdict}（红 {res['red']} · 黄 {res['yellow']}）</div>
  <div class="meta">
    <div>模式<b>{'切片 clip' if meta['mode']=='clip' else '全片 full'}</b></div>
    <div>画幅<b>{meta['W']}×{meta['H']}</b></div>
    <div>字幕条数<b>{meta['cues']}</b></div>
    <div>规则库<b>{meta['rules']} 条</b></div>
    <div>生成时间<b>{meta['now']}</b></div>
  </div>
</header>
<h2>命中项（{len(res['findings'])}）</h2>
<div class="risks">{cards}</div>
<div class="note"><b>这份报告只覆盖“字幕几何 + 台词关键词”。</b>画面类规则（暴力、宗教符号、低龄演员）需要抽帧与视觉模型，本版本没有做。
本报告不代表平台审核结论，只表示命中了规则库里的哪些条目。</div>
<footer>preflight.py v0.1 · 规则库 v1 · 单条规则均可回溯到“依据”字段</footer>
</div></body></html>"""

# ---------- main ----------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--srt", required=True)
    ap.add_argument("--rules", default="rules.json")
    ap.add_argument("--out", default="out")
    ap.add_argument("--width", type=int, default=1080)
    ap.add_argument("--height", type=int, default=1920)
    ap.add_argument("--font-size", type=int, default=58)
    ap.add_argument("--mode", choices=["full", "clip"], default="full")
    a = ap.parse_args()

    cfg_all = json.load(open(a.rules, encoding="utf-8"))
    geo, tr = cfg_all["geometry"], cfg_all["text_rules"]

    cues = load_srt(a.srt)
    if not cues:
        print("没读到字幕，检查 SRT 格式"); sys.exit(1)

    findings = []
    for c in cues:
        findings += geometry_checks(c, geo, a.width, a.height, a.font_size, a.mode)
        findings += text_checks(c, tr, a.mode)

    red = sum(1 for f in findings if f["level"] == "红")
    yel = len(findings) - red
    res = {"findings": findings, "red": red, "yellow": yel}

    os.makedirs(a.out, exist_ok=True)
    json.dump(res, open(os.path.join(a.out, "findings.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    meta = dict(file=os.path.basename(a.srt), mode=a.mode, W=a.width, H=a.height,
                cues=len(cues), rules=len(tr), now=datetime.now().strftime("%Y-%m-%d %H:%M"))
    open(os.path.join(a.out, "report.html"), "w", encoding="utf-8").write(render_html(res, meta))

    print(f"字幕 {len(cues)} 条 → 命中 {len(findings)} 项（红 {red} / 黄 {yel}）")
    for f in findings:
        print(f"  [{f['level']}] {f['ts']}  {f['id']}  {f['title']}")
    print(f"\n已输出：{a.out}/findings.json  {a.out}/report.html")

if __name__ == "__main__":
    main()
