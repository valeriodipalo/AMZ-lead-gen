"""
Jungle Scout API configuration.
"""

import os

# Jungle Scout API credentials
# Key Name: found on your JS Developer page next to the key
# API Key: the secret value generated once
JS_API_KEY_NAME = os.getenv("JS_API_KEY_NAME", "")
JS_API_KEY = os.getenv("JS_API_KEY", "")

# API base URL
JS_BASE_URL = "https://developer.junglescout.com"

# Default marketplace
JS_MARKETPLACE = "it"

# API call budget - we only have 60 free calls TOTAL
JS_CALL_BUDGET = 60  # Hard limit - script will refuse to exceed this

# Pagination
JS_PAGE_SIZE = 100  # Max allowed

# Retry settings
JS_MAX_RETRIES = 3
JS_RETRY_DELAY = 2  # seconds

# Input/Output paths
BLACKBOX_XLSX = "input/IT_AMAZON_blackBoxProducts_1_2026-02-06.xlsx"
OUTPUT_DIR = "output"
OUTPUT_CSV = f"{OUTPUT_DIR}/enriched_leads_lqs.csv"
