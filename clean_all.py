"""
clean_all.py

Orchestrates every component cleaning pipeline in a safe order.

Phase 2 status: CPU and motherboard pipelines are implemented. Other
pipelines are stubs and are skipped until their slices land.
"""

from __future__ import annotations

import argparse
from typing import Callable, Dict, List

from utils.helpers import get_logger

logger = get_logger(__name__)

# Import implemented pipelines eagerly; stubs stay lazy so clean_all can
# still run while other components are unfinished.
from pipelines.cpu_pipeline import run_pipeline as run_cpu_pipeline
from pipelines.motherboard_pipeline import run_pipeline as run_motherboard_pipeline


IMPLEMENTED_PIPELINES: Dict[str, Callable] = {
    "cpu": run_cpu_pipeline,
    "motherboard": run_motherboard_pipeline,
}

STUB_PIPELINES: List[str] = [
    "gpu",
    "ram",
    "storage",
    "psu",
    "case",
    "cooler",
]


def main(selected: List[str] | None = None) -> None:
    targets = selected or list(IMPLEMENTED_PIPELINES.keys())
    for name in targets:
        if name in STUB_PIPELINES:
            logger.warning("Skipping stub pipeline '%s' (not implemented yet).", name)
            continue
        if name not in IMPLEMENTED_PIPELINES:
            raise ValueError(
                f"Unknown pipeline '{name}'. "
                f"Implemented: {sorted(IMPLEMENTED_PIPELINES)} | "
                f"Stubs: {STUB_PIPELINES}"
            )
        logger.info("=== Running %s pipeline ===", name)
        result = IMPLEMENTED_PIPELINES[name]()
        logger.info(
            "=== Finished %s pipeline: %d rows, %d columns ===",
            name,
            result.shape[0],
            result.shape[1],
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run PBRS cleaning pipelines.")
    parser.add_argument(
        "--only",
        nargs="+",
        help="Optional subset of pipelines to run (e.g. --only cpu).",
    )
    args = parser.parse_args()
    main(args.only)
