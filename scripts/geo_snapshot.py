#!/usr/bin/env python3
"""
GEO snapshot checker (lightweight)

Checks:
- robots.txt availability + AI crawler directives
- llms.txt presence
- homepage metadata and JSON-LD signal presence

Usage:
  python3 scripts/geo_snapshot.py --url https://example.com --outdir out
"""

from __future__ import annotations

import argparse
import json
import os
import re
from typing import Dict, List, Tuple
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

AI_BOTS = [
    "GPTBot",
    "ChatGPT-User",
    "ClaudeBot",
    "PerplexityBot",
    "Google-Extended",
    "CCBot",
    "Bytespider",
]


def http_get(url: str, timeout: int = 15) -> Tuple[int, str]:
    req = Request(url, headers={"User-Agent": "ai-seo-debugger/1.0"})
    with urlopen(req, timeout=timeout) as resp:
        return getattr(resp, "status", 200), resp.read().decode("utf-8", errors="ignore")


def parse_robots(text: str) -> Dict[str, List[str]]:
    groups: Dict[str, List[str]] = {}
    current = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            continue
        k, v = [x.strip() for x in line.split(":", 1)]
        kl = k.lower()
        if kl == "user-agent":
            current = v
            groups.setdefault(current, [])
        elif kl in {"allow", "disallow"} and current:
            groups[current].append(f"{kl}:{v}")
    return groups


def parse_jsonld_types(html: str) -> List[str]:
    types: List[str] = []
    blocks = re.findall(
        r"<script[^>]+type=['\"]application/ld\+json['\"][^>]*>([\s\S]*?)</script>",
        html,
        flags=re.I,
    )
    for b in blocks:
        try:
            obj = json.loads(b.strip())
        except Exception:
            continue

        def walk(x):
            if isinstance(x, dict):
                t = x.get("@type")
                if isinstance(t, str):
                    types.append(t)
                elif isinstance(t, list):
                    types.extend([i for i in t if isinstance(i, str)])
                for v in x.values():
                    walk(v)
            elif isinstance(x, list):
                for i in x:
                    walk(i)

        walk(obj)

    seen = set()
    out = []
    for t in types:
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out


def check_site(base_url: str) -> Dict:
    parsed = urlparse(base_url)
    base = f"{parsed.scheme}://{parsed.netloc}"

    # robots
    robots_url = urljoin(base, "/robots.txt")
    try:
        robots_status, robots_text = http_get(robots_url)
    except Exception:
        robots_status, robots_text = 0, ""

    robots_groups = parse_robots(robots_text) if robots_text else {}
    bot_presence = {bot: (bot in robots_groups) for bot in AI_BOTS}

    # llms
    llms_url = urljoin(base, "/llms.txt")
    try:
        llms_status, llms_text = http_get(llms_url)
    except Exception:
        llms_status, llms_text = 0, ""

    # homepage
    try:
        home_status, html = http_get(base)
    except Exception:
        home_status, html = 0, ""

    has_title = bool(re.search(r"<title>.+?</title>", html, flags=re.I | re.S))
    has_meta_desc = bool(re.search(r"<meta[^>]+name=['\"]description['\"][^>]+>", html, flags=re.I))
    has_canonical = bool(re.search(r"<link[^>]+rel=['\"]canonical['\"][^>]+>", html, flags=re.I))
    jsonld_types = parse_jsonld_types(html)

    # score (simple weighted rubric)
    score = 0
    if robots_status == 200:
        score += 20
    if any(bot_presence.values()) or "*" in robots_groups:
        score += 15
    if llms_status == 200 and len(llms_text.strip()) > 0:
        score += 20
    if has_title and has_meta_desc and has_canonical:
        score += 15
    if any(t in jsonld_types for t in ["Organization", "WebSite", "MedicalWebPage", "FAQPage"]):
        score += 20
    if home_status == 200:
        score += 10

    return {
        "base": base,
        "robots": {
            "url": robots_url,
            "status": robots_status,
            "bot_presence": bot_presence,
        },
        "llms": {
            "url": llms_url,
            "status": llms_status,
            "has_content": bool(llms_text.strip()),
        },
        "homepage": {
            "status": home_status,
            "has_title": has_title,
            "has_meta_description": has_meta_desc,
            "has_canonical": has_canonical,
            "jsonld_types": jsonld_types,
        },
        "geo_score": score,
    }


def to_markdown(d: Dict) -> str:
    bots = d["robots"]["bot_presence"]
    bot_line = ", ".join([f"{k}:{'yes' if v else 'no'}" for k, v in bots.items()])

    out = [
        "# GEO Snapshot",
        "",
        f"- Site: {d['base']}",
        f"- GEO readiness score: **{d['geo_score']}/100**",
        "",
        "## Robots",
        f"- URL: {d['robots']['url']}",
        f"- Status: {d['robots']['status']}",
        f"- AI bot directives present: {bot_line}",
        "",
        "## llms.txt",
        f"- URL: {d['llms']['url']}",
        f"- Status: {d['llms']['status']}",
        f"- Has content: {'yes' if d['llms']['has_content'] else 'no'}",
        "",
        "## Homepage Signals",
        f"- Status: {d['homepage']['status']}",
        f"- Title/meta/canonical: {d['homepage']['has_title']}/{d['homepage']['has_meta_description']}/{d['homepage']['has_canonical']}",
        f"- JSON-LD types: {', '.join(d['homepage']['jsonld_types']) if d['homepage']['jsonld_types'] else '(none found)'}",
        "",
        "## Priority Fixes",
    ]

    fixes = []
    if d["robots"]["status"] != 200:
        fixes.append("Add robots.txt and define crawl policy intentionally.")
    if not (any(d["robots"]["bot_presence"].values()) or "*" in d["robots"]["bot_presence"]):
        fixes.append("Add explicit AI crawler directives (or document intentional block policy).")
    if d["llms"]["status"] != 200:
        fixes.append("Add llms.txt with key pages, entities, and content map.")
    if not d["homepage"]["jsonld_types"]:
        fixes.append("Add Organization/WebSite (and page-type schema where relevant).")
    if not d["homepage"]["has_meta_description"]:
        fixes.append("Add a clear meta description for snippet control.")

    if not fixes:
        fixes.append("No major blockers detected in this lightweight snapshot.")

    for f in fixes:
        out.append(f"- {f}")

    return "\n".join(out) + "\n"


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--url", required=True, help="Base site URL, e.g. https://example.com")
    p.add_argument("--outdir", default="out")
    args = p.parse_args()

    data = check_site(args.url)
    os.makedirs(args.outdir, exist_ok=True)

    with open(os.path.join(args.outdir, "geo_snapshot.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)

    with open(os.path.join(args.outdir, "geo_snapshot.md"), "w", encoding="utf-8") as f:
        f.write(to_markdown(data))

    print(f"Wrote {args.outdir}/geo_snapshot.md")
    print(f"Wrote {args.outdir}/geo_snapshot.json")


if __name__ == "__main__":
    main()
