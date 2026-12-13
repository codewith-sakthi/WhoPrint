"""Pytest configuration ensuring complete test data isolation and automatic cleanup."""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
from pathlib import Path

_TEST_DATA_DIR = Path(tempfile.mkdtemp(prefix="whoprint_pytest_"))
os.environ["WHOPRINT_DATA_DIR"] = str(_TEST_DATA_DIR)


def pytest_unconfigure(config) -> None:
    """Close log handlers and delete temporary test data after testing completes."""
    logging.shutdown()
    if _TEST_DATA_DIR.exists():
        shutil.rmtree(_TEST_DATA_DIR, ignore_errors=True)
