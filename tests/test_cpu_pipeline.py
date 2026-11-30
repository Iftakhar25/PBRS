"""Tests for CPU socket resolution."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from pipelines.cpu_pipeline import (
    apply_socket_reference,
    load_socket_reference,
    make_model_key,
    normalize_series,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SOCKET_REF = PROJECT_ROOT / "data" / "reference" / "cpu_socket_reference.csv"


def test_make_model_key_strips_noise():
    key = make_model_key("AMD Ryzen 5 5600X Processor (Tray Box)")
    assert key == "amd ryzen 5 5600x processor"


def test_socket_reference_resolves_catalog_models():
    ref = load_socket_reference(SOCKET_REF)
    df = pd.DataFrame(
        {
            "name": [
                "AMD Ryzen 5 5600X Processor",
                "Intel Core Ultra 5 245K Arrow Lake Processor",
                "Intel Pentium Gold G7400 Alder Lake Processor",
            ],
            "brand": ["AMD", "Intel", "Intel"],
            "series": ["Ryzen 5", "Core Ultra 5", "Pentium"],
            "generation": [None, None, None],
            "socket": [None, None, None],
        }
    )
    df = normalize_series(df)
    resolved = apply_socket_reference(df, ref)
    assert list(resolved["socket"]) == ["AM4", "LGA1851", "LGA1700"]
    assert set(resolved["socket_source"]) == {"reference"}


def test_naming_rule_fallback_when_reference_misses():
    ref = pd.DataFrame({"model_key": ["unrelated key"], "socket": ["AM4"]})
    df = pd.DataFrame(
        {
            "name": ["AMD Ryzen 5 5600 Processor"],
            "brand": ["AMD"],
            "series": ["Ryzen 5"],
            "generation": [None],
            "socket": [None],
        }
    )
    resolved = apply_socket_reference(df, ref)
    assert resolved.loc[0, "socket"] == "AM4"
    assert resolved.loc[0, "socket_source"] == "naming_rule"
