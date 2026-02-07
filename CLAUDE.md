# AMZ Lead Generation

Amazon seller research and lead enrichment pipeline for the Italian marketplace.

---

## Project Overview

Multi-stage pipeline to find Amazon.it sellers, score their listings, and enrich with contact information for outreach:

1. **BlackBox export** (input XLSX) → raw product/seller data from Amazon.it
2. **Jungle Scout enrichment** → listing quality scores, buy box ownership, fees
3. **Seller contact enrichment** → business name, LinkedIn people, email/phone via Apollo

## Key Files

```
AMZ-lead-gen/
├── enrich_seller_contacts.py  # 3-stage contact enrichment pipeline (Apify)
├── js_enrich_lqs.py           # Jungle Scout LQS enrichment
├── js_api_client.py           # Jungle Scout API client
├── js_config.py               # Jungle Scout configuration
├── prompts.py                 # Prompt templates
├── analysis/
│   └── js_buybox_analysis.py  # Buy box mismatch analysis
├── future_feature/
│   └── extract_store_products.py  # Amazon store scraper (Rainforest API)
├── input/
│   └── *.xlsx                 # BlackBox export files
├── output/
│   ├── enriched_leads_lqs.csv # Jungle Scout enriched leads
│   ├── seller_profiles.csv    # Stage 1: Amazon seller profiles
│   ├── linkedin_people.csv    # Stage 2: LinkedIn employees
│   ├── apollo_contacts.csv    # Stage 3: Apollo email/phone
│   ├── enriched_leads_full.csv # Final merged output
│   └── buybox_mismatches.csv  # Buy box analysis
└── docs/
    └── joungle_scout_api_docs.md
```

## Contact Enrichment Pipeline

Replicates the manual lead research workflow:

```
Stage 1: Amazon seller page → legal business name, address, phone
Stage 2: LinkedIn search → company page → employees + roles
Stage 3: Apollo enrichment → verified email + phone for top leads
```

### Usage

```bash
# Set API token
export APIFY_API_TOKEN='apify_api_...'

# Cost estimate
python3 enrich_seller_contacts.py --dry-run

# Test with 3 sellers
python3 enrich_seller_contacts.py --test

# Full run
python3 enrich_seller_contacts.py

# Run specific stage, resuming from saved intermediates
python3 enrich_seller_contacts.py --stage 2 --resume
```

## Jungle Scout Enrichment

```bash
export JS_API_KEY_NAME='your_key_name'
export JS_API_KEY='your_api_key'

python3 js_enrich_lqs.py           # Full run
python3 js_enrich_lqs.py --test    # Test with 3 ASINs
```

## Credentials & Configuration

All credentials via environment variables:

| Variable | Service |
|----------|---------|
| `APIFY_API_TOKEN` | Apify (contact enrichment actors) |
| `JS_API_KEY_NAME` | Jungle Scout API |
| `JS_API_KEY` | Jungle Scout API |
| `RAINFOREST_API_KEY` | Rainforest API (store scraping) |
| `ANCHOR_API_KEY` | Anchor Browser (Helium10 automation) |

## Anti-Patterns

- **Never hardcode API keys** — use environment variables
- **Never skip delays between requests** — APIs will block rapid requests
- **Never commit .env or .mcp.json** — contain secrets
