"""Student directory management and CSV/Excel import-export service."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

import pandas as pd

from database.db_manager import DatabaseManager
from utils.logger import get_logger
from utils.validators import validate_student_id, validate_student_name

logger = get_logger("student_service")


class StudentService:
    """Handles student records, ID mapping, CSV/Excel import, and list export."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def list_students(self, search_query: str = "") -> list[dict[str, Any]]:
        """List students optionally filtered by ID, name, college, department, or section."""
        q = (search_query or "").strip()
        with self.db.connection() as conn:
            if q:
                like = f"%{q}%"
                rows = conn.execute(
                    """
                    SELECT id, student_id, student_name, department, college, year, section,
                           created_at, updated_at
                    FROM students
                    WHERE student_id LIKE ?
                       OR student_name LIKE ?
                       OR department LIKE ?
                       OR college LIKE ?
                       OR section LIKE ?
                    ORDER BY student_id ASC
                    """,
                    (like, like, like, like, like),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, student_id, student_name, department, college, year, section,
                           created_at, updated_at
                    FROM students
                    ORDER BY student_id ASC
                    """
                ).fetchall()
        return [dict(row) for row in rows]

    def get_student(self, student_id: str) -> dict[str, Any] | None:
        with self.db.connection() as conn:
            row = conn.execute(
                """
                SELECT id, student_id, student_name, department, college, year, section,
                       created_at, updated_at
                FROM students
                WHERE student_id = ?
                """,
                (student_id.strip(),),
            ).fetchone()
        return dict(row) if row else None

    def get_student_by_pk(self, pk: int) -> dict[str, Any] | None:
        with self.db.connection() as conn:
            row = conn.execute(
                """
                SELECT id, student_id, student_name, department, college, year, section,
                       created_at, updated_at
                FROM students
                WHERE id = ?
                """,
                (pk,),
            ).fetchone()
        return dict(row) if row else None

    def add_student(
        self,
        student_id: str,
        student_name: str,
        department: str = "",
        year: str = "",
        section: str = "",
        college: str = "",
    ) -> int:
        """Create a new student record."""
        ok_id, clean_id = validate_student_id(student_id)
        if not ok_id:
            raise ValueError(clean_id)
        ok_name, clean_name = validate_student_name(student_name)
        if not ok_name:
            raise ValueError(clean_name)

        with self.db.transaction() as conn:
            existing = conn.execute(
                "SELECT id FROM students WHERE student_id = ?", (clean_id,)
            ).fetchone()
            if existing:
                raise ValueError(f"Student ID '{clean_id}' already exists.")
            cursor = conn.execute(
                """
                INSERT INTO students (student_id, student_name, department, college, year, section)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    clean_id,
                    clean_name,
                    (department or "").strip(),
                    (college or "").strip(),
                    (year or "").strip(),
                    (section or "").strip(),
                ),
            )
            return int(cursor.lastrowid)

    def update_student(
        self,
        pk: int,
        student_id: str,
        student_name: str,
        department: str = "",
        year: str = "",
        section: str = "",
        college: str = "",
    ) -> None:
        """Update an existing student record."""
        ok_id, clean_id = validate_student_id(student_id)
        if not ok_id:
            raise ValueError(clean_id)
        ok_name, clean_name = validate_student_name(student_name)
        if not ok_name:
            raise ValueError(clean_name)

        with self.db.transaction() as conn:
            dup = conn.execute(
                "SELECT id FROM students WHERE student_id = ? AND id != ?",
                (clean_id, pk),
            ).fetchone()
            if dup:
                raise ValueError(f"Another student already uses ID '{clean_id}'.")
            cur = conn.execute(
                """
                UPDATE students
                SET student_id = ?,
                    student_name = ?,
                    department = ?,
                    college = ?,
                    year = ?,
                    section = ?,
                    updated_at = strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime')
                WHERE id = ?
                """,
                (
                    clean_id,
                    clean_name,
                    (department or "").strip(),
                    (college or "").strip(),
                    (year or "").strip(),
                    (section or "").strip(),
                    pk,
                ),
            )
            if cur.rowcount == 0:
                raise ValueError(f"Student record #{pk} not found.")

    def upsert_student(
        self,
        student_id: str,
        student_name: str,
        department: str = "",
        year: str = "",
        section: str = "",
        college: str = "",
    ) -> None:
        """Insert or update a student by biometric student_id."""
        ok_id, clean_id = validate_student_id(student_id)
        if not ok_id:
            raise ValueError(clean_id)
        ok_name, clean_name = validate_student_name(student_name)
        if not ok_name:
            raise ValueError(clean_name)

        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO students (student_id, student_name, department, college, year, section)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(student_id) DO UPDATE SET
                    student_name = excluded.student_name,
                    department = CASE WHEN excluded.department != '' THEN excluded.department ELSE students.department END,
                    college = CASE WHEN excluded.college != '' THEN excluded.college ELSE students.college END,
                    year = CASE WHEN excluded.year != '' THEN excluded.year ELSE students.year END,
                    section = CASE WHEN excluded.section != '' THEN excluded.section ELSE students.section END,
                    updated_at = strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime')
                """,
                (
                    clean_id,
                    clean_name,
                    (department or "").strip(),
                    (college or "").strip(),
                    (year or "").strip(),
                    (section or "").strip(),
                ),
            )

    def delete_student(self, pk: int) -> None:
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM students WHERE id = ?", (pk,))

    def get_unmapped_student_ids(self) -> list[str]:
        """Return student IDs seen in attendance_logs that have no entry in students."""
        with self.db.connection() as conn:
            rows = conn.execute(
                """
                SELECT DISTINCT a.student_id
                FROM attendance_logs a
                LEFT JOIN students s ON s.student_id = a.student_id
                WHERE s.id IS NULL
                ORDER BY a.student_id ASC
                """
            ).fetchall()
        return [row["student_id"] for row in rows]

    def list_departments(self) -> list[str]:
        """Return distinct non-empty departments from the student table."""
        with self.db.connection() as conn:
            rows = conn.execute(
                """
                SELECT DISTINCT department
                FROM students
                WHERE TRIM(department) != ''
                ORDER BY department ASC
                """
            ).fetchall()
        return [row["department"] for row in rows]

    def get_total_students(self) -> int:
        with self.db.connection() as conn:
            row = conn.execute("SELECT COUNT(*) FROM students").fetchone()
            return int(row[0]) if row else 0

    def _import_rows(self, rows: list[dict[str, Any]], fieldnames: list[str]) -> dict[str, Any]:
        header_map = {
            str(h).strip().lower().replace(" ", "_"): str(h) for h in fieldnames
        }

        def _pick(row: dict[str, Any], *candidates: str) -> str:
            for cand in candidates:
                orig = header_map.get(cand)
                if orig and row.get(orig) is not None:
                    val = str(row[orig]).strip()
                    if val.lower() != "nan":
                        return val
            return ""

        imported = 0
        updated = 0
        skipped = 0
        errors: list[str] = []

        with self.db.transaction() as conn:
            for idx, row in enumerate(rows, start=2):
                sid = _pick(row, "student_id", "id", "user_id", "roll_no", "biometric_id")
                sname = _pick(row, "student_name", "name", "full_name")
                dept = _pick(row, "department", "dept", "branch")
                college = _pick(row, "college", "college_name", "institution")
                year = _pick(row, "year", "academic_year")
                section = _pick(row, "section", "sec", "class")

                ok_id, clean_id = validate_student_id(sid)
                ok_name, clean_name = validate_student_name(sname)
                if not ok_id or not ok_name:
                    skipped += 1
                    err_msg = clean_id if not ok_id else clean_name
                    errors.append(f"Row {idx}: {err_msg}")
                    continue

                existing = conn.execute(
                    "SELECT id FROM students WHERE student_id = ?", (clean_id,)
                ).fetchone()
                if existing:
                    conn.execute(
                        """
                        UPDATE students
                        SET student_name = ?,
                            department = CASE WHEN ? != '' THEN ? ELSE department END,
                            college = CASE WHEN ? != '' THEN ? ELSE college END,
                            year = CASE WHEN ? != '' THEN ? ELSE year END,
                            section = CASE WHEN ? != '' THEN ? ELSE section END,
                            updated_at = strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime')
                        WHERE student_id = ?
                        """,
                        (
                            clean_name,
                            dept,
                            dept,
                            college,
                            college,
                            year,
                            year,
                            section,
                            section,
                            clean_id,
                        ),
                    )
                    updated += 1
                else:
                    conn.execute(
                        """
                        INSERT INTO students (student_id, student_name, department, college, year, section)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (clean_id, clean_name, dept, college, year, section),
                    )
                    imported += 1

        logger.info(
            "Student import: %d imported, %d updated, %d skipped",
            imported,
            updated,
            skipped,
        )
        return {
            "imported": imported,
            "updated": updated,
            "skipped": skipped,
            "errors": errors,
        }

    def import_csv(self, csv_path: str | Path) -> dict[str, Any]:
        """Import students from a CSV file with flexible column header names."""
        path = Path(csv_path)
        if not path.exists():
            raise FileNotFoundError(f"CSV file not found: {path}")

        with path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            if not reader.fieldnames:
                raise ValueError("CSV file has no header row.")
            rows = list(reader)
            return self._import_rows(rows, list(reader.fieldnames))

    def import_excel(self, excel_path: str | Path) -> dict[str, Any]:
        """Import students from an Excel (.xlsx / .xls) workbook."""
        path = Path(excel_path)
        if not path.exists():
            raise FileNotFoundError(f"Excel file not found: {path}")

        df = pd.read_excel(path, dtype=str, keep_default_na=False)
        if df.empty and len(df.columns) == 0:
            raise ValueError("Excel file has no columns or data.")
        rows = df.to_dict(orient="records")
        return self._import_rows(rows, [str(c) for c in df.columns])

    def export_csv(self, destination_path: str | Path, search_query: str = "") -> Path:
        """Export the student directory to CSV."""
        dest = Path(destination_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        students = self.list_students(search_query)
        with dest.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(
                ["Student ID", "Student Name", "College", "Department", "Year", "Section"]
            )
            for s in students:
                writer.writerow(
                    [
                        s["student_id"],
                        s["student_name"],
                        s.get("college", ""),
                        s["department"],
                        s["year"],
                        s["section"],
                    ]
                )
        return dest
