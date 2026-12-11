"""Tests for date range filtering, combined machine/student filters, and exports."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

import openpyxl
import pandas as pd

from database.db_manager import DatabaseManager
from services.attendance_service import AttendanceService
from services.export_service import ExportService
from services.machine_service import MachineService
from services.student_service import StudentService
from services.sync_service import SyncService
from utils.date_filters import resolve_date_range


class _FakeZKConn:
    def __init__(self, logs, users, fw="Ver 6.60", serial="X990-TEST-01"):
        self._logs = logs
        self._users = users
        self._fw = fw
        self._serial = serial
        self.disconnected = False

    def disable_device(self):
        return True

    def enable_device(self):
        return True

    def get_firmware_version(self):
        return self._fw

    def get_serialnumber(self):
        return self._serial

    def get_device_name(self):
        return "X990"

    def get_attendance(self):
        return self._logs

    def get_users(self):
        return self._users

    def disconnect(self):
        self.disconnected = True


def _make_fake_zk_factory(logs_by_ip: dict[str, list]):
    def factory(ip, port=4370, timeout=10, password=0, force_udp=False, ommit_ping=True):
        class _Client:
            def connect(self):
                if ip not in logs_by_ip:
                    raise ConnectionError(f"Unreachable {ip}")
                return _FakeZKConn(logs_by_ip[ip], [])

        return _Client()

    return factory


def test_date_filter_presets() -> None:
    ref = date(2026, 12, 11)  # Friday
    assert resolve_date_range("Today", reference_date=ref) == ("2026-12-11", "2026-12-11")
    assert resolve_date_range("Yesterday", reference_date=ref) == ("2026-12-10", "2026-12-10")
    assert resolve_date_range("This Week", reference_date=ref) == ("2026-12-07", "2026-12-13")
    assert resolve_date_range("This Month", reference_date=ref) == ("2026-12-01", "2026-12-31")
    assert resolve_date_range(
        "Custom Date Range", custom_start="01-12-2026", custom_end="11-12-2026"
    ) == ("2026-12-01", "2026-12-11")


def test_combined_machine_date_student_filters_and_exports(tmp_path: Path) -> None:
    db = DatabaseManager(db_path=tmp_path / "filters.db")
    logs_by_ip = {
        "192.168.6.202": [
            SimpleNamespace(
                uid=1,
                user_id="1025",
                timestamp=datetime(2026, 12, 5, 8, 55, 0),
                status=1,
                punch=0,
            ),
            SimpleNamespace(
                uid=1,
                user_id="1025",
                timestamp=datetime(2026, 12, 5, 16, 15, 0),
                status=1,
                punch=1,
            ),
            SimpleNamespace(
                uid=2,
                user_id="1026",
                timestamp=datetime(2026, 12, 11, 9, 5, 0),
                status=1,
                punch=0,
            ),
        ],
        "192.168.6.203": [
            SimpleNamespace(
                uid=3,
                user_id="1025",
                timestamp=datetime(2026, 12, 11, 10, 0, 0),
                status=1,
                punch=0,
            ),
        ],
    }

    ms = MachineService(db, zk_factory=_make_fake_zk_factory(logs_by_ip))
    m1 = ms.list_machines()[0]
    ms.update_machine(
        m1["id"],
        "Main Block",
        "192.168.6.202",
        4370,
        college_name="ABC Engineering College",
    )
    m2_id = ms.add_machine(
        "Computer Lab",
        "192.168.6.203",
        4370,
        college_name="XYZ Science College",
    )

    ss = StudentService(db)
    ss.add_student("1025", "Aarav Sharma", "CSE", "III", "A", college="ABC Engineering College")
    ss.add_student("1026", "Priya Nair", "ECE", "II", "B", college="ABC Engineering College")

    sync = SyncService(db, ms)
    res_all = sync.sync_all_machines()
    assert all(r.success for r in res_all)

    att = AttendanceService(db)

    # Example from requirements: Main Block + 01-12-2026 to 11-12-2026 + Student ID 1025
    filtered = att.get_attendance_records(
        date_preset="Custom Date Range",
        custom_start="01-12-2026",
        custom_end="11-12-2026",
        machine_id=m1["id"],
        student_id_query="1025",
    )
    assert len(filtered) == 1
    assert filtered[0]["student_id"] == "1025"
    assert filtered[0]["student_name"] == "Aarav Sharma"
    assert filtered[0]["machine"] == "Main Block"
    assert filtered[0]["college"] == "ABC Engineering College"
    assert filtered[0]["check_in"] == "08:55:00"
    assert filtered[0]["check_out"] == "16:15:00"
    assert filtered[0]["status"] == "Present"

    # All Machines view combines both machines
    all_records = att.get_attendance_records(
        date_preset="Custom Date Range",
        custom_start="01-12-2026",
        custom_end="11-12-2026",
        machine_id=None,
    )
    assert len(all_records) == 3

    # College filter + Name filter
    college_only = att.get_attendance_records(
        date_preset="Custom Date Range",
        custom_start="01-12-2026",
        custom_end="11-12-2026",
        college_filter="ABC Engineering College",
        student_name_query="Priya",
    )
    assert len(college_only) == 1
    assert college_only[0]["student_id"] == "1026"

    # Machine switching to Computer Lab only
    lab_only = att.get_attendance_records(
        date_preset="Custom Date Range",
        custom_start="01-12-2026",
        custom_end="11-12-2026",
        machine_id=m2_id,
    )
    assert len(lab_only) == 1
    assert lab_only[0]["machine"] == "Computer Lab"
    assert lab_only[0]["college"] == "XYZ Science College"

    # Export filtered only -> CSV & Excel
    exp = ExportService()
    csv_out = exp.export_attendance_csv(filtered, tmp_path / "filtered.csv")
    xlsx_out = exp.export_attendance_excel(
        filtered, tmp_path / "filtered.xlsx", report_subtitle="Main Block"
    )

    df_csv = pd.read_csv(csv_out, dtype=str)
    assert len(df_csv) == 1
    assert df_csv.iloc[0]["Student ID"] == "1025"
    assert df_csv.iloc[0]["Machine"] == "Main Block"

    wb = openpyxl.load_workbook(xlsx_out)
    ws = wb["Attendance Report"]
    # Subtitle in row 1, blank row 2, headers in row 3, single data row in row 4
    assert ws.cell(row=4, column=1).value == "1025"
    assert ws.cell(row=4, column=2).value == "Aarav Sharma"
