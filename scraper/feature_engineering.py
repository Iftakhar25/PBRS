"""
feature_engineering.py
-----------------------
Turns the raw scraped CSVs (data/raw/*.csv) into ML-ready processed CSVs
(data/processed/*.csv).

What this step does
====================
1. Re-parses `bullet_specs` + `spec_raw_json` with the category-specific
   regex parsers in spec_parsers.py, producing clean typed columns
   (cores, socket, wattage, capacity_gb, ...).
2. Cleans price fields to plain floats and drops rows with no price
   (can't train a budget-aware recommender on unknown prices).
3. Builds a `model_key` (normalized name) and joins against
   data/benchmark_reference.csv to attach an approximate
   `performance_score` (1-100) and `tier_label` for CPUs and GPUs. This
   mirrors the synthetic-augmentation approach used in ScoreIQ: real
   scraped specs + a small curated reference table standing in for real
   benchmark data until you have something better (e.g. a scraped
   PassMark/TechPowerUp table).
4. Writes one processed CSV per category, plus `all_parts.csv` which
   stacks every category with a shared column set — handy for a single
   Streamlit selector or a first exploratory pass.

Run after main.py has populated data/raw/:
    python feature_engineering.py
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path

from config import CATEGORIES, PROCESSED_DIR, RAW_DIR
from spec_parsers import PARSERS, parse_storage
from utils import logger

BENCHMARK_PATH = Path(__file__).resolve().parent / "data" / "benchmark_reference.csv"


def load_benchmark_reference() -> dict[tuple[str, str], dict]:
    """{(category, model_key): {performance_score, tier_label}}"""
    ref = {}
    if not BENCHMARK_PATH.exists():
        logger.warning("No benchmark reference file found at %s", BENCHMARK_PATH)
        return ref
    with open(BENCHMARK_PATH, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            key = (row["category"], row["model_key"].strip().lower())
            ref[key] = {
                "performance_score": float(row["performance_score"]),
                "tier_label": row["tier_label"],
            }
    return ref


def make_model_key(name: str) -> str:
    """
    Normalize a product name down to the token sequence the benchmark
    reference table keys on, e.g.
      'AMD Ryzen 5 5600 Processor (Tray Box)' -> 'ryzen 5 5600'
      'ASUS RTX 4060 Ti Dual OC 8GB'          -> 'rtx 4060 ti'
    This is intentionally simple substring matching rather than fuzzy
    matching — good enough for a v1 seed table, and easy to extend.
    """
    text = name.lower()
    text = re.sub(r"\(.*?\)", " ", text)  # drop parenthetical notes
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def attach_benchmark(row: dict, category: str, benchmark_ref: dict) -> dict:
    if category not in ("cpu", "gpu"):
        return row
    model_key = make_model_key(row.get("name", ""))
    match = None
    # try exact key first, then "contains" fallback against all reference keys
    for (cat, ref_key), payload in benchmark_ref.items():
        if cat != category:
            continue
        if ref_key and ref_key in model_key:
            match = payload
            break
    row["performance_score"] = match["performance_score"] if match else None
    row["tier_label"] = match["tier_label"] if match else None
    return row


def clean_price(value) -> float | None:
    if value in (None, "", "None"):
        return None
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return None


def process_category(category_key: str, benchmark_ref: dict) -> list[dict]:
    cfg = CATEGORIES[category_key]
    raw_path = RAW_DIR / cfg["csv_name"]
    if not raw_path.exists():
        logger.warning("No raw file for %s at %s (run main.py first)", category_key, raw_path)
        return []

    processed_rows = []
    with open(raw_path, newline="", encoding="utf-8-sig") as f:
        for raw_row in csv.DictReader(f):
            bullet_specs = raw_row.get("bullet_specs", "") or ""
            try:
                spec_dict = json.loads(raw_row.get("spec_raw_json") or "{}")
            except json.JSONDecodeError:
                spec_dict = {}
            name = raw_row.get("name", "") or ""

            if category_key in ("ssd", "hdd"):
                parsed = parse_storage(bullet_specs, spec_dict, name, "storage")
            else:
                parser_fn = PARSERS.get(cfg["component_type"])
                parsed = parser_fn(bullet_specs, spec_dict, name) if parser_fn else {}

            price = clean_price(raw_row.get("price_bdt"))
            if price is None:
                # Can't use this row for a budget-aware recommender.
                continue

            row = {
                "component_type": cfg["component_type"],
                "name": name,
                "price_bdt": price,
                "regular_price_bdt": clean_price(raw_row.get("regular_price_bdt")),
                "availability": raw_row.get("availability"),
                "product_url": raw_row.get("product_url"),
                "image_url": raw_row.get("image_url"),
                "source_site": raw_row.get("source_site"),
                **parsed,
            }
            # parser-provided brand overrides raw listing brand only if raw is empty
            if not row.get("brand"):
                row["brand"] = raw_row.get("brand")

            row = attach_benchmark(row, cfg["component_type"], benchmark_ref)
            processed_rows.append(row)

    return processed_rows


def write_csv(rows: list[dict], path: Path):
    if not rows:
        logger.warning("Nothing to write for %s", path)
        return
    fieldnames = sorted({key for row in rows for key in row.keys()})
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    logger.info("Processed %d rows -> %s", len(rows), path)


def main():
    benchmark_ref = load_benchmark_reference()
    all_rows = []
    for category_key in CATEGORIES:
        rows = process_category(category_key, benchmark_ref)
        if rows:
            write_csv(rows, PROCESSED_DIR / f"{category_key}_processed.csv")
            all_rows.extend(rows)

    if all_rows:
        write_csv(all_rows, PROCESSED_DIR / "all_parts.csv")


if __name__ == "__main__":
    main()
