"""Tests for multi-device management, DPAPI credentials, locking, and honest TCP error handling."""

from __future__ import annotations

import socket
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from database.db_manager import DatabaseManager
from services.device_connection import (
    DeviceBusyError,
    DeviceConnectionManager,
    format_connection_status,
    is_online_status,
)
from services.machine_service import MachineService
from services.sync_service import SyncService
from utils.credentials import is_dpapi_available, is_protected, protect_secret, reveal_secret
from utils.validators import validate_device_name, validate_ipv4, validate_location


class _FakeSession:
    def __init__(
        self,
        *,
        fw: str = "Ver 6.60",
        serial: str = "X990-SN-1",
        delay: float = 0.0,
        fail_probe: bool = False,
        logs=None,
    ) -> None:
        self._fw = fw
        self._serial = serial
        self._delay = delay
        self.fail_probe = fail_probe
        self._logs = logs or []
        self.disconnected = False

    def get_firmware_version(self) -> str:
        if self.fail_probe:
            raise ConnectionError("Socket dropped")
        if self._delay:
            time.sleep(self._delay)
        return self._fw

    def get_serialnumber(self) -> str:
        if self.fail_probe:
            raise ConnectionError("Socket dropped")
        return self._serial

    def get_device_name(self) -> str:
        if self.fail_probe:
            raise ConnectionError("Socket dropped")
        return "eSSL X990"

    def get_platform(self) -> str:
        return "ZMM220_TFT"

    def read_sizes(self) -> None:
        self.users = 42
        self.records = len(self._logs)

    def disable_device(self) -> bool:
        return True

    def enable_device(self) -> bool:
        return True

    def get_attendance(self):
        if self._delay:
            time.sleep(self._delay)
        return self._logs

    def get_users(self):
        return []

    def disconnect(self) -> None:
        self.disconnected = True


def test_validator_rejects_invalid_device_ips_and_fields() -> None:
    assert validate_ipv4("192.168.6.202")[0] is True
    assert validate_ipv4("0.0.0.0")[0] is False
    assert validate_ipv4("255.255.255.255")[0] is False
    assert validate_ipv4("224.0.0.1")[0] is False
    assert validate_ipv4("192.168.6.999")[0] is False
    assert validate_ipv4("not-an-ip")[0] is False
    assert validate_device_name("")[0] is False
    assert validate_device_name("x" * 101)[0] is False
    assert validate_device_name("Gate A")[0] is True
    assert validate_location("")[0] is True
    assert validate_location("y" * 121)[0] is False


def test_credential_protection_and_legacy_plaintext_compatibility() -> None:
    secret = "48291"
    protected = protect_secret(secret)
    if is_dpapi_available():
        assert is_protected(protected) is True
        assert secret not in protected
    assert reveal_secret(protected) == secret
    # Legacy plaintext values remain readable for seamless upgrades
    assert reveal_secret("12345") == "12345"
    assert reveal_secret("") == "0"


def test_five_devices_location_persistence_and_password_not_exposed(tmp_path: Path) -> None:
    db_file = tmp_path / "five_devices.db"
    db = DatabaseManager(db_path=db_file)
    ms = MachineService(db)

    # Update initial device with location & custom password
    first = ms.list_machines()[0]
    ms.update_machine(
        machine_id=first["id"],
        machine_name="Gate A",
        location="Main Entrance",
        ip_address="192.168.6.202",
        port=4370,
        communication_password="1234",
    )

    for idx in range(2, 6):
        ms.add_machine(
            machine_name=f"Block {idx}",
            location=f"Floor {idx}",
            ip_address=f"192.168.6.{201 + idx}",
            port=4370,
            communication_password=str(1000 + idx),
        )

    machines = ms.list_machines()
    assert len(machines) == 5
    for m in machines:
        # Plaintext password must never be exposed in public machine dicts
        assert "communication_password" not in m
        assert m["has_password"] is True
        assert m["online_state"] == "Offline"
        assert m["location"]

    # Editing name/location with communication_password=None preserves existing key
    ms.update_machine(
        machine_id=first["id"],
        machine_name="Gate A Renamed",
        location="North Entrance",
        ip_address="192.168.6.202",
        port=4370,
        communication_password=None,
    )
    _pub, decrypted = ms._get_machine_secret(first["id"])
    assert decrypted == "1234"
    assert _pub["location"] == "North Entrance"

    # Restart simulation confirms persistence
    db2 = DatabaseManager(db_path=db_file)
    ms2 = MachineService(db2)
    assert len(ms2.list_machines()) == 5
    assert ms2.get_machine(first["id"])["machine_name"] == "Gate A Renamed"


def test_migration_v2_to_v3_adds_columns_and_protects_plaintext_keys(tmp_path: Path) -> None:
    db_file = tmp_path / "v2.db"
    conn = sqlite3.connect(str(db_file))
    conn.executescript(
        """
        CREATE TABLE machines (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            machine_name TEXT NOT NULL,
            college_name TEXT NOT NULL DEFAULT '',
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
            college TEXT NOT NULL DEFAULT '',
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
        INSERT INTO schema_migrations (version, name) VALUES (2, 'add_college_fields');
        INSERT INTO machines (machine_name, ip_address, port, communication_password)
            VALUES ('Legacy X990', '192.168.6.202', 4370, '9876');
        """
    )
    conn.close()

    db = DatabaseManager(db_path=db_file)
    with db.connection() as check_conn:
        cols = {row[1] for row in check_conn.execute("PRAGMA table_info(machines)").fetchall()}
        assert {"location", "last_checked_at", "last_error"}.issubset(cols)
        stored_pwd = check_conn.execute(
            "SELECT communication_password FROM machines WHERE machine_name = 'Legacy X990'"
        ).fetchone()[0]
        if is_dpapi_available():
            assert is_protected(stored_pwd) is True
            assert stored_pwd != "9876"
        assert reveal_secret(stored_pwd) == "9876"


def test_per_device_locking_prevents_simultaneous_interference(tmp_path: Path) -> None:
    db = DatabaseManager(db_path=tmp_path / "locks.db")
    entered_sync = threading.Event()
    release_sync = threading.Event()

    def slow_factory(ip, **kwargs):
        class _Client:
            def connect(self):
                if ip == "192.168.6.202":
                    logs = [
                        SimpleNamespace(
                            uid=1,
                            user_id="101",
                            timestamp=datetime(2026, 12, 30, 9, 0, 0),
                            status=1,
                            punch=0,
                        )
                    ]

                    class _SlowSession(_FakeSession):
                        def get_attendance(self):
                            entered_sync.set()
                            release_sync.wait(timeout=3.0)
                            return self._logs

                    return _SlowSession(logs=logs, serial="X990-A")
                return _FakeSession(serial="X990-B")

        return _Client()

    ms = MachineService(db, zk_factory=slow_factory)
    m1_id = ms.list_machines()[0]["id"]
    m2_id = ms.add_machine("Lab X990", "192.168.6.203", 4370, location="Lab 1")
    sync = SyncService(db, ms)

    with ThreadPoolExecutor(max_workers=3) as pool:
        sync_future = pool.submit(sync.sync_machine, m1_id)
        assert entered_sync.wait(timeout=2.0)

        # Simultaneous operation on the SAME device must fail cleanly with busy error
        busy_connect = ms.connect_machine(m1_id)
        assert busy_connect.success is False
        assert busy_connect.error_kind == "busy"

        busy_sync = sync.sync_machine(m1_id)
        assert busy_sync.success is False
        assert "busy" in busy_sync.message.lower()

        with pytest.raises(DeviceBusyError):
            ms.delete_machine(m1_id)

        # Operation on a DIFFERENT device must proceed without interference
        m2_connect = ms.connect_machine(m2_id)
        assert m2_connect.success is True
        assert m2_connect.serial_number == "X990-B"

        release_sync.set()
        m1_result = sync_future.result(timeout=3.0)
        assert m1_result.success is True
        assert m1_result.inserted_count == 1

    # After release, operations on device 1 work again
    test_after = ms.test_machine_connection(m1_id)
    assert test_after.success is True


def test_honest_live_probe_and_none_connect_handling(tmp_path: Path) -> None:
    db = DatabaseManager(db_path=tmp_path / "honest.db")
    sessions: dict[str, _FakeSession] = {}

    def factory(ip, **kwargs):
        class _Client:
            def connect(self):
                if ip == "192.168.6.209":
                    return None
                sess = _FakeSession(serial="LIVE-1")
                sessions["live"] = sess
                return sess

        return _Client()

    ms = MachineService(db, zk_factory=factory)
    m1_id = ms.list_machines()[0]["id"]
    m_none_id = ms.add_machine("Broken Handshake", "192.168.6.209", 4370)

    # Returning None from zk.connect() must never report Connected
    none_res = ms.connect_machine(m_none_id)
    assert none_res.success is False
    assert ms.get_machine(m_none_id)["connection_status"] == "Error"
    assert ms.get_machine(m_none_id)["last_error"]

    # Initially connects honestly
    c1 = ms.connect_machine(m1_id)
    assert c1.success is True
    assert is_online_status(ms.get_machine(m1_id)["connection_status"]) is True
    assert format_connection_status("Connected") == "Online (Connected)"
    assert format_connection_status("Disconnected") == "Offline"

    # Simulate cable unplug: probe fails, old session is discarded, fresh reconnect runs
    old_session = sessions["live"]
    old_session.fail_probe = True
    c2 = ms.connect_machine(m1_id)
    assert c2.success is True
    assert old_session.disconnected is True


def test_real_tcp_connection_refused_without_mocks() -> None:
    # Bind and immediately close an ephemeral port so connection is reliably refused
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        closed_port = s.getsockname()[1]

    mgr = DeviceConnectionManager()
    res = mgr.test_endpoint("127.0.0.1", closed_port, "0", timeout=2)
    assert res.success is False
    assert res.error_kind in ("refused", "timeout", "network")
