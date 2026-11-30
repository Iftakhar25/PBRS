"""
main.py
-------
CLI entry point.

Examples
--------
Scrape just processors, 2 pages, with full detail-page specs:
    python main.py --category cpu --max-pages 2

Scrape everything (all categories), detail pages included (slow but thorough):
    python main.py --category all

Quick listing-only pass (no detail-page visits — much faster, less complete data):
    python main.py --category gpu --no-details

Dump raw HTML of the first CPU listing page for debugging selectors:
    python main.py --category cpu --debug-html
"""

from __future__ import annotations

import argparse
import csv

from config import CATEGORIES, RAW_DIR
from startech_scraper import fetch_soup, scrape_category
from utils import get_session, logger


def write_csv(rows: list[dict], path):
    if not rows:
        logger.warning("No rows to write for %s", path)
        return
    fieldnames = sorted({key for row in rows for key in row.keys()})
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    logger.info("Wrote %d rows -> %s", len(rows), path)


def run_debug_html(category_key: str):
    cfg = CATEGORIES[category_key]
    session = get_session()
    soup = fetch_soup(session, cfg["listing_url"])
    if soup is None:
        logger.error("Could not fetch listing page for debug dump.")
        return
    debug_path = RAW_DIR / "_debug_listing.html"
    debug_path.write_text(str(soup), encoding="utf-8")
    logger.info("Raw HTML saved to %s — open it in a browser or editor.", debug_path)


def main():
    parser = argparse.ArgumentParser(description="PBRS PC parts scraper (startech.com.bd)")
    parser.add_argument(
        "--category",
        choices=list(CATEGORIES.keys()) + ["all"],
        default="all",
        help="Which category to scrape (default: all)",
    )
    parser.add_argument(
        "--max-pages",
        type=int,
        default=None,
        help="Cap the number of listing pages per category (default: all pages)",
    )
    parser.add_argument(
        "--no-details",
        action="store_true",
        help="Skip visiting each product's detail page (faster, less complete spec data)",
    )
    parser.add_argument(
        "--debug-html",
        action="store_true",
        help="Save raw HTML of the first listing page and exit (for selector debugging)",
    )
    args = parser.parse_args()

    if args.debug_html:
        target = args.category if args.category != "all" else "cpu"
        run_debug_html(target)
        return

    targets = list(CATEGORIES.keys()) if args.category == "all" else [args.category]

    session = get_session()
    for cat_key in targets:
        cfg = CATEGORIES[cat_key]
        rows = scrape_category(
            session,
            category_key=cat_key,
            listing_url=cfg["listing_url"],
            component_type=cfg["component_type"],
            max_pages=args.max_pages,
            fetch_details=not args.no_details,
        )
        out_path = RAW_DIR / cfg["csv_name"]
        write_csv(rows, out_path)


if __name__ == "__main__":
    main()
