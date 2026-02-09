# Stage 3: Decision-Maker Identification — Methodology

## Objective

From the LinkedIn employees retrieved in Stage 3, identify the people most likely to be **decision-makers for adopting an e-commerce consulting service**. These are the contacts we pass to Stage 4 (Apollo enrichment) for email/phone lookup and eventual outreach.

---

## Target Roles

We are selling a consulting service for selling online. The decision to hire this kind of service is typically made by:

| Priority | Role (EN) | Role (IT) | Why |
|----------|-----------|-----------|-----|
| 1 | CEO / Owner / Founder | CEO / Proprietario / Titolare / Fondatore | Final budget authority, especially in small companies |
| 2 | Marketing Director | Direttore Marketing | Owns the online growth strategy |
| 3 | Commercial Director | Direttore Commerciale | Owns revenue channels including e-commerce |
| 4 | E-commerce / Digital Manager | Responsabile E-commerce / Digital | Directly manages the online sales channel |

### Secondary roles (still valuable)

| Role | Why |
|------|-----|
| COO / Direttore Operativo | Often involved in operational decisions at small companies |
| Amministratore Delegato | Italian equivalent of CEO/Managing Director |
| Partner / Socio | Co-owner, has decision authority |
| General Manager | Broad authority in SMEs |

---

## Current Approach (Manual Analysis)

### What we have

Stage 3 returns for each employee:
- `person_name` — full name
- `person_title` — role/position at the company
- `person_linkedin_url` — profile link
- `person_location` — city/region/country
- `seller_id` / `company_name` — mapped back to our seller

### Keyword matching

We scan `person_title` (case-insensitive) against these keywords:

```
ceo, founder, co-founder, cofounder, owner, proprietario, titolare,
amministratore, direttore, director, marketing, commerciale,
e-commerce, ecommerce, digital, responsabile, manager, head, chief,
presidente, general manager, managing director, partner, socio
```

### Results (leads_30 dataset, 11 companies with LinkedIn)

| Metric | Value |
|--------|-------|
| Total employees retrieved | 86 |
| Matched to sellers | 74 (12 skipped — company name mismatch) |
| Decision-maker keyword matches | 43 |
| Companies with at least 1 match | 7 / 9 |
| Adding CFO + Imprenditore | ~46 across 8 / 9 companies |

---

## Known Issues & Improvement Areas

### 1. Company name matching gaps

The batch actor call returns `companyName` from each person's profile, which doesn't always match the company's LinkedIn page name.

| Our lookup (from LinkedIn page) | Employee profile says |
|---------------------------------|----------------------|
| `Most - Technical Cosmetics` | `MOST Skincare` |
| `Web Al Chilo Srl` | `WAC Web Al Chilo` |
| `EIDON salus srl` | `EIDONsalus srl` |
| `Bionativa Spa` | `Bionativa Spa linee Pharcos e Agex...` |
| `Lamacoppa Leaf Sciences` | `Lamacoppa Leaf Sciences srl` |

**Impact:** 12 out of 86 profiles (14%) were skipped because of name variations.

**Future fix:** Use fuzzy matching (e.g. partial string containment or Levenshtein distance) instead of exact case-insensitive match. A simple `in` check (is one name a substring of the other) would catch most of these.

### 2. Keyword matching is broad

The current keyword list catches too many non-decision-makers:
- "Area Manager", "Account Manager", "Project Manager" — mid-level roles
- "Responsabile compliance", "Responsabile risorse umane" — not e-commerce related
- "Store Manager" — retail operations, not strategic

**Future fix:** Use a two-tier system:
1. **Tier 1 (high priority):** CEO, founder, owner, proprietario, titolare, amministratore delegato, direttore marketing, direttore commerciale, responsabile e-commerce, responsabile digital
2. **Tier 2 (medium priority):** COO, partner, socio, marketing manager, head of marketing, head of digital, general manager
3. **Exclude:** area manager, account manager, project manager, customer service, HR, compliance, receptionist, hair stylist, agente di commercio

### 3. Missing roles that should match

Some titles use Italian terms not in our keyword list:
- `Imprenditore` / `Imprenditrice` — entrepreneur/owner
- `Fondatore` / `Fondatrice` — founder
- `Legale rappresentante` — legal representative (often the owner)

### 4. One person, multiple positions

The actor returns `currentPositions` as a list. We only check `currentPositions[0]`. A person might list the target company in position `[1]` and get skipped or misattributed.

---

## Proposed Future Pipeline (Stage 3b)

Once automated, the decision-maker filtering should be a sub-step after Stage 3:

```
Stage 3:  LinkedIn employees (batch)     → linkedin_people.csv (all employees)
Stage 3b: Decision-maker filter + rank   → decision_makers.csv (top 1-3 per company)
Stage 4:  Apollo enrichment              → only for decision_makers.csv
```

### Ranking logic for Stage 3b

For each company, score each person:

| Signal | Points |
|--------|--------|
| Title contains Tier 1 keyword | +10 |
| Title contains Tier 2 keyword | +5 |
| Location is Italy | +3 |
| Has LinkedIn profile URL | +1 |

Select top 1-3 people per company by score. Pass only those to Stage 4 to minimize Apollo costs.

---

## Batch Optimization (Implemented)

Stage 3 now uses a single batch actor call instead of one call per company:

| | Before (N calls) | After (1 call) |
|---|---|---|
| Actor starts | N x $0.02 | 1 x $0.02 |
| Profile cost | same | same |
| Savings (11 companies) | — | ~$0.20 (91% on start costs) |

Config: `companyBatchMode: "one_by_one"` is required — `"all_at_once"` returns 0 results.
Timeout: 300s (up from 120s) to handle the larger batch.
