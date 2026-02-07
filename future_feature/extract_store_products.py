#!/usr/bin/env python3
"""
Script to extract all products from an Amazon store using Rainforest API.
Fetches products from all store categories.
"""

import os
import requests
import json
import time
import argparse
import re
from typing import Optional


API_KEY = os.getenv("RAINFOREST_API_KEY", "")
BASE_URL = "https://api.rainforestapi.com/request"


def extract_page_id(url: str) -> Optional[str]:
    """Extract page ID from Amazon store URL."""
    match = re.search(r'/stores/page/([A-F0-9-]+)', url, re.IGNORECASE)
    return match.group(1) if match else None


def fetch_store_categories(store_id: str, amazon_domain: str = "amazon.it") -> list:
    """Fetch all categories from a store."""
    params = {
        "api_key": API_KEY,
        "type": "store",
        "store_id": store_id,
        "amazon_domain": amazon_domain
    }

    response = requests.get(BASE_URL, params=params, timeout=60)
    response.raise_for_status()
    data = response.json()

    categories = data.get("categories", [])
    store_info = data.get("store_info", {})

    print(f"Store: {store_info.get('name', 'Unknown')}")
    print(f"Found {len(categories)} categories")

    return categories


def fetch_category_products(
    page_id: str,
    category_name: str,
    amazon_domain: str = "amazon.it",
    max_pages: Optional[int] = None
) -> list:
    """Fetch all products from a specific category page."""
    all_products = []
    page = 1

    while True:
        print(f"  Fetching {category_name} - page {page}...")

        params = {
            "api_key": API_KEY,
            "type": "store",
            "store_id": page_id,
            "amazon_domain": amazon_domain,
            "page": page
        }

        try:
            response = requests.get(BASE_URL, params=params, timeout=60)
            response.raise_for_status()
            data = response.json()

            if "request_info" in data and not data["request_info"].get("success", True):
                print(f"  API Error: {data.get('request_info', {}).get('message', 'Unknown error')}")
                break

            products = data.get("store_results", [])

            if not products:
                if page == 1:
                    print(f"  No products in {category_name}")
                break

            # Add category info to each product
            for product in products:
                product["category"] = category_name

            all_products.extend(products)
            print(f"  Found {len(products)} products (Total from category: {len(all_products)})")

            pagination = data.get("pagination", {})
            has_next = pagination.get("has_next_page", False)

            if not has_next:
                break

            if max_pages and page >= max_pages:
                print(f"  Reached max pages limit ({max_pages})")
                break

            page += 1
            time.sleep(1)

        except requests.exceptions.RequestException as e:
            print(f"  Request error: {e}")
            break
        except json.JSONDecodeError as e:
            print(f"  JSON decode error: {e}")
            break

    return all_products


def fetch_all_store_products(
    store_id: str,
    amazon_domain: str = "amazon.it",
    max_pages_per_category: Optional[int] = None
) -> list:
    """Fetch all products from all categories in a store."""
    # Get all categories
    categories = fetch_store_categories(store_id, amazon_domain)

    all_products = []
    seen_asins = set()

    # Skip Home page, process unique category pages
    processed_page_ids = set()

    for category in categories:
        name = category.get("name", "Unknown")
        link = category.get("link", "")
        page_id = extract_page_id(link)

        if not page_id:
            continue

        # Skip if already processed (avoid duplicates)
        if page_id in processed_page_ids:
            continue

        # Skip home page (same as store_id)
        if page_id.upper() == store_id.upper():
            continue

        processed_page_ids.add(page_id)

        print(f"\nCategory: {name}")
        products = fetch_category_products(
            page_id,
            name,
            amazon_domain,
            max_pages_per_category
        )

        # Deduplicate by ASIN
        for product in products:
            asin = product.get("asin")
            if asin and asin not in seen_asins:
                seen_asins.add(asin)
                all_products.append(product)

        time.sleep(1)

    return all_products


def save_products(products: list, output_file: str):
    """Save products to a JSON file."""
    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(products, f, indent=2, ensure_ascii=False)
    print(f"\nSaved {len(products)} products to {output_file}")


def main():
    parser = argparse.ArgumentParser(description="Extract all products from an Amazon store")
    parser.add_argument("--store-id", required=True, help="Store ID (from home page URL)")
    parser.add_argument("--domain", default="amazon.it", help="Amazon domain (default: amazon.it)")
    parser.add_argument("--max-pages", type=int, help="Maximum pages per category")
    parser.add_argument("--output", "-o", default="store_products.json", help="Output file")

    args = parser.parse_args()

    print(f"Starting extraction from Amazon store...")
    print(f"Store ID: {args.store_id}")
    print(f"Domain: {args.domain}")

    products = fetch_all_store_products(
        store_id=args.store_id,
        amazon_domain=args.domain,
        max_pages_per_category=args.max_pages
    )

    if products:
        save_products(products, args.output)
        print(f"\nExtraction complete! Total unique products: {len(products)}")
    else:
        print("\nNo products found.")


if __name__ == "__main__":
    main()
