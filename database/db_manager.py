"""SQLite database manager with transaction support, seeding, and backup/restore."""

from __future__ import annotations

import shutil
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from config.settings import (
    INITIAL_MACHINE_CONFIG,
    get_default_db_path,
    get_default_settings,
    get_resource_path,
)
from database.migrations import run_migrations
from utils.credentials import protect_secret
from utils.logger import get_logger

logger = get_logger("db")


class DatabaseManager:
    """Thread-safe SQLite database manager for WhoPrint."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path else get_default_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.initialize()

    def _create_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        return conn

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        """Yield a SQLite connection for read or single-statement operations."""
        with self._lock:
            conn = self._create_connection()
            try:
                yield conn
            finally:
                conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Yield a SQLite connection wrapped in an atomic transaction."""
        with self._lock:
            conn = self._create_connection()
            try:
                conn.execute("BEGIN IMMEDIATE")
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def initialize(self) -> None:
        """Create schema, run migrations, seed defaults and initial machine."""
        schema_path = get_resource_path("database/schema.sql")
        schema_sql = schema_path.read_text(encoding="utf-8")

        with self.connection() as conn:
            conn.executescript(schema_sql)

        with self.transaction() as conn:
            run_migrations(conn)
            self._seed_default_settings(conn)
            self._seed_initial_machine(conn)
            # On fresh startup, no live socket connections are open yet
            conn.execute("UPDATE machines SET connection_status = 'Disconnected'")

        logger.info("SQLite database initialized at %s", self.db_path)

    def _seed_default_settings(self, conn: sqlite3.Connection) -> None:
        for key, value in get_default_settings().items():
            conn.execute(
                "INSERT OR IGNORE INTO app_settings (key, value) VALUES (?, ?)",
                (key, value),
            )

    def _seed_initial_machine(self, conn: sqlite3.Connection) -> None:
        row = conn.execute(
            "SELECT value FROM app_settings WHERE key = 'initial_machine_seeded'"
        ).fetchone()
        if row is not None:
            return

        count = conn.execute("SELECT COUNT(*) FROM machines").fetchone()[0]
        if count == 0:
            cfg = INITIAL_MACHINE_CONFIG
            conn.execute(
                """
                INSERT INTO machines (
                    machine_name, location, college_name, model, ip_address, subnet_mask, port,
                    dhcp_enabled, connection_type, communication_password, connection_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Disconnected')
                """,
                (
                    cfg["machine_name"],
                    cfg.get("location", ""),
                    cfg.get("college_name", ""),
                    cfg["model"],
                    cfg["ip_address"],
                    cfg["subnet_mask"],
                    cfg["port"],
                    cfg["dhcp_enabled"],
                    cfg["connection_type"],
                    protect_secret(cfg["communication_password"]),
                ),
            )
            logger.info(
                "Seeded initial machine '%s' (%s:%s)",
                cfg["machine_name"],
                cfg["ip_address"],
                cfg["port"],
            )

        conn.execute(
            "INSERT OR IGNORE INTO app_settings (key, value) VALUES ('initial_machine_seeded', '1')"
        )

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT value FROM app_settings WHERE key = ?", (key,)
            ).fetchone()
            return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO app_settings (key, value, updated_at)
                VALUES (?, ?, strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime'))
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at
                """,
                (key, str(value)),
            )

    def get_all_settings(self) -> dict[str, str]:
        with self.connection() as conn:
            rows = conn.execute("SELECT key, value FROM app_settings").fetchall()
            return {row["key"]: row["value"] for row in rows}

    def backup_database(self, destination_path: str | Path) -> Path:
        """Create a consistent hot backup of the SQLite database."""
        dest = Path(destination_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            src_conn = self._create_connection()
            dst_conn = sqlite3.connect(str(dest))
            try:
                src_conn.backup(dst_conn)
            finally:
                dst_conn.close()
                src_conn.close()
        logger.info("Database backed up to %s", dest)
        return dest

    def restore_database(self, source_path: str | Path) -> None:
        """Validate and restore the SQLite database from a backup file."""
        src = Path(source_path)
        if not src.exists():
            raise FileNotFoundError(f"Backup file not found: {src}")

        # Validate SQLite integrity and required tables before overwriting live DB
        check_conn = sqlite3.connect(str(src))
        try:
            integrity = check_conn.execute("PRAGMA integrity_check").fetchone()[0]
            if str(integrity).lower() != "ok":
                raise ValueError(f"Backup database failed integrity check: {integrity}")
            tables = {
                row[0]
                for row in check_conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            required = {"machines", "students", "attendance_logs"}
            missing = required - tables
            if missing:
                raise ValueError(
                    f"Backup file is missing required tables: {', '.join(sorted(missing))}"
                )
        finally:
            check_conn.close()

        with self._lock:
            # Remove WAL/SHM sidecars if present before replacing file
            for suffix in ("-wal", "-shm"):
                sidecar = Path(f"{self.db_path}{suffix}")
                if sidecar.exists():
                    sidecar.unlink()
            shutil.copy2(src, self.db_path)
            self.initialize()
        logger.info("Database restored from %s", src)
