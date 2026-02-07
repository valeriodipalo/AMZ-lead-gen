# Vendora Lead Generation

Amazon seller research and product data extraction tool using Helium10 via Anchor Browser automation.

---

## CURRENT STATUS (Last Updated: Feb 3, 2026)

### Where We Left Off
Helium10 login triggers **email verification** for new browser sessions. The Anchor Browser session is not recognized by Helium10, so it sends a verification code to the account email.

### ASINs Pending Extraction
```
B0DNSYN3YR  (previously failed)
B0FPG3WH5C
B0DVLTV22W
B0DNTD77CX
B0DY8BKSP4
```

### To Resume Tomorrow

**Option A: Verify via Email (Quick)**
1. Say: "Log into Helium10 and extract data for the ASINs"
2. Claude will navigate to login page and enter credentials
3. When verification page appears, check email for the code/link
4. Click the verification link OR tell Claude the code
5. Extraction will proceed automatically

**Option B: Pre-authorize the Session**
1. Before starting Claude, manually log into Helium10 in a regular browser
2. Approve the verification email
3. Then tell Claude to continue - the account will be "warmed up"

### What Claude Should Do Next
1. Navigate to: Helium10 Listing Analyzer URL
2. Enter credentials from environment variables
3. Handle email verification (user must click link or provide code)
4. Once logged in, for each ASIN:
   - Enter ASIN in Listing Analyzer search
   - Extract: monthly_sales, monthly_revenue, BSR, LHS scores
   - Save to `helium10/output/helium10_data.csv`

---

## Project Overview

This project extracts Amazon product data for lead generation:
- **Amazon Store Scraping**: Extract products from Amazon storefronts using Rainforest API
- **Helium10 Data Extraction**: Get sales estimates, revenue, BSR, and LHS scores via browser automation

## Development Workflow

```bash
# 1. Activate virtual environment (if exists)
source helium10/venv/bin/activate

# 2. Run Python scripts
python3 helium10/helium10_extractor.py --input asins.csv

# 3. For store extraction
python3 extract_store_products.py --store-id <STORE_ID>
```

## Credentials & Configuration

### Anchor Browser
- **API Key**: Set via `ANCHOR_API_KEY` environment variable
- MCP server configured in Claude Code project settings

### Helium10 Login
- **URL**: `https://members.helium10.com/listing-analyzer`
- **Email**: Set via `HELIUM10_EMAIL` environment variable
- **Password**: Set via `HELIUM10_PASSWORD` environment variable
- **Email Verification**: Helium10 sends a verification code/link to the email for unrecognized sessions. User must approve manually.

### Rainforest API
- **API Key**: Set via `RAINFOREST_API_KEY` environment variable

## Key Files

```
Vendora-lead-gen/
├── extract_store_products.py   # Amazon store scraper (Rainforest API)
├── store_products.json         # Extracted store products
└── helium10/
    ├── config.py               # All configuration settings
    ├── helium10_extractor.py   # Main Helium10 extraction script
    ├── setup_extension.py      # One-time extension setup
    ├── explore_extension.py    # Interactive debugging tool
    ├── utils.py                # Helper functions
    ├── asins.csv               # Input ASINs to process
    └── output/                 # Extraction results
```

## Anchor Browser MCP Usage

When using Anchor Browser tools for Helium10 login:

1. **Create session** with stealth mode and proxy enabled
2. **Navigate** to Helium10 login page
3. **Fill credentials** using the values above
4. **Wait for redirect** to Listing Analyzer dashboard
5. **Take screenshot** to verify successful login

### Session Configuration
```javascript
{
  session: { proxy: { active: true } },
  browser: {
    captcha_solver: { active: true },
    extra_stealth: { active: true }
  }
}
```

## Anti-Patterns (Don't Do These)

- **Never hardcode API keys in scripts** - Use environment variables or config.py
- **Never skip delays between requests** - Amazon/Helium10 will block rapid requests
- **Never commit .env files** - Use .env.example as template
- **Don't use headless mode for Helium10** - Extension may not load properly
- **Don't forget to close browser sessions** - They cost money when left open

## Common Issues & Fixes

### Extension Not Loading
Run `python3 helium10/explore_extension.py` to debug. Re-run setup if needed.

### CAPTCHA Triggered
- Ensure `extra_stealth: true` in browser config
- Ensure `proxy: true` in session config
- Increase delays in `config.py`

### Selectors Changed
Helium10 updates their UI periodically. Use `explore_extension.py` to find current selectors.

## Output Formats

### Helium10 Data (CSV/JSON)
Columns: asin, title, price, monthly_sales, monthly_revenue, bsr, review_count, rating, lhs_overall_score, lhs_title_score, lhs_bullets_score, lhs_description_score, lhs_images_score, lhs_keywords_score

### Store Products (JSON)
Contains: asin, title, link, image, price, rating, review_count, category

## Notes

- Amazon domain default: `amazon.com` (configurable in config.py)
- Session timeout: 30 minutes max
- Always verify Helium10 login with screenshot before extraction
