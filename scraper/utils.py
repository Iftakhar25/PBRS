"""
utils.py
--------
Small, reusable helpers: a polite requests.Session, HTML fetching with
retries, and generic parsing utilities (price strings -> numbers, meta-tag
reading, specification-table extraction).

Kept separate from the scraping logic so scraper code stays readable.
"""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Optional

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from config import (
    MAX_RETRIES,
    REQUEST_DELAY_SECONDS,
    REQUEST_TIMEOUT_SECONDS,
    USER_AGENT,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("pbrs_scraper")


def get_session() -> requests.Session:
    """A requests.Session configured with retries and a realistic header set."""
    session = requests.Session()
    retry_strategy = Retry(
        total=MAX_RETRIES,
        backoff_factor=1.5,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    adapter = HTTPAdapter(max_retries=retry_strategy)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update(
        {
            "User-Agent": USER_AGENT,
            "Accept-Language": "en-US,en;q=0.9",
        }
    )
    return session


def fetch_soup(
    session: requests.Session, url: str, delay: float = REQUEST_DELAY_SECONDS
) -> Optional[BeautifulSoup]:
    """
    GET a URL and return a parsed BeautifulSoup tree, or None on failure.
    Sleeps `delay` seconds *before* returning so every caller automatically
    rate-limits itself without having to remember to call time.sleep().
    """
    try:
        resp = session.get(url, timeout=REQUEST_TIMEOUT_SECONDS)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        return soup
    except requests.RequestException as exc:
        logger.warning("Failed to fetch %s: %s", url, exc)
        return None
    finally:
        time.sleep(delay)


# ---------------------------------------------------------------------------
# Price / text helpers
# ---------------------------------------------------------------------------
_PRICE_RE = re.compile(r"([\d,]+)\s*(?:৳|Tk|BDT)?", re.IGNORECASE)


def parse_price(text: str) -> Optional[float]:
    """
    Turn '14,500৳' or '৳ 14,500' or '14500' into 14500.0.
    Returns None if no number is found.
    """
    if not text:
        return None
    match = _PRICE_RE.search(text.replace("\xa0", " "))
    if not match:
        return None
    digits = match.group(1).replace(",", "")
    try:
        return float(digits)
    except ValueError:
        return None


def find_all_prices(text: str) -> list[float]:
    """Return every price-looking number in a blob of text, in order."""
    if not text:
        return []
    out = []
    for m in re.finditer(r"[\d][\d,]*(?=\s*৳)", text):
        val = parse_price(m.group(0))
        if val is not None:
            out.append(val)
    return out


# ---------------------------------------------------------------------------
# Open Graph / product meta tags
# ---------------------------------------------------------------------------
def read_meta_tags(soup: BeautifulSoup) -> dict:
    """
    Star Tech (and most OpenCart-based BD shops) embed structured
    `<meta property="product:...">` / og: tags on product detail pages.
    These are far more reliable than scraping visible DOM text because
    they rarely change even when the visual template does.
    """
    meta = {}
    for tag in soup.find_all("meta"):
        prop = tag.get("property") or tag.get("name")
        content = tag.get("content")
        if prop and content is not None:
            meta[prop] = content
    return meta


# ---------------------------------------------------------------------------
# Specification table extraction
# ---------------------------------------------------------------------------
def extract_spec_table(soup: BeautifulSoup) -> dict:
    """
    Parse the "Specification" tab on a Star Tech product page into a flat
    {label: value} dict.

    Star Tech (OpenCart-derived theme) renders this as a definition-style
    list inside the specification tab content. We defensively try a few
    common structural patterns because minor theme tweaks are common:

      1. <table> rows with two <td>/<th> cells            (label, value)
      2. <ul><li><b>Label</b> Value</li></ul>              (bold label prefix)
      3. <div class="row"><div>Label</div><div>Value</div>>

    If none of these match, we fall back to a generic text scrape of the
    specification container and return it under the key "_raw_text" so
    category-specific regex parsers still have something to work with.
    """
    spec: dict[str, str] = {}

    # Find a container that plausibly holds the specification tab.
    # OpenCart commonly uses id="tab-specification" for this tab.
    container = (
        soup.find(id=re.compile(r"tab-specification", re.I))
        or soup.find(attrs={"class": re.compile(r"specification", re.I)})
    )
    if container is None:
        return spec

    # Pattern 1: tables
    for row in container.find_all("tr"):
        cells = row.find_all(["td", "th"])
        if len(cells) >= 2:
            label = cells[0].get_text(strip=True)
            value = cells[1].get_text(" ", strip=True)
            if label:
                spec[label] = value

    if spec:
        return spec

    # Pattern 2: <li><b>Label</b> Value</li> or <li><strong>...
    for li in container.find_all("li"):
        bold = li.find(["b", "strong"])
        if bold:
            label = bold.get_text(strip=True)
            # value = full text minus the label prefix
            full_text = li.get_text(" ", strip=True)
            value = full_text[len(label):].strip(" :-")
            if label:
                spec[label] = value

    if spec:
        return spec

    # Pattern 3: label/value pairs inside sibling <div>s (two-column rows)
    for row in container.find_all(attrs={"class": re.compile(r"row", re.I)}):
        cols = row.find_all("div", recursive=False)
        if len(cols) >= 2:
            label = cols[0].get_text(strip=True)
            value = cols[1].get_text(" ", strip=True)
            if label:
                spec[label] = value

    if spec:
        return spec

    # Last resort: dump raw text so downstream regex parsers still have a shot
    spec["_raw_text"] = container.get_text("\n", strip=True)
    return spec


def spec_dict_to_json(spec: dict) -> str:
    try:
        return json.dumps(spec, ensure_ascii=False)
    except (TypeError, ValueError):
        return "{}"
