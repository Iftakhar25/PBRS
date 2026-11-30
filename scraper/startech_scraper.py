"""
startech_scraper.py
--------------------
Scraping logic for startech.com.bd category (listing) and product (detail)
pages.

Design notes / why it's written this way
=========================================
Star Tech's theme is a customized OpenCart build. OpenCart-family listing
pages almost always render each product card as:

    <div class="product-thumb" | "p-item">
        <div class="image"><a href="PRODUCT_URL"><img ...></a></div>
        <div class="caption">
            <h4><a href="PRODUCT_URL">Title</a></h4>
            <ul>...bullet specs...</ul>
            <p class="price">new_price old_price</p>
        </div>
    </div>

Rather than betting everything on one exact class name (themes get
tweaked and class names drift), the listing parser anchors on the most
structurally stable element — the `<h4><a>` product title link, which
every OpenCart-derived theme uses consistently for product cards — and
then walks *up* to the nearest common ancestor to pull the price and
bullet text that live alongside it. This makes the scraper noticeably
more resistant to minor CSS/markup changes than a scraper hard-coded to
one class name.

If Star Tech changes its markup enough to break this, run:
    python main.py --category cpu --debug-html
which dumps the raw HTML of the first listing page to
data/raw/_debug_listing.html so you can inspect it in a browser and
adjust the selectors in `parse_listing_page()` below.
"""

from __future__ import annotations

import re
from typing import Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from config import BASE_URL
from utils import (
    extract_spec_table,
    fetch_soup,
    find_all_prices,
    logger,
    read_meta_tags,
    spec_dict_to_json,
)

PRODUCT_TITLE_SELECTOR = "h4 a"


def get_page_count(soup: BeautifulSoup) -> int:
    """
    Star Tech shows 'Showing 1 to 20 of 120 (6 Pages)' at the bottom of a
    category listing. Fall back to scanning pagination links if that text
    isn't found, and fall back to 1 if neither works (still scrape page 1).
    """
    text = soup.get_text(" ", strip=True)
    match = re.search(r"\((\d+)\s*Pages?\)", text, re.IGNORECASE)
    if match:
        return int(match.group(1))

    page_numbers = []
    for a in soup.find_all("a", href=re.compile(r"[?&]page=\d+")):
        m = re.search(r"page=(\d+)", a["href"])
        if m:
            page_numbers.append(int(m.group(1)))
    return max(page_numbers) if page_numbers else 1


def parse_listing_page(soup: BeautifulSoup) -> list[dict]:
    """Extract lightweight product cards (title, url, price, bullets) from
    a single category listing page."""
    products = []
    seen_urls = set()

    for title_link in soup.select(PRODUCT_TITLE_SELECTOR):
        url = title_link.get("href")
        name = title_link.get_text(strip=True)
        if not url or not name or url in seen_urls:
            continue
        seen_urls.add(url)

        # Walk up to the card container so we can find price/bullets/image
        # that live as *siblings* of the title, not inside it.
        card = title_link
        for _ in range(6):  # don't walk up forever
            if card.parent is None:
                break
            card = card.parent
            classes = " ".join(card.get("class", []))
            if re.search(r"product|caption|p-item", classes, re.IGNORECASE):
                break

        card_text = card.get_text(" ", strip=True)
        prices = find_all_prices(card_text)
        current_price = prices[0] if prices else None
        regular_price = prices[1] if len(prices) > 1 else current_price

        bullets = []
        for li in card.find_all("li"):
            t = li.get_text(strip=True)
            if t:
                bullets.append(t)
        bullet_text = " | ".join(bullets)

        img_tag = card.find("img")
        image_url = None
        if img_tag:
            image_url = img_tag.get("data-src") or img_tag.get("src")

        products.append(
            {
                "name": name,
                "product_url": urljoin(BASE_URL, url),
                "price_bdt": current_price,
                "regular_price_bdt": regular_price,
                "bullet_specs": bullet_text,
                "image_url": urljoin(BASE_URL, image_url) if image_url else None,
            }
        )

    return products


def parse_detail_page(soup: BeautifulSoup) -> dict:
    """
    Pull the reliable structured fields (price, brand, availability,
    product id) from Open Graph / product meta tags, and the full
    specification table from the Specification tab.
    """
    meta = read_meta_tags(soup)
    spec = extract_spec_table(soup)

    price = meta.get("product:price:amount")
    result = {
        "brand": meta.get("product:brand"),
        "availability": meta.get("product:availability"),
        "product_id": meta.get("product:retailer_item_id"),
        "meta_price_bdt": float(price) if price else None,
        "spec_raw_json": spec_dict_to_json(spec),
        "spec_dict": spec,  # kept in-memory only; not written to CSV directly
    }
    return result


def scrape_category(
    session,
    category_key: str,
    listing_url: str,
    component_type: str,
    max_pages: Optional[int] = None,
    fetch_details: bool = True,
) -> list[dict]:
    """
    Scrape one category end-to-end: paginate the listing, optionally visit
    each product's detail page for the full spec table, and return a list
    of flat dict rows ready to write to CSV.
    """
    logger.info("=== Scraping category: %s ===", category_key)

    first_soup = fetch_soup(session, listing_url)
    if first_soup is None:
        logger.error("Could not load first page of %s, skipping category.", category_key)
        return []

    total_pages = get_page_count(first_soup)
    if max_pages:
        total_pages = min(total_pages, max_pages)
    logger.info("%s: %d page(s) to scrape", category_key, total_pages)

    all_rows: list[dict] = []
    for page_num in range(1, total_pages + 1):
        if page_num == 1:
            page_soup = first_soup
        else:
            page_url = f"{listing_url}?page={page_num}"
            page_soup = fetch_soup(session, page_url)
            if page_soup is None:
                continue

        cards = parse_listing_page(page_soup)
        logger.info("  page %d/%d: %d products found", page_num, total_pages, len(cards))

        for card in cards:
            row = {
                "component_type": component_type,
                "name": card["name"],
                "brand": None,
                "price_bdt": card["price_bdt"],
                "regular_price_bdt": card["regular_price_bdt"],
                "availability": None,
                "product_id": None,
                "product_url": card["product_url"],
                "image_url": card["image_url"],
                "bullet_specs": card["bullet_specs"],
                "spec_raw_json": "{}",
                "source_site": "startech.com.bd",
            }

            if fetch_details:
                detail_soup = fetch_soup(session, card["product_url"])
                if detail_soup is not None:
                    details = parse_detail_page(detail_soup)
                    row["brand"] = details["brand"]
                    row["availability"] = details["availability"]
                    row["product_id"] = details["product_id"]
                    row["spec_raw_json"] = details["spec_raw_json"]
                    # meta price is the most reliable current price; prefer
                    # it over the listing-card price when both exist
                    if details["meta_price_bdt"]:
                        row["price_bdt"] = details["meta_price_bdt"]

            all_rows.append(row)

    logger.info("%s: %d total products scraped", category_key, len(all_rows))
    return all_rows
