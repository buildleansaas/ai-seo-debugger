#!/usr/bin/env python3
"""
AI SEO Debugger

Diagnose common AI-content SEO failure modes from GSC exports and produce:
- findings.md
- actions.csv
- findings.json

Usage:
  python3 scripts/ai_seo_debugger.py \
    --queries-csv queries.csv \
    --pages-csv pages.csv \
    --indexing-file indexing_status.json \
    --outdir out
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import statistics
from collections import defaultdict
from typing import Dict, List, Optional, Tuple


def _pick_key(keys: List[str], options: Tuple[str, ...]) -> Optional[str]:
    for key in options:
        if key in keys:
            return key
    return None


def _to_float(v: Optional[str], default: float = 0.0) -> float:
    if v is None:
        return default
    s = str(v).strip().replace(",", "")
    if not s:
        return default
    try:
        return float(s)
    except ValueError:
        return default


def _to_ctr(v: Optional[str]) -> float:
    if v is None:
        return 0.0
    s = str(v).strip()
    if not s:
        return 0.0
    pct = "%" in s
    n = _to_float(s.replace("%", ""), 0.0)
    if not pct and 0 < n <= 1:
        return n * 100
    return n


def _position_bucket(pos: float) -> str:
    if pos <= 3:
        return "1-3"
    if pos <= 6:
        return "4-6"
    if pos <= 10:
        return "7-10"
    if pos <= 20:
        return "11-20"
    if pos <= 50:
        return "21-50"
    return "51+"


def read_queries(path: str) -> List[Dict]:
    rows: List[Dict] = []
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        fields = reader.fieldnames or []
        qk = _pick_key(fields, ("Top queries", "Query", "Queries"))
        ck = _pick_key(fields, ("Clicks",))
        ik = _pick_key(fields, ("Impressions",))
        tk = _pick_key(fields, ("CTR", "Click-through rate"))
        pk = _pick_key(fields, ("Position", "Average position"))

        if not all([qk, ck, ik, tk, pk]):
            raise SystemExit("queries CSV missing required columns: query/clicks/impressions/ctr/position")

        for r in reader:
            q = str(r.get(qk, "")).strip()
            if not q:
                continue
            rows.append(
                {
                    "query": q,
                    "clicks": _to_float(r.get(ck)),
                    "impressions": _to_float(r.get(ik)),
                    "ctr": _to_ctr(r.get(tk)),
                    "position": _to_float(r.get(pk)),
                }
            )

    return rows


def read_pages(path: str) -> List[Dict]:
    rows: List[Dict] = []
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        fields = reader.fieldnames or []
        pk = _pick_key(fields, ("Top pages", "Page", "Pages"))
        ck = _pick_key(fields, ("Clicks",))
        ik = _pick_key(fields, ("Impressions",))
        tk = _pick_key(fields, ("CTR", "Click-through rate"))
        rk = _pick_key(fields, ("Position", "Average position"))

        if not all([pk, ck, ik, tk, rk]):
            return rows

        for r in reader:
            p = str(r.get(pk, "")).strip()
            if not p:
                continue
            rows.append(
                {
                    "page": p,
                    "clicks": _to_float(r.get(ck)),
                    "impressions": _to_float(r.get(ik)),
                    "ctr": _to_ctr(r.get(tk)),
                    "position": _to_float(r.get(rk)),
                }
            )

    return rows


def parse_indexing_file(path: Optional[str]) -> Dict[str, int]:
    if not path or not os.path.exists(path):
        return {"discovered_not_indexed": 0, "crawled_not_indexed": 0}

    discovered = 0
    crawled = 0

    if path.endswith(".json"):
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)

        def walk(x):
            nonlocal discovered, crawled
            if isinstance(x, str):
                t = x.lower()
                if "discovered - currently not indexed" in t:
                    discovered += 1
                if "crawled - currently not indexed" in t:
                    crawled += 1
            elif isinstance(x, dict):
                for v in x.values():
                    walk(v)
            elif isinstance(x, list):
                for v in x:
                    walk(v)

        walk(raw)
    else:
        raw = open(path, "r", encoding="utf-8", errors="ignore").read()
        text = raw.lower()

        mode = ""
        for line in raw.splitlines():
            l = line.strip().lower()
            if l.startswith("## "):
                if "discovered - currently not indexed" in l:
                    mode = "discovered"
                elif "crawled - currently not indexed" in l:
                    mode = "crawled"
                else:
                    mode = ""
                continue

            if mode and re.match(r"^-\s+https?://", line.strip(), flags=re.I):
                if mode == "discovered":
                    discovered += 1
                elif mode == "crawled":
                    crawled += 1

        # Fallback when markdown sections are not present
        if discovered == 0 and crawled == 0:
            discovered = len(re.findall(r"discovered - currently not indexed", text))
            crawled = len(re.findall(r"crawled - currently not indexed", text))

    return {"discovered_not_indexed": discovered, "crawled_not_indexed": crawled}


def score_queries(queries: List[Dict]) -> Tuple[Dict[str, float], List[Dict]]:
    buckets: Dict[str, List[float]] = defaultdict(list)
    for q in queries:
        b = _position_bucket(q["position"])
        buckets[b].append(q["ctr"])

    medians: Dict[str, float] = {}
    for b, vals in buckets.items():
        non_zero = [v for v in vals if v > 0]
        medians[b] = statistics.median(non_zero) if non_zero else statistics.median(vals)

    enriched = []
    for q in queries:
        b = _position_bucket(q["position"])
        expected = medians.get(b, 0)
        delta = q["ctr"] - expected
        q2 = dict(q)
        q2.update(
            {
                "bucket": b,
                "expected_ctr": expected,
                "ctr_delta": delta,
                "missed_clicks": max(0.0, q["impressions"] * max(0.0, expected - q["ctr"]) / 100.0),
            }
        )
        enriched.append(q2)

    return medians, enriched


def canonical_topic(query: str) -> str:
    q = query.lower()
    q = re.sub(r"[^a-z0-9\s]", " ", q)
    stop = {
        "the",
        "for",
        "and",
        "with",
        "without",
        "to",
        "a",
        "of",
        "in",
        "on",
        "by",
        "how",
        "what",
        "is",
        "best",
        "calculator",
        "dose",
        "dosing",
        "dosage",
    }
    toks = [t for t in q.split() if t and t not in stop]
    return " ".join(toks[:3])


def build_findings(queries: List[Dict], pages: List[Dict], indexing: Dict[str, int]) -> Dict:
    medians, q = score_queries(queries)

    ctr_leakage = [
        r
        for r in q
        if r["position"] <= 10 and r["impressions"] >= 100 and (r["ctr_delta"] <= -1.0 or r["ctr"] <= 2.0)
    ]
    ctr_leakage.sort(key=lambda x: (x["missed_clicks"], x["impressions"]), reverse=True)

    page2 = [r for r in q if 11 <= r["position"] <= 20 and r["impressions"] >= 80]
    page2.sort(key=lambda x: x["impressions"], reverse=True)

    zero_click = [r for r in q if r["clicks"] == 0 and r["impressions"] >= 150 and r["position"] <= 30]
    zero_click.sort(key=lambda x: x["impressions"], reverse=True)

    topic_counts: Dict[str, int] = defaultdict(int)
    for r in q:
        t = canonical_topic(r["query"])
        if t:
            topic_counts[t] += 1
    overlap_topics = sorted([(k, v) for k, v in topic_counts.items() if v >= 4], key=lambda x: x[1], reverse=True)

    weak_pages = []
    if pages:
        weak_pages = [
            p
            for p in pages
            if p["impressions"] >= 200 and p["ctr"] < 1.5 and p["position"] > 10
        ]
        weak_pages.sort(key=lambda x: x["impressions"], reverse=True)

    issue_scores = {
        "CTR leakage on ranking queries": round(sum(x["missed_clicks"] for x in ctr_leakage[:30]), 1),
        "Page-2 bottleneck": sum(1 for _ in page2[:50]),
        "Indexation drag": indexing.get("discovered_not_indexed", 0) + indexing.get("crawled_not_indexed", 0),
        "Content similarity/cannibalization risk": sum(v for _, v in overlap_topics[:10]),
        "Low information gain signals": sum(1 for _ in zero_click[:40]),
        "Weak authority/evidence signals (proxy)": sum(1 for _ in weak_pages[:30]) if weak_pages else 0,
        "Distribution/entity amplification gap": len([r for r in q if r["query"].lower().startswith("best ")]),
    }

    ranked_issues = sorted(issue_scores.items(), key=lambda x: x[1], reverse=True)

    return {
        "bucket_medians": medians,
        "issue_scores": ranked_issues,
        "ctr_leakage": ctr_leakage[:20],
        "page2": page2[:20],
        "zero_click": zero_click[:20],
        "overlap_topics": overlap_topics[:20],
        "weak_pages": weak_pages[:20],
        "indexing": indexing,
    }


def actions_from_findings(f: Dict) -> List[Dict]:
    actions: List[Dict] = []

    for i, row in enumerate(f["ctr_leakage"][:10], 1):
        actions.append(
            {
                "priority": "P0",
                "issue": "CTR leakage",
                "action": f"Rewrite title/H1/meta for query intent: {row['query']}",
                "evidence": f"impr={int(row['impressions'])}, ctr={row['ctr']:.2f}%, pos={row['position']:.2f}",
                "expected_impact": f"~+{row['missed_clicks']:.1f} clicks/period",
                "effort": "S",
                "tier": "A" if i <= 5 else "B",
            }
        )

    for row in f["page2"][:5]:
        actions.append(
            {
                "priority": "P1",
                "issue": "Page-2 bottleneck",
                "action": f"Deepen content + links to move query into top 10: {row['query']}",
                "evidence": f"impr={int(row['impressions'])}, pos={row['position']:.2f}",
                "expected_impact": "Top-10 entry can double/triple clicks",
                "effort": "M",
                "tier": "B",
            }
        )

    if f["indexing"]["discovered_not_indexed"] + f["indexing"]["crawled_not_indexed"] > 0:
        actions.append(
            {
                "priority": "P0",
                "issue": "Indexation drag",
                "action": "Prune sitemap + consolidate thin URLs + enforce canonical/noindex strategy",
                "evidence": (
                    f"discovered_not_indexed={f['indexing']['discovered_not_indexed']}, "
                    f"crawled_not_indexed={f['indexing']['crawled_not_indexed']}"
                ),
                "expected_impact": "More crawl budget on pages that can rank",
                "effort": "M",
                "tier": "A",
            }
        )

    if f["overlap_topics"]:
        top_topic = f["overlap_topics"][0]
        actions.append(
            {
                "priority": "P1",
                "issue": "Cannibalization risk",
                "action": f"Consolidate overlapping intent cluster: '{top_topic[0]}'",
                "evidence": f"{top_topic[1]} similar query variants detected",
                "expected_impact": "Higher authority concentration per target URL",
                "effort": "M",
                "tier": "B",
            }
        )

    actions.append(
        {
            "priority": "P2",
            "issue": "Distribution/entity gap",
            "action": "Ship one linkable asset and seed in 3 relevant communities",
            "evidence": "On-site improvements alone cap upside",
            "expected_impact": "Improved mentions/referrals + stronger AI retrieval probability",
            "effort": "M",
            "tier": "B",
        }
    )

    return actions[:20]


def write_outputs(outdir: str, findings: Dict, actions: List[Dict]) -> None:
    os.makedirs(outdir, exist_ok=True)

    with open(os.path.join(outdir, "findings.json"), "w", encoding="utf-8") as f:
        json.dump(findings, f, indent=2)

    with open(os.path.join(outdir, "actions.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["priority", "issue", "action", "evidence", "expected_impact", "effort", "tier"],
        )
        w.writeheader()
        for row in actions:
            w.writerow(row)

    lines = []
    lines.append("# AI SEO Debugger Findings")
    lines.append("")
    lines.append("## Top 7 Critical Issues")
    for i, (name, score) in enumerate(findings["issue_scores"][:7], 1):
        lines.append(f"{i}. **{name}** — score: `{score}`")

    lines.append("")
    lines.append("## Top CTR Leakage Queries")
    for r in findings["ctr_leakage"][:10]:
        lines.append(
            f"- {r['query']} | impr {int(r['impressions'])} | ctr {r['ctr']:.2f}% | pos {r['position']:.2f} | missed~ {r['missed_clicks']:.1f}"
        )

    lines.append("")
    lines.append("## Page-2 Opportunities")
    for r in findings["page2"][:10]:
        lines.append(f"- {r['query']} | impr {int(r['impressions'])} | pos {r['position']:.2f}")

    if findings["indexing"]["discovered_not_indexed"] + findings["indexing"]["crawled_not_indexed"] > 0:
        lines.append("")
        lines.append("## Indexation Signals")
        lines.append(
            f"- Discovered-not-indexed: {findings['indexing']['discovered_not_indexed']} | "
            f"Crawled-not-indexed: {findings['indexing']['crawled_not_indexed']}"
        )

    lines.append("")
    lines.append("## Next")
    lines.append("- Apply P0 actions first, then re-run after one publish cycle.")
    lines.append("- Track indexed ratio, CTR on top-20 targets, and click delta.")

    with open(os.path.join(outdir, "findings.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--queries-csv", required=True)
    p.add_argument("--pages-csv", default="")
    p.add_argument("--indexing-file", default="")
    p.add_argument("--outdir", default="out")
    args = p.parse_args()

    queries = read_queries(args.queries_csv)
    pages = read_pages(args.pages_csv) if args.pages_csv and os.path.exists(args.pages_csv) else []
    indexing = parse_indexing_file(args.indexing_file)

    findings = build_findings(queries, pages, indexing)
    actions = actions_from_findings(findings)
    write_outputs(args.outdir, findings, actions)

    print(f"Wrote {args.outdir}/findings.md")
    print(f"Wrote {args.outdir}/actions.csv")
    print(f"Wrote {args.outdir}/findings.json")


if __name__ == "__main__":
    main()
