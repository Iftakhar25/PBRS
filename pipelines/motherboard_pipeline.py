"""
pipelines/motherboard_pipeline.py

Motherboard cleaning pipeline:

    1. load_data
    2. basic inspection
    3. common cleaning
    4. component-specific normalization (socket, form factor, memory, chipset)
    5. validation
    6. light feature engineering
    7. save_dataset

Run:
    python -m pipelines.motherboard_pipeline
"""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from pipelines.common_cleaning import CleaningConfig, run_common_cleaning
from utils.constants import FORM_FACTOR_ALIASES, SOCKET_ALIASES
from utils.helpers import get_logger, log_shape_change

logger = get_logger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INPUT_PATH = PROJECT_ROOT / "data" / "processed" / "motherboard_processed.csv"
DEFAULT_OUTPUT_PATH = PROJECT_ROOT / "data" / "processed" / "motherboard_cleaned.csv"

MOTHERBOARD_CONFIG = CleaningConfig(
    required_columns=["name", "brand", "price_bdt", "socket", "memory_type"],
    numeric_columns=[
        "price_bdt",
        "pcie_version",
        "m2_slots",
        "max_memory_gb",
        "memory_slots",
    ],
    categorical_columns=[
        "availability",
        "component_type",
        "chipset",
        "form_factor",
        "memory_type",
        "socket",
    ],
    brand_column="brand",
    drop_columns=["image_url", "regular_price_bdt"],
    dedup_subset=["name"],
    impossible_value_rules={
        "price_bdt": (500, None),
        "pcie_version": (1, 6),
        "m2_slots": (0, 12),
        "memory_slots": (1, 16),
        "max_memory_gb": (4, 1024),
    },
    # Compatibility fields must never be invented.
    no_impute_columns=[
        "socket",
        "memory_type",
        "form_factor",
        "chipset",
        "pcie_version",
        "m2_slots",
        "max_memory_gb",
        "memory_slots",
    ],
    numeric_fill_strategy=None,
)


def _canonical_token(value: object) -> str | None:
    if pd.isna(value):
        return None
    text = str(value).strip().upper()
    if text in {"", "NAN", "NONE", "NULL", "UNKNOWN"}:
        return None
    return re.sub(r"[^A-Z0-9]", "", text)


def normalize_socket(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize motherboard socket labels to canonical forms."""
    df = df.copy()
    if "socket" not in df.columns:
        return df

    def _norm(value: object) -> object:
        token = _canonical_token(value)
        if token is None:
            return pd.NA
        return SOCKET_ALIASES.get(token, token)

    df["socket"] = df["socket"].apply(_norm)
    return df


def normalize_form_factor(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize form-factor aliases (EATX, ITX, MICRO ATX, ...)."""
    df = df.copy()
    if "form_factor" not in df.columns:
        return df

    def _norm(value: object) -> object:
        token = _canonical_token(value)
        if token is None:
            return pd.NA
        return FORM_FACTOR_ALIASES.get(token, token)

    before_null = int(df["form_factor"].isna().sum())
    df["form_factor"] = df["form_factor"].apply(_norm)
    unknown = sorted(
        {
            v
            for v in df["form_factor"].dropna().unique()
            if v not in set(FORM_FACTOR_ALIASES.values())
        }
    )
    if unknown:
        logger.warning("Unrecognized form_factor value(s): %s", unknown)
    after_null = int(df["form_factor"].isna().sum())
    logger.info(
        "form_factor normalize: nulls %d -> %d",
        before_null,
        after_null,
    )
    return df


def normalize_memory_type(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    if "memory_type" not in df.columns:
        return df
    mem = df["memory_type"].astype("string").str.strip().str.upper()
    mem = mem.mask(mem.isin({"UNKNOWN", "NAN", "NONE", "NULL", ""}), pd.NA)
    df["memory_type"] = mem
    known = {"DDR3", "DDR4", "DDR5"}
    unexpected = set(df["memory_type"].dropna().unique()) - known
    if unexpected:
        logger.warning("Unrecognized memory_type value(s): %s", unexpected)
    return df


def normalize_chipset(df: pd.DataFrame) -> pd.DataFrame:
    """Uppercase chipset codes and strip noise; leave null if missing."""
    df = df.copy()
    if "chipset" not in df.columns:
        return df

    def _norm(value: object) -> object:
        if pd.isna(value):
            return pd.NA
        text = str(value).strip().upper()
        text = re.sub(r"\s+", "", text)
        if text in {"", "NAN", "NONE", "NULL", "UNKNOWN"}:
            return pd.NA
        return text

    df["chipset"] = df["chipset"].apply(_norm)
    return df


def remove_combo_listings(df: pd.DataFrame) -> pd.DataFrame:
    """Drop CPU+motherboard combo SKUs that are not standalone boards.

    These listings break a motherboard-only recommender (mixed pricing,
    missing board specs, duplicated CPU identity).
    """
    df = df.copy()
    name = df["name"].astype(str)
    combo_mask = name.str.contains(
        r"\bcombo\b|processor\s*&|cpu\s*&",
        case=False,
        regex=True,
    )
    removed = int(combo_mask.sum())
    if removed:
        logger.info("Removing %d CPU/motherboard combo listing(s).", removed)
        logger.info("Combo names: %s", df.loc[combo_mask, "name"].tolist())
    return df.loc[~combo_mask].copy()


def validate_motherboard_logic(df: pd.DataFrame) -> pd.DataFrame:
    """Warn on domain inconsistencies without inventing fixes."""
    if {"memory_slots", "max_memory_gb"}.issubset(df.columns):
        odd = df[
            df["memory_slots"].notna()
            & df["max_memory_gb"].notna()
            & (df["max_memory_gb"] < df["memory_slots"])
        ]
        if not odd.empty:
            logger.warning(
                "%d row(s) have max_memory_gb < memory_slots: %s",
                len(odd),
                odd["name"].tolist(),
            )

    if "socket" in df.columns and "memory_type" in df.columns:
        # Soft sanity: AM5 boards are DDR5 in practice for this catalog.
        am5_ddr4 = df[(df["socket"] == "AM5") & (df["memory_type"] == "DDR4")]
        if not am5_ddr4.empty:
            logger.warning(
                "%d AM5 board(s) labeled DDR4 (unusual): %s",
                len(am5_ddr4),
                am5_ddr4["name"].tolist(),
            )
    return df


def engineer_features(df: pd.DataFrame) -> pd.DataFrame:
    """Lightweight motherboard features for later ranking.

    expansion_score prefers real slot counts and stays NaN when both
    inputs are missing — never fabricates connectivity.
    """
    df = df.copy()
    m2 = pd.to_numeric(df.get("m2_slots"), errors="coerce")
    slots = pd.to_numeric(df.get("memory_slots"), errors="coerce")
    df["expansion_score"] = m2.fillna(0) + slots.fillna(0)
    both_missing = m2.isna() & slots.isna()
    df.loc[both_missing, "expansion_score"] = pd.NA

    df["price_tier"] = pd.cut(
        df["price_bdt"],
        bins=[0, 12_000, 25_000, 45_000, float("inf")],
        labels=["Budget", "Mid-Range", "High-End", "Enthusiast"],
    ).astype("object")
    return df


def load_data(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(
            f"Motherboard input not found at {path}. "
            "Run scraper feature-engineering first, or pass another path."
        )
    logger.info("Loading motherboard data from %s", path)
    return pd.read_csv(path)


def inspect_dataset(df: pd.DataFrame) -> None:
    logger.info("Basic inspection: %d rows, %d columns.", *df.shape)
    logger.info("Columns: %s", df.columns.tolist())
    null_counts = df.isna().sum()
    columns_with_nulls = null_counts[null_counts > 0]
    if not columns_with_nulls.empty:
        logger.info("Columns with missing values:\n%s", columns_with_nulls.to_string())


def save_dataset(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False)
    logger.info(
        "Saved cleaned motherboard data to %s (%d rows, %d columns).",
        path,
        *df.shape,
    )


def run_pipeline(
    input_path: Path = DEFAULT_INPUT_PATH,
    output_path: Path = DEFAULT_OUTPUT_PATH,
) -> pd.DataFrame:
    """Run the full motherboard cleaning pipeline end-to-end."""
    df = load_data(input_path)
    inspect_dataset(df)

    # Combo removal before required-column drop so noisy SKUs never enter.
    before = df
    df = remove_combo_listings(df)
    log_shape_change(logger, "remove_combo_listings", before, df)

    df = run_common_cleaning(df, MOTHERBOARD_CONFIG)

    before = df
    df = normalize_socket(df)
    df = normalize_form_factor(df)
    df = normalize_memory_type(df)
    df = normalize_chipset(df)
    # Re-drop rows whose compatibility keys became null after normalize.
    before_req = len(df)
    df = df.dropna(subset=["socket", "memory_type"]).reset_index(drop=True)
    if len(df) != before_req:
        logger.info(
            "Dropped %d row(s) still missing socket/memory_type after normalize.",
            before_req - len(df),
        )
    log_shape_change(logger, "normalize_motherboard_fields", before, df)

    df = validate_motherboard_logic(df)

    before = df
    df = engineer_features(df)
    log_shape_change(logger, "engineer_features", before, df)

    save_dataset(df, output_path)
    return df


if __name__ == "__main__":
    result = run_pipeline()
    cols = [
        "name",
        "brand",
        "socket",
        "chipset",
        "form_factor",
        "memory_type",
        "price_bdt",
        "availability",
        "expansion_score",
    ]
    print("\nSample of final output:")
    print(result[cols].head(12).to_string())
    print("\nSocket counts:\n", result["socket"].value_counts(dropna=False).to_string())
    print("\nForm factor counts:\n", result["form_factor"].value_counts(dropna=False).to_string())
    print("\nAvailability counts:\n", result["availability"].value_counts(dropna=False).to_string())
