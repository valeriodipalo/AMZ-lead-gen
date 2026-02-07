"""
Jungle Scout API client for Product Database queries.

Usage:
    from js_api_client import JungleScoutClient

    client = JungleScoutClient(key_name="MY_KEY", api_key="MY_SECRET")
    results = client.product_database_query(asins=["B06XWYQFQP", "B00VXDQ46W"])
"""

import json
import time
from pathlib import Path
import requests
from urllib.parse import urlparse, parse_qs
from js_config import (
    JS_BASE_URL, JS_MARKETPLACE, JS_PAGE_SIZE,
    JS_MAX_RETRIES, JS_RETRY_DELAY, JS_CALL_BUDGET,
)

# Persistent call counter file — survives across script runs
CALL_LOG_FILE = Path(__file__).parent / "output" / ".js_api_calls.json"


class JungleScoutAPIError(Exception):
    """Raised when the Jungle Scout API returns an error."""
    def __init__(self, status_code, errors):
        self.status_code = status_code
        self.errors = errors
        detail = "; ".join(e.get("detail", e.get("title", "Unknown")) for e in errors)
        super().__init__(f"JS API {status_code}: {detail}")


class JungleScoutClient:
    """Client for Jungle Scout's REST API (JSON:API format)."""

    def __init__(self, key_name: str, api_key: str, marketplace: str = JS_MARKETPLACE):
        self.base_url = JS_BASE_URL
        self.marketplace = marketplace
        self.budget = JS_CALL_BUDGET
        self.calls_this_session = 0
        self.session = requests.Session()
        self.session.headers.update({
            "Authorization": f"{key_name}:{api_key}",
            "X-API-Type": "junglescout",
            "Accept": "application/vnd.junglescout.v1+json",
            "Content-Type": "application/vnd.api+json",
        })
        # Load persistent call counter
        self._load_call_log()
        remaining = self.budget - self.total_calls_ever
        print(f"[Budget] {self.total_calls_ever}/{self.budget} API calls used. {remaining} remaining.")
        if remaining <= 0:
            raise RuntimeError(f"API call budget exhausted! {self.total_calls_ever} calls already made.")

    def _load_call_log(self):
        """Load the persistent call counter from disk."""
        if CALL_LOG_FILE.exists():
            data = json.loads(CALL_LOG_FILE.read_text())
            self.total_calls_ever = data.get("total_calls", 0)
        else:
            self.total_calls_ever = 0

    def _save_call_log(self):
        """Save the persistent call counter to disk."""
        CALL_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        CALL_LOG_FILE.write_text(json.dumps({
            "total_calls": self.total_calls_ever,
            "budget": self.budget,
        }, indent=2))

    def _check_budget(self):
        """Raise if we'd exceed the call budget."""
        remaining = self.budget - self.total_calls_ever
        if remaining <= 0:
            raise RuntimeError(
                f"STOPPING: API call budget exhausted ({self.total_calls_ever}/{self.budget} used). "
                f"Will not make more calls."
            )

    def _request(self, method: str, path: str, params: dict = None, json_body: dict = None) -> dict:
        """Make an API request with retries, error handling, and budget tracking."""
        self._check_budget()

        url = f"{self.base_url}{path}"
        if params is None:
            params = {}
        params["marketplace"] = self.marketplace

        for attempt in range(1, JS_MAX_RETRIES + 1):
            try:
                # Count every actual HTTP request against the budget
                self.total_calls_ever += 1
                self.calls_this_session += 1
                self._save_call_log()
                remaining = self.budget - self.total_calls_ever
                print(f"  [API call #{self.total_calls_ever} | {remaining} remaining] {method} {path}")

                resp = self.session.request(method, url, params=params, json=json_body, timeout=30)

                if resp.status_code == 429:
                    wait = JS_RETRY_DELAY * attempt
                    print(f"  Rate limited (429). Waiting {wait}s before retry {attempt}/{JS_MAX_RETRIES}...")
                    time.sleep(wait)
                    continue

                data = resp.json()

                if resp.status_code >= 400:
                    errors = data.get("errors", [{"title": f"HTTP {resp.status_code}"}])
                    raise JungleScoutAPIError(resp.status_code, errors)

                return data

            except requests.exceptions.RequestException as e:
                if attempt == JS_MAX_RETRIES:
                    raise
                wait = JS_RETRY_DELAY * attempt
                print(f"  Request error: {e}. Retrying in {wait}s ({attempt}/{JS_MAX_RETRIES})...")
                time.sleep(wait)

        raise RuntimeError("Max retries exceeded")

    def _paginated_post(self, path: str, body: dict, page_size: int = JS_PAGE_SIZE) -> list:
        """
        Make a paginated POST request, collecting all pages.

        For POST endpoints, the same request body must be sent with each page request.
        The next page URL comes from links['next'] in the response.
        """
        params = {"page[size]": page_size}
        all_results = []
        page_num = 1

        while True:
            print(f"  Fetching page {page_num}...")
            data = self._request("POST", path, params=params, json_body=body)

            results = data.get("data", [])
            all_results.extend(results)

            total = data.get("meta", {}).get("total_items", "?")
            print(f"  Got {len(results)} results (total available: {total})")

            # Check for next page
            next_url = data.get("links", {}).get("next")
            if not next_url or not results:
                break

            # Extract cursor from next URL and add to params
            parsed = urlparse(next_url)
            qs = parse_qs(parsed.query)
            cursor = qs.get("page[cursor]", [None])[0]
            if not cursor:
                break

            params["page[cursor]"] = cursor
            page_num += 1
            time.sleep(0.5)  # Small delay between pages

        return all_results

    def product_database_query(self, asins: list[str], min_price: float = 0.01, max_price: float = 99999) -> list[dict]:
        """
        Query the Product Database for specific ASINs.

        Uses include_keywords with ASINs to look up specific products.
        Auto-batches if more than 100 ASINs (API limit per request).

        Returns:
            List of raw API result dicts (JSON:API resource objects)
        """
        BATCH_SIZE = 100
        all_results = []

        for i in range(0, len(asins), BATCH_SIZE):
            batch = asins[i:i + BATCH_SIZE]
            batch_num = i // BATCH_SIZE + 1
            total_batches = (len(asins) + BATCH_SIZE - 1) // BATCH_SIZE
            print(f"\n  Batch {batch_num}/{total_batches}: {len(batch)} ASINs")

            body = {
                "data": {
                    "type": "product_database_query",
                    "attributes": {
                        "include_keywords": batch,
                        "min_price": min_price,
                        "max_price": max_price,
                    }
                }
            }

            results = self._paginated_post("/api/product_database_query", body)
            all_results.extend(results)

        return all_results

    @staticmethod
    def extract_product_data(result: dict) -> dict:
        """
        Extract enrichment fields from a single product_database_result.

        Args:
            result: A single item from the API 'data' array

        Returns:
            Dict with ASIN as key identifier and enrichment fields
        """
        attrs = result.get("attributes", {})
        result_id = result.get("id", "")
        # ID format is "marketplace/ASIN", e.g. "it/B06XWYQFQP"
        asin = result_id.split("/", 1)[-1] if "/" in result_id else result_id

        fees = attrs.get("fee_breakdown") or {}

        return {
            "asin": asin,
            "listing_quality_score": attrs.get("listing_quality_score"),
            "buy_box_owner": attrs.get("buy_box_owner"),
            "buy_box_owner_seller_id": attrs.get("buy_box_owner_seller_id"),
            "fba_fee": fees.get("fba_fee"),
            "referral_fee": fees.get("referral_fee"),
            "variable_closing_fee": fees.get("variable_closing_fee"),
            "total_fees": fees.get("total_fees"),
            "js_30d_revenue": attrs.get("approximate_30_day_revenue"),
            "js_30d_units": attrs.get("approximate_30_day_units_sold"),
            "js_seller_type": attrs.get("seller_type"),
            "js_num_sellers": attrs.get("number_of_sellers"),
            "js_date_first_available": attrs.get("date_first_available"),
        }
