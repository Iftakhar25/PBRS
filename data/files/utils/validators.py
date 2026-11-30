"""
utils/validators.py

Custom exceptions and column-level validation helpers.

Why this exists
----------------
The project philosophy (see project spec) says: "Raise warnings instead
of silently failing." A pipeline that silently drops a required column,
or silently lets a negative price through, produces a dataset that
*looks* clean but will quietly poison downstream ML training.

This module centralizes the exception types and the "does this dataset
have what I need to proceed" checks, so every component pipeline
(CPU, GPU, RAM, ...) raises the same kind of error in the same way,
instead of each one inventing its own ad-hoc checks.
"""

from __future__ import annotations

import logging
from typing import Iterable, List

import pandas as pd

logger = logging.getLogger(__name__)


class MissingColumnError(Exception):
    """Raised when a dataset is missing one or more columns it must have.

    This is intentionally a *hard failure* (not a warning), because a
    missing required column almost always means the scraper output
    changed shape upstream, or the wrong file was loaded. Continuing to
    process a dataset that is missing, say, `price` or `socket`, would
    silently corrupt every downstream feature and compatibility check.
    """


class DataIntegrityError(Exception):
    """Raised when a dataset fails a structural integrity check.

    Examples: the dataframe is empty after cleaning, or every row was
    dropped because of an overly strict validation rule.
    """


def validate_required_columns(df: pd.DataFrame, required_columns: Iterable[str]) -> None:
    """Ensure every column in `required_columns` exists in `df`.

    This is deliberately run *first*, before any cleaning happens, so
    we fail fast with a clear error message rather than failing deep
    inside a cleaning step with a confusing KeyError.

    Args:
        df: The dataframe to check.
        required_columns: Column names that must be present.

    Raises:
        MissingColumnError: If any required column is absent.
    """
    missing: List[str] = [col for col in required_columns if col not in df.columns]
    if missing:
        raise MissingColumnError(
            f"Dataset is missing required column(s): {missing}. "
            f"Columns present: {list(df.columns)}"
        )


def warn_if_empty(df: pd.DataFrame, stage_name: str) -> None:
    """Log a warning (not a crash) if a dataframe became empty at some stage.

    We warn instead of raising here because an empty dataframe mid-pipeline
    is often recoverable information for the caller to inspect, whereas a
    missing column is not. Callers that consider "empty" to be fatal for
    their use case can raise DataIntegrityError themselves.

    Args:
        df: The dataframe to check.
        stage_name: Human-readable name of the pipeline stage, used in the
            log message so the source of the problem is obvious.
    """
    if df.empty:
        logger.warning("Dataframe is EMPTY after stage '%s'.", stage_name)
