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
