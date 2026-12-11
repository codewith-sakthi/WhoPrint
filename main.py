"""Application entry point for WhoPrint."""

from __future__ import annotations

import io
import os
import sys
import traceback
from pathlib import Path


class _NullStream(io.TextIOBase):
    """Fallback text stream for windowed (--noconsole) Windows builds."""

    def write(self, s: str) -> int:
        return len(s)

    def flush(self) -> None:
        pass


# Must run before importing customtkinter (v6.0.0 writes warnings to sys.stderr at import)
if sys.stdout is None:
    sys.stdout = _NullStream()
if sys.stderr is None:
    sys.stderr = _NullStream()

# Ensure project root is on sys.path both in source and frozen runs
_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from database.db_manager import DatabaseManager
from ui.app import WhoPrintApp
from utils.logger import get_logger


def main() -> int:
    logger = get_logger("main")
    logger.info("Starting WhoPrint application (pid=%s)", os.getpid())
    try:
        db = DatabaseManager()
        app = WhoPrintApp(db=db)
        app.mainloop()
        return 0
    except Exception:
        logger.critical("Fatal unhandled error:\n%s", traceback.format_exc())
        raise


if __name__ == "__main__":
    raise SystemExit(main())
