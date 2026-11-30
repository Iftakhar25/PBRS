"""
pipelines/component_configs_reference.py

Reference `CleaningConfig` templates for every component type, verified
against representative synthetic data to confirm `common_cleaning.py`
works unmodified across CPU, GPU, RAM, Motherboard, SSD, PSU, Case, and
Cooler datasets.

This file is NOT meant to be imported and run as-is in production. Your
real scraped column names will differ slightly from these examples (as
they already do for CPU — e.g. `price_bdt` instead of `price`). Treat
each config below as a starting point: copy the relevant block into the
top of your real `gpu_pipeline.py`, `ram_pipeline.py`, etc., and adjust
column names to match your actual scraped CSV.

IMPORTANT CAVEAT - read before using these as-is
----------------------------------------------------
`drop_unnecessary_columns()` in common_cleaning.py refuses to drop any
column whose name exactly matches `PROTECTED_COMPATIBILITY_COLUMNS` in
utils/constants.py. That protection is an EXACT STRING MATCH. If your
real scraper names a column `gpu_length_mm` instead of `length`, or
`recommended_psu_w` instead of `recommended_psu`, the safety net will
NOT catch an accidental drop of that column, because the name doesn't
match.

Two ways to fix this once you know your real column names:
    1. Rename columns to match PROTECTED_COMPATIBILITY_COLUMNS right
       after loading each raw file (recommended - keeps naming
       consistent across all 8 component pipelines), e.g.:
           df = df.rename(columns={"gpu_length_mm": "length"})
    2. Add your actual column names as additional entries to
       PROTECTED_COMPATIBILITY_COLUMNS in utils/constants.py.

Option 1 is strongly preferred: consistent column names across
components also makes the future compatibility engine and feature
engineering code far simpler to write.
"""

from __future__ import annotations

from pipelines.common_cleaning import CleaningConfig

# ---------------------------------------------------------------------------
# CPU  (already validated against your real cpu_processed.csv)
# ---------------------------------------------------------------------------
CPU_CONFIG = CleaningConfig(
    required_columns=["name", "brand", "price_bdt", "cores", "threads"],
    numeric_columns=[
        "base_clock_ghz", "boost_clock_ghz", "cores", "threads", "generation",
        "memory_max_speed_mhz", "performance_score", "price_bdt", "tdp_w",
    ],
    categorical_columns=["availability", "component_type", "memory_type", "series", "tier_label"],
    brand_column="brand",
    drop_columns=["image_url", "l2_cache_mb", "l3_cache_mb", "regular_price_bdt", "product_url"],
    dedup_subset=["name"],
    impossible_value_rules={
        "price_bdt": (100, None),
        "cores": (1, 128),
        "threads": (1, 256),
        "tdp_w": (1, 500),
        "base_clock_ghz": (0.1, 10),
        "boost_clock_ghz": (0.1, 10),
        "performance_score": (0, 200),
    },
)

# ---------------------------------------------------------------------------
# GPU  (validated against real gpu_processed.csv, 552 rows)
# ---------------------------------------------------------------------------
# NOTE: the raw file uses `length_mm` and `recommended_psu_w`. Rename these
# to `length` / `recommended_psu` right after loading so they match
# PROTECTED_COMPATIBILITY_COLUMNS and get the drop-protection safety net:
#     df = df.rename(columns={"length_mm": "length", "recommended_psu_w": "recommended_psu"})
GPU_CONFIG = CleaningConfig(
    required_columns=["name", "brand", "price_bdt", "memory_gb"],
    numeric_columns=["memory_gb", "length", "pcie_version", "performance_score",
                      "price_bdt", "recommended_psu", "tdp_w"],
    categorical_columns=["availability", "component_type", "memory_type", "tier_label", "board_partner"],
    brand_column="brand",
    drop_columns=["image_url", "regular_price_bdt", "product_url"],
    dedup_subset=["name"],
    impossible_value_rules={
        "memory_gb": (1, 128),
        "length": (50, 500),
        "price_bdt": (1000, None),
        "tdp_w": (10, 700),
        "recommended_psu": (150, 2000),
        "performance_score": (0, 150),
        "pcie_version": (1, 6),
    },
)

# ---------------------------------------------------------------------------
# RAM  (validated against real ram_processed.csv, 391 rows - cleanest dataset so far)
# ---------------------------------------------------------------------------
RAM_CONFIG = CleaningConfig(
    required_columns=["name", "brand", "capacity_gb", "speed_mhz", "memory_type", "price_bdt"],
    numeric_columns=["capacity_gb", "speed_mhz", "price_bdt"],
    categorical_columns=["availability", "component_type", "memory_type", "kit_config"],
    brand_column="brand",
    drop_columns=["image_url", "regular_price_bdt", "product_url"],
    dedup_subset=["name"],
    impossible_value_rules={
        "capacity_gb": (1, 256),
        "speed_mhz": (800, 10000),
        "price_bdt": (500, None),
    },
)

# ---------------------------------------------------------------------------
# Motherboard
# ---------------------------------------------------------------------------
MOTHERBOARD_CONFIG = CleaningConfig(
    required_columns=["product_name", "brand", "socket", "memory_type"],
    numeric_columns=["price_bdt", "pcie_generation"],
    categorical_columns=["chipset", "memory_type", "form_factor"],
    brand_column="brand",
    dedup_subset=["product_name", "brand"],
    impossible_value_rules={
        "price_bdt": (500, None),
        "pcie_generation": (1, 6),
    },
)

# ---------------------------------------------------------------------------
# SSD
# ---------------------------------------------------------------------------
SSD_CONFIG = CleaningConfig(
    required_columns=["product_name", "brand", "capacity_gb", "interface"],
    numeric_columns=["capacity_gb", "pcie_generation", "read_speed_mbps", "write_speed_mbps", "price_bdt"],
    categorical_columns=["interface", "nand_type"],
    brand_column="brand",
    dedup_subset=["product_name", "brand"],
    impossible_value_rules={
        "capacity_gb": (16, 16000),
        "price_bdt": (500, None),
    },
)

# ---------------------------------------------------------------------------
# PSU
# ---------------------------------------------------------------------------
PSU_CONFIG = CleaningConfig(
    required_columns=["product_name", "brand", "wattage"],
    numeric_columns=["wattage", "price_bdt"],
    categorical_columns=["efficiency_rating", "modular"],
    brand_column="brand",
    dedup_subset=["product_name", "brand"],
    impossible_value_rules={"wattage": (150, 2000)},
)

# ---------------------------------------------------------------------------
# Case
# ---------------------------------------------------------------------------
CASE_CONFIG = CleaningConfig(
    required_columns=["product_name", "brand", "max_gpu_length"],
    numeric_columns=["max_gpu_length", "max_cooler_height", "price_bdt"],
    categorical_columns=["supported_motherboard_sizes"],
    brand_column="brand",
    dedup_subset=["product_name", "brand"],
    impossible_value_rules={"max_gpu_length": (100, 600)},
)

# ---------------------------------------------------------------------------
# Cooler
# ---------------------------------------------------------------------------
COOLER_CONFIG = CleaningConfig(
    required_columns=["product_name", "brand", "cooler_type"],
    numeric_columns=["height", "price_bdt"],
    categorical_columns=["cooler_type", "supported_sockets"],
    brand_column="brand",
    dedup_subset=["product_name", "brand"],
    impossible_value_rules={"height": (20, 300)},
)
