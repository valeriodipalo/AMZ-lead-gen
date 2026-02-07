#!/usr/bin/env python3
"""
Buy Box mismatch analysis.

Identifies leads where the BlackBox seller is NOT the buy box owner,
meaning they're losing sales to a competitor who holds the buy box.

Usage:
    python3 js_buybox_analysis.py
"""

from pathlib import Path

import pandas as pd

# Resolve paths relative to project root (one level up from analysis/)
PROJECT_ROOT = Path(__file__).resolve().parent.parent
INPUT_CSV = str(PROJECT_ROOT / "output" / "enriched_leads_lqs.csv")
OUTPUT_CSV = str(PROJECT_ROOT / "output" / "buybox_mismatches.csv")


def main():
    df = pd.read_csv(INPUT_CSV)

    # Filter: seller and buy_box_owner both present, and they differ
    has_both = df["buy_box_owner"].notna() & df["Seller"].notna()
    candidates = df[has_both].copy()

    # Normalize for comparison
    candidates["_seller_norm"] = candidates["Seller"].str.lower().str.strip()
    candidates["_bb_norm"] = candidates["buy_box_owner"].str.lower().str.strip()

    # Mismatch = neither name is a substring of the other
    def is_mismatch(row):
        s = row["_seller_norm"]
        b = row["_bb_norm"]
        return s not in b and b not in s

    mismatches = candidates[candidates.apply(is_mismatch, axis=1)].copy()
    mismatches = mismatches.drop(columns=["_seller_norm", "_bb_norm"])
    mismatches = mismatches.sort_values("ASIN Revenue", ascending=False)

    # Select output columns
    cols = [
        "ASIN", "Brand", "Seller", "buy_box_owner",
        "Price", "ASIN Revenue", "ASIN Sales",
        "listing_quality_score", "lqs_priority",
        "total_fees", "estimated_net_margin",
        "Number of Active Sellers",
    ]
    output = mismatches[cols].copy()

    # Who's winning the buy box?
    bb_winners = output["buy_box_owner"].value_counts()
    amazon_steals = (output["buy_box_owner"].str.lower() == "amazon").sum()

    # Print report
    print("=" * 65)
    print("BUY BOX MISMATCH ANALYSIS")
    print("=" * 65)
    print(f"Total leads analyzed:     {len(candidates)}")
    print(f"Buy box mismatches:       {len(mismatches)} ({len(mismatches)/len(candidates)*100:.0f}%)")
    print(f"Of which lost to Amazon:  {amazon_steals}")
    print()

    print("--- ALL MISMATCHES (sorted by revenue) ---")
    print()
    for _, r in output.iterrows():
        lost_to = "AMAZON" if str(r["buy_box_owner"]).lower() == "amazon" else r["buy_box_owner"]
        print(f"  {r['ASIN']}  LQS:{int(r['listing_quality_score']):>2}  {r['lqs_priority']:<7}"
              f"  EUR {r['ASIN Revenue']:>7,.0f}/mo")
        print(f"    Seller:    {r['Seller']}")
        print(f"    Buy Box:   {lost_to}")
        print(f"    Price: EUR {r['Price']:.2f}  |  Margin: EUR {r['estimated_net_margin']:.2f}"
              f"  |  Active sellers: {int(r['Number of Active Sellers'])}")
        print()

    print("--- BUY BOX WINNERS RANKING ---")
    print("(Who is stealing the buy box most often)")
    print()
    for owner, count in bb_winners.head(10).items():
        print(f"  {count}x  {owner}")

    # Save
    output.to_csv(OUTPUT_CSV, index=False)
    print(f"\nSaved to: {OUTPUT_CSV} ({len(output)} rows)")


if __name__ == "__main__":
    main()
