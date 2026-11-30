"""
pipelines/common_cleaning.py

Reusable, component-agnostic cleaning pipeline shared by every component
pipeline (CPU, GPU, RAM, Motherboard, SSD, PSU, Case, Cooler) in the
PC Build Recommendation System.

Design principle
-----------------
Every component dataset is shaped differently (a GPU has VRAM, a PSU has
wattage), but the *category* of cleaning problem is identical across all
of them: duplicate rows, inconsistent whitespace, empty strings hiding as
missing values, inconsistent brand/category casing, numeric columns
stored as text, physically impossible values, and rows that are unusable
because a critical field is missing.

Rather than re-implementing these checks in every component pipeline,
this module exposes:

    * `CleaningConfig`   - a dataclass each component pipeline fills in
                            with its own column names and rules.
    * individual `clean_*` / `remove_*` / `handle_*` functions - one per
                            cleaning concern, independently testable and
                            independently reusable.
    * `run_common_cleaning()` - an orchestrator that runs all steps in a
                            safe, fail-fast order and logs the effect of
                            every step.

Usage from a component pipeline
--------------------------------
    from pipelines.common_cleaning import CleaningConfig, run_common_cleaning

    config = CleaningConfig(
        required_columns=["product_name", "brand", "price", "socket"],
        numeric_columns=["price", "cores", "threads"],
        categorical_columns=["socket", "architecture"],
        brand_column="brand",
        drop_columns=["scraped_at", "product_url"],
        dedup_subset=["product_name", "brand"],
        impossible_value_rules={"price": (0, None), "cores": (1, 256)},
    )
    df = run_common_cleaning(raw_df, config)

Execution order and why it differs from a flat checklist
----------------------------------------------------------
The project spec lists common-cleaning concerns as a checklist, not a
strict sequence. Running them in checklist order would actually cause
bugs (e.g. trying to standardize categorical values *before* trimming
whitespace means " Gaming " and "Gaming" get treated as different
categories). The order below was chosen deliberately:

    1.  validate_required_columns
    2.  trim_whitespace
    3.  replace_empty_strings_with_nan
    4.  normalize_availability
    5.  remove_out_of_stock_products
    6.  drop_unnecessary_columns
    7.  standardize_categorical_values  (strip only; no title-case)
    8.  normalize_brand_names
    9.  remove_duplicate_products
    10. convert_numeric_columns
    11. detect_impossible_values
    12. handle_missing_values           (skips no_impute_columns)
    13. remove_invalid_rows
    14. reset_dataframe_index
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from utils.constants import (
    AVAILABILITY_ALIASES,
    BRAND_ALIASES,
    OUT_OF_STOCK_LABELS,
    PROTECTED_COMPATIBILITY_COLUMNS,
)
from utils.helpers import get_logger, log_shape_change
from utils.validators import validate_required_columns, warn_if_empty

logger: logging.Logger = get_logger(__name__)


@dataclass
class CleaningConfig:
    """Configuration for a single component's pass through common cleaning.

    Every field is deliberately explicit rather than "smart"/inferred,
    because silently guessing which columns are numeric vs. categorical
    is exactly the kind of hidden behavior that causes hard-to-debug
    data corruption later in an ML pipeline.

    Attributes:
        required_columns: Columns that MUST exist and MUST be non-null
            for a row to be usable. Validated first (existence) and last
            (non-null, via remove_invalid_rows).
        numeric_columns: Columns that should be coerced to numeric dtype.
        categorical_columns: Text columns whose values should be
            standardized (trimmed, cased consistently).
        brand_column: Name of the column holding the manufacturer/brand,
            or None if this dataset has no brand column.
        drop_columns: Columns to remove because they carry no modeling
            or compatibility value (e.g. scrape timestamps, raw URLs).
            Columns listed in PROTECTED_COMPATIBILITY_COLUMNS are never
            dropped, even if they appear here.
        dedup_subset: Columns used to identify duplicate products. If
            None, all columns are used (an exact row match is required
            to count as a duplicate).
        impossible_value_rules: Maps a numeric column name to an
            (min, max) tuple. Values outside this inclusive range are
            treated as sensor/scrape errors and set to NaN. Use None
            for an unbounded side, e.g. {"price": (0, None)} means
            "price must be >= 0, no upper bound".
        numeric_fill_strategy: How to impute *non-required* numeric
            columns with missing values. One of "median", "mean", or
            None (skip imputation, leave as NaN).
        categorical_fill_value: Value used to impute *non-required*
            categorical columns with missing values.
        no_impute_columns: Columns that must never be imputed, even if
            they are non-required. Use for fields where a fabricated
            value would silently poison scoring (e.g. performance_score).
        availability_column: Column holding stock status. If present,
            out-of-stock rows are removed during common cleaning.
        remove_out_of_stock: When True (default), drop rows whose
            availability is in OUT_OF_STOCK_LABELS.
    """

    required_columns: List[str]
    numeric_columns: List[str] = field(default_factory=list)
    categorical_columns: List[str] = field(default_factory=list)
    brand_column: Optional[str] = None
    drop_columns: List[str] = field(default_factory=list)
    dedup_subset: Optional[List[str]] = None
    impossible_value_rules: Dict[str, Tuple[Optional[float], Optional[float]]] = field(
        default_factory=dict
    )
    numeric_fill_strategy: Optional[str] = "median"
    categorical_fill_value: str = "Unknown"
    no_impute_columns: List[str] = field(default_factory=list)
    availability_column: Optional[str] = "availability"
    remove_out_of_stock: bool = True


# ---------------------------------------------------------------------------
# Individual cleaning steps
# ---------------------------------------------------------------------------


def trim_whitespace(df: pd.DataFrame) -> pd.DataFrame:
    """Strip leading/trailing whitespace from every text (object) column.

    Scraped values like `"Ryzen 5 5600X "` or `" AM4"` compare unequal
    to their trimmed counterparts, which breaks deduplication, brand
    grouping, and categorical standardization. This must run before any
    other text-comparison step.

    Args:
        df: Input dataframe.

    Returns:
        A new dataframe with whitespace trimmed on all object columns.
    """
    df = df.copy()
    # Explicitly include both "object" and pandas' newer "string" dtype so
    # this works identically on pandas 2.x and pandas 3.x, where the two
    # are being split into distinct dtypes.
    object_columns = df.select_dtypes(include=["object", "string"]).columns
    for column in object_columns:
        # .str accessor already skips NaN safely, no need to guard.
        df[column] = df[column].str.strip()
    return df


def replace_empty_strings_with_nan(df: pd.DataFrame) -> pd.DataFrame:
    """Convert empty strings (post-trim) into proper `NaN` values.

    An empty string `""` is NOT the same thing as missing data to pandas
    (`.isna()` returns False for `""`), which means empty strings silently
    evade every missing-value check downstream unless converted here.

    Args:
        df: Input dataframe (should already be whitespace-trimmed).

    Returns:
        A new dataframe with `""` replaced by `np.nan` in all object
        columns.
    """
    df = df.copy()
    object_columns = df.select_dtypes(include=["object", "string"]).columns
    for column in object_columns:
        df[column] = df[column].replace("", np.nan)
    return df


def drop_unnecessary_columns(df: pd.DataFrame, config: CleaningConfig) -> pd.DataFrame:
    """Drop columns that carry no modeling or compatibility value.

    Columns named in `PROTECTED_COMPATIBILITY_COLUMNS` are never dropped,
    even if a caller mistakenly lists them in `config.drop_columns` — the
    project spec explicitly forbids removing compatibility-related
    columns, since the rule-based compatibility engine depends on them.

    Args:
        df: Input dataframe.
        config: Cleaning configuration for this component.

    Returns:
        A new dataframe with the safe subset of `config.drop_columns`
        removed.
    """
    df = df.copy()
    requested = set(config.drop_columns)
    protected_hits = requested & PROTECTED_COMPATIBILITY_COLUMNS
    if protected_hits:
        logger.warning(
            "Refusing to drop protected compatibility column(s): %s",
            sorted(protected_hits),
        )
    safe_to_drop = [
        col for col in config.drop_columns
        if col in df.columns and col not in PROTECTED_COMPATIBILITY_COLUMNS
    ]
    return df.drop(columns=safe_to_drop)


def remove_duplicate_products(df: pd.DataFrame, config: CleaningConfig) -> pd.DataFrame:
    """Remove duplicate product rows.

    Duplicates commonly occur in scraped e-commerce data because the
    same product is listed under multiple categories, or the scraper
    was re-run and appended to an existing file.

    Args:
        df: Input dataframe.
        config: Cleaning configuration. `dedup_subset` controls which
            columns define a "duplicate"; if None, an exact full-row
            match is required.

    Returns:
        A new dataframe with duplicate rows removed (first occurrence
        kept).
    """
    subset = config.dedup_subset
    if subset is not None:
        missing_subset_cols = [c for c in subset if c not in df.columns]
        if missing_subset_cols:
            raise KeyError(
                f"dedup_subset references column(s) not in dataframe: {missing_subset_cols}"
            )
    return df.drop_duplicates(subset=subset, keep="first")


def standardize_categorical_values(df: pd.DataFrame, config: CleaningConfig) -> pd.DataFrame:
    """Strip categorical text columns without changing technical casing.

    Earlier drafts title-cased every categorical value. That is unsafe
    for hardware enums: ``DDR4`` became ``Ddr4``, which breaks
    compatibility matching. Component pipelines own domain-specific
    casing (sockets, memory type, form factors). This step only removes
    inconsistent whitespace so dedup/grouping behave predictably.

    Args:
        df: Input dataframe.
        config: Cleaning configuration; uses `categorical_columns`.

    Returns:
        A new dataframe with categorical columns stripped.
    """
    df = df.copy()
    for column in config.categorical_columns:
        if column not in df.columns:
            logger.warning("categorical_columns references missing column '%s' - skipped.", column)
            continue
        df[column] = df[column].astype("string").str.strip()
    return df


def normalize_availability(df: pd.DataFrame, config: CleaningConfig) -> pd.DataFrame:
    """Map availability labels onto a small canonical set.

    Args:
        df: Input dataframe.
        config: Uses `availability_column`.

    Returns:
        Dataframe with canonical availability labels where known.
    """
    column = config.availability_column
    if column is None or column not in df.columns:
        return df

    df = df.copy()

    def _normalize(value: object) -> object:
        if pd.isna(value):
            return value
        key = str(value).strip().lower()
        return AVAILABILITY_ALIASES.get(key, str(value).strip())

    df[column] = df[column].apply(_normalize)
    return df


def remove_out_of_stock_products(df: pd.DataFrame, config: CleaningConfig) -> pd.DataFrame:
    """Drop out-of-stock rows completely from cleaned outputs.

    Phase 2 product decision: unavailable products are not kept for
    historical pricing or performance-score coverage. Expand the
    benchmark reference table separately if score coverage is thin.

    Rows with missing availability are kept (unknown != confirmed OOS).
    """
    column = config.availability_column
    if not config.remove_out_of_stock or column is None or column not in df.columns:
        return df

    mask = df[column].isin(OUT_OF_STOCK_LABELS)
    removed = int(mask.sum())
    if removed:
        logger.info(
            "Removing %d out-of-stock row(s) via column '%s'.",
            removed,
            column,
        )
    return df.loc[~mask].copy()


def normalize_brand_names(df: pd.DataFrame, config: CleaningConfig) -> pd.DataFrame:
    """Normalize brand names to a canonical spelling using `BRAND_ALIASES`.

    Grouping by brand for feature engineering (e.g. "average price by
    brand") is meaningless if "AMD", "amd", and "Amd " are all counted
    as different brands. Any brand value not found in the alias table is
    left as its trimmed, title-cased self, rather than dropped or
    replaced with an unknown marker, so we don't lose long-tail brands
    the alias table hasn't been extended to cover yet.

    Args:
        df: Input dataframe.
        config: Cleaning configuration; uses `brand_column`.

    Returns:
        A new dataframe with the brand column normalized. Unchanged if
        `config.brand_column` is None or not present in `df`.
    """
    if config.brand_column is None:
        return df
    if config.brand_column not in df.columns:
        logger.warning("brand_column '%s' not found in dataframe - skipped.", config.brand_column)
        return df

    df = df.copy()
    column = config.brand_column

    def _normalize(value: object) -> object:
        if pd.isna(value):
            return value
        key = str(value).strip().lower()
        return BRAND_ALIASES.get(key, str(value).strip().title())

    df[column] = df[column].apply(_normalize)
    return df


def convert_numeric_columns(df: pd.DataFrame, config: CleaningConfig) -> pd.DataFrame:
    """Coerce configured columns to numeric dtype.

    Scraped numeric fields (price, cores, wattage, ...) are almost always
    strings on load, sometimes with units or stray characters (e.g.
    "650W", "3,499 BDT"). `pd.to_numeric(errors="coerce")` is used rather
    than a manual regex-strip here because unit-stripping is component-
    specific (a PSU pipeline strips "W", a price column strips currency
    symbols) — that logic belongs in the component pipeline's own
    cleaning step, run *after* this one. This function's job is only to
    turn "already-numeric-looking" strings into real numeric dtype and
    flag anything that fails as NaN, which is reported so silent data
    loss is visible.

    Args:
        df: Input dataframe.
        config: Cleaning configuration; uses `numeric_columns`.

    Returns:
        A new dataframe with `numeric_columns` converted to numeric
        dtype. Values that cannot be parsed become NaN.
    """
    df = df.copy()
    for column in config.numeric_columns:
        if column not in df.columns:
            logger.warning("numeric_columns references missing column '%s' - skipped.", column)
            continue
        before_non_null = df[column].notna().sum()
        df[column] = pd.to_numeric(df[column], errors="coerce")
        after_non_null = df[column].notna().sum()
        newly_lost = before_non_null - after_non_null
        if newly_lost > 0:
            logger.warning(
                "Column '%s': %d value(s) could not be parsed as numeric and became NaN.",
                column,
                newly_lost,
            )
    return df


def detect_impossible_values(df: pd.DataFrame, config: CleaningConfig) -> pd.DataFrame:
    """Flag physically impossible numeric values as NaN.

    A negative price or a CPU with 0 cores is not "low quality data" to
    silently keep - it is scraper/source corruption that must not reach
    feature engineering or model training. We set the value to NaN
    (rather than dropping the whole row here) so `handle_missing_values`
    / `remove_invalid_rows` can decide the row's fate consistently with
    every other kind of missing value.

    Args:
        df: Input dataframe (should already be numeric-converted).
        config: Cleaning configuration; uses `impossible_value_rules`.

    Returns:
        A new dataframe with out-of-range values replaced by NaN.
    """
    df = df.copy()
    for column, (min_value, max_value) in config.impossible_value_rules.items():
        if column not in df.columns:
            logger.warning(
                "impossible_value_rules references missing column '%s' - skipped.", column
            )
            continue

        out_of_range = pd.Series(False, index=df.index)
        if min_value is not None:
            out_of_range |= df[column] < min_value
        if max_value is not None:
            out_of_range |= df[column] > max_value

        violation_count = int(out_of_range.sum())
        if violation_count > 0:
            logger.warning(
                "Column '%s': %d value(s) outside allowed range [%s, %s] -> set to NaN.",
                column,
                violation_count,
                min_value,
                max_value,
            )
            df.loc[out_of_range, column] = np.nan
    return df


def handle_missing_values(df: pd.DataFrame, config: CleaningConfig) -> pd.DataFrame:
    """Impute missing values in *non-required* columns.

    Required columns are deliberately NOT imputed here. Imputing a
    missing `socket` value on a CPU, for example, would invent a
    compatibility fact that isn't true and could recommend an
    incompatible build. Rows missing a required column are instead
    handled explicitly by `remove_invalid_rows`.

    Args:
        df: Input dataframe.
        config: Cleaning configuration; uses `numeric_columns`,
            `categorical_columns`, `numeric_fill_strategy`, and
            `categorical_fill_value`.

    Returns:
        A new dataframe with non-required columns imputed.
    """
    df = df.copy()
    required = set(config.required_columns)
    blocked = set(config.no_impute_columns)

    imputable_numeric = [
        c
        for c in config.numeric_columns
        if c not in required and c not in blocked and c in df.columns
    ]
    if config.numeric_fill_strategy is not None:
        for column in imputable_numeric:
            missing_count = int(df[column].isna().sum())
            if missing_count == 0:
                continue
            if config.numeric_fill_strategy == "median":
                fill_value = df[column].median()
            elif config.numeric_fill_strategy == "mean":
                fill_value = df[column].mean()
            else:
                raise ValueError(
                    f"Unsupported numeric_fill_strategy: {config.numeric_fill_strategy!r}"
                )
            df[column] = df[column].fillna(fill_value)
            logger.info(
                "Column '%s': imputed %d missing value(s) with %s=%.3f.",
                column,
                missing_count,
                config.numeric_fill_strategy,
                fill_value,
            )

    imputable_categorical = [
        c
        for c in config.categorical_columns
        if c not in required and c not in blocked and c in df.columns
    ]
    for column in imputable_categorical:
        missing_count = int(df[column].isna().sum())
        if missing_count == 0:
            continue
        df[column] = df[column].fillna(config.categorical_fill_value)
        logger.info(
            "Column '%s': imputed %d missing value(s) with '%s'.",
            column,
            missing_count,
            config.categorical_fill_value,
        )

    return df


def remove_invalid_rows(df: pd.DataFrame, config: CleaningConfig) -> pd.DataFrame:
    """Drop rows still missing a value in any required column.

    This runs after imputation so that only genuinely unusable rows
    (missing data in a column we refuse to guess at, like `socket` or
    `price`) are removed.

    Args:
        df: Input dataframe.
        config: Cleaning configuration; uses `required_columns`.

    Returns:
        A new dataframe with invalid rows removed.
    """
    present_required = [c for c in config.required_columns if c in df.columns]
    return df.dropna(subset=present_required)


def reset_dataframe_index(df: pd.DataFrame) -> pd.DataFrame:
    """Reset the dataframe index after row removal.

    Always the final step: earlier steps drop rows (dedup, invalid-row
    removal), which leaves gaps in the index. A clean, contiguous
    0..n-1 index avoids subtle bugs in later steps that assume
    positional alignment (e.g. `.iloc`, joining with a numpy array of
    predictions).

    Args:
        df: Input dataframe.

    Returns:
        A new dataframe with a fresh `RangeIndex`.
    """
    return df.reset_index(drop=True)


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------


def run_common_cleaning(df: pd.DataFrame, config: CleaningConfig) -> pd.DataFrame:
    """Run the full common cleaning pipeline in the correct order.

    Every component pipeline (cpu_pipeline.py, gpu_pipeline.py, ...)
    should call this as its "common cleaning" stage, before applying its
    own component-specific cleaning and feature engineering.

    Args:
        df: Raw, freshly-loaded dataframe for one component.
        config: This component's cleaning configuration.

    Returns:
        A cleaned dataframe, ready for component-specific processing.

    Raises:
        MissingColumnError: If `df` is missing any `config.required_columns`.
    """
    logger.info("Starting common cleaning pipeline on %d rows, %d columns.", *df.shape)

    validate_required_columns(df, config.required_columns)

    steps = [
        ("trim_whitespace", lambda d: trim_whitespace(d)),
        ("replace_empty_strings_with_nan", lambda d: replace_empty_strings_with_nan(d)),
        ("normalize_availability", lambda d: normalize_availability(d, config)),
        ("remove_out_of_stock_products", lambda d: remove_out_of_stock_products(d, config)),
        ("drop_unnecessary_columns", lambda d: drop_unnecessary_columns(d, config)),
        ("standardize_categorical_values", lambda d: standardize_categorical_values(d, config)),
        ("normalize_brand_names", lambda d: normalize_brand_names(d, config)),
        ("remove_duplicate_products", lambda d: remove_duplicate_products(d, config)),
        ("convert_numeric_columns", lambda d: convert_numeric_columns(d, config)),
        ("detect_impossible_values", lambda d: detect_impossible_values(d, config)),
        ("handle_missing_values", lambda d: handle_missing_values(d, config)),
        ("remove_invalid_rows", lambda d: remove_invalid_rows(d, config)),
        ("reset_dataframe_index", lambda d: reset_dataframe_index(d)),
    ]

    for stage_name, stage_fn in steps:
        before = df
        df = stage_fn(df)
        log_shape_change(logger, stage_name, before, df)
        warn_if_empty(df, stage_name)

    logger.info("Common cleaning complete: %d rows, %d columns remain.", *df.shape)
    return df


# ---------------------------------------------------------------------------
# Example usage (safe to delete once component pipelines import this module)
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    sample_data = pd.DataFrame(
        {
            "product_name": ["Ryzen 5 5600X", "Ryzen 5 5600X", "Core i5-13400F", " ", "Ryzen 7 5800X"],
            "brand": [" amd", "AMD", "intel", "AMD", "amd "],
            "socket": ["AM4", "AM4", "LGA1700", "AM4", "AM4"],
            "category": ["gaming", "Gaming", "GAMING ", "gaming", "productivity"],
            "price": ["18500", "18500", "15200", "9999999", "-500"],
            "cores": ["6", "6", "10", "6", "8"],
            "scraped_at": ["2026-07-01", "2026-07-01", "2026-07-01", "2026-07-01", "2026-07-01"],
        }
    )

    example_config = CleaningConfig(
        required_columns=["product_name", "brand", "socket", "price"],
        numeric_columns=["price", "cores"],
        categorical_columns=["category"],
        brand_column="brand",
        drop_columns=["scraped_at"],
        dedup_subset=["product_name", "brand"],
        impossible_value_rules={"price": (0, 2_000_000), "cores": (1, 256)},
    )

    cleaned = run_common_cleaning(sample_data, example_config)
    print("\nCleaned result:\n", cleaned)
