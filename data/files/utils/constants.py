"""
utils/constants.py

Static lookup tables shared by every pipeline.

Why this exists
----------------
Values like "brand spelling variants" or "which columns are safe to
drop" are *data*, not logic. Keeping them here (instead of hard-coded
inside common_cleaning.py) means:

  1. Updating a brand alias doesn't require touching pipeline code.
  2. Every component pipeline (CPU, GPU, RAM, ...) references the same
     source of truth, so "AMD" is normalized the same way everywhere.

This file will grow as component pipelines are built (e.g. socket
alias maps, chipset alias maps). For now it holds what
common_cleaning.py needs.
"""

from __future__ import annotations

from typing import Dict, Set

# ---------------------------------------------------------------------------
# Brand normalization
# ---------------------------------------------------------------------------
# Scraped e-commerce data almost never has consistent brand casing/spelling
# (e.g. "amd", "AMD ", "Amd", "ASRock" vs "Asrock"). Grouping products by
# brand for feature engineering (e.g. "avg price per brand") silently
# breaks if "AMD" and "amd" are treated as two different brands.
#
# Keys MUST be lowercase, stripped strings — normalize_brand_names() will
# lowercase + strip the incoming value before looking it up here.
BRAND_ALIASES: Dict[str, str] = {
    "amd": "AMD",
    "intel": "Intel",
    "nvidia": "NVIDIA",
    "asus": "ASUS",
    "rog": "ASUS",
    "msi": "MSI",
    "gigabyte": "Gigabyte",
    "asrock": "ASRock",
    "corsair": "Corsair",
    "cooler master": "Cooler Master",
    "coolermaster": "Cooler Master",
    "deepcool": "Deepcool",
    "thermaltake": "Thermaltake",
    "nzxt": "NZXT",
    "be quiet": "be quiet!",
    "be quiet!": "be quiet!",
    "seasonic": "Seasonic",
    "western digital": "Western Digital",
    "wd": "Western Digital",
    "samsung": "Samsung",
    "kingston": "Kingston",
    "adata": "ADATA",
    "xpg": "ADATA",
    "gskill": "G.Skill",
    "g.skill": "G.Skill",
    "g skill": "G.Skill",
    "crucial": "Crucial",
    "zotac": "ZOTAC",
    "gainward": "Gainward",
    "palit": "Palit",
    "colorful": "Colorful",
    "antec": "Antec",
    "lian li": "Lian Li",
}

# ---------------------------------------------------------------------------
# Compatibility-critical columns
# ---------------------------------------------------------------------------
# These columns feed the rule-based compatibility engine (CPU<->Motherboard
# socket matching, GPU length <-> case clearance, PSU wattage headroom,
# etc.). drop_unnecessary_columns() in common_cleaning.py refuses to drop
# any column whose *name* appears here, even if a component pipeline
# mistakenly asks for it to be dropped. This is a safety net, not a
# replacement for careful pipeline configuration.
#
# Column names are stored generically (as they appear within a single
# component's dataframe), since e.g. the CPU dataframe just has a
# `socket` column — the "CPU." prefix in the project spec only exists to
# disambiguate which component the column belongs to.
PROTECTED_COMPATIBILITY_COLUMNS: Set[str] = {
    "socket",
    "memory_type",
    "length",
    "max_gpu_length",
    "height",
    "max_cooler_height",
    "wattage",
    "recommended_psu",
    "form_factor",
    "chipset",
    "pcie_generation",
}
