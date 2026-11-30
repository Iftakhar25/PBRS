"""
utils/constants.py

Static lookup tables shared by every pipeline.

Values like brand spelling variants and availability labels are *data*,
not logic. Keeping them here means every component pipeline normalizes
the same way.
"""

from __future__ import annotations

from typing import Dict, Set

# ---------------------------------------------------------------------------
# Brand normalization
# ---------------------------------------------------------------------------
# Keys MUST be lowercase, stripped strings.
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
# Availability
# ---------------------------------------------------------------------------
# Canonical labels after normalize_availability().
AVAILABILITY_ALIASES: Dict[str, str] = {
    "in stock": "In Stock",
    "out of stock": "Out Of Stock",
    "sold out": "Out Of Stock",
    "up coming": "Up Coming",
    "upcoming": "Up Coming",
    "pre order": "Pre Order",
    "pre-order": "Pre Order",
    "preorder": "Pre Order",
}

# Removed completely during common cleaning (user decision, Phase 2).
# Includes upcoming / pre-order — not currently purchaseable for builds.
# Not kept for performance-score coverage — expand benchmarks separately.
OUT_OF_STOCK_LABELS: Set[str] = {
    "Out Of Stock",
    "Up Coming",
    "Pre Order",
}

# ---------------------------------------------------------------------------
# Form-factor normalization (motherboard + case)
# ---------------------------------------------------------------------------
# Keys MUST be uppercase with spaces/hyphens stripped for lookup after
# a first pass of .upper().replace("-", "").replace(" ", "").
FORM_FACTOR_ALIASES: Dict[str, str] = {
    "ATX": "ATX",
    "MICROATX": "MICRO-ATX",
    "MATX": "MICRO-ATX",
    "MINIITX": "MINI-ITX",
    "ITX": "MINI-ITX",
    "EATX": "E-ATX",
    "EXTENDEDATX": "E-ATX",
}

# ---------------------------------------------------------------------------
# Socket normalization
# ---------------------------------------------------------------------------
SOCKET_ALIASES: Dict[str, str] = {
    "AM4": "AM4",
    "AM5": "AM5",
    "LGA1150": "LGA1150",
    "LGA1151": "LGA1151",
    "LGA1200": "LGA1200",
    "LGA1700": "LGA1700",
    "LGA1851": "LGA1851",
    "LGA2011": "LGA2011",
    "LGA20113": "LGA2011-3",
    "LGA2066": "LGA2066",
    "STR4": "sTR4",
    "STRX4": "sTRX4",
    "TR4": "TR4",
}

# ---------------------------------------------------------------------------
# Compatibility-critical columns
# ---------------------------------------------------------------------------
# drop_unnecessary_columns() refuses to drop these even if requested.
PROTECTED_COMPATIBILITY_COLUMNS: Set[str] = {
    "socket",
    "memory_type",
    "length",
    "length_mm",
    "max_gpu_length",
    "max_gpu_length_mm",
    "height",
    "max_cooler_height",
    "max_cooler_height_mm",
    "wattage",
    "recommended_psu",
    "recommended_psu_w",
    "form_factor",
    "form_factor_support",
    "chipset",
    "pcie_generation",
    "pcie_version",
    "socket_compatibility",
}
