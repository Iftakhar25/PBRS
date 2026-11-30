"""
utils/helpers.py

Small, generic utilities with no business logic of their own. Anything
that is "plumbing" (logging setup, shape-change reporting) lives here so
pipeline files stay focused on *what* cleaning happens rather than *how*
logging is wired up.
"""

from __future__ import annotations

import logging

import pandas as pd


def get_logger(name: str) -> logging.Logger:
    """Return a module-level logger with consistent formatting.

    Using this instead of calling `logging.getLogger()` directly in every
    file guarantees every pipeline logs in the same format, which matters
    once we're reading logs from 8 different component pipelines at once.

    Args:
        name: Usually `__name__` of the calling module.

    Returns:
        A configured `logging.Logger` instance.
    """
    logger = logging.getLogger(name)
    if not logger.handlers:
        # Guard against adding duplicate handlers if get_logger() is called
        # more than once for the same module (e.g. during interactive use
        # in a notebook, or repeated pipeline runs in the same process).
        handler = logging.StreamHandler()
        formatter = logging.Formatter(
            "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            datefmt="%H:%M:%S",
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger


def log_shape_change(
    logger: logging.Logger,
    stage_name: str,
    before: pd.DataFrame,
    after: pd.DataFrame,
) -> None:
    """Log how many rows/columns a cleaning stage added or removed.

    Every cleaning step in this project either removes rows (dedup,
    invalid-row removal) or removes columns (dropping unnecessary ones).
    Logging the delta at every stage turns the pipeline into a visible,
    auditable trail instead of a black box — useful both for debugging
    and for noticing when a step is unexpectedly destructive (e.g. a
    validation rule that is too strict and wipes out 90% of the data).

    Args:
        logger: Logger to write to.
        stage_name: Human-readable name of the stage just completed.
        before: Dataframe snapshot before the stage ran.
        after: Dataframe snapshot after the stage ran.
    """
    rows_delta = len(after) - len(before)
    cols_delta = after.shape[1] - before.shape[1]
    logger.info(
        "[%s] rows: %d -> %d (%+d) | columns: %d -> %d (%+d)",
        stage_name,
        len(before),
        len(after),
        rows_delta,
        before.shape[1],
        after.shape[1],
        cols_delta,
    )
