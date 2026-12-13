"""Unit and integration tests for SQLite database initialization, persistence, and machines."""

from __future__ import annotations

from pathlib import Path

import pytest

from database.db_manager import DatabaseManager
from services.machine_service import MachineService
from utils.validators import validate_comm_password, validate_ipv4, validate_port, validate_subnet_mask


def test_database_initialization_and_initial_machine(tmp_path: Path) -> None:
    db_file = tmp_path / "whoprint_test.db"
    db = DatabaseManager(db_path=db_file)
    ms = MachineService(db)

    machines = ms.list_machines()
    assert len(machines) == 1
    m = machines[0]
    assert m["machine_name"] == "Main Attendance Machine"
    assert m["model"] == "eSSL X990"
    assert m["ip_address"] == "192.168.6.202"
    assert m["subnet_mask"] == "255.255.255.0"
    assert m["port"] == 4370
    assert m["dhcp_enabled"] == 0
    assert m["connection_type"] == "LAN"
    assert m["connection_status"] == "Disconnected"


def test_ip_port_mask_validation() -> None:
    assert validate_ipv4("192.168.6.202")[0] is True
    assert validate_ipv4("999.168.1.1")[0] is False
    assert validate_ipv4("not-an-ip")[0] is False
    assert validate_subnet_mask("255.255.255.0")[0] is True
    assert validate_subnet_mask("255.0.255.0")[0] is False
    assert validate_port("4370") == (True, 4370)
    assert validate_port("70000")[0] is False
    assert validate_comm_password("0") == (True, "0")
    assert validate_comm_password("abc")[0] is False


def test_add_edit_delete_multiple_machines_and_persistence(tmp_path: Path) -> None:
    db_file = tmp_path / "persist.db"
    db = DatabaseManager(db_path=db_file)
    ms = MachineService(db)

    # Edit initial machine
    initial = ms.list_machines()[0]
    ms.update_machine(
        machine_id=initial["id"],
        machine_name="Main Block",
        ip_address="192.168.6.202",
        port=4370,
        model="eSSL X990",
    )

    # Add multiple machines
    m2_id = ms.add_machine("Computer Lab", "192.168.6.203", 4370)
    m3_id = ms.add_machine("Library", "192.168.6.204", 4370)

    with pytest.raises(ValueError):
        ms.add_machine("Duplicate IP", "192.168.6.203", 4370)

    # Simulate app restart with new DatabaseManager instance on same file
    db_restarted = DatabaseManager(db_path=db_file)
    ms_restarted = MachineService(db_restarted)
    machines = ms_restarted.list_machines()
    assert [m["machine_name"] for m in machines] == [
        "Main Block",
        "Computer Lab",
        "Library",
    ]

    # Delete Library machine
    ms_restarted.delete_machine(m3_id)
    assert len(ms_restarted.list_machines()) == 2
    assert ms_restarted.get_machine(m2_id) is not None


def test_backup_and_restore(tmp_path: Path) -> None:
    db_file = tmp_path / "live.db"
    backup_file = tmp_path / "backup.db"
    db = DatabaseManager(db_path=db_file)
    ms = MachineService(db)
    ms.add_machine("Exam Hall", "192.168.6.210", 4370)

    db.backup_database(backup_file)
    assert backup_file.exists()

    # Delete machine from live DB, then restore from backup
    for m in ms.list_machines():
        if m["machine_name"] == "Exam Hall":
            ms.delete_machine(m["id"])
    assert all(m["machine_name"] != "Exam Hall" for m in ms.list_machines())

    db.restore_database(backup_file)
    assert any(m["machine_name"] == "Exam Hall" for m in ms.list_machines())


def test_upgrade_v1_database_without_college_columns(tmp_path: Path) -> None:
    """Verify upgrading an existing v1 database (without college/college_name) succeeds cleanly."""
    import sqlite3

    db_file = tmp_path / "legacy_v1.db"
    conn = sqlite3.connect(str(db_file))
    conn.executescript(
        """
        CREATE TABLE machines (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            machine_name TEXT NOT NULL,
            model TEXT NOT NULL DEFAULT 'eSSL X990',
            ip_address TEXT NOT NULL,
            subnet_mask TEXT NOT NULL DEFAULT '255.255.255.0',
            port INTEGER NOT NULL DEFAULT 4370,
            dhcp_enabled INTEGER NOT NULL DEFAULT 0,
            connection_type TEXT NOT NULL DEFAULT 'LAN',
            communication_password TEXT NOT NULL DEFAULT '0',
            connection_status TEXT NOT NULL DEFAULT 'Disconnected',
            last_sync TEXT DEFAULT NULL,
            firmware_version TEXT DEFAULT NULL,
            serial_number TEXT DEFAULT NULL,
            created_at TEXT NOT NULL DEFAULT '2026-12-11 10:00:00',
            updated_at TEXT NOT NULL DEFAULT '2026-12-11 10:00:00',
            CONSTRAINT uq_machines_ip_port UNIQUE (ip_address, port)
        );
        CREATE TABLE students (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id TEXT NOT NULL UNIQUE,
            student_name TEXT NOT NULL,
            department TEXT NOT NULL DEFAULT '',
            year TEXT NOT NULL DEFAULT '',
            section TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT '2026-12-11 10:00:00',
            updated_at TEXT NOT NULL DEFAULT '2026-12-11 10:00:00'
        );
        CREATE TABLE attendance_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            machine_id INTEGER NOT NULL,
            student_id TEXT NOT NULL,
            punch_datetime TEXT NOT NULL,
            punch_date TEXT NOT NULL,
            punch_status TEXT NOT NULL DEFAULT 'CHECK_IN',
            raw_status INTEGER DEFAULT NULL,
            raw_punch INTEGER DEFAULT NULL,
            uid INTEGER DEFAULT NULL,
            created_at TEXT NOT NULL DEFAULT '2026-12-11 10:00:00',
            FOREIGN KEY (machine_id) REFERENCES machines(id) ON DELETE CASCADE,
            CONSTRAINT uq_attendance_unique_punch UNIQUE (machine_id, student_id, punch_datetime)
        );
        CREATE TABLE app_settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT '2026-12-11 10:00:00'
        );
        CREATE TABLE schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TEXT NOT NULL DEFAULT '2026-12-11 10:00:00'
        );
        INSERT INTO schema_migrations (version, name) VALUES (1, 'baseline_schema_verification');
        INSERT INTO machines (machine_name, ip_address, port) VALUES ('Main Attendance Machine', '192.168.6.202', 4370);
        INSERT INTO students (student_id, student_name, department) VALUES ('1001', 'Test Student', 'CSE');
        INSERT INTO attendance_logs (machine_id, student_id, punch_datetime, punch_date) VALUES (1, '1001', '2026-12-11 09:00:00', '2026-12-11');
        """
    )
    conn.close()

    # Initializing DatabaseManager on v1 DB must migrate cleanly without losing rows
    db = DatabaseManager(db_path=db_file)
    ms = MachineService(db)
    machines = ms.list_machines()
    assert len(machines) == 1
    assert machines[0]["college_name"] == ""
    with db.connection() as check_conn:
        assert check_conn.execute("SELECT COUNT(*) FROM attendance_logs").fetchone()[0] == 1
        stu = check_conn.execute("SELECT student_name, college FROM students WHERE student_id = '1001'").fetchone()
        assert stu["student_name"] == "Test Student"
        assert stu["college"] == ""
