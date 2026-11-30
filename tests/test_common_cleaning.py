"""Tests for shared common-cleaning behavior."""

from __future__ import annotations

import pandas as pd

from pipelines.common_cleaning import CleaningConfig, run_common_cleaning


def _base_config(**overrides) -> CleaningConfig:
    cfg = CleaningConfig(
        required_columns=["name", "brand", "price_bdt"],
        numeric_columns=["price_bdt", "performance_score"],
        categorical_columns=["availability", "memory_type"],
        brand_column="brand",
        dedup_subset=["name"],
        impossible_value_rules={"price_bdt": (100, None)},
        no_impute_columns=["performance_score"],
        numeric_fill_strategy="median",
    )
    for key, value in overrides.items():
        setattr(cfg, key, value)
    return cfg


def test_unavailable_rows_are_removed():
    df = pd.DataFrame(
        {
            "name": ["CPU A", "CPU B", "CPU C", "CPU D"],
            "brand": ["AMD", "Intel", "AMD", "Intel"],
            "price_bdt": [10000, 12000, 9000, 11000],
            "availability": ["In Stock", "Out Of Stock", "Sold Out", "Up Coming"],
            "memory_type": ["DDR4", "DDR5", "DDR4", "DDR5"],
            "performance_score": [40.0, None, 20.0, 30.0],
        }
    )
    cleaned = run_common_cleaning(df, _base_config())
    assert list(cleaned["name"]) == ["CPU A"]
    assert set(cleaned["availability"]) == {"In Stock"}


def test_memory_type_casing_is_preserved():
    df = pd.DataFrame(
        {
            "name": ["RAM Kit"],
            "brand": ["Kingston"],
            "price_bdt": [5000],
            "availability": ["In Stock"],
            "memory_type": ["DDR4"],
            "performance_score": [None],
        }
    )
    cleaned = run_common_cleaning(df, _base_config())
    assert cleaned.loc[0, "memory_type"] == "DDR4"


def test_performance_score_is_not_imputed():
    df = pd.DataFrame(
        {
            "name": ["CPU A", "CPU B"],
            "brand": ["AMD", "Intel"],
            "price_bdt": [10000, 12000],
            "availability": ["In Stock", "In Stock"],
            "memory_type": ["DDR4", "DDR5"],
            "performance_score": [40.0, None],
        }
    )
    cleaned = run_common_cleaning(df, _base_config())
    assert pd.isna(cleaned.loc[cleaned["name"] == "CPU B", "performance_score"].iloc[0])
