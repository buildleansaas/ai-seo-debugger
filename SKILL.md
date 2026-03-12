---
name: ai-seo-debugger
description: Debug underperforming AI-assisted SEO programs and recover traffic with a structured diagnosis workflow. Use when pages are published but rankings/clicks stay weak, when GSC shows low CTR or stuck positions, when index coverage degrades, or when you need a prioritized fix plan combining SEO fundamentals and GEO (AI-search) readiness.
---

# AI SEO Debugger

Run this workflow when a site has shipped content (often AI-assisted) but growth is flat.

## Inputs
- `queries.csv` (GSC query export, required)
- `pages.csv` (GSC page export, optional but recommended)
- `indexing_status.json|md` (optional)
- Site URL for GEO checks (optional)

## Workflow
1. Diagnose query/page leakage.
   - Run `scripts/ai_seo_debugger.py` to surface opportunity buckets and priority actions.
2. Diagnose GEO readiness.
   - Run `scripts/geo_snapshot.py --url <site>`.
3. Map findings to fix tracks using `references/fix-playbook.md`.
4. Produce a 30-day plan with:
   - quick wins (7 days),
   - structural fixes (30 days),
   - KPI targets.

## Commands
```bash
python3 scripts/ai_seo_debugger.py \
  --queries-csv queries.csv \
  --pages-csv pages.csv \
  --indexing-file indexing_status.json \
  --outdir out

python3 scripts/geo_snapshot.py --url https://example.com --outdir out
```

## Required Output
- `out/findings.md` from `ai_seo_debugger.py`
- `out/actions.csv` from `ai_seo_debugger.py`
- `out/geo_snapshot.md` from `geo_snapshot.py`

Then deliver:
- Top 7 critical issues (ranked)
- Top 20 actions by impact and effort
- Weekly KPI operating loop (indexed pages, CTR, clicks, AI-readiness)

## Guardrails
- Prioritize quality/indexability before new content volume.
- Keep recommendations reversible for robots/sitemap changes.
- Do not claim GEO wins without measurable before/after metrics.
- Keep secret keys in environment variables; never commit them.
