"""
config.py
---------
Central configuration for the PBRS (PC Build Recommendation System) scraper.

Everything that is likely to change (target URLs, output paths, request
behaviour) lives here so the rest of the codebase doesn't need to be touched
when Star Tech tweaks a category slug or you want to scrape more/fewer pages.

Source site: Star Tech Ltd (startech.com.bd) — the largest PC component
retailer in Bangladesh. Its category pages are public, unauthenticated,
and paginated with `?page=N`.
"""

from pathlib import Path

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
RAW_DIR = BASE_DIR / "data" / "raw"
PROCESSED_DIR = BASE_DIR / "data" / "processed"
RAW_DIR.mkdir(parents=True, exist_ok=True)
PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# Networking / politeness settings
# ---------------------------------------------------------------------------
BASE_URL = "https://www.startech.com.bd"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36 PBRS-DataCollector/1.0"
)
# Seconds to wait between requests. Keep this polite — we are a guest on
# someone else's server. 1.5-2.5s is a reasonable default for a student
# project scraping a few hundred pages.
REQUEST_DELAY_SECONDS = 1.8
REQUEST_TIMEOUT_SECONDS = 15
MAX_RETRIES = 3

# ---------------------------------------------------------------------------
# Category map
# ---------------------------------------------------------------------------
# `listing_url`   -> category page to paginate over (?page=N is appended)
# `csv_name`      -> output file under data/raw/
# `component_type`-> tag stored in every row, used later by feature_engineering.py
CATEGORIES = {
    "cpu": {
        "listing_url": f"{BASE_URL}/component/processor",
        "csv_name": "cpu_raw.csv",
        "component_type": "cpu",
    },
    "motherboard": {
        "listing_url": f"{BASE_URL}/component/motherboard",
        "csv_name": "motherboard_raw.csv",
        "component_type": "motherboard",
    },
    "gpu": {
        "listing_url": f"{BASE_URL}/component/graphics-card",
        "csv_name": "gpu_raw.csv",
        "component_type": "gpu",
    },
    "ram": {
        "listing_url": f"{BASE_URL}/component/ram",
        "csv_name": "ram_raw.csv",
        "component_type": "ram",
    },
    "psu": {
        "listing_url": f"{BASE_URL}/component/power-supply",
        "csv_name": "psu_raw.csv",
        "component_type": "psu",
    },
    "ssd": {
        "listing_url": f"{BASE_URL}/ssd",
        "csv_name": "ssd_raw.csv",
        "component_type": "storage",
    },
    "hdd": {
        "listing_url": f"{BASE_URL}/component/hard-disk-drive",
        "csv_name": "hdd_raw.csv",
        "component_type": "storage",
    },
    "case": {
        "listing_url": f"{BASE_URL}/component/casing",
        "csv_name": "case_raw.csv",
        "component_type": "case",
    },
    "cpu_cooler": {
        "listing_url": f"{BASE_URL}/component/CPU-Cooler",
        "csv_name": "cpu_cooler_raw.csv",
        "component_type": "cpu_cooler",
    },
}

# Columns every raw row will have, regardless of category, before
# category-specific spec columns are appended.
COMMON_FIELDS = [
    "component_type",
    "name",
    "brand",
    "price_bdt",
    "regular_price_bdt",
    "availability",
    "product_id",
    "product_url",
    "image_url",
    "bullet_specs",     # short feature bullets from the listing card
    "spec_raw_json",    # full label:value spec table from the detail page
    "source_site",
]
