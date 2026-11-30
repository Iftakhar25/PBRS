"""
pipelines/cpu_pipeline.py

Full component pipeline for CPU data. Follows the project's standard
pipeline philosophy:

    1. load_data
    2. basic inspection
    3. common cleaning        (delegates to pipelines/common_cleaning.py)
    4. component-specific cleaning  (socket inference, name normalization)
    5. validation             (CPU-specific logical checks)
    6. feature engineering    (price_performance, performance_per_watt, ...)
    7. save_dataset

Run directly:
    python -m pipelines.cpu_pipeline

Or import and use from another script/notebook:
    from pipelines.cpu_pipeline import run_pipeline
    cleaned_df = run_pipeline()
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

from pipelines.common_cleaning import CleaningConfig, run_common_cleaning
from utils.helpers import get_logger, log_shape_change

logger = get_logger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RAW_PATH = PROJECT_ROOT / "data" / "raw" / "cpu_processed.csv"
DEFAULT_PROCESSED_PATH = PROJECT_ROOT / "data" / "processed" / "cpu_cleaned.csv"


# ---------------------------------------------------------------------------
# CleaningConfig for CPU - validated against real cpu_processed.csv (114 rows)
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
    # `generation` and `performance_score` MUST NOT be median-imputed.
    # `generation`: normalize_socket() below relies on telling "genuinely
    # missing" apart from "really is the median value" - imputing it
    # caused real Intel CPUs to get an incorrectly inferred socket.
    # `performance_score`: this feeds price_performance and
    # performance_per_watt directly. Imputing it was silently producing
    # a fabricated price_performance value for 75 of 113 CPUs (66%) - all
    # sharing one median-derived number that has nothing to do with their
    # actual performance. Leaving it NaN means those two derived features
    # correctly become NaN too, which is honest: we have no performance
    # data for that CPU, so we should not report a value-for-money score.
    no_impute_columns=["generation", "performance_score"],
)


# ---------------------------------------------------------------------------
# Socket inference lookup rules
# ---------------------------------------------------------------------------
# WHY THIS EXISTS: the raw scraper only captured `socket` directly for 5 of
# 114 CPUs (4.4%). Socket is the single most important field for the
# rule-based compatibility engine (CPU <-> Motherboard matching), so
# leaving it 96% empty would make compatibility checking almost useless.
#
# Instead of guessing, these rules encode PUBLIC, DOCUMENTED naming
# conventions from AMD and Intel:
#   - AMD Ryzen model numbers starting with 2/3/4/5 -> AM4 generation chips
#   - AMD Ryzen model numbers starting with 7/8/9   -> AM5 generation chips
#   - AMD Athlon desktop parts                      -> always AM4
#   - Intel Core generation 10-11                   -> LGA1200
#   - Intel Core generation 12-14                   -> LGA1700
#   - Intel "Core Ultra" series (Arrow Lake)         -> LGA1851
#
# Validated against this project's real data: resolves 110/114 rows
# (96.5%), and correctly refuses to guess on the 4 remaining edge cases
# (a Haswell-E HEDT chip on a non-standard socket, and two Pentium models
# whose scraped title didn't include a usable generation).
_AMD_MODEL_PATTERN = re.compile(
    r"(?:Ryzen|Athlon)\s+(?:Threadripper\s+)?(?:\d\s+)?(?:PRO\s+)?(\d{3,4})",
    re.IGNORECASE,
)


def _infer_amd_socket(name: str, series: str) -> Optional[str]:
    """Infer an AMD CPU's socket from its model number in the name string.

    Args:
        name: The full scraped product name, e.g. "AMD Ryzen 5 5600X Processor".
        series: The already-cleaned series value, e.g. "Ryzen 5", "Athlon".

    Returns:
        A socket string ("AM4", "AM5", "sTR4"), or None if it can't be
        determined with confidence.
    """
    match = _AMD_MODEL_PATTERN.search(name)
    if match is None:
        return None
    first_digit = match.group(1)[0]

    if "Threadripper" in series:
        # Only Threadripper 1000/2000-series (first digit 1 or 2) is
        # confidently sTR4 from this rule; later Threadripper generations
        # use different sockets (sTRX4, sWRX8) that need model-specific
        # lookup, so we deliberately don't guess for those.
        return "sTR4" if first_digit in ("1", "2") else None

    if "Athlon" in series:
        return "AM4"

    if first_digit in ("2", "3", "4", "5"):
        return "AM4"
    if first_digit in ("7", "8", "9"):
        return "AM5"
    return None


def _infer_intel_socket(series: str, generation: float) -> Optional[str]:
    """Infer an Intel CPU's socket from its series and generation number.

    Args:
        series: The already-cleaned series value, e.g. "Core I5", "Core Ultra 5".
        generation: The scraped Intel Core generation number, or NaN.

    Returns:
        A socket string ("LGA1200", "LGA1700", "LGA1851"), or None if it
        can't be determined with confidence.
    """
    if "Ultra" in series:
        # Core Ultra (Arrow Lake, "Core Ultra 5/7/9 2xxK") always uses
        # LGA1851 regardless of generation field, which the scraper
        # doesn't populate for this series anyway.
        return "LGA1851"
    if pd.notna(generation):
        if generation in (10, 11):
            return "LGA1200"
        if generation in (12, 13, 14):
            return "LGA1700"
    return None


def infer_missing_sockets(df: pd.DataFrame) -> pd.DataFrame:
    """Fill missing `socket` values using documented AMD/Intel naming rules.

    Rows that already have a scraped socket value are left untouched. A
    new boolean column `socket_inferred` is added so downstream consumers
    (the compatibility engine, ML feature pipeline) can distinguish
    "confirmed from the listing" from "inferred from naming convention" -
    both are usable, but that distinction matters if we ever need to
    audit or re-verify data quality.

    Args:
        df: Dataframe with `socket`, `name`, `brand`, `series`, and
            `generation` columns (post common-cleaning).

    Returns:
        A new dataframe with `socket` filled in where possible, plus a
        `socket_inferred` boolean column.
    """
    df = df.copy()
    df["socket_inferred"] = False

    still_missing = df["socket"].isna()
    resolved_count = 0

    for idx in df[still_missing].index:
        brand = str(df.at[idx, "brand"]).upper()
        name = str(df.at[idx, "name"])
        series = str(df.at[idx, "series"])
        generation = df.at[idx, "generation"]

        inferred: Optional[str] = None
        if brand == "AMD":
            inferred = _infer_amd_socket(name, series)
        elif brand == "INTEL":
            inferred = _infer_intel_socket(series, generation)

        if inferred is not None:
            df.at[idx, "socket"] = inferred
            df.at[idx, "socket_inferred"] = True
            resolved_count += 1

    remaining = int(df["socket"].isna().sum())
    logger.info(
        "Socket inference: resolved %d row(s); %d row(s) still unresolved "
        "(left as NaN rather than guessed - see log below).",
        resolved_count,
        remaining,
    )
    if remaining > 0:
        unresolved_names = df.loc[df["socket"].isna(), "name"].tolist()
        logger.warning("Could not infer socket for: %s", unresolved_names)

    return df


# ---------------------------------------------------------------------------
# Component-specific cleaning
# ---------------------------------------------------------------------------


def normalize_socket(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize socket text formatting, then infer missing values.

    Args:
        df: Post-common-cleaning dataframe.

    Returns:
        A new dataframe with `socket` normalized and gaps filled where
        confidently inferable.
    """
    df = df.copy()
    if "socket" in df.columns:
        df["socket"] = df["socket"].astype("string").str.upper().str.strip()
    df = infer_missing_sockets(df)
    return df


def normalize_memory_type(df: pd.DataFrame) -> pd.DataFrame:
    """Validate that memory_type only contains recognized DDR generations.

    common_cleaning.py already normalizes casing (e.g. "ddr4" -> "DDR4")
    and imputes missing values to "Unknown". This function's job is
    narrower: catch anything that made it through as neither a known DDR
    generation nor "Unknown", which would indicate a scraper change or a
    genuinely new memory standard we haven't accounted for yet.

    Args:
        df: Post-common-cleaning dataframe.

    Returns:
        The same dataframe (unchanged), with a warning logged for any
        unrecognized values.
    """
    known_values = {"DDR3", "DDR4", "DDR5", "Unknown"}
    if "memory_type" in df.columns:
        unexpected = set(df["memory_type"].dropna().unique()) - known_values
        if unexpected:
            logger.warning(
                "memory_type contains unrecognized value(s): %s. "
                "This may indicate a new memory standard or a scraper issue.",
                unexpected,
            )
    return df


def normalize_cpu_name(df: pd.DataFrame) -> pd.DataFrame:
    """Extract a clean, canonical model identifier from the raw name text.

    The raw `name` field is a marketing title ("AMD Ryzen 5 5600X
    Processor"), not a clean model code. A canonical `model_number`
    ("5600X") is far more useful for future work like joining an external
    benchmark database by exact model, or de-duplicating near-identical
    listings ("... (Tray Box)" vs "... (Global)" variants of the same chip).

    Args:
        df: Post-common-cleaning dataframe with `name`, `brand`, `series`.

    Returns:
        A new dataframe with an added `model_number` column. Left as NaN
        where no confident extraction was possible - this is metadata,
        not something we want to invent.
    """
    df = df.copy()

    def _extract(row: pd.Series) -> Optional[str]:
        name = str(row["name"])
        brand = str(row["brand"]).upper()
        if brand == "AMD":
            match = _AMD_MODEL_PATTERN.search(name)
            if match:
                # Recover the full alphanumeric suffix (e.g. "5600X", not
                # just "5600") by searching from the matched digits onward.
                start = match.start(1)
                tail_match = re.match(r"\d{3,4}[A-Za-z0-9]*", name[start:])
                return tail_match.group(0) if tail_match else match.group(1)
        elif brand == "INTEL":
            # Intel model numbers appear as "i5-13400F", "245K", "G6400".
            match = re.search(r"\b(?:i[3579]-)?(\d{4,5}[A-Za-z]{0,3})\b", name)
            if match:
                return match.group(0)
        return None

    df["model_number"] = df.apply(_extract, axis=1)
    unresolved = int(df["model_number"].isna().sum())
    if unresolved > 0:
        logger.info("model_number could not be extracted for %d row(s).", unresolved)
    return df


# ---------------------------------------------------------------------------
# CPU-specific validation
# ---------------------------------------------------------------------------


def validate_cpu_logic(df: pd.DataFrame) -> pd.DataFrame:
    """Check CPU-specific logical constraints that common_cleaning can't know.

    common_cleaning.py validates that individual columns fall within sane
    ranges, but it has no domain knowledge linking columns together. This
    function checks relationships that must hold true for any real CPU.

    Currently checks:
        * threads >= cores (a CPU cannot have fewer logical threads than
          physical cores - if it does, either `cores` or `threads` was
          scraped incorrectly).

    Args:
        df: Cleaned dataframe with `cores` and `threads` columns.

    Returns:
        The same dataframe (unchanged). Violations are logged as
        warnings, per the project's "raise warnings instead of silently
        failing" philosophy - we don't drop these rows automatically,
        since the correct fix (which column is wrong) isn't obvious.
    """
    if "cores" in df.columns and "threads" in df.columns:
        violations = df[df["threads"] < df["cores"]]
        if not violations.empty:
            logger.warning(
                "%d row(s) have threads < cores, which is physically impossible. "
                "Names: %s",
                len(violations),
                violations["name"].tolist(),
            )
    return df


# ---------------------------------------------------------------------------
# Feature engineering
# ---------------------------------------------------------------------------


def engineer_features(df: pd.DataFrame) -> pd.DataFrame:
    """Create CPU-specific ML features.

    Args:
        df: Cleaned, validated dataframe.

    Returns:
        A new dataframe with added feature columns:
            * price_performance: performance_score per 1000 BDT spent.
              Higher = better value for money. Scaled by 1000 purely for
              readability (raw score/price ratios are tiny numbers).
            * performance_per_watt: performance_score per watt of TDP.
              Higher = more efficient.
            * threads_per_core: simultaneous-multithreading ratio (1.0 =
              no SMT, 2.0 = full SMT/Hyper-Threading on every core).
            * price_tier: fixed-boundary price bucket (see PRICE_TIER_BINS_BDT).
            * performance_tier: fixed-boundary performance bucket, or
              "Unknown" where performance_score has no real data (see
              PERFORMANCE_TIER_BINS).

    Note: division-by-zero is not possible here because `price_bdt` is a
    required column (validated > 0 by common cleaning's
    impossible_value_rules) and `cores`/`tdp_w` are likewise
    range-validated before this function runs. Rows where the numerator
    is NaN (e.g. performance_score has no real data for that CPU - see
    CPU_CONFIG.no_impute_columns) will simply produce NaN features, which
    is correct behavior - we should not invent a performance ratio for a
    CPU we have no performance data for.
    """
    df = df.copy()
    df["price_performance"] = (df["performance_score"] / df["price_bdt"]) * 1000
    df["performance_per_watt"] = df["performance_score"] / df["tdp_w"]
    df["threads_per_core"] = df["threads"] / df["cores"]
    df = add_tier_features(df)
    return df


# ---------------------------------------------------------------------------
# Tier / binning features
# ---------------------------------------------------------------------------
# WHY FIXED BOUNDARIES INSTEAD OF QUANTILES (pd.qcut):
#
# Quantile-based binning (e.g. pd.qcut(df["price_bdt"], q=4)) computes bin
# edges FROM THE CURRENT CATALOG SNAPSHOT. Two problems follow from that:
#
#   1. INSTABILITY: a 15,000 BDT CPU could be labeled "Mid-Range" today and
#      "Budget" next month, purely because Star Tech's catalog shifted -
#      not because that CPU changed at all. For a user-facing label like
#      this, the meaning of "Budget" should be stable across pipeline runs.
#
#   2. IT CAN OUTRIGHT FAIL on skewed data. performance_score is a real
#      example: roughly two-thirds of CPUs have no real benchmark data, so
#      before we fixed the imputation bug, the column was dominated by one
#      repeated median value. Quantile edges landed on top of each other,
#      and pd.qcut raised "Bin edges must be unique". Fixed, hand-chosen
#      boundaries don't have this failure mode at all.
#
# The tradeoff: fixed boundaries need to be chosen deliberately (below,
# informed by inspecting the real price_bdt/performance_score
# distributions) and re-checked occasionally as the market shifts - they
# don't auto-adapt the way quantiles do. For a Bangladeshi PC market
# recommender where "Budget" needs to mean the same thing every time a
# user sees it, that tradeoff is the right one.
PRICE_TIER_BINS_BDT = [0, 15_000, 30_000, 55_000, float("inf")]
PRICE_TIER_LABELS = ["Budget", "Mid-Range", "High-End", "Enthusiast"]

PERFORMANCE_TIER_BINS = [0, 20, 40, 60, float("inf")]
PERFORMANCE_TIER_LABELS = ["Entry", "Mid", "High", "Enthusiast"]


def add_tier_features(df: pd.DataFrame) -> pd.DataFrame:
    """Bucket price and performance into fixed, stable tiers.

    Args:
        df: Dataframe with `price_bdt` and `performance_score` columns.

    Returns:
        A new dataframe with `price_tier` and `performance_tier` columns
        added. `price_tier` is always populated (price_bdt is required
        and validated > 0). `performance_tier` is "Unknown" wherever
        performance_score has no real data - most CPUs right now, given
        the scraper's benchmark coverage gap flagged earlier. This is an
        honest reflection of data completeness, not a bug: it will fill
        in as benchmark coverage improves, and downstream consumers
        (rules engine, ML model) can treat "Unknown" as its own
        meaningful category rather than a silently wrong guess.
    """
    df = df.copy()
    df["price_tier"] = pd.cut(
        df["price_bdt"], bins=PRICE_TIER_BINS_BDT, labels=PRICE_TIER_LABELS
    ).astype("object")

    df["performance_tier"] = pd.cut(
        df["performance_score"], bins=PERFORMANCE_TIER_BINS, labels=PERFORMANCE_TIER_LABELS
    ).astype("object")
    df["performance_tier"] = df["performance_tier"].fillna("Unknown")

    return df


# ---------------------------------------------------------------------------
# Load / save / orchestration
# ---------------------------------------------------------------------------


def load_data(path: Path) -> pd.DataFrame:
    """Load the raw CPU CSV from disk.

    Args:
        path: Path to the raw CSV file.

    Returns:
        The loaded dataframe.

    Raises:
        FileNotFoundError: If no file exists at `path`.
    """
    if not path.exists():
        raise FileNotFoundError(
            f"Raw CPU file not found at {path}. "
            f"Expected the scraper output to be placed there first."
        )
    logger.info("Loading raw CPU data from %s", path)
    return pd.read_csv(path)


def inspect_dataset(df: pd.DataFrame) -> None:
    """Log basic diagnostic information about a dataframe.

    This is intentionally logging-only (no return value) - its purpose
    is purely to give a human a quick sanity check of what was loaded,
    before any cleaning happens.

    Args:
        df: Dataframe to inspect.
    """
    logger.info("Basic inspection: %d rows, %d columns.", *df.shape)
    logger.info("Columns: %s", df.columns.tolist())
    null_counts = df.isna().sum()
    columns_with_nulls = null_counts[null_counts > 0]
    if not columns_with_nulls.empty:
        logger.info("Columns with missing values:\n%s", columns_with_nulls.to_string())


def save_dataset(df: pd.DataFrame, path: Path) -> None:
    """Save the fully processed dataframe to disk.

    Args:
        df: Final dataframe to save.
        path: Destination CSV path. Parent directories are created if
            they don't already exist.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False)
    logger.info("Saved processed CPU data to %s (%d rows, %d columns).", path, *df.shape)


def run_pipeline(
    raw_path: Path = DEFAULT_RAW_PATH,
    processed_path: Path = DEFAULT_PROCESSED_PATH,
) -> pd.DataFrame:
    """Run the full CPU pipeline end-to-end: load -> clean -> feature-engineer -> save.

    Args:
        raw_path: Path to the raw CPU CSV. Defaults to data/raw/cpu_processed.csv.
        processed_path: Where to save the final output. Defaults to
            data/processed/cpu_cleaned.csv.

    Returns:
        The final, fully processed dataframe (also saved to disk).
    """
    df = load_data(raw_path)
    inspect_dataset(df)

    df = run_common_cleaning(df, CPU_CONFIG)

    before = df
    df = normalize_socket(df)
    log_shape_change(logger, "normalize_socket", before, df)

    df = normalize_memory_type(df)
    df = normalize_cpu_name(df)
    df = validate_cpu_logic(df)

    before = df
    df = engineer_features(df)
    log_shape_change(logger, "engineer_features", before, df)

    save_dataset(df, processed_path)
    return df


if __name__ == "__main__":
    result = run_pipeline()
    print("\nSample of final output:")
    print(result[["name", "socket", "socket_inferred", "model_number",
                   "price_performance", "performance_per_watt", "threads_per_core"]].head(10).to_string())
