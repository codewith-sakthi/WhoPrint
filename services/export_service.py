"""CSV and Excel (.xlsx) export service for filtered attendance reports."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from utils.logger import get_logger

logger = get_logger("export_service")

REPORT_COLUMNS = [
    "Student ID",
    "Student Name",
    "Date",
    "Check-in",
    "Check-out",
    "OT-In",
    "OT-Out",
    "Machine",
    "College",
    "Status",
]


def _records_to_dataframe(records: list[dict[str, Any]]) -> pd.DataFrame:
    rows = [
        {
            "Student ID": r.get("student_id", ""),
            "Student Name": r.get("student_name", "Unknown Student"),
            "Date": str(r.get("date", "")),
            "Check-in": r.get("check_in", "--"),
            "Check-out": r.get("check_out", "--"),
            "OT-In": r.get("ot_in", "--"),
            "OT-Out": r.get("ot_out", "--"),
            "Machine": r.get("machine", ""),
            "College": r.get("college", ""),
            "Status": r.get("status", ""),
        }
        for r in records
    ]
    return pd.DataFrame(rows, columns=REPORT_COLUMNS)


class ExportService:
    """Exports currently filtered attendance records to CSV or Excel (.xlsx)."""

    def export_attendance_csv(
        self, records: list[dict[str, Any]], destination_path: str | Path
    ) -> Path:
        dest = Path(destination_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        df = _records_to_dataframe(records)
        df.to_csv(dest, index=False, encoding="utf-8-sig")
        logger.info("Exported %d attendance record(s) to CSV: %s", len(records), dest)
        return dest

    def export_attendance_excel(
        self,
        records: list[dict[str, Any]],
        destination_path: str | Path,
        report_subtitle: str = "",
    ) -> Path:
        dest = Path(destination_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        df = _records_to_dataframe(records)

        with pd.ExcelWriter(dest, engine="openpyxl") as writer:
            start_row = 2 if report_subtitle else 0
            df.to_excel(
                writer,
                sheet_name="Attendance Report",
                index=False,
                startrow=start_row,
            )
            ws = writer.sheets["Attendance Report"]

            if report_subtitle:
                ws["A1"] = f"WhoPrint Attendance Report — {report_subtitle}"
                ws["A1"].font = Font(name="Segoe UI", size=12, bold=True, color="0B1220")
                ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(REPORT_COLUMNS))

            header_row_idx = start_row + 1
            header_fill = PatternFill(start_color="0B1220", end_color="0B1220", fill_type="solid")
            header_font = Font(name="Segoe UI", size=10, bold=True, color="FFFFFF")

            for col_idx in range(1, len(REPORT_COLUMNS) + 1):
                cell = ws.cell(row=header_row_idx, column=col_idx)
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = Alignment(horizontal="center", vertical="center")

            for col_idx, col_name in enumerate(REPORT_COLUMNS, start=1):
                max_len = len(col_name) + 4
                for r_idx in range(header_row_idx + 1, header_row_idx + 1 + len(df)):
                    val = str(ws.cell(row=r_idx, column=col_idx).value or "")
                    if len(val) + 3 > max_len:
                        max_len = len(val) + 3
                ws.column_dimensions[get_column_letter(col_idx)].width = min(max_len, 42)

            ws.freeze_panes = ws.cell(row=header_row_idx + 1, column=1)

        logger.info("Exported %d attendance record(s) to Excel: %s", len(records), dest)
        return dest
