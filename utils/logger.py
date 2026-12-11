"""Centralized rotating file and console logging for WhoPrint."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from config.settings import get_log_dir

_LOGGER_INITIALIZED = False


def get_logger(name: str = "whoprint") -> logging.Logger:
    """Return a configured logger writing to persistent app data logs."""
    global _LOGGER_INITIALIZED
    root_logger = logging.getLogger("whoprint")

    if not _LOGGER_INITIALIZED:
        root_logger.setLevel(logging.INFO)
        formatter = logging.Formatter(
            "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )

        try:
            log_file: Path = get_log_dir() / "whoprint.log"
            file_handler = RotatingFileHandler(
                log_file, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8"
            )
            file_handler.setFormatter(formatter)
            root_logger.addHandler(file_handler)
        except OSError:
            pass

        import sys

        if sys.stderr is not None:
            stream_handler = logging.StreamHandler()
            stream_handler.setFormatter(formatter)
            root_logger.addHandler(stream_handler)

        _LOGGER_INITIALIZED = True

    if name == "whoprint":
        return root_logger
    return logging.getLogger(f"whoprint.{name}")
