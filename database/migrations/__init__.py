"""Database migration utilities for WhoPrint."""

from __future__ import annotations

import sqlite3
from typing import Callable

from utils.logger import get_logger

logger = get_logger("migrations")


def _migrate_v1(conn: sqlite3.Connection) -> None:
    """Ensure baseline schema columns exist."""
    cursor = conn.execute("PRAGMA table_info(machines)")
    machine_cols = {row[1] for row in cursor.fetchall()}
    optional_machine_cols = {
        "subnet_mask": "TEXT NOT NULL DEFAULT '255.255.255.0'",
        "dhcp_enabled": "INTEGER NOT NULL DEFAULT 0",
        "connection_type": "TEXT NOT NULL DEFAULT 'LAN'",
        "firmware_version": "TEXT DEFAULT NULL",
        "serial_number": "TEXT DEFAULT NULL",
        "updated_at": "TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime'))",
    }
    for col, col_def in optional_machine_cols.items():
        if col not in machine_cols:
            conn.execute(f"ALTER TABLE machines ADD COLUMN {col} {col_def}")

    cursor = conn.execute("PRAGMA table_info(attendance_logs)")
    att_cols = {row[1] for row in cursor.fetchall()}
    optional_att_cols = {
        "punch_date": "TEXT NOT NULL DEFAULT ''",
        "raw_punch": "INTEGER DEFAULT NULL",
        "uid": "INTEGER DEFAULT NULL",
    }
    for col, col_def in optional_att_cols.items():
        if col not in att_cols:
            conn.execute(f"ALTER TABLE attendance_logs ADD COLUMN {col} {col_def}")
            if col == "punch_date":
                conn.execute(
                    "UPDATE attendance_logs SET punch_date = substr(punch_datetime, 1, 10) WHERE punch_date = ''"
                )


def _migrate_v2(conn: sqlite3.Connection) -> None:
    """Add college_name to machines and college to students for college-level filtering."""
    machine_cols = {row[1] for row in conn.execute("PRAGMA table_info(machines)").fetchall()}
    if "college_name" not in machine_cols:
        conn.execute("ALTER TABLE machines ADD COLUMN college_name TEXT NOT NULL DEFAULT ''")

    student_cols = {row[1] for row in conn.execute("PRAGMA table_info(students)").fetchall()}
    if "college" not in student_cols:
        conn.execute("ALTER TABLE students ADD COLUMN college TEXT NOT NULL DEFAULT ''")

    conn.execute("CREATE INDEX IF NOT EXISTS idx_machines_college ON machines(college_name)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_students_college ON students(college)")


MIGRATIONS: list[tuple[int, str, Callable[[sqlite3.Connection], None]]] = [
    (1, "baseline_schema_verification", _migrate_v1),
    (2, "add_college_fields", _migrate_v2),
]


def run_migrations(conn: sqlite3.Connection) -> None:
    """Apply any pending numbered database migrations idempotently."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime'))
        )
        """
    )
    applied = {
        row[0]
        for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
    }
    for version, name, func in MIGRATIONS:
        if version not in applied:
            logger.info("Applying database migration v%d: %s", version, name)
            func(conn)
            conn.execute(
                "INSERT INTO schema_migrations (version, name) VALUES (?, ?)",
                (version, name),
            )
