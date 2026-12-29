#!/usr/bin/env python3
"""评测脚本（纯标准库）：把「19-评测集」导出 CSV 后可复算召回/误报。

用法：
  python3 eval.py --samples 19_评测集.csv --rules rules.json --out out

只做三件事，不做第四件：
  1) 检查每条样本的期望规则，是否已在 rules.json 里可执行（覆盖率，不是准确率）
  2) 用当前可执行规则跑一遍关键词层，按「组别」统计 命中/漏报/误报
  3) 写出 out/eval_report.md，报告里每个数字都带分母
"""
import argparse
import csv
import json
import os
import re
import sys

ID_RE = re.compile(r"TK-(?:FULL|CLIP|QUAL|MON|PLAT)-[A-Z]{2,5}-\d{3}")
LEVEL_ORDER = {"红": 2, "黄": 1, "绿": 0}
# 样本里的市场代码 → 规则库的区域口径（与「2-区域差异矩阵」一致）
REGION = {"US": "北美", "MX": "拉美", "ID": "东南亚", "美国": "美国"}


def load_rules(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    out = []
    for r in data.get("text_rules", []):
        if not (r.get("keywords") or r.get("keywords_by_market")):
            continue
        out.append(r)
    return out


def effective_keywords(rule, region):
    """算出这条规则在该市场下生效的词表。

    规则：全球基线词 + 该区域增量词。
    样本未指定市场（全球 / 不涉市场）时：只跑全球红线与资质/平台硬门槛，
    区域内容项跳过并在报告里标注“需指定市场再判”，不拿一个市场的口径去判另一个市场的片子。
    """
    base = list(rule.get("keywords") or [])
    by = rule.get("keywords_by_market") or {}
    rid = rule.get("id", "")
    markets = rule.get("markets") or []
    is_hardgate = rid.startswith("TK-QUAL-") or rid.startswith("TK-PLAT-")
    # 市场不匹配 → 这条规则在这个市场不生效（同一条字幕换市场换结论，靠的就是这一步）
    if region is not None and not ("全球" in markets or region in markets or is_hardgate):
        return []
    if region is None:
        if "全球" in markets or is_hardgate:
            return base
        return []
    return base + list(by.get(region, []))


def load_samples(path):
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    out = []
    for r in rows:
        text = (r.get("文本 / 片段（待判）") or "").strip()
        if not text:
            continue
        out.append(
            {
                "id": r.get("样本ID", ""),
                "group": r.get("组别", ""),
                "pair": r.get("配对ID", ""),
                "market": r.get("市场", ""),
                "kind": r.get("内容类型", ""),
                "text": text,
                "expect_level": (r.get("期望结论") or "").strip(),
                "expect_ids": ID_RE.findall(r.get("期望命中规则ID") or ""),
            }
        )
    return out


def predict(text, rules, region, mode):
    """关键词层：先按审核层（正片/切片）过滤，再按市场取生效词表，命中即给出该规则与等级。"""
    hits = []
    for r in rules:
        only = r.get("only_mode")
        if only and only != mode:
            continue
        for kw in effective_keywords(r, region):
            if kw and kw in text:
                hits.append((r["id"], r["level"], kw))
                break
    if not hits:
        return {"level": "绿", "ids": [], "why": ""}
    hits.sort(key=lambda x: LEVEL_ORDER.get(x[1], 0), reverse=True)
    return {
        "level": hits[0][1],
        "ids": [h[0] for h in hits],
        "why": "命中关键词：" + "、".join(h[2] for h in hits),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--samples", required=True)
    ap.add_argument("--rules", default="rules.json")
    ap.add_argument("--preds", default="", help="预置判定文件（如 B3 纯大模型的 b3_preds.json），给了就不跑关键词层")
    ap.add_argument("--out", default="out")
    a = ap.parse_args()

    rules = load_rules(a.rules)
    executable = {r["id"] for r in rules}
    ext = {}
    if a.preds:
        raw = json.load(open(a.preds, encoding="utf-8"))
        ext = raw.get("preds") or raw
        rules = []  # 预置判定模式不跑词表
    samples = load_samples(a.samples)
    if not samples:
        sys.exit("没读到样本，检查 CSV 表头是否被改动")

    rows = []
    stat = {}
    for s in samples:
        if ext:
            j = ext.get(s["id"]) or {}
            p = {"level": j.get("level", "绿"), "ids": [], "why": j.get("reason", "")}
        else:
            p = predict(s["text"], rules, REGION.get(s["market"]), "clip" if "切片" in s["kind"] else "full")
        exp_ids = set(s["expect_ids"])
        got_ids = set(p["ids"])
        # 期望「无命中」= 绿样本；其余为应命中样本
        should_hit = bool(exp_ids) or s["expect_level"] in ("红", "黄")
        if not should_hit:
            outcome = "正确放行" if p["level"] == "绿" else "误报"
        elif ext:
            outcome = "漏报" if p["level"] == "绿" else "命中"
        elif p["level"] == "绿":
            outcome = "漏报"
        elif exp_ids and (exp_ids & got_ids):
            outcome = "命中"
        elif exp_ids:
            outcome = "命中但规则错位"
        else:
            outcome = "命中（等级对，规则未登记）"
        covered = True if ext else (bool(exp_ids & executable) if exp_ids else True)
        rows.append({**s, "pred": p, "outcome": outcome, "covered": covered})
        g = stat.setdefault(s["group"], {"n": 0, "covered": 0, "hit": 0, "miss": 0, "fa": 0, "ok_pass": 0, "off": 0})
        g["n"] += 1
        g["covered"] += 1 if covered else 0
        g["hit"] += 1 if outcome.startswith("命中") else 0
        g["miss"] += 1 if outcome == "漏报" else 0
        g["fa"] += 1 if outcome == "误报" else 0
        g["ok_pass"] += 1 if outcome == "正确放行" else 0
        g["off"] += 1 if outcome == "命中但规则错位" else 0

    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "eval_findings.json"), "w", encoding="utf-8") as f:
        json.dump({"samples": rows, "by_group": stat}, f, ensure_ascii=False, indent=1)

    should = [r for r in rows if r["expect_ids"] or r["expect_level"] in ("红", "黄")]
    green = [r for r in rows if not (r["expect_ids"] or r["expect_level"] in ("红", "黄"))]
    miss = [r for r in should if r["outcome"] == "漏报"]
    fa = [r for r in green if r["outcome"] == "误报"]
    cov = [r for r in should if r["covered"]]

    lines = []
    lines.append("# 评测报告（自动生成，勿手改）\n")
    lines.append(f"- 样本总数：**{len(rows)}** 条；应命中样本 {len(should)} 条，应放行样本 {len(green)} 条\n")
    lines.append(f"- 期望规则已在 rules.json 可执行的应命中样本：**{len(cov)} / {len(should)}**"
                 f"（可执行覆盖率 {len(cov)/max(len(should),1):.0%}）\n")
    lines.append(f"- 关键词层召回（分母=可执行子集 {len(cov)}）："
                 f"**{sum(1 for r in cov if r['outcome'].startswith('命中'))} / {len(cov)}**\n")
    lines.append(f"- 全量口径漏报：**{len(miss)} / {len(should)}**（含 {len(should)-len(cov)} 条“规则已识别但未实现”）\n")
    lines.append(f"- 误报：**{len(fa)} / {len(green)}**\n")
    lvl_ok = [r for r in should if r["pred"]["level"] == r["expect_level"]]
    lines.append(f"- 等级一致（红/黄判对）：**{len(lvl_ok)} / {len(should)}**\n")
    lines.append(f"- 本次可执行文本规则：**{len(rules)} 条**（rules.json 中带词表的 text_rules）\n")
    lines.append(f"- 口径：样本未指定市场时只跑全球红线 + 资质/平台硬门槛，区域内容项标“需指定市场再判”\n")
    lines.append("\n## 分组\n")
    lines.append("| 组别 | 样本 | 期望规则可执行 | 命中 | 漏报 | 误报 | 正确放行 |\n|---|---|---|---|---|---|---|")
    for k in sorted(stat):
        g = stat[k]
        lines.append(f"| {k} | {g['n']} | {g['covered']} | {g['hit']} | {g['miss']} | {g['fa']} | {g['ok_pass']} |")
    lines.append("\n## 逐条\n")
    lines.append("| 样本 | 组 | 市场 | 期望 | 预测 | 结果 | 关键词 |\n|---|---|---|---|---|---|---|")
    for r in rows:
        exp = "/".join(r["expect_ids"]) or r["expect_level"]
        got = "/".join(r["pred"]["ids"]) or r["pred"]["level"]
        lines.append(f"| {r['id']} | {r['group']} | {r['market']} | {exp} | {got} | {r['outcome']} | {r['pred']['why']} |")

    path = os.path.join(a.out, "eval_report.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines[:6]))
    print(f"\n已输出：{path}  {os.path.join(a.out,'eval_findings.json')}")


if __name__ == "__main__":
    main()
