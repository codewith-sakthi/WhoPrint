"""Tests for sync duplicate prevention, attendance classification rules, and student mapping."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

from database.db_manager import DatabaseManager
from services.attendance_service import AttendanceService
from services.machine_service import MachineService
from services.student_service import StudentService
from services.sync_service import SyncService


class _MockZKConn:
    def __init__(self, logs, users=None):
        self._logs = logs
        self._users = users or []

    def disable_device(self):
        return True

    def enable_device(self):
        return True

    def get_firmware_version(self):
        return "Ver 6.60"

    def get_serialnumber(self):
        return "ESSL-990-001"

    def get_device_name(self):
        return "eSSL X990"

    def get_attendance(self):
        return self._logs

    def get_users(self):
        return self._users

    def disconnect(self):
        pass


def test_sync_duplicate_prevention_and_unknown_student_mapping(tmp_path: Path) -> None:
    db = DatabaseManager(db_path=tmp_path / "sync.db")
    sample_logs = [
        SimpleNamespace(
            uid=1,
            user_id="2001",
            timestamp=datetime(2026, 12, 11, 9, 0, 0),
            status=1,
            punch=0,
        ),
        SimpleNamespace(
            uid=2,
            user_id="2001",
            timestamp=datetime(2026, 12, 11, 17, 5, 0),
            status=1,
            punch=1,
        ),
    ]

    def zk_factory(ip, port=4370, timeout=10, password=0, force_udp=False, ommit_ping=True):
        class _Client:
            def connect(self):
                return _MockZKConn(sample_logs)

        return _Client()

    ms = MachineService(db, zk_factory=zk_factory)
    m1 = ms.list_machines()[0]
    sync = SyncService(db, ms)

    # First sync inserts 2 records
    r1 = sync.sync_machine(m1["id"])
    assert r1.success is True
    assert r1.inserted_count == 2
    assert r1.duplicate_count == 0

    # Second sync of exact same records inserts 0, skips 2 duplicates
    r2 = sync.sync_machine(m1["id"])
    assert r2.success is True
    assert r2.inserted_count == 0
    assert r2.duplicate_count == 2

    # Before student mapping -> Unknown Student
    att = AttendanceService(db)
    recs_before = att.get_attendance_records(
        date_preset="Custom Date Range",
        custom_start="2026-12-11",
        custom_end="2026-12-11",
    )
    assert len(recs_before) == 1
    assert recs_before[0]["student_name"] == "Unknown Student"
    assert recs_before[0]["is_unknown_student"] is True

    # Student CSV import maps ID 2001
    csv_path = tmp_path / "students.csv"
    csv_path.write_text(
        "Student ID,Student Name,Department,Year,Section\n"
        "2001,Divya Krishnan,IT,IV,A\n",
        encoding="utf-8",
    )
    ss = StudentService(db)
    imp = ss.import_csv(csv_path)
    assert imp["imported"] == 1
    assert ss.get_unmapped_student_ids() == []

    recs_after = att.get_attendance_records(
        date_preset="Custom Date Range",
        custom_start="2026-12-11",
        custom_end="2026-12-11",
    )
    assert recs_after[0]["student_name"] == "Divya Krishnan"
    assert recs_after[0]["is_unknown_student"] is False

    # Dashboard stats match real SQLite counts
    stats = att.get_dashboard_stats(reference_date=date(2026, 12, 11))
    assert stats["total_students"] == 1
    assert stats["total_records"] == 2
    assert stats["today_check_ins"] == 1
    assert stats["today_check_outs"] == 1
    assert stats["connected_machines"] == 1


def test_configurable_classification_rules_do_not_guess_alternate_punches(tmp_path: Path) -> None:
    db = DatabaseManager(db_path=tmp_path / "classify.db")
    # Simulate device where all punches report punch=0 (no explicit OUT key pressed)
    # 08:50, 08:51 (accidental double scan 1 min apart), 16:20
    logs = [
        SimpleNamespace(uid=1, user_id="301", timestamp=datetime(2026, 12, 11, 8, 50, 0), status=1, punch=0),
        SimpleNamespace(uid=2, user_id="301", timestamp=datetime(2026, 12, 11, 8, 51, 0), status=1, punch=0),
        SimpleNamespace(uid=3, user_id="301", timestamp=datetime(2026, 12, 11, 16, 20, 0), status=1, punch=0),
        # Single punch student 302
        SimpleNamespace(uid=4, user_id="302", timestamp=datetime(2026, 12, 11, 9, 5, 0), status=1, punch=0),
    ]

    def zk_factory(ip, **kwargs):
        class _Client:
            def connect(self):
                return _MockZKConn(logs)

        return _Client()

    ms = MachineService(db, zk_factory=zk_factory)
    m1 = ms.list_machines()[0]
    SyncService(db, ms).sync_machine(m1["id"])
    att = AttendanceService(db)

    # 1. auto_device_first: sees no explicit OUT codes, uses first/last with 15 min gap
    recs = att.get_attendance_records(
        date_preset="Custom Date Range",
        custom_start="2026-12-11",
        custom_end="2026-12-11",
    )
    by_id = {r["student_id"]: r for r in recs}
    assert by_id["301"]["check_in"] == "08:50:00"
    assert by_id["301"]["check_out"] == "16:20:00"
    assert by_id["302"]["check_in"] == "09:05:00"
    assert by_id["302"]["check_out"] == "Missing"
    assert by_id["302"]["status"] == "Missing Checkout"

    # 2. device_only: strictly refuses to invent Check-out when device sent only code 0
    db.set_setting("classification_mode", "device_only")
    recs_dev = att.get_attendance_records(
        date_preset="Custom Date Range",
        custom_start="2026-12-11",
        custom_end="2026-12-11",
    )
    by_id_dev = {r["student_id"]: r for r in recs_dev}
    assert by_id_dev["301"]["check_out"] == "--"
    assert by_id_dev["301"]["status"] == "Checked In (Device Code Only)"

    # 3. time_cutoff: cutoff at 12:30 -> 08:50 is IN, 16:20 is OUT; 09:05 is IN only
    db.set_setting("classification_mode", "time_cutoff")
    db.set_setting("cutoff_time", "12:30")
    recs_cut = att.get_attendance_records(
        date_preset="Custom Date Range",
        custom_start="2026-12-11",
        custom_end="2026-12-11",
    )
    by_id_cut = {r["student_id"]: r for r in recs_cut}
    assert by_id_cut["301"]["check_in"] == "08:50:00"
    assert by_id_cut["301"]["check_out"] == "16:20:00"
    assert by_id_cut["302"]["check_out"] == "Missing"


def test_overtime_in_out_and_excel_student_import_and_device_edit_preserves_logs(
    tmp_path: Path,
) -> None:
    import pandas as pd

    db = DatabaseManager(db_path=tmp_path / "ot_excel.db")
    logs = [
        SimpleNamespace(uid=1, user_id="501", timestamp=datetime(2026, 12, 11, 9, 0, 0), status=1, punch=0),
        SimpleNamespace(uid=2, user_id="501", timestamp=datetime(2026, 12, 11, 17, 0, 0), status=1, punch=1),
        SimpleNamespace(uid=3, user_id="501", timestamp=datetime(2026, 12, 11, 17, 30, 0), status=1, punch=4),
        SimpleNamespace(uid=4, user_id="501", timestamp=datetime(2026, 12, 11, 19, 15, 0), status=1, punch=5),
    ]

    def zk_factory(ip, **kwargs):
        class _Client:
            def connect(self):
                return _MockZKConn(logs)

        return _Client()

    ms = MachineService(db, zk_factory=zk_factory)
    m1 = ms.list_machines()[0]
    SyncService(db, ms).sync_machine(m1["id"])

    # Updating device settings must never overwrite attendance_logs
    ms.update_machine(
        machine_id=m1["id"],
        machine_name="Main Attendance Machine",
        college_name="Apex College",
        ip_address="192.168.6.205",
        port=4370,
    )

    # Import students from Excel
    xlsx_path = tmp_path / "students.xlsx"
    pd.DataFrame(
        [{"Student ID": "501", "Student Name": "Kiran Patel", "College": "Apex College"}]
    ).to_excel(xlsx_path, index=False)
    ss = StudentService(db)
    imp = ss.import_excel(xlsx_path)
    assert imp["imported"] == 1

    att = AttendanceService(db)
    recs = att.get_attendance_records(
        date_preset="Custom Date Range",
        custom_start="2026-12-11",
        custom_end="2026-12-11",
    )
    assert len(recs) == 1
    assert recs[0]["student_name"] == "Kiran Patel"
    assert recs[0]["check_in"] == "09:00:00"
    assert recs[0]["check_out"] == "17:00:00"
    assert recs[0]["ot_in"] == "17:30:00"
    assert recs[0]["ot_out"] == "19:15:00"
    assert recs[0]["status"] == "Present + OT"


def test_connection_test_error_handling(tmp_path: Path) -> None:
    db = DatabaseManager(db_path=tmp_path / "conn_err.db")

    def failing_factory(ip, **kwargs):
        class _Client:
            def connect(self):
                raise ConnectionError("Device unreachable")

        return _Client()

    ms = MachineService(db, zk_factory=failing_factory)
    m1 = ms.list_machines()[0]
    res = ms.test_machine_connection(m1["id"])
    assert res.success is False
    assert ms.get_machine(m1["id"])["connection_status"] == "Error"
