#!/usr/bin/env python3
"""
Seller Contact Enrichment Pipeline

Replicates the manual lead research workflow:

  Stage 1: Amazon seller page → legal business name, address, phone
           (click seller under buy button → seller profile page)
  Stage 2: LinkedIn search with business name → company page → employees + roles
           (search company on LinkedIn, browse employees, see titles)
  Stage 3: Apollo-style enrichment → verified email + phone for interesting people
           (run Apollo/leads-finder on the decision makers you want to contact)

Usage:
    python3 enrich_seller_contacts.py --test          # 3 sellers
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
OUTPUT_DIR = Path("helium10/output")

STAGE1_OUTPUT = OUTPUT_DIR / "seller_profiles.csv"
STAGE2_OUTPUT = OUTPUT_DIR / "linkedin_people.csv"
STAGE3_OUTPUT = OUTPUT_DIR / "apollo_contacts.csv"
FINAL_OUTPUT = OUTPUT_DIR / "enriched_leads_full.csv"

AMAZON_DOMAIN_CODE = "it"
DEFAULT_TOP_LEADS = 15

# Actors
ACTOR_SELLER_SCRAPER = "axesso_data/amazon-seller-scraper"
ACTOR_LINKEDIN_COMPANY_SEARCH = "harvestapi/linkedin-company-search"
ACTOR_LINKEDIN_EMPLOYEES = "harvestapi/linkedin-company-employees"
ACTOR_LEADS_FINDER = "code_crafter/leads-finder"

# Boilerplate URLs to ignore from Amazon seller descriptions
IGNORED_URL_DOMAINS = [
    "ec.europa.eu", "europa.eu", "webgate.ec.europa.eu",
    "amazon.it", "amazon.com", "amazon.de", "amazon.co.uk",
    "amazon.fr", "amazon.es", "sellercentral.amazon",
]

# LinkedIn seniority filter IDs for decision makers
# 320=Owner/Partner, 310=CXO, 300=VP, 220=Director, 130=Strategic
SENIORITY_FILTER = ["320", "310", "300", "220"]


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

def stage1_amazon_sellers(sellers: list[dict], batch_size: int = 10) -> list[dict]:
    """
    Like clicking the seller name under the buy button on Amazon.
    Extracts: legal business name, address, phone from seller profile.
    """
    print("\n" + "=" * 60)
    print("STAGE 1: Amazon Seller Profiles")
    print(f"  {len(sellers)} sellers to look up")
    print("=" * 60)

    all_results = []

    for i in range(0, len(sellers), batch_size):
        batch = sellers[i:i + batch_size]
        batch_num = i // batch_size + 1
        total_batches = (len(sellers) + batch_size - 1) // batch_size
        print(f"\n  Batch {batch_num}/{total_batches} ({len(batch)} sellers)")

        input_data = {
            "input": [
                {"sellerId": s["seller_id"], "domainCode": AMAZON_DOMAIN_CODE}
                for s in batch
            ]
        }

        try:
            items = run_actor_and_get_results(ACTOR_SELLER_SCRAPER, input_data, timeout=120)
        except Exception as e:
            print(f"    ERROR in batch {batch_num}: {e}")
            items = []

        for item in items:
            details = item.get("sellerDetails", {}) or {}

            # Extract business name (key varies: "Business Name:", etc.)
            biz_name = ""
            for key in details:
                if "name" in key.lower() and "business" in key.lower():
                    biz_name = details[key]
                    break

            # Extract address (pipe-separated)
            address = ""
            for key in details:
                if "address" in key.lower():
                    raw = details[key]
                    if raw and "|" in raw:
                        address = ", ".join(p.strip() for p in raw.split("|") if p.strip())
                    else:
                        address = raw or ""
                    break

            # Use business name, fallback to Amazon store name
            display_name = biz_name or item.get("sellerName", "")

            result = {
                "seller_id": item.get("sellerId", ""),
                "seller_name": item.get("sellerName", ""),
                "business_name": biz_name,
                "business_name_for_search": display_name,  # What we'll search on LinkedIn
                "address": address,
                "phone": item.get("sellerContactPhone", ""),
                "rating": item.get("rating", ""),
                "review_count": item.get("countRating", ""),
            }
            all_results.append(result)

        if i + batch_size < len(sellers):
            time.sleep(2)

    found_names = sum(1 for r in all_results if r["business_name_for_search"])
    print(f"\n  Stage 1 complete: {len(all_results)} profiles, {found_names} with business names")
    return all_results


# ---------------------------------------------------------------------------
# Stage 2: LinkedIn — Search Company → List Employees + Roles
# ---------------------------------------------------------------------------

def stage2_linkedin_people(profiles: list[dict]) -> list[dict]:
    """
    Like searching a company name on LinkedIn, clicking into it,
    and browsing the employees to see who works there and their roles.

    Two sub-steps:
      2a: Search LinkedIn for company by business name → get company URL
      2b: List employees of that company filtered by seniority
    """
    print("\n" + "=" * 60)
    print("STAGE 2: LinkedIn Company Search + Employees")
    print("=" * 60)

    sellers_to_search = [p for p in profiles if p.get("business_name_for_search")]
    print(f"  {len(sellers_to_search)} sellers with business names to search")

    if not sellers_to_search:
        print("  No business names found - skipping Stage 2")
        return []

    # --- 2a: Search LinkedIn for each company name ---
    print("\n  --- Step 2a: Finding companies on LinkedIn ---")
    company_urls = {}  # seller_id -> linkedin company URL

    for idx, profile in enumerate(sellers_to_search, 1):
        name = profile["business_name_for_search"]
        sid = profile["seller_id"]
        print(f"  [{idx}/{len(sellers_to_search)}] Searching LinkedIn for '{name}'...")

        input_data = {
            "scraperMode": "short",
            "searchQuery": name,
            "locations": ["Italy"],
            "maxItems": 3,
        }

        try:
            items = run_actor_and_get_results(ACTOR_LINKEDIN_COMPANY_SEARCH, input_data, timeout=60)
        except Exception as e:
            print(f"    ERROR: {e}")
            items = []

        if items:
            # Take best match — first result from LinkedIn search
            best = items[0]
            li_url = best.get("url", "") or best.get("linkedInUrl", "") or best.get("companyUrl", "")
            if not li_url:
                # Try to construct from universalName
                uname = best.get("universalName", "") or best.get("companyId", "")
                if uname:
                    li_url = f"https://www.linkedin.com/company/{uname}"
            if li_url:
                company_urls[sid] = li_url
                print(f"    Found: {li_url}")
            else:
                print(f"    No URL in result")
        else:
            print(f"    Not found on LinkedIn")

        time.sleep(1)

    print(f"\n  Found {len(company_urls)} companies on LinkedIn")

    if not company_urls:
        print("  No LinkedIn companies found - skipping employee search")
        return []

    # --- 2b: Get employees for each company ---
    print("\n  --- Step 2b: Listing employees + roles ---")

    # Process companies one-by-one to map results back to sellers
    all_people = []

    for idx, (sid, company_url) in enumerate(company_urls.items(), 1):
        seller_name = next((p["business_name_for_search"] for p in profiles if p["seller_id"] == sid), sid)
        print(f"  [{idx}/{len(company_urls)}] Getting employees of '{seller_name}'...")

        # Don't filter by seniority — small Italian companies often
        # have 1-5 people, and the owner might not have formal seniority
        # tags. Just get everyone, we'll pick the decision maker ourselves.
        input_data = {
            "companies": [company_url],
            "profileScraperMode": "Short ($4 per 1k)",
            "maxItems": 10,
            "companyBatchMode": "one_by_one",
            "maxItemsPerCompany": 10,
        }

        try:
            items = run_actor_and_get_results(ACTOR_LINKEDIN_EMPLOYEES, input_data, timeout=120)
        except Exception as e:
            print(f"    ERROR: {e}")
            items = []

        for person in items:
            # harvestapi returns: firstName, lastName, linkedinUrl, currentPositions
            first = person.get("firstName", "")
            last = person.get("lastName", "")
            full_name = f"{first} {last}".strip() or person.get("fullName", "") or person.get("name", "")

            # Title is inside currentPositions[0].title
            positions = person.get("currentPositions", [])
            if positions and isinstance(positions, list):
                title = positions[0].get("title", "")
            else:
                title = person.get("headline", "") or person.get("title", "")

            profile_url = person.get("linkedinUrl", "") or person.get("url", "") or person.get("profileUrl", "")
            loc = person.get("location", {})
            location = loc.get("linkedinText", "") if isinstance(loc, dict) else str(loc)

            all_people.append({
                "seller_id": sid,
                "company_name": seller_name,
                "company_linkedin_url": company_url,
                "person_name": full_name,
                "person_title": title,
                "person_linkedin_url": profile_url,
                "person_location": location,
            })

        time.sleep(1)

    print(f"\n  Stage 2 complete: {len(all_people)} people found across {len(company_urls)} companies")
    return all_people


# ---------------------------------------------------------------------------
# Stage 3: Apollo-style Enrichment → Email + Phone
# ---------------------------------------------------------------------------

def stage3_apollo_enrichment(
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
    print("STAGE 3: Apollo Enrichment (Email + Phone)")
    print("=" * 60)

    if not people:
        print("  No people from Stage 2 - skipping")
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
    print(f"\n  Stage 3 complete: {found_emails}/{len(results)} contacts with verified email")
    return results


# ---------------------------------------------------------------------------
# Merge into final output
# ---------------------------------------------------------------------------

def merge_all(
    leads: list[dict],
    profiles: list[dict],
    people: list[dict],
    contacts: list[dict],
) -> list[dict]:
    """Merge all enrichment data back into the original leads."""
    print("\n" + "=" * 60)
    print("MERGING ALL STAGES")
    print("=" * 60)

    # Index by seller_id
    profile_map = {p["seller_id"]: p for p in profiles}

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
        row["seller_address"] = prof.get("address", "")
        row["seller_phone_amazon"] = prof.get("phone", "")

        # Stage 2: LinkedIn people
        person = people_map.get(sid, {})
        row["linkedin_company_url"] = person.get("company_linkedin_url", "")
        row["contact_person_name"] = person.get("person_name", "")
        row["contact_person_title"] = person.get("person_title", "")
        row["contact_linkedin_url"] = person.get("person_linkedin_url", "")

        # Stage 3: Apollo contacts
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
        if person.get("person_name"):
            stage = 2
        if contact.get("person_email") or contact.get("person_phone"):
            stage = 3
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
    print("  Stage 1 (Amazon seller page):")
    print(f"    Business name:      {has_biz_name:>3}/{total}")
    print(f"    Business address:   {has_address:>3}/{total}")
    print(f"    Amazon phone:       {sum(1 for r in enriched if r.get('seller_phone_amazon')):>3}/{total}")
    print()
    print("  Stage 2 (LinkedIn people):")
    print(f"    Contact person:     {has_li_person:>3}/{total}")
    print(f"    LinkedIn profile:   {has_li_url:>3}/{total}")
    print()
    print("  Stage 3 (Apollo email+phone):")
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
        2: "Amazon + LinkedIn people",
        3: "Full (Amazon + LinkedIn + Apollo email/phone)",
    }
    for stage in sorted(stage_counts.keys()):
        print(f"    Stage {stage}: {stage_counts[stage]:>3} leads - {labels.get(stage, '')}")

    print("=" * 60)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Seller Contact Enrichment Pipeline")
    parser.add_argument("--stage", type=int, choices=[1, 2, 3],
                        help="Run only this stage")
    parser.add_argument("--test", action="store_true",
                        help="Test mode: first 3 sellers only")
    parser.add_argument("--resume", action="store_true",
                        help="Resume using saved intermediate files")
    parser.add_argument("--top-leads", type=int, default=DEFAULT_TOP_LEADS,
                        help=f"How many top sellers for Apollo (stage 3, default: {DEFAULT_TOP_LEADS})")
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

    if args.test:
        sellers = sellers[:3]
        print(f"*** TEST MODE: {len(sellers)} sellers ***")

    if args.dry_run:
        n = len(sellers)
        li_est = int(n * 0.6)  # estimate 60% found on LinkedIn
        top = min(args.top_leads, li_est)
        print(f"\n*** DRY RUN ***")
        print(f"\nStage 1: Amazon seller profiles")
        print(f"  {n} sellers × $0.0015 = ${n * 0.0015:.2f}")
        print(f"\nStage 2: LinkedIn company search + employees")
        print(f"  Company search: {n} searches × $0.002 = ${n * 0.002:.2f}")
        print(f"  Employee listing: ~{li_est} companies × $0.02 start + ~5 people × $0.004 = ${li_est * 0.04:.2f}")
        print(f"\nStage 3: Apollo enrichment (top {top})")
        print(f"  {top} lookups × $0.02 start + ~3 leads × $0.002 = ${top * 0.026:.2f}")
        total = n * 0.0015 + n * 0.002 + li_est * 0.04 + top * 0.026
        print(f"\nEstimated total: ~${total:.2f}")
        return

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    run_stage = args.stage

    profiles = None
    people = None
    contacts = None

    # Stage 1
    if run_stage is None or run_stage == 1:
        profiles = stage1_amazon_sellers(sellers)
        save_csv(profiles, STAGE1_OUTPUT)
    elif args.resume:
        profiles = load_csv(STAGE1_OUTPUT)
        print(f"Resumed Stage 1: {len(profiles)} profiles")

    # Stage 2
    if run_stage is None or run_stage == 2:
        if profiles is None and args.resume:
            profiles = load_csv(STAGE1_OUTPUT)
        people = stage2_linkedin_people(profiles or [])
        save_csv(people, STAGE2_OUTPUT)
    elif args.resume:
        people = load_csv(STAGE2_OUTPUT)
        print(f"Resumed Stage 2: {len(people)} people")

    # Stage 3
    if run_stage is None or run_stage == 3:
        if people is None and args.resume:
            people = load_csv(STAGE2_OUTPUT)
        contacts = stage3_apollo_enrichment(leads, people or [], top_n=args.top_leads)
        save_csv(contacts, STAGE3_OUTPUT)
    elif args.resume:
        contacts = load_csv(STAGE3_OUTPUT)
        print(f"Resumed Stage 3: {len(contacts)} contacts")

    # Merge
    if profiles is None:
        profiles = load_csv(STAGE1_OUTPUT)
    if people is None:
        people = load_csv(STAGE2_OUTPUT) if STAGE2_OUTPUT.exists() else []
    if contacts is None:
        contacts = load_csv(STAGE3_OUTPUT) if STAGE3_OUTPUT.exists() else []

    enriched = merge_all(leads, profiles, people, contacts)
    save_csv(enriched, FINAL_OUTPUT)
    print_summary(enriched)


if __name__ == "__main__":
    main()
