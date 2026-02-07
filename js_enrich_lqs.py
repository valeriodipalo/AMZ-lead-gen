#!/usr/bin/env python3
"""
Phase 1: Enrich BlackBox leads with Jungle Scout LQS, buy box, and fee data.

Reads the BlackBox XLSX export, queries Jungle Scout Product Database API,
and outputs an enriched CSV with lead priority flags.

Usage:
    # Set credentials
    export JS_API_KEY_NAME="your_key_name"
    export JS_API_KEY="your_api_key"

    # Run enrichment (all 160 ASINs)
    python3 js_enrich_lqs.py

    # Test with first 3 ASINs only
    python3 js_enrich_lqs.py --test
"""

import argparse
import os
import sys
from pathlib import Path

import pandas as pd

from js_api_client import JungleScoutClient, JungleScoutAPIError
from js_config import (
    JS_API_KEY_NAME, JS_API_KEY,
    BLACKBOX_XLSX, OUTPUT_DIR, OUTPUT_CSV,
)


def load_blackbox_data(xlsx_path: str) -> pd.DataFrame:
    """Load the BlackBox XLSX export."""
    print(f"Loading {xlsx_path}...")
    df = pd.read_excel(xlsx_path, engine="openpyxl")
    print(f"  Loaded {len(df)} rows, {len(df.columns)} columns")
    print(f"  ASIN column: {df['ASIN'].notna().sum()} valid ASINs")
    return df


def fetch_enrichment_data(client: JungleScoutClient, asins: list[str]) -> dict[str, dict]:
    """
    Query Jungle Scout for all ASINs and return a dict keyed by ASIN.

    The Product Database endpoint uses include_keywords to search by ASIN.
    With page[size]=100 and 160 ASINs, this should take ~2-3 API calls.
    """
    print(f"\nQuerying Jungle Scout Product Database for {len(asins)} ASINs...")
    raw_results = client.product_database_query(asins)
    print(f"  Received {len(raw_results)} results from API")

    enrichment = {}
    for result in raw_results:
        data = client.extract_product_data(result)
        asin = data["asin"]
        enrichment[asin] = data

    matched = len(enrichment)
    missing = len(asins) - matched
    print(f"  Matched: {matched}/{len(asins)} ASINs")
    if missing > 0:
        missing_asins = set(asins) - set(enrichment.keys())
        print(f"  Missing ({missing}): {', '.join(sorted(missing_asins)[:10])}")
        if missing > 10:
            print(f"    ...and {missing - 10} more")

    return enrichment


def compute_derived_fields(row: pd.Series) -> pd.Series:
    """Compute derived enrichment fields for a single row."""
    lqs = row.get("listing_quality_score")
    price = row.get("Price")
    total_fees = row.get("total_fees")
    seller = row.get("Seller", "")
    buy_box_owner = row.get("buy_box_owner", "")

    # LQS priority tier
    if pd.notna(lqs):
        lqs_val = float(lqs)
        if lqs_val <= 4:
            lqs_priority = "Hot"
        elif lqs_val <= 6:
            lqs_priority = "Warm"
        else:
            lqs_priority = "Cold"
    else:
        lqs_priority = "Unknown"

    # Estimated net margin (Price - total_fees)
    if pd.notna(price) and pd.notna(total_fees):
        estimated_net_margin = round(float(price) - float(total_fees), 2)
    else:
        estimated_net_margin = None

    # Buy box ownership check
    if pd.notna(seller) and pd.notna(buy_box_owner) and seller and buy_box_owner:
        # Fuzzy match: check if seller name appears in buy box owner or vice versa
        seller_lower = str(seller).lower().strip()
        bb_lower = str(buy_box_owner).lower().strip()
        owns_buy_box = seller_lower in bb_lower or bb_lower in seller_lower
    else:
        owns_buy_box = None

    return pd.Series({
        "estimated_net_margin": estimated_net_margin,
        "owns_buy_box": owns_buy_box,
        "lqs_priority": lqs_priority,
    })


def enrich_dataframe(df: pd.DataFrame, enrichment: dict[str, dict]) -> pd.DataFrame:
    """Merge enrichment data into the BlackBox dataframe."""
    # Create enrichment dataframe
    enrich_rows = []
    for asin in df["ASIN"]:
        data = enrichment.get(asin, {})
        enrich_rows.append(data)

    enrich_df = pd.DataFrame(enrich_rows)

    # Drop the redundant 'asin' column from enrichment (we already have ASIN)
    if "asin" in enrich_df.columns:
        enrich_df = enrich_df.drop(columns=["asin"])

    # Concatenate side by side
    enriched = pd.concat([df.reset_index(drop=True), enrich_df.reset_index(drop=True)], axis=1)

    # Compute derived fields
    derived = enriched.apply(compute_derived_fields, axis=1)
    enriched = pd.concat([enriched, derived], axis=1)

    return enriched


def print_summary(df: pd.DataFrame):
    """Print enrichment summary statistics."""
    total = len(df)
    has_lqs = df["listing_quality_score"].notna().sum()

    print("\n" + "=" * 60)
    print("ENRICHMENT SUMMARY")
    print("=" * 60)
    print(f"Total leads: {total}")
    print(f"LQS data available: {has_lqs}/{total} ({has_lqs/total*100:.0f}%)")

    if has_lqs > 0:
        lqs = df["listing_quality_score"].dropna()
        print(f"\nLQS Distribution:")
        print(f"  Mean: {lqs.mean():.1f}")
        print(f"  Median: {lqs.median():.1f}")
        print(f"  Min: {lqs.min():.0f}  Max: {lqs.max():.0f}")

        print(f"\nLead Priority Breakdown:")
        priority_counts = df["lqs_priority"].value_counts()
        for tier in ["Hot", "Warm", "Cold", "Unknown"]:
            count = priority_counts.get(tier, 0)
            pct = count / total * 100
            label = {
                "Hot": "Hot  (LQS 1-4) - Needs optimization badly",
                "Warm": "Warm (LQS 5-6) - Room for improvement",
                "Cold": "Cold (LQS 7-10) - Already well-optimized",
                "Unknown": "Unknown - No LQS data",
            }[tier]
            print(f"  {label}: {count} ({pct:.0f}%)")

    has_bb = df["buy_box_owner"].notna().sum()
    if has_bb > 0:
        owns = df["owns_buy_box"].sum() if "owns_buy_box" in df.columns else 0
        loses = has_bb - owns
        print(f"\nBuy Box Status:")
        print(f"  Owns buy box: {owns}")
        print(f"  Loses buy box: {loses} (opportunity for consulting)")

    has_margin = df["estimated_net_margin"].notna().sum()
    if has_margin > 0:
        margin = df["estimated_net_margin"].dropna()
        print(f"\nEstimated Net Margin (Price - Fees):")
        print(f"  Mean: EUR {margin.mean():.2f}")
        print(f"  Median: EUR {margin.median():.2f}")

    print("=" * 60)


def main():
    parser = argparse.ArgumentParser(description="Enrich BlackBox leads with Jungle Scout LQS data")
    parser.add_argument("--test", action="store_true", help="Test mode: only process first 3 ASINs")
    parser.add_argument("--input", default=BLACKBOX_XLSX, help=f"Input XLSX path (default: {BLACKBOX_XLSX})")
    parser.add_argument("--output", default=OUTPUT_CSV, help=f"Output CSV path (default: {OUTPUT_CSV})")
    args = parser.parse_args()

    # Check credentials
    key_name = JS_API_KEY_NAME
    api_key = JS_API_KEY
    if not key_name or not api_key:
        print("ERROR: Jungle Scout API credentials not set.")
        print("Set environment variables:")
        print("  export JS_API_KEY_NAME='your_key_name'")
        print("  export JS_API_KEY='your_api_key'")
        sys.exit(1)

    # Load data
    df = load_blackbox_data(args.input)
    asins = df["ASIN"].dropna().tolist()

    if args.test:
        test_asins = asins[:3]
        print(f"\n*** TEST MODE: Using only {len(test_asins)} ASINs: {test_asins} ***\n")
        asins = test_asins
        df = df[df["ASIN"].isin(asins)].copy()

    # Query API
    client = JungleScoutClient(key_name=key_name, api_key=api_key)
    try:
        enrichment = fetch_enrichment_data(client, asins)
    except JungleScoutAPIError as e:
        print(f"\nAPI Error: {e}")
        if e.status_code == 401:
            print("Check your JS_API_KEY_NAME and JS_API_KEY environment variables.")
        elif e.status_code == 403:
            print("Your API key may not have access to marketplace=it.")
        sys.exit(1)

    # Enrich
    enriched = enrich_dataframe(df, enrichment)

    # Save
    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    enriched.to_csv(args.output, index=False)
    print(f"\nSaved enriched data to: {args.output}")
    print(f"  Rows: {len(enriched)}, Columns: {len(enriched.columns)}")

    # Summary
    print_summary(enriched)


if __name__ == "__main__":
    main()
