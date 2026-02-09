#!/usr/bin/env python3
"""
Seller Contact Enrichment Pipeline

Replicates the manual lead research workflow:

  Stage 1: Amazon seller page → legal business name, address, phone
           (click seller under buy button → seller profile page)
  Stage 2: LinkedIn company search → find company URL by business name
  Stage 3: LinkedIn employees → list people + roles for each company
  Stage 4: Apollo-style enrichment → verified email + phone for interesting people
           (run Apollo/leads-finder on the decision makers you want to contact)

Usage:
    python3 enrich_seller_contacts.py --test          # 5 sellers
    python3 enrich_seller_contacts.py --dry-run       # cost estimate only
    python3 enrich_seller_contacts.py                 # full run
    python3 enrich_seller_contacts.py --stage 2 --resume  # resume from stage 2
"""

import argparse
import csv
import json
import os
import re
import sys
import time
from pathlib import Path

import requests

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

APIFY_API_TOKEN = os.getenv("APIFY_API_TOKEN", "")
APIFY_BASE_URL = "https://api.apify.com/v2"

INPUT_CSV = Path("output/enriched_leads_lqs.csv")
OUTPUT_DIR = Path("output")

STAGE1_OUTPUT = OUTPUT_DIR / "seller_profiles.csv"
STAGE2_OUTPUT = OUTPUT_DIR / "linkedin_companies.csv"
STAGE3_OUTPUT = OUTPUT_DIR / "linkedin_people.csv"
STAGE4_OUTPUT = OUTPUT_DIR / "apollo_contacts.csv"
FINAL_OUTPUT = OUTPUT_DIR / "enriched_leads_full.csv"

AMAZON_DOMAIN_CODE = "it"
DEFAULT_TOP_LEADS = 15

# Actors
ACTOR_SELLER_SCRAPER = "jdZC3PJbfw7tuh88C"  # junglee/amazon-seller-scraper
ACTOR_LINKEDIN_COMPANY_SEARCH = "apimaestro/linkedin-companies-search-scraper"
ACTOR_LINKEDIN_EMPLOYEES = "harvestapi/linkedin-company-employees"
ACTOR_LEADS_FINDER = "code_crafter/leads-finder"

# LinkedIn location filter (Italy geoId)
LINKEDIN_LOCATION_ID = "103350119"

# Industry whitelist — only keep LinkedIn matches in relevant sectors
INDUSTRY_WHITELIST = [
    "cosmetics", "personal care", "beauty", "skincare", "hair",
    "wellness", "fitness", "health",
    "pharmaceutical",
    "retail health", "retail",
    "apparel", "fashion",
    "consumer goods",
    "manufacturing",
    "trade", "e-commerce", "wholesale", "distribution",
]
def is_industry_relevant(industry: str) -> bool:
    """Check if a LinkedIn company industry matches our target sectors."""
    if not industry:
        return True  # no industry info = don't filter out
    ind_lower = industry.lower()
    return any(w in ind_lower for w in INDUSTRY_WHITELIST)

# Italian legal form suffixes to strip for fuzzy LinkedIn search
# Applied in order: first remove compound forms, then simple ones
_LEGAL_FORM_PATTERNS = [
    r"\bsociet[àáaÀÁA]\s+benefit\b",   # "società benefit" / "societá benefit"
    r"\bs\.?r\.?l\.?s\.?\b\.?",         # srls / s.r.l.s.
    r"\bs\.?r\.?l\.?\b\.?",             # srl / s.r.l.
    r"\bs\.?p\.?a\.?\b\.?",             # spa / s.p.a.
    r"\bs\.?a\.?s\.?\b\.?",             # sas / s.a.s.
    r"\bs\.?n\.?c\.?\b\.?",             # snc / s.n.c.
    r"\b&\s*c\.?\s*$",                   # trailing "& C." (before "di" so it's stripped first)
    r"\be\s+c\.?\s*$",                   # trailing "e C."
    r"\bdi\s+\S+(\s+\S+)*\s*$",         # trailing "di <name>" (\S+ to match & and accents)
]


def strip_legal_form(name: str) -> str:
    """Remove Italian legal form suffixes from a company name.

    Only modifies the name if a legal form is actually present.
    Returns the cleaned name, or the original if nothing matched.
    """
    cleaned = name.strip()
    for pattern in _LEGAL_FORM_PATTERNS:
        cleaned = re.sub(pattern, "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip().rstrip("- ,.")
    if cleaned and cleaned != name.strip():
        return cleaned
    return name.strip()


# Dotted legal form → compact version (S.R.L. → SRL, etc.)
_LEGAL_SIMPLIFY = [
    (r"\bs\.r\.l\.s\.?\b", "SRLS"),
    (r"\bs\.r\.l\.?\b", "SRL"),
    (r"\bs\.p\.a\.?\b", "SPA"),
    (r"\bs\.a\.s\.?\b", "SAS"),
    (r"\bs\.n\.c\.?\b", "SNC"),
]


def simplify_legal_punctuation(name: str) -> str:
    """Replace dotted legal forms with compact versions: S.R.L. → SRL."""
    result = name
    for pattern, replacement in _LEGAL_SIMPLIFY:
        result = re.sub(pattern, replacement, result, flags=re.IGNORECASE)
    return result.strip()


# ---------------------------------------------------------------------------
# Apify API helpers
# ---------------------------------------------------------------------------

def apify_run_actor(actor_id: str, input_data: dict, timeout: int = 300) -> dict:
    """Run an Apify actor synchronously and return the run metadata."""
    url = f"{APIFY_BASE_URL}/acts/{actor_id.replace('/', '~')}/runs"
    params = {"token": APIFY_API_TOKEN, "timeout": timeout, "waitForFinish": timeout}
    resp = requests.post(url, json=input_data, params=params, timeout=timeout + 30)
    resp.raise_for_status()
    return resp.json()["data"]


def apify_get_dataset_items(dataset_id: str, limit: int = 1000) -> list[dict]:
    """Fetch all items from an Apify dataset."""
    url = f"{APIFY_BASE_URL}/datasets/{dataset_id}/items"
    params = {"token": APIFY_API_TOKEN, "limit": limit, "format": "json"}
    resp = requests.get(url, params=params, timeout=60)
    resp.raise_for_status()
    return resp.json()


def run_actor_and_get_results(actor_id: str, input_data: dict, timeout: int = 300) -> list[dict]:
    """Run an actor and return its dataset items."""
    print(f"    Running {actor_id}...")
    run = apify_run_actor(actor_id, input_data, timeout=timeout)
    status = run.get("status")
    dataset_id = run.get("defaultDatasetId")
    if status != "SUCCEEDED":
        print(f"    WARNING: Actor run status = {status}")
        if not dataset_id:
            return []
    items = apify_get_dataset_items(dataset_id)
    print(f"    Got {len(items)} results")
    return items


# ---------------------------------------------------------------------------
# CSV helpers
# ---------------------------------------------------------------------------

def load_leads(csv_path: Path) -> list[dict]:
    with open(csv_path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def get_unique_sellers(leads: list[dict]) -> list[dict]:
    seen = set()
    sellers = []
    for lead in leads:
        sid = lead.get("buy_box_owner_seller_id", "").strip()
        name = lead.get("buy_box_owner", "").strip()
        if sid and sid not in seen:
            seen.add(sid)
            sellers.append({"seller_id": sid, "seller_name": name})
    return sellers


def save_csv(rows: list[dict], path: Path):
    if not rows:
        print(f"  No data to save for {path}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = list(rows[0].keys())
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    print(f"  Saved {len(rows)} rows to {path}")


def load_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


# ---------------------------------------------------------------------------
# Stage 1: Amazon Seller Page → Business Name
# ---------------------------------------------------------------------------

def stage1_amazon_sellers(leads_subset: list[dict], batch_size: int = 5) -> list[dict]:
    """
    Scrape seller info from product pages using junglee/amazon-seller-scraper.
    Input: product URLs (the actor visits the product page and extracts the seller).
    Output: business name, VAT, address, phone, email for each seller.
    """
    print("\n" + "=" * 60)
    print("STAGE 1: Amazon Seller Profiles (via product pages)")
    print(f"  {len(leads_subset)} product URLs to process")
    print("=" * 60)

    # Deduplicate by seller_id so we only scrape each seller once
    seen_sellers = set()
    urls_to_scrape = []
    for lead in leads_subset:
        sid = lead.get("buy_box_owner_seller_id", "").strip()
        url = lead.get("URL", "").strip()
        if sid and url and sid not in seen_sellers:
            seen_sellers.add(sid)
            urls_to_scrape.append({"url": url, "seller_id": sid, "seller_name": lead.get("buy_box_owner", "")})

    print(f"  {len(urls_to_scrape)} unique sellers to scrape")

    all_results = []

    for i in range(0, len(urls_to_scrape), batch_size):
        batch = urls_to_scrape[i:i + batch_size]
        batch_num = i // batch_size + 1
        total_batches = (len(urls_to_scrape) + batch_size - 1) // batch_size
        print(f"\n  Batch {batch_num}/{total_batches} ({len(batch)} products)")

        # Build a mapping from URL to seller info for matching results back
        url_to_seller = {item["url"]: item for item in batch}

        input_data = {
            "startUrls": [{"url": item["url"]} for item in batch],
            "maxItemsPerStartUrl": 1,
            "saveOnlySeller": True,
            "proxyCountry": "IT",
        }

        try:
            items = run_actor_and_get_results(ACTOR_SELLER_SCRAPER, input_data, timeout=180)
        except Exception as e:
            print(f"    ERROR in batch {batch_num}: {e}")
            items = []

        for item in items:
            seller_id = item.get("id", "")
            seller_name = item.get("name", "")
            biz_name = item.get("businessName", "")
            vat = item.get("VAT", "")
            phone = item.get("phone", "")
            email = item.get("email", "")

            # Address comes as a list: [street, city, province, zip, country]
            addr_parts = item.get("address", [])
            if isinstance(addr_parts, list):
                address = ", ".join(str(p) for p in addr_parts if p)
            else:
                address = str(addr_parts) if addr_parts else ""

            # Feedback stats
            positive_lifetime = item.get("positiveLifetime", "")
            feedback_lifetime = item.get("feedbackCountLifetime", "")

            display_name = biz_name or seller_name

            result = {
                "seller_id": seller_id,
                "seller_name": seller_name,
                "business_name": biz_name,
                "business_name_for_search": display_name,
                "vat_number": vat,
                "address": address,
                "phone": phone,
                "email": email,
                "positive_feedback_pct": positive_lifetime,
                "feedback_count": feedback_lifetime,
            }
            all_results.append(result)
            print(f"    {seller_name}: {biz_name or '(no biz name)'} | {email or '(no email)'} | {phone or '(no phone)'}")

        if i + batch_size < len(urls_to_scrape):
            time.sleep(2)

    found_names = sum(1 for r in all_results if r["business_name_for_search"])
    found_emails = sum(1 for r in all_results if r["email"])
    found_phones = sum(1 for r in all_results if r["phone"])
    print(f"\n  Stage 1 complete: {len(all_results)} profiles")
    print(f"    With business names: {found_names}")
    print(f"    With email: {found_emails}")
    print(f"    With phone: {found_phones}")
    return all_results


# ---------------------------------------------------------------------------
# Stage 2: LinkedIn — Search Company URL by Business Name
# ---------------------------------------------------------------------------

def stage2_linkedin_companies(profiles: list[dict]) -> list[dict]:
    """
    Search LinkedIn for each seller's company by business name.

    Strategy — progressive relaxation of the legal form:
      1. Seller name (brand, e.g. "Apaxil")
      2. Exact business name (e.g. "Pegasus Italia srl")
      3. Business name with simplified punctuation (e.g. "UNIONDERMA SRL" from "UNIONDERMA S.R.L.")
      4. Business name without legal form (e.g. "Pegasus Italia")
    Duplicates across steps are automatically skipped.

    Returns rows: seller_id, seller_name, linkedin_url, linkedin_name, linkedin_industry
    """
    print("\n" + "=" * 60)
    print("STAGE 2: LinkedIn Company Search")
    print("=" * 60)

    sellers_to_search = [p for p in profiles if p.get("seller_name") or p.get("business_name")]
    print(f"  {len(sellers_to_search)} sellers to search")

    if not sellers_to_search:
        print("  No seller names found - skipping Stage 2")
        return []

    results = []

    for idx, profile in enumerate(sellers_to_search, 1):
        sid = profile["seller_id"]
        seller_name = profile.get("seller_name", "").strip()
        biz_name = profile.get("business_name", "").strip()

        # Build search attempts with deduplication
        search_attempts = []
        seen_queries = set()

        def _add(label, query):
            q = query.strip()
            q_lower = q.lower()
            if q_lower and q_lower not in seen_queries:
                seen_queries.add(q_lower)
                search_attempts.append((label, q))

        # 1. Seller / brand name
        if seller_name:
            _add("seller name", seller_name)
        # 2-4. Business name variants (exact → simplified dots → no legal form)
        if biz_name:
            _add("business name (exact)", biz_name)
            _add("business name (no dots)", simplify_legal_punctuation(biz_name))
            _add("business name (no legal form)", strip_legal_form(biz_name))

        print(f"  [{idx}/{len(sellers_to_search)}] {seller_name} ({biz_name})")

        found = False
        for attempt_label, query in search_attempts:
            print(f"    Trying {attempt_label}: '{query}'...")

            input_data = {"keyword": query, "limit": 3}

            try:
                items = run_actor_and_get_results(ACTOR_LINKEDIN_COMPANY_SEARCH, input_data, timeout=60)
            except Exception as e:
                print(f"      ERROR: {e}")
                items = []

            # Filter out "not found" placeholder results
            items = [it for it in items if not it.get("message")]

            if items:
                best = items[0]
                li_url = best.get("company_url", "") or best.get("url", "")
                li_name = best.get("name", "")
                li_industry = best.get("industry", "")
                if li_url:
                    if not is_industry_relevant(li_industry):
                        print(f"      Skipped: {li_name} ({li_industry}) - irrelevant industry")
                    else:
                        results.append({
                            "seller_id": sid,
                            "seller_name": seller_name,
                            "linkedin_url": li_url,
                            "linkedin_name": li_name,
                            "linkedin_industry": li_industry,
                        })
                        print(f"      Found: {li_name} ({li_industry}) → {li_url}")
                        found = True
                        break
                else:
                    print(f"      No URL in result")
            else:
                print(f"      Not found")

            time.sleep(1)

        if not found:
            print(f"    Not found on LinkedIn with any name")

        time.sleep(1)

    print(f"\n  Stage 2 complete: {len(results)} companies found on LinkedIn")
    return results


# ---------------------------------------------------------------------------
# Stage 3: LinkedIn — List Employees + Roles for Each Company
# ---------------------------------------------------------------------------

def stage3_linkedin_people(companies: list[dict]) -> list[dict]:
    """
    List employees for each LinkedIn company found in Stage 2.

    Takes the companies list (from stage 2 output or CSV) and fetches
    employees for each one.
    """
    print("\n" + "=" * 60)
    print("STAGE 3: LinkedIn Employee Search")
    print("=" * 60)

    if not companies:
        print("  No companies from Stage 2 - skipping")
        return []

    # Build name→seller lookup for matching results back to sellers
    name_to_seller = {}
    all_urls = []
    for c in companies:
        sid = c["seller_id"]
        li_url = c.get("linkedin_url", "")
        li_name = c.get("linkedin_name", "").strip()
        if li_url:
            all_urls.append(li_url)
            if li_name:
                name_to_seller[li_name.lower()] = {
                    "seller_id": sid,
                    "seller_name": c.get("seller_name", sid),
                    "linkedin_url": li_url,
                }

    print(f"  {len(all_urls)} companies to search for employees")

    if not all_urls:
        print("  No LinkedIn company URLs - skipping employee search")
        return []

    # Single batch call for all companies
    max_per_company = 20
    input_data = {
        "companies": all_urls,
        "profileScraperMode": "Short ($4 per 1k)",
        "maxItems": len(all_urls) * max_per_company,
        "companyBatchMode": "one_by_one",
        "maxItemsPerCompany": max_per_company,
    }

    print(f"  Batch call: {len(all_urls)} companies, up to {input_data['maxItems']} profiles...")

    try:
        items = run_actor_and_get_results(ACTOR_LINKEDIN_EMPLOYEES, input_data, timeout=300)
    except Exception as e:
        print(f"    ERROR: {e}")
        items = []

    # Map results back to sellers via companyName
    all_people = []
    unmatched = 0

    for person in items:
        # harvestapi returns: firstName, lastName, linkedinUrl, currentPositions
        positions = person.get("currentPositions", [])

        # Match by companyName from currentPositions[0]
        company_name_raw = ""
        if positions and isinstance(positions, list):
            company_name_raw = positions[0].get("companyName", "")

        seller_info = name_to_seller.get(company_name_raw.lower()) if company_name_raw else None
        if not seller_info:
            unmatched += 1
            continue

        first = person.get("firstName", "")
        last = person.get("lastName", "")
        full_name = f"{first} {last}".strip() or person.get("fullName", "") or person.get("name", "")

        # Title is inside currentPositions[0].title
        if positions and isinstance(positions, list):
            title = positions[0].get("title", "")
        else:
            title = person.get("headline", "") or person.get("title", "")

        profile_url = person.get("linkedinUrl", "") or person.get("url", "") or person.get("profileUrl", "")
        loc = person.get("location", {})
        location = loc.get("linkedinText", "") if isinstance(loc, dict) else str(loc)

        all_people.append({
            "seller_id": seller_info["seller_id"],
            "company_name": seller_info["seller_name"],
            "company_linkedin_url": seller_info["linkedin_url"],
            "person_name": full_name,
            "person_title": title,
            "person_linkedin_url": profile_url,
            "person_location": location,
        })

    if unmatched:
        print(f"  Skipped {unmatched} profiles (company name didn't match any seller)")

    print(f"\n  Stage 3 complete: {len(all_people)} people found across {len(all_urls)} companies")
    return all_people


# ---------------------------------------------------------------------------
# Stage 4: Apollo-style Enrichment → Email + Phone
# ---------------------------------------------------------------------------

def stage4_apollo_enrichment(
    leads: list[dict],
    people: list[dict],
    top_n: int = DEFAULT_TOP_LEADS,
) -> list[dict]:
    """
    Like running Apollo on the interesting people to get their email and phone.
    Uses code_crafter/leads-finder (Apollo alternative) which searches by
    company domain + seniority to find verified contact details.

    Only runs on the top N sellers by revenue.
    """
    print("\n" + "=" * 60)
    print("STAGE 4: Apollo Enrichment (Email + Phone)")
    print("=" * 60)

    if not people:
        print("  No people from Stage 3 - skipping")
        return []

    # Get unique seller IDs that have people
    seller_ids_with_people = set(p["seller_id"] for p in people if p.get("person_name"))

    # Rank sellers by total revenue across their products
    seller_revenue = {}
    for lead in leads:
        sid = lead.get("buy_box_owner_seller_id", "").strip()
        if sid in seller_ids_with_people:
            try:
                revenue = float(lead.get("ASIN Revenue", "0") or "0")
            except ValueError:
                revenue = 0
            seller_revenue[sid] = seller_revenue.get(sid, 0) + revenue

    ranked = sorted(seller_revenue.items(), key=lambda x: x[1], reverse=True)
    top_sids = [sid for sid, rev in ranked[:top_n]]
    print(f"  Top {len(top_sids)} sellers by revenue selected for Apollo enrichment")

    if not top_sids:
        print("  No sellers to enrich")
        return []

    # For each top seller, find the best person (first one listed = highest seniority)
    # and look them up via leads-finder using their company name
    results = []

    for idx, sid in enumerate(top_sids, 1):
        # Get the people for this seller
        seller_people = [p for p in people if p["seller_id"] == sid]
        if not seller_people:
            continue

        best_person = seller_people[0]
        company = best_person["company_name"]
        person_name = best_person["person_name"]
        person_title = best_person["person_title"]

        print(f"  [{idx}/{len(top_sids)}] Apollo lookup: {person_name} at {company}...")

        # Build leads-finder query: search by company keywords + seniority
        input_data = {
            "fetch_count": 5,
            "file_name": f"seller_{sid}",
            "company_keywords": [company],
            "seniority_level": ["founder", "owner", "c_suite"],
            "contact_location": ["italy"],
            "email_status": ["validated"],
        }

        try:
            items = run_actor_and_get_results(ACTOR_LEADS_FINDER, input_data, timeout=120)
        except Exception as e:
            print(f"    ERROR: {e}")
            items = []

        if items:
            # Try to match by name, or take the first result
            matched = None
            for item in items:
                item_name = (item.get("name", "") or item.get("full_name", "")).lower()
                if person_name.lower() in item_name or item_name in person_name.lower():
                    matched = item
                    break
            if not matched:
                matched = items[0]

            results.append({
                "seller_id": sid,
                "company_name": company,
                "person_name": matched.get("name", "") or matched.get("full_name", "") or person_name,
                "person_title": matched.get("title", "") or matched.get("job_title", "") or person_title,
                "person_email": matched.get("email", "") or matched.get("work_email", ""),
                "person_phone": matched.get("phone", "") or matched.get("mobile_number", "") or matched.get("mobile", ""),
                "person_linkedin_url": matched.get("linkedin_url", "") or matched.get("linkedin", "") or best_person.get("person_linkedin_url", ""),
                "person_company_domain": matched.get("company_domain", "") or matched.get("domain", ""),
            })
            print(f"    Found: {matched.get('email', 'no email')}")
        else:
            results.append({
                "seller_id": sid,
                "company_name": company,
                "person_name": person_name,
                "person_title": person_title,
                "person_email": "",
                "person_phone": "",
                "person_linkedin_url": best_person.get("person_linkedin_url", ""),
                "person_company_domain": "",
            })
            print(f"    No results from Apollo")

        time.sleep(1)

    found_emails = sum(1 for r in results if r.get("person_email"))
    print(f"\n  Stage 4 complete: {found_emails}/{len(results)} contacts with verified email")
    return results


# ---------------------------------------------------------------------------
# Merge into final output
# ---------------------------------------------------------------------------

def merge_all(
    leads: list[dict],
    profiles: list[dict],
    companies: list[dict],
    people: list[dict],
    contacts: list[dict],
) -> list[dict]:
    """Merge all enrichment data back into the original leads."""
    print("\n" + "=" * 60)
    print("MERGING ALL STAGES")
    print("=" * 60)

    # Index by seller_id
    profile_map = {p["seller_id"]: p for p in profiles}
    company_map = {c["seller_id"]: c for c in companies}

    # For people: pick the best person per seller (first = highest seniority)
    people_map = {}
    for p in people:
        sid = p.get("seller_id", "")
        if sid and sid not in people_map:
            people_map[sid] = p

    contact_map = {c["seller_id"]: c for c in contacts}

    enriched = []
    for lead in leads:
        row = dict(lead)
        sid = lead.get("buy_box_owner_seller_id", "").strip()

        # Stage 1: Amazon seller profile
        prof = profile_map.get(sid, {})
        row["seller_business_name"] = prof.get("business_name", "") or prof.get("business_name_for_search", "")
        row["seller_vat"] = prof.get("vat_number", "")
        row["seller_address"] = prof.get("address", "")
        row["seller_phone_amazon"] = prof.get("phone", "")
        row["seller_email_amazon"] = prof.get("email", "")
        row["seller_feedback_pct"] = prof.get("positive_feedback_pct", "")
        row["seller_feedback_count"] = prof.get("feedback_count", "")

        # Stage 2-3: LinkedIn people
        person = people_map.get(sid, {})
        row["linkedin_company_url"] = person.get("company_linkedin_url", "")
        row["contact_person_name"] = person.get("person_name", "")
        row["contact_person_title"] = person.get("person_title", "")
        row["contact_linkedin_url"] = person.get("person_linkedin_url", "")

        # Stage 4: Apollo contacts
        contact = contact_map.get(sid, {})
        if contact:
            # Apollo data overrides/enriches LinkedIn data
            row["contact_person_name"] = contact.get("person_name", "") or row["contact_person_name"]
            row["contact_person_title"] = contact.get("person_title", "") or row["contact_person_title"]
            row["contact_linkedin_url"] = contact.get("person_linkedin_url", "") or row["contact_linkedin_url"]
        row["contact_email"] = contact.get("person_email", "")
        row["contact_phone"] = contact.get("person_phone", "")
        row["contact_company_domain"] = contact.get("person_company_domain", "")

        # Enrichment depth
        stage = 0
        if prof.get("business_name") or prof.get("address") or prof.get("phone"):
            stage = 1
        if company_map.get(sid):
            stage = 2
        if person.get("person_name"):
            stage = 3
        if contact.get("person_email") or contact.get("person_phone"):
            stage = 4
        row["enrichment_stage"] = stage

        enriched.append(row)

    return enriched


def print_summary(enriched: list[dict]):
    total = len(enriched)
    if total == 0:
        return

    # Count unique sellers
    unique_sellers = set(r.get("buy_box_owner_seller_id", "") for r in enriched)

    has_biz_name = sum(1 for r in enriched if r.get("seller_business_name"))
    has_address = sum(1 for r in enriched if r.get("seller_address"))
    has_phone = sum(1 for r in enriched if r.get("seller_phone_amazon") or r.get("contact_phone"))
    has_li_person = sum(1 for r in enriched if r.get("contact_person_name"))
    has_li_url = sum(1 for r in enriched if r.get("contact_linkedin_url"))
    has_email = sum(1 for r in enriched if r.get("contact_email"))
    has_contact_phone = sum(1 for r in enriched if r.get("contact_phone"))

    print("\n" + "=" * 60)
    print("ENRICHMENT COVERAGE REPORT")
    print("=" * 60)
    print(f"Total leads: {total}  |  Unique sellers: {len(unique_sellers)}")
    print()
    has_vat = sum(1 for r in enriched if r.get("seller_vat"))
    has_amz_email = sum(1 for r in enriched if r.get("seller_email_amazon"))

    print("  Stage 1 (Amazon seller page):")
    print(f"    Business name:      {has_biz_name:>3}/{total}")
    print(f"    VAT number:         {has_vat:>3}/{total}")
    print(f"    Business address:   {has_address:>3}/{total}")
    print(f"    Amazon email:       {has_amz_email:>3}/{total}")
    print(f"    Amazon phone:       {sum(1 for r in enriched if r.get('seller_phone_amazon')):>3}/{total}")
    print()
    print("  Stage 2-3 (LinkedIn company + people):")
    print(f"    Contact person:     {has_li_person:>3}/{total}")
    print(f"    LinkedIn profile:   {has_li_url:>3}/{total}")
    print()
    print("  Stage 4 (Apollo email+phone):")
    print(f"    Verified email:     {has_email:>3}/{total}")
    print(f"    Phone number:       {has_contact_phone:>3}/{total}")

    stage_counts = {}
    for r in enriched:
        s = r.get("enrichment_stage", 0)
        stage_counts[s] = stage_counts.get(s, 0) + 1

    print()
    print("  Enrichment depth:")
    labels = {
        0: "No data",
        1: "Amazon profile only",
        2: "Amazon + LinkedIn company",
        3: "Amazon + LinkedIn company + people",
        4: "Full (Amazon + LinkedIn + Apollo email/phone)",
    }
    for stage in sorted(stage_counts.keys()):
        print(f"    Stage {stage}: {stage_counts[stage]:>3} leads - {labels.get(stage, '')}")

    print("=" * 60)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Seller Contact Enrichment Pipeline")
    parser.add_argument("--stage", type=int, choices=[1, 2, 3, 4],
                        help="Run only this stage")
    parser.add_argument("--test", action="store_true",
                        help="Test mode: first 3 sellers only")
    parser.add_argument("--resume", action="store_true",
                        help="Resume using saved intermediate files")
    parser.add_argument("--top-leads", type=int, default=DEFAULT_TOP_LEADS,
                        help=f"How many top sellers for Apollo (stage 4, default: {DEFAULT_TOP_LEADS})")
    parser.add_argument("--input", type=str, default=str(INPUT_CSV))
    parser.add_argument("--dry-run", action="store_true",
                        help="Show cost estimate only")
    args = parser.parse_args()

    if not APIFY_API_TOKEN and not args.dry_run:
        print("ERROR: APIFY_API_TOKEN not set.")
        print("  export APIFY_API_TOKEN='apify_api_...'")
        sys.exit(1)

    input_path = Path(args.input)
    if not input_path.exists():
        print(f"ERROR: Input file not found: {input_path}")
        sys.exit(1)

    leads = load_leads(input_path)
    sellers = get_unique_sellers(leads)
    print(f"Loaded {len(leads)} leads with {len(sellers)} unique sellers")

    test_leads = None
    if args.test:
        sellers = sellers[:5]
        test_sids = set(s["seller_id"] for s in sellers)
        test_leads = [l for l in leads if l.get("buy_box_owner_seller_id", "").strip() in test_sids]
        print(f"*** TEST MODE: {len(sellers)} sellers, {len(test_leads)} leads ***")

    if args.dry_run:
        n = len(sellers)
        li_est = int(n * 0.6)  # estimate 60% found on LinkedIn
        top = min(args.top_leads, li_est)
        print(f"\n*** DRY RUN ***")
        print(f"\nStage 1: Amazon seller profiles")
        print(f"  {n} sellers × $0.0015 = ${n * 0.0015:.2f}")
        print(f"\nStage 2: LinkedIn company search")
        print(f"  {n} searches × $0.002 = ${n * 0.002:.2f}")
        print(f"\nStage 3: LinkedIn employee listing")
        print(f"  ~{li_est} companies × $0.02 start + ~5 people × $0.004 = ${li_est * 0.04:.2f}")
        print(f"\nStage 4: Apollo enrichment (top {top})")
        print(f"  {top} lookups × $0.02 start + ~3 leads × $0.002 = ${top * 0.026:.2f}")
        total = n * 0.0015 + n * 0.002 + li_est * 0.04 + top * 0.026
        print(f"\nEstimated total: ~${total:.2f}")
        return

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    run_stage = args.stage

    profiles = None
    companies = None
    people = None
    contacts = None

    # In test mode, use the filtered leads subset
    leads_for_stage1 = test_leads if args.test else leads

    # Stage 1: Amazon seller profiles
    if run_stage is None or run_stage == 1:
        profiles = stage1_amazon_sellers(leads_for_stage1)
        save_csv(profiles, STAGE1_OUTPUT)
    elif args.resume:
        profiles = load_csv(STAGE1_OUTPUT)
        print(f"Resumed Stage 1: {len(profiles)} profiles")

    # Stage 2: LinkedIn company search
    if run_stage is None or run_stage == 2:
        if profiles is None and args.resume:
            profiles = load_csv(STAGE1_OUTPUT)
        companies = stage2_linkedin_companies(profiles or [])
        save_csv(companies, STAGE2_OUTPUT)
    elif args.resume:
        companies = load_csv(STAGE2_OUTPUT)
        print(f"Resumed Stage 2: {len(companies)} companies")

    # Stage 3: LinkedIn employee search
    if run_stage is None or run_stage == 3:
        if companies is None and args.resume:
            companies = load_csv(STAGE2_OUTPUT)
        people = stage3_linkedin_people(companies or [])
        save_csv(people, STAGE3_OUTPUT)
    elif args.resume:
        people = load_csv(STAGE3_OUTPUT)
        print(f"Resumed Stage 3: {len(people)} people")

    # Stage 4: Apollo enrichment
    if run_stage is None or run_stage == 4:
        if people is None and args.resume:
            people = load_csv(STAGE3_OUTPUT)
        contacts = stage4_apollo_enrichment(leads, people or [], top_n=args.top_leads)
        save_csv(contacts, STAGE4_OUTPUT)
    elif args.resume:
        contacts = load_csv(STAGE4_OUTPUT)
        print(f"Resumed Stage 4: {len(contacts)} contacts")

    # Merge
    if profiles is None:
        profiles = load_csv(STAGE1_OUTPUT)
    if companies is None:
        companies = load_csv(STAGE2_OUTPUT) if STAGE2_OUTPUT.exists() else []
    if people is None:
        people = load_csv(STAGE3_OUTPUT) if STAGE3_OUTPUT.exists() else []
    if contacts is None:
        contacts = load_csv(STAGE4_OUTPUT) if STAGE4_OUTPUT.exists() else []

    enriched = merge_all(leads, profiles, companies, people, contacts)
    save_csv(enriched, FINAL_OUTPUT)
    print_summary(enriched)


if __name__ == "__main__":
    main()
