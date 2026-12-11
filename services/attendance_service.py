"""Attendance querying, configurable IN/OUT/OT classification, and dashboard statistics."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
from typing import Any

from database.db_manager import DatabaseManager
from utils.date_filters import format_display_date, format_display_time, resolve_date_range

# ZKTeco / eSSL standard punch state codes
IN_PUNCH_CODES = {0, 3}       # Check-In, Break-In
OUT_PUNCH_CODES = {1, 2}      # Check-Out, Break-Out
OT_IN_PUNCH_CODES = {4}       # Overtime-In
OT_OUT_PUNCH_CODES = {5}      # Overtime-Out
ALL_IN_CODES = IN_PUNCH_CODES | OT_IN_PUNCH_CODES
ALL_OUT_CODES = OUT_PUNCH_CODES | OT_OUT_PUNCH_CODES


def describe_punch_code(raw_punch: int | None) -> str:
    """Human-readable label for a raw device punch state code."""
    mapping = {
        0: "0 (Check-In)",
        1: "1 (Check-Out)",
        2: "2 (Break-Out)",
        3: "3 (Break-In)",
        4: "4 (Overtime-In)",
        5: "5 (Overtime-Out)",
        255: "255 (Unspecified)",
    }
    if raw_punch is None:
        return "N/A"
    return mapping.get(raw_punch, f"{raw_punch} (Custom)")


def describe_verify_status(raw_status: int | None) -> str:
    """Human-readable label for ZKTeco verification mode status code."""
    mapping = {
        0: "0 (Password)",
        1: "1 (Fingerprint)",
        2: "2 (RF Card)",
        3: "3 (Pwd/FP)",
        4: "4 (FP/Card)",
        15: "15 (Face)",
    }
    if raw_status is None:
        return "N/A"
    return mapping.get(raw_status, f"{raw_status} (Mode {raw_status})")


class AttendanceService:
    """Queries raw punches, classifies IN/OUT/OT events, and computes KPIs."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def get_classification_config(self) -> dict[str, Any]:
        """Read current attendance, shift, and display format settings from SQLite."""
        mode = self.db.get_setting("classification_mode", "auto_device_first") or "auto_device_first"
        shift_start = self.db.get_setting("shift_start_time", "09:00") or "09:00"
        shift_end = self.db.get_setting("shift_end_time", "17:00") or "17:00"
        cutoff = self.db.get_setting("cutoff_time", "12:30") or "12:30"
        missing_out = self.db.get_setting("missing_checkout_handling", "Missing Checkout") or "Missing Checkout"
        time_format = self.db.get_setting("time_format", "24-hour (HH:MM:SS)") or "24-hour (HH:MM:SS)"
        date_format = self.db.get_setting("date_format", "DD-MM-YYYY") or "DD-MM-YYYY"
        gap_raw = self.db.get_setting("min_checkout_gap_minutes", "15") or "15"
        try:
            gap_minutes = max(0, int(gap_raw))
        except ValueError:
            gap_minutes = 15
        return {
            "classification_mode": mode,
            "shift_start_time": shift_start,
            "shift_end_time": shift_end,
            "cutoff_time": cutoff,
            "missing_checkout_handling": missing_out,
            "time_format": time_format,
            "date_format": date_format,
            "min_checkout_gap_minutes": gap_minutes,
        }

    def _fetch_filtered_raw_logs(
        self,
        start_date: str,
        end_date: str,
        machine_id: int | None = None,
        student_id_query: str = "",
        student_name_query: str = "",
        college_filter: str = "",
    ) -> list[dict[str, Any]]:
        """Query raw attendance_logs joined with machines and optional students."""
        sql = """
            SELECT
                a.id,
                a.machine_id,
                m.machine_name,
                COALESCE(NULLIF(TRIM(m.college_name), ''), '') AS machine_college,
                a.student_id,
                COALESCE(NULLIF(TRIM(s.student_name), ''), 'Unknown Student') AS student_name,
                COALESCE(NULLIF(TRIM(m.college_name), ''), NULLIF(TRIM(s.college), ''), s.department, '') AS college_name,
                COALESCE(s.department, '') AS department,
                COALESCE(s.year, '') AS year,
                COALESCE(s.section, '') AS section,
                CASE WHEN s.id IS NULL THEN 1 ELSE 0 END AS is_unknown_student,
                a.punch_datetime,
                a.punch_date,
                a.punch_status,
                a.raw_status,
                a.raw_punch,
                a.uid,
                a.created_at
            FROM attendance_logs a
            INNER JOIN machines m ON m.id = a.machine_id
            LEFT JOIN students s ON s.student_id = a.student_id
            WHERE a.punch_date >= ? AND a.punch_date <= ?
        """
        params: list[Any] = [start_date, end_date]

        if machine_id is not None:
            sql += " AND a.machine_id = ?"
            params.append(machine_id)

        sid_q = (student_id_query or "").strip()
        if sid_q:
            sql += " AND a.student_id LIKE ?"
            params.append(f"%{sid_q}%")

        sname_q = (student_name_query or "").strip()
        if sname_q:
            sql += " AND COALESCE(NULLIF(TRIM(s.student_name), ''), 'Unknown Student') LIKE ?"
            params.append(f"%{sname_q}%")

        col_q = (college_filter or "").strip()
        if col_q and col_q not in ("All Colleges", "All Departments"):
            sql += """
                AND (
                    TRIM(COALESCE(m.college_name, '')) = ?
                    OR TRIM(COALESCE(s.college, '')) = ?
                    OR TRIM(COALESCE(s.department, '')) = ?
                )
            """
            params.extend([col_q, col_q, col_q])

        sql += " ORDER BY a.punch_date DESC, a.student_id ASC, a.punch_datetime ASC"

        with self.db.connection() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    @staticmethod
    def _parse_dt(dt_str: str) -> datetime:
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
            try:
                return datetime.strptime(dt_str, fmt)
            except ValueError:
                continue
        return datetime.fromisoformat(dt_str)

    @staticmethod
    def _missing_checkout_display(missing_handling: str) -> tuple[str | None, str]:
        if missing_handling == "Checked In (No Out)":
            return None, "Checked In (No Out)"
        if missing_handling == "Blank (--)":
            return None, "Checked In"
        return "Missing", "Missing Checkout"

    def _classify_day_punches(
        self,
        punches: list[dict[str, Any]],
        cfg: dict[str, Any],
    ) -> tuple[str | None, str | None, str | None, str | None, str]:
        """Classify a sorted list of raw punches for one student on one day.

        Returns (check_in_hhmmss, check_out_hhmmss, ot_in_hhmmss, ot_out_hhmmss, status_label).
        """
        if not punches:
            return None, None, None, None, "Absent"

        mode = cfg["classification_mode"]
        cutoff_time = cfg["cutoff_time"]
        min_gap_minutes = cfg["min_checkout_gap_minutes"]
        missing_handling = cfg["missing_checkout_handling"]
        shift_end_str = cfg["shift_end_time"]

        parsed = [(self._parse_dt(p["punch_datetime"]), p) for p in punches]
        parsed.sort(key=lambda item: item[0])

        # Extract explicit Overtime-In (4) and Overtime-Out (5) punches when present
        ot_in_times = [dt for dt, p in parsed if p.get("raw_punch") in OT_IN_PUNCH_CODES]
        ot_out_times = [dt for dt, p in parsed if p.get("raw_punch") in OT_OUT_PUNCH_CODES]
        ot_in = min(ot_in_times).strftime("%H:%M:%S") if ot_in_times else None
        ot_out = max(ot_out_times).strftime("%H:%M:%S") if ot_out_times else None

        has_explicit_out = any(p.get("raw_punch") in OUT_PUNCH_CODES for _, p in parsed)
        has_explicit_ot = bool(ot_in or ot_out)

        check_in: str | None = None
        check_out: str | None = None
        status = "Unclassified"

        if mode == "device_only" or (
            mode == "auto_device_first" and (has_explicit_out or has_explicit_ot)
        ):
            in_times = [dt for dt, p in parsed if p.get("raw_punch") in IN_PUNCH_CODES]
            out_times = [dt for dt, p in parsed if p.get("raw_punch") in OUT_PUNCH_CODES]
            check_in = min(in_times).strftime("%H:%M:%S") if in_times else None
            check_out = max(out_times).strftime("%H:%M:%S") if out_times else None

            if check_in and check_out:
                status = "Present + OT" if has_explicit_ot else "Present"
            elif check_in and not check_out and has_explicit_ot:
                status = "Checked In + OT"
            elif check_in and not check_out:
                if mode == "device_only" and len(parsed) > 1 and not has_explicit_out:
                    status = "Checked In (Device Code Only)"
                else:
                    disp_out, status = self._missing_checkout_display(missing_handling)
                    if disp_out == "Missing":
                        check_out = "Missing"
            elif check_out and not check_in:
                status = "Out Punch Only"
            elif ot_in and ot_out:
                status = "Overtime In / Out"
            elif ot_in:
                status = "Overtime In"
            elif ot_out:
                status = "Overtime Out"
            else:
                status = f"Unclassified ({len(parsed)} punches)"

        elif mode == "time_cutoff":
            try:
                cutoff_t = datetime.strptime(cutoff_time, "%H:%M").time()
            except ValueError:
                cutoff_t = datetime.strptime("12:30", "%H:%M").time()
            morning = [dt for dt, _ in parsed if dt.time() < cutoff_t]
            afternoon = [dt for dt, _ in parsed if dt.time() >= cutoff_t]
            check_in = min(morning).strftime("%H:%M:%S") if morning else None
            check_out = max(afternoon).strftime("%H:%M:%S") if afternoon else None
            if check_in and check_out:
                status = "Present"
            elif check_in:
                disp_out, status = self._missing_checkout_display(missing_handling)
                if disp_out == "Missing":
                    check_out = "Missing"
            else:
                status = "Afternoon / Out Only"

        else:
            # First-In / Last-Out with minimum gap
            first_dt = parsed[0][0]
            last_dt = parsed[-1][0]
            check_in = first_dt.strftime("%H:%M:%S")
            if len(parsed) == 1:
                disp_out, status = self._missing_checkout_display(missing_handling)
                if disp_out == "Missing":
                    check_out = "Missing"
            else:
                gap_seconds = (last_dt - first_dt).total_seconds()
                if gap_seconds >= min_gap_minutes * 60:
                    check_out = last_dt.strftime("%H:%M:%S")
                    try:
                        shift_end_t = datetime.strptime(shift_end_str, "%H:%M").time()
                        if last_dt.time() > shift_end_t:
                            status = "Present (Overtime)"
                        else:
                            status = "Present"
                    except ValueError:
                        status = "Present"
                else:
                    disp_out, status = self._missing_checkout_display(missing_handling)
                    if disp_out == "Missing":
                        check_out = "Missing"

        return check_in, check_out, ot_in, ot_out, status

    def get_attendance_records(
        self,
        date_preset: str = "Today",
        custom_start: str | None = None,
        custom_end: str | None = None,
        machine_id: int | None = None,
        student_id_query: str = "",
        student_name_query: str = "",
        department_filter: str = "",
        college_filter: str = "",
        reference_date: date | None = None,
    ) -> list[dict[str, Any]]:
        """Return filtered, classified daily attendance records."""
        start_iso, end_iso = resolve_date_range(
            date_preset, custom_start, custom_end, reference_date=reference_date
        )
        effective_college = college_filter or department_filter
        raw_logs = self._fetch_filtered_raw_logs(
            start_iso,
            end_iso,
            machine_id=machine_id,
            student_id_query=student_id_query,
            student_name_query=student_name_query,
            college_filter=effective_college,
        )
        cfg = self.get_classification_config()

        grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for row in raw_logs:
            grouped[(row["punch_date"], row["student_id"])].append(row)

        records: list[dict[str, Any]] = []
        for (punch_date, student_id), punches in grouped.items():
            check_in_raw, check_out_raw, ot_in_raw, ot_out_raw, status = self._classify_day_punches(
                punches, cfg
            )
            machine_names = sorted({p["machine_name"] for p in punches})
            colleges = sorted({p["college_name"] for p in punches if p.get("college_name")})
            first_row = punches[0]

            fmt_out = (
                "Missing"
                if check_out_raw == "Missing"
                else format_display_time(check_out_raw, cfg["time_format"])
            )

            records.append(
                {
                    "student_id": student_id,
                    "student_name": first_row["student_name"],
                    "college": ", ".join(colleges),
                    "department": first_row["department"],
                    "year": first_row["year"],
                    "section": first_row["section"],
                    "is_unknown_student": bool(first_row["is_unknown_student"]),
                    "iso_date": punch_date,
                    "date": format_display_date(punch_date, cfg["date_format"]),
                    "check_in": format_display_time(check_in_raw, cfg["time_format"]),
                    "check_out": fmt_out,
                    "ot_in": format_display_time(ot_in_raw, cfg["time_format"]),
                    "ot_out": format_display_time(ot_out_raw, cfg["time_format"]),
                    "machine": ", ".join(machine_names),
                    "machine_ids": sorted({int(p["machine_id"]) for p in punches}),
                    "status": status,
                    "raw_punch_count": len(punches),
                    "raw_punches": punches,
                }
            )

        records.sort(key=lambda r: (r["iso_date"], r["student_id"]), reverse=True)
        return records

    def get_raw_punches_for_student_date(
        self,
        student_id: str,
        punch_date: str,
        machine_id: int | None = None,
    ) -> list[dict[str, Any]]:
        """Return original raw punch timestamps and status codes for inspection."""
        return self._fetch_filtered_raw_logs(
            punch_date,
            punch_date,
            machine_id=machine_id,
            student_id_query=student_id,
        )

    def get_dashboard_stats(self, reference_date: date | None = None) -> dict[str, int]:
        """Compute real dashboard statistics from SQLite."""
        today = reference_date or date.today()
        today_iso = today.isoformat()

        with self.db.connection() as conn:
            total_students = conn.execute("SELECT COUNT(*) FROM students").fetchone()[0]
            total_records = conn.execute("SELECT COUNT(*) FROM attendance_logs").fetchone()[0]
            connected_machines = conn.execute(
                "SELECT COUNT(*) FROM machines WHERE connection_status = 'Connected'"
            ).fetchone()[0]

        today_records = self.get_attendance_records(
            date_preset="Custom Date Range",
            custom_start=today_iso,
            custom_end=today_iso,
            reference_date=today,
        )
        today_check_ins = sum(
            1 for r in today_records if r["check_in"] not in ("--", "Missing")
        )
        today_check_outs = sum(
            1 for r in today_records if r["check_out"] not in ("--", "Missing")
        )

        return {
            "total_students": int(total_students),
            "total_records": int(total_records),
            "today_check_ins": int(today_check_ins),
            "today_check_outs": int(today_check_outs),
            "connected_machines": int(connected_machines),
        }

    def get_recent_punches(self, limit: int = 12) -> list[dict[str, Any]]:
        """Return the latest raw biometric punches for the Dashboard activity feed."""
        with self.db.connection() as conn:
            rows = conn.execute(
                """
                SELECT a.student_id,
                       COALESCE(NULLIF(TRIM(s.student_name), ''), 'Unknown Student') AS student_name,
                       m.machine_name,
                       a.punch_datetime,
                       a.punch_status,
                       a.raw_punch,
                       a.raw_status
                FROM attendance_logs a
                INNER JOIN machines m ON m.id = a.machine_id
                LEFT JOIN students s ON s.student_id = a.student_id
                ORDER BY a.punch_datetime DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]
