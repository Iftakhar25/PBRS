"""Tests for motherboard-specific normalization."""

from __future__ import annotations

import pandas as pd

from pipelines.motherboard_pipeline import (
    normalize_form_factor,
    normalize_memory_type,
    normalize_socket,
    remove_combo_listings,
)


def test_form_factor_aliases():
    df = pd.DataFrame({"form_factor": ["EATX", "ITX", "MICRO ATX", "ATX", None]})
    out = normalize_form_factor(df)
    assert out["form_factor"].tolist()[:4] == ["E-ATX", "MINI-ITX", "MICRO-ATX", "ATX"]
    assert pd.isna(out["form_factor"].iloc[4])


def test_socket_aliases():
    df = pd.DataFrame({"socket": ["am5", "LGA 1700", "lga1851", None]})
    out = normalize_socket(df)
    assert out["socket"].tolist()[:3] == ["AM5", "LGA1700", "LGA1851"]
    assert pd.isna(out["socket"].iloc[3])


def test_memory_type_uppercased():
    df = pd.DataFrame({"memory_type": ["ddr5", "DDR4", "Unknown"]})
    out = normalize_memory_type(df)
    assert out["memory_type"].tolist()[:2] == ["DDR5", "DDR4"]
    assert pd.isna(out["memory_type"].iloc[2])


def test_combo_listings_removed():
    df = pd.DataFrame(
        {
            "name": [
                "MSI B650 Motherboard",
                "Intel Core i5 & Asus TUF Motherboard Combo",
            ]
        }
    )
    out = remove_combo_listings(df)
    assert list(out["name"]) == ["MSI B650 Motherboard"]
