"""
pipelines/cpu_pipeline.py

CPU cleaning pipeline:

    1. load_data
    2. basic inspection
    3. common cleaning        (dedup, OOS removal, brands, numerics, ...)
    4. component-specific     (socket reference + inference, name normalize)
    5. validation
    6. feature engineering
    7. save_dataset

Input is the *already-parsed* first-pass file produced by the scraper
feature-engineering step (`data/processed/cpu_processed.csv`). Raw CSVs
do not yet contain typed columns like `cores` / `socket`; a later Phase 2
slice will re-parse `spec_raw_json` directly into this pipeline.

Run:
    python -m pipelines.cpu_pipeline
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

import pandas as pd

from pipelines.common_cleaning import CleaningConfig, run_common_cleaning
from utils.helpers import get_logger, log_shape_change

logger = get_logger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INPUT_PATH = PROJECT_ROOT / "data" / "processed" / "cpu_processed.csv"
DEFAULT_OUTPUT_PATH = PROJECT_ROOT / "data" / "processed" / "cpu_cleaned.csv"
DEFAULT_SOCKET_REFERENCE_PATH = (
    PROJECT_ROOT / "data" / "reference" / "cpu_socket_reference.csv"
)

CPU_CONFIG = CleaningConfig(
    required_columns=["name", "brand", "price_bdt", "cores", "threads"],
    numeric_columns=[
        "base_clock_ghz",
        "boost_clock_ghz",
        "cores",
        "threads",
        "generation",
        "memory_max_speed_mhz",
        "performance_score",
        "price_bdt",
        "tdp_w",
    ],
    categorical_columns=[
        "availability",
        "component_type",
        "memory_type",
        "series",
        "tier_label",
    ],
    brand_column="brand",
    # Keep product_url for traceability; drop empty / non-modeling fields.
    drop_columns=["image_url", "l2_cache_mb", "l3_cache_mb", "regular_price_bdt"],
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
    # Never invent sockets or scores — resolve sockets after common cleaning.
    no_impute_columns=[
        "generation",
        "performance_score",
        "memory_max_speed_mhz",
        "socket",
        "memory_type",
        "tier_label",
    ],
    numeric_fill_strategy=None,
)


_AMD_MODEL_PATTERN = re.compile(
    r"(?:Ryzen|Athlon)\s+(?:Threadripper\s+)?(?:\d\s+)?(?:PRO\s+)?(\d{3,4})",
    re.IGNORECASE,
)


def make_model_key(name: str) -> str:
    """Normalize a product title into a stable lookup key."""
    text = str(name).lower()
    text = re.sub(r"\(.*?\)", " ", text)
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def load_socket_reference(path: Path) -> pd.DataFrame:
    """Load curated model_key -> socket mapping.

    This is intentional external knowledge: Star Tech CPU pages do not
    list socket, so we must not invent sockets from empty retailer text.
    """
    if not path.exists():
        raise FileNotFoundError(
            f"CPU socket reference not found at {path}. "
            "Expected data/reference/cpu_socket_reference.csv."
        )
    ref = pd.read_csv(path)
    required = {"model_key", "socket"}
    missing = required - set(ref.columns)
    if missing:
        raise ValueError(f"Socket reference missing columns: {sorted(missing)}")
    ref = ref.copy()
    ref["model_key"] = ref["model_key"].astype(str).str.strip().str.lower()
    ref["socket"] = ref["socket"].astype(str).str.strip()
    return ref.drop_duplicates(subset=["model_key"], keep="first")


def _infer_amd_socket(name: str, series: str) -> Optional[str]:
    match = _AMD_MODEL_PATTERN.search(name)
    if match is None:
        return None
    first_digit = match.group(1)[0]

    if "Threadripper" in series:
        return "sTR4" if first_digit in ("1", "2") else None
    if "Athlon" in series:
        return "AM4"
    if first_digit in ("2", "3", "4", "5"):
        return "AM4"
    if first_digit in ("7", "8", "9"):
        return "AM5"
    return None


def _infer_intel_socket(series: str, generation: float) -> Optional[str]:
    if "Ultra" in str(series):
        return "LGA1851"
    if pd.notna(generation):
        if generation in (10, 11):
            return "LGA1200"
        if generation in (12, 13, 14):
            return "LGA1700"
    return None


def normalize_series(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize CPU series labels without inventing missing values."""
    df = df.copy()
    if "series" not in df.columns:
        return df

    def _norm(value: object) -> object:
        if pd.isna(value):
            return value
        text = str(value).strip()
        text = re.sub(r"\s+", " ", text)
        # Preserve tokens like "i3" / "Ultra" with readable casing.
        parts = []
        for token in text.split(" "):
            lower = token.lower()
            if lower.startswith("ryzen"):
                parts.append("Ryzen")
            elif lower == "athlon":
                parts.append("Athlon")
            elif lower == "threadripper":
                parts.append("Threadripper")
            elif lower == "pentium":
                parts.append("Pentium")
            elif lower == "core":
                parts.append("Core")
            elif lower == "ultra":
                parts.append("Ultra")
            elif re.fullmatch(r"i[3579]", lower):
                parts.append(lower)
            elif token.isdigit():
                parts.append(token)
            else:
                parts.append(token.title())
        return " ".join(parts)

    df["series"] = df["series"].apply(_norm)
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


def apply_socket_reference(
    df: pd.DataFrame,
    reference: pd.DataFrame,
) -> pd.DataFrame:
    """Fill missing sockets via curated reference, then naming-rule fallback.

    Priority:
        1. Existing scraped socket (rare but trusted)
        2. Longest matching model_key contained in the product model_key
        3. Documented AMD/Intel naming inference
        4. Leave NaN (never fabricate)
    """
    df = df.copy()
    df["model_key"] = df["name"].map(make_model_key)

    # Treat placeholder imputations / blanks as missing so reference join can run.
    socket = df["socket"].astype("string").str.strip()
    socket = socket.str.upper().str.replace(" ", "", regex=False)
    invalid_placeholders = {"UNKNOWN", "NAN", "NONE", "NULL", ""}
    socket = socket.mask(socket.isin(invalid_placeholders), pd.NA)
    df["socket"] = socket

    df["socket_inferred"] = False
    df["socket_source"] = pd.Series(pd.NA, index=df.index, dtype="string")
    df.loc[df["socket"].notna(), "socket_source"] = "scraped"

    # Sort longest keys first so "ryzen 5 5600x" wins over "ryzen 5 5600".
    ref_rows = reference.sort_values(
        by="model_key",
        key=lambda s: s.str.len(),
        ascending=False,
    )

    still_missing = df["socket"].isna()
    ref_hits = 0
    for idx in df.index[still_missing]:
        product_key = df.at[idx, "model_key"]
        matched_socket = None
        for _, ref_row in ref_rows.iterrows():
            ref_key = ref_row["model_key"]
            if ref_key and ref_key in product_key:
                matched_socket = ref_row["socket"]
                break
        if matched_socket is not None:
            df.at[idx, "socket"] = matched_socket
            df.at[idx, "socket_inferred"] = True
            df.at[idx, "socket_source"] = "reference"
            ref_hits += 1

    still_missing = df["socket"].isna()
    rule_hits = 0
    for idx in df.index[still_missing]:
        brand = str(df.at[idx, "brand"]).upper()
        name = str(df.at[idx, "name"])
        series = str(df.at[idx, "series"])
        generation = df.at[idx, "generation"]
        inferred = None
        if brand == "AMD":
            inferred = _infer_amd_socket(name, series)
        elif brand == "INTEL":
            inferred = _infer_intel_socket(series, generation)
        if inferred is not None:
            df.at[idx, "socket"] = inferred
            df.at[idx, "socket_inferred"] = True
            df.at[idx, "socket_source"] = "naming_rule"
            rule_hits += 1

    remaining = int(df["socket"].isna().sum())
    logger.info(
        "Socket resolution: reference=%d, naming_rule=%d, still_missing=%d",
        ref_hits,
        rule_hits,
        remaining,
    )
    if remaining:
        unresolved = df.loc[df["socket"].isna(), "name"].tolist()
        logger.warning("Could not resolve socket for: %s", unresolved)
    return df


def normalize_cpu_name(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()

    def _extract(row: pd.Series) -> Optional[str]:
        name = str(row["name"])
        brand = str(row["brand"]).upper()
        if brand == "AMD":
            match = _AMD_MODEL_PATTERN.search(name)
            if match:
                start = match.start(1)
                tail = re.match(r"\d{3,4}[A-Za-z0-9]*", name[start:])
                return tail.group(0) if tail else match.group(1)
        if brand == "INTEL":
            match = re.search(
                r"\b(?:i[3579]-)?(?:ultra\s+[579]\s+)?(\d{3,5}[A-Za-z]{0,3})\b",
                name,
                flags=re.IGNORECASE,
            )
            if match:
                return match.group(0)
        return None

    df["model_number"] = df.apply(_extract, axis=1)
    return df


def validate_cpu_logic(df: pd.DataFrame) -> pd.DataFrame:
    if "cores" in df.columns and "threads" in df.columns:
        violations = df[df["threads"] < df["cores"]]
        if not violations.empty:
            logger.warning(
                "%d row(s) have threads < cores: %s",
                len(violations),
                violations["name"].tolist(),
            )
    return df


PRICE_TIER_BINS_BDT = [0, 15_000, 30_000, 55_000, float("inf")]
PRICE_TIER_LABELS = ["Budget", "Mid-Range", "High-End", "Enthusiast"]
PERFORMANCE_TIER_BINS = [0, 20, 40, 60, float("inf")]
PERFORMANCE_TIER_LABELS = ["Entry", "Mid", "High", "Enthusiast"]


def add_tier_features(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["price_tier"] = pd.cut(
        df["price_bdt"], bins=PRICE_TIER_BINS_BDT, labels=PRICE_TIER_LABELS
    ).astype("object")
    df["performance_tier"] = pd.cut(
        df["performance_score"],
        bins=PERFORMANCE_TIER_BINS,
        labels=PERFORMANCE_TIER_LABELS,
    ).astype("object")
    df["performance_tier"] = df["performance_tier"].fillna("Unknown")
    return df


def engineer_features(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["price_performance"] = (df["performance_score"] / df["price_bdt"]) * 1000
    df["performance_per_watt"] = df["performance_score"] / df["tdp_w"]
    df["threads_per_core"] = df["threads"] / df["cores"]
    return add_tier_features(df)


def load_data(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(
            f"CPU input file not found at {path}. "
            "Run the scraper feature-engineering step first, or pass another path."
        )
    logger.info("Loading CPU data from %s", path)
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
    logger.info("Saved cleaned CPU data to %s (%d rows, %d columns).", path, *df.shape)


def run_pipeline(
    input_path: Path = DEFAULT_INPUT_PATH,
    output_path: Path = DEFAULT_OUTPUT_PATH,
    socket_reference_path: Path = DEFAULT_SOCKET_REFERENCE_PATH,
) -> pd.DataFrame:
    """Run the full CPU cleaning pipeline end-to-end."""
    df = load_data(input_path)
    inspect_dataset(df)

    df = run_common_cleaning(df, CPU_CONFIG)

    before = df
    df = normalize_series(df)
    df = normalize_memory_type(df)
    reference = load_socket_reference(socket_reference_path)
    df = apply_socket_reference(df, reference)
    log_shape_change(logger, "resolve_sockets", before, df)

    df = normalize_cpu_name(df)
    df = validate_cpu_logic(df)

    before = df
    df = engineer_features(df)
    log_shape_change(logger, "engineer_features", before, df)

    save_dataset(df, output_path)
    return df


if __name__ == "__main__":
    result = run_pipeline()
    cols = [
        "name",
        "socket",
        "socket_source",
        "socket_inferred",
        "model_number",
        "availability",
        "price_bdt",
        "performance_score",
    ]
    print("\nSample of final output:")
    print(result[cols].head(12).to_string())
    print("\nSocket value counts:")
    print(result["socket"].value_counts(dropna=False).to_string())
    print("\nAvailability value counts:")
    print(result["availability"].value_counts(dropna=False).to_string())
