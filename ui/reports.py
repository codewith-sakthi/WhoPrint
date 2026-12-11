"""Reports & Export view with always-visible date range, College filter, and CSV/Excel export."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from tkinter import filedialog
from typing import Any, Callable

import customtkinter as ctk

from config.settings import DATE_FILTER_PRESETS, get_default_export_dir
from database.db_manager import DatabaseManager
from services.attendance_service import AttendanceService
from services.export_service import ExportService
from services.machine_service import MachineService
from ui.components import DataTable, build_machine_option_list
from utils.date_filters import format_display_date, resolve_date_range


class ReportsView(ctk.CTkFrame):
    """Attendance report preview and filtered CSV / Excel export page."""

    def __init__(
        self,
        master: Any,
        palette: dict[str, str],
        db: DatabaseManager,
        machine_service: MachineService,
        attendance_service: AttendanceService,
        export_service: ExportService,
        on_status_change: Callable[[str, bool], None] | None = None,
    ) -> None:
        super().__init__(master, fg_color=palette["bg_primary"])
        self.p = palette
        self.db = db
        self.machine_service = machine_service
        self.attendance_service = attendance_service
        self.export_service = export_service
        self.on_status_change = on_status_change

        self._machine_map: dict[str, int | None] = {"All Machines": None}
        self._filtered_records: list[dict[str, Any]] = []

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        self._build_controls()
        self._build_preview_table()
        self._build_export_bar()

        default_preset = self.db.get_setting("default_date_filter", "Today") or "Today"
        if default_preset in DATE_FILTER_PRESETS:
            self.date_preset_var.set(default_preset)
        self._sync_date_entries_to_preset()

    def _build_controls(self) -> None:
        card = ctk.CTkFrame(
            self,
            fg_color=self.p["bg_card"],
            corner_radius=12,
            border_width=1,
            border_color=self.p["border"],
        )
        card.grid(row=0, column=0, sticky="ew", padx=20, pady=(16, 10))
        for col in range(5):
            card.grid_columnconfigure(col, weight=1 if col in (0, 2, 3) else 0)

        for col, lbl in enumerate(["Machine", "Date Preset", "College", "Student ID"]):
            ctk.CTkLabel(
                card,
                text=lbl,
                font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
                text_color=self.p["text_secondary"],
                anchor="w",
            ).grid(row=0, column=col, sticky="w", padx=12, pady=(10, 2))

        self.machine_var = ctk.StringVar(value="All Machines")
        self.machine_dropdown = ctk.CTkOptionMenu(
            card,
            variable=self.machine_var,
            values=["All Machines"],
            fg_color=self.p["bg_input"],
            button_color=self.p["accent_primary"],
            text_color=self.p["text_primary"],
            dropdown_fg_color=self.p["bg_card"],
            dropdown_text_color=self.p["text_primary"],
            command=lambda _v: self.generate_preview(),
        )
        self.machine_dropdown.grid(row=1, column=0, sticky="ew", padx=(12, 6), pady=(0, 8))

        self.date_preset_var = ctk.StringVar(value="Today")
        self.date_dropdown = ctk.CTkOptionMenu(
            card,
            variable=self.date_preset_var,
            values=DATE_FILTER_PRESETS,
            width=175,
            fg_color=self.p["bg_input"],
            button_color=self.p["accent_secondary"],
            text_color=self.p["text_primary"],
            dropdown_fg_color=self.p["bg_card"],
            dropdown_text_color=self.p["text_primary"],
            command=self._on_preset_changed,
        )
        self.date_dropdown.grid(row=1, column=1, sticky="ew", padx=6, pady=(0, 8))

        self.college_var = ctk.StringVar(value="All Colleges")
        self.college_dropdown = ctk.CTkOptionMenu(
            card,
            variable=self.college_var,
            values=["All Colleges"],
            fg_color=self.p["bg_input"],
            button_color=self.p["accent_secondary"],
            text_color=self.p["text_primary"],
            dropdown_fg_color=self.p["bg_card"],
            dropdown_text_color=self.p["text_primary"],
            command=lambda _v: self.generate_preview(),
        )
        self.college_dropdown.grid(row=1, column=2, sticky="ew", padx=6, pady=(0, 8))

        self.student_id_entry = ctk.CTkEntry(
            card,
            placeholder_text="Optional Student ID",
            fg_color=self.p["bg_input"],
            border_color=self.p["border"],
            text_color=self.p["text_primary"],
        )
        self.student_id_entry.grid(row=1, column=3, sticky="ew", padx=6, pady=(0, 8))
        self.student_id_entry.bind("<Return>", lambda _e: self.generate_preview())

        ctk.CTkButton(
            card,
            text="Generate Preview",
            width=135,
            fg_color=self.p["accent_primary"],
            hover_color=self.p["accent_primary_hover"],
            text_color=self.p["text_on_accent"],
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self.generate_preview,
        ).grid(row=1, column=4, padx=(6, 12), pady=(0, 8))

        # Always-visible Date Range bar so user always sees From Date -> To Date
        self.range_bar = ctk.CTkFrame(card, fg_color="transparent")
        self.range_bar.grid(row=2, column=0, columnspan=5, sticky="ew", padx=12, pady=(2, 10))

        ctk.CTkLabel(
            self.range_bar,
            text="From Date:",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=self.p["text_secondary"],
        ).pack(side="left", padx=(0, 6))
        self.start_entry = ctk.CTkEntry(
            self.range_bar,
            width=130,
            placeholder_text="DD-MM-YYYY",
            fg_color=self.p["bg_input"],
            border_color=self.p["border"],
            text_color=self.p["text_primary"],
        )
        self.start_entry.pack(side="left", padx=(0, 12))

        ctk.CTkLabel(
            self.range_bar,
            text="To Date:",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=self.p["text_secondary"],
        ).pack(side="left", padx=(0, 6))
        self.end_entry = ctk.CTkEntry(
            self.range_bar,
            width=130,
            placeholder_text="DD-MM-YYYY",
            fg_color=self.p["bg_input"],
            border_color=self.p["border"],
            text_color=self.p["text_primary"],
        )
        self.end_entry.pack(side="left", padx=(0, 12))

        ctk.CTkButton(
            self.range_bar,
            text="Apply Custom Dates",
            width=140,
            fg_color=self.p["accent_secondary"],
            hover_color=self.p["accent_secondary_hover"],
            text_color=self.p["text_on_accent"],
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self._apply_custom_dates,
        ).pack(side="left", padx=4)

        ctk.CTkButton(
            self.range_bar,
            text="Clear Filter",
            width=100,
            fg_color=self.p["bg_input"],
            hover_color=self.p["bg_hover"],
            border_width=1,
            border_color=self.p["border"],
            text_color=self.p["text_primary"],
            command=self.clear_filters,
        ).pack(side="left", padx=6)

        self.active_range_label = ctk.CTkLabel(
            self.range_bar,
            text="",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color=self.p["accent_primary"],
        )
        self.active_range_label.pack(side="right", padx=6)

    def _build_preview_table(self) -> None:
        self.table = DataTable(
            self,
            columns=[
                ("student_id", "Student ID", 90),
                ("student_name", "Student Name", 150),
                ("date", "Date", 100),
                ("check_in", "Check-in", 95),
                ("check_out", "Check-out", 95),
                ("ot_in", "OT-In", 90),
                ("ot_out", "OT-Out", 90),
                ("machine", "Machine", 145),
                ("college", "College", 135),
                ("status", "Status", 160),
            ],
            palette=self.p,
        )
        self.table.grid(row=1, column=0, sticky="nsew", padx=20, pady=(0, 10))

    def _build_export_bar(self) -> None:
        bar = ctk.CTkFrame(
            self,
            fg_color=self.p["bg_card"],
            corner_radius=12,
            border_width=1,
            border_color=self.p["border"],
        )
        bar.grid(row=2, column=0, sticky="ew", padx=20, pady=(0, 16))

        self.summary_label = ctk.CTkLabel(
            bar,
            text="0 filtered records ready for export",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=self.p["text_secondary"],
        )
        self.summary_label.pack(side="left", padx=16, pady=12)

        btn_box = ctk.CTkFrame(bar, fg_color="transparent")
        btn_box.pack(side="right", padx=14, pady=10)

        ctk.CTkButton(
            btn_box,
            text="Export CSV",
            width=130,
            fg_color=self.p["bg_input"],
            hover_color=self.p["bg_hover"],
            border_width=1,
            border_color=self.p["accent_secondary"],
            text_color=self.p["accent_secondary"],
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self._export_csv,
        ).pack(side="left", padx=6)

        ctk.CTkButton(
            btn_box,
            text="Export Excel (.xlsx)",
            width=160,
            fg_color=self.p["accent_primary"],
            hover_color=self.p["accent_primary_hover"],
            text_color=self.p["text_on_accent"],
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self._export_excel,
        ).pack(side="left")

    def _notify(self, msg: str, is_error: bool = False) -> None:
        if self.on_status_change:
            self.on_status_change(msg, is_error)

    def _sync_date_entries_to_preset(self) -> None:
        preset = self.date_preset_var.get()
        if preset == "Custom Date Range":
            return
        try:
            start_iso, end_iso = resolve_date_range(preset)
        except ValueError:
            return
        date_fmt = self.db.get_setting("date_format", "DD-MM-YYYY") or "DD-MM-YYYY"
        self.start_entry.delete(0, "end")
        self.start_entry.insert(0, format_display_date(start_iso, date_fmt))
        self.end_entry.delete(0, "end")
        self.end_entry.insert(0, format_display_date(end_iso, date_fmt))

    def _on_preset_changed(self, _value: str) -> None:
        self._sync_date_entries_to_preset()
        if self.date_preset_var.get() != "Custom Date Range":
            self.generate_preview()

    def _apply_custom_dates(self) -> None:
        self.date_preset_var.set("Custom Date Range")
        self.generate_preview()

    def clear_filters(self) -> None:
        default_preset = self.db.get_setting("default_date_filter", "Today") or "Today"
        self.machine_var.set("All Machines")
        self.college_var.set("All Colleges")
        self.date_preset_var.set(default_preset)
        self.student_id_entry.delete(0, "end")
        self._sync_date_entries_to_preset()
        self.generate_preview()

    def generate_preview(self) -> None:
        machine_id = self._machine_map.get(self.machine_var.get())
        start_val = self.start_entry.get().strip()
        end_val = self.end_entry.get().strip()
        preset = self.date_preset_var.get()

        try:
            s_iso, e_iso = resolve_date_range(preset, start_val, end_val)
            records = self.attendance_service.get_attendance_records(
                date_preset="Custom Date Range",
                custom_start=s_iso,
                custom_end=e_iso,
                machine_id=machine_id,
                student_id_query=self.student_id_entry.get().strip(),
                college_filter=self.college_var.get(),
            )
        except ValueError as exc:
            self._notify(str(exc), True)
            return

        date_fmt = self.db.get_setting("date_format", "DD-MM-YYYY") or "DD-MM-YYYY"
        self.active_range_label.configure(
            text=f"Showing: {format_display_date(s_iso, date_fmt)} to {format_display_date(e_iso, date_fmt)}"
        )

        self._filtered_records = records
        self.table.set_rows(
            records,
            lambda r: (
                [
                    r["student_id"],
                    r["student_name"],
                    r["date"],
                    r["check_in"],
                    r["check_out"],
                    r["ot_in"],
                    r["ot_out"],
                    r["machine"],
                    r["college"] or "--",
                    r["status"],
                ],
                ("error",)
                if "Missing" in r["status"]
                else ("success",)
                if "Present" in r["status"]
                else (),
            ),
        )
        present_cnt = sum(1 for r in records if "Present" in r["status"])
        self.summary_label.configure(
            text=f"{len(records)} filtered record(s) ready for export  |  Complete IN+OUT: {present_cnt}"
        )

    def _get_export_dir(self) -> Path:
        configured = self.db.get_setting("export_folder", "")
        if configured:
            p = Path(configured)
            p.mkdir(parents=True, exist_ok=True)
            return p
        return get_default_export_dir()

    def _export_csv(self) -> None:
        if not self._filtered_records:
            self._notify("No filtered records to export.", True)
            return
        stamp = date.today().isoformat()
        path = filedialog.asksaveasfilename(
            parent=self,
            title="Export Filtered Report as CSV",
            initialdir=str(self._get_export_dir()),
            initialfile=f"WhoPrint_Attendance_{stamp}.csv",
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv")],
        )
        if not path:
            return
        try:
            out = self.export_service.export_attendance_csv(self._filtered_records, path)
            self._notify(f"Exported {len(self._filtered_records)} record(s) to {out}", False)
        except Exception as exc:
            self._notify(f"CSV export failed: {exc}", True)

    def _export_excel(self) -> None:
        if not self._filtered_records:
            self._notify("No filtered records to export.", True)
            return
        stamp = date.today().isoformat()
        path = filedialog.asksaveasfilename(
            parent=self,
            title="Export Filtered Report as Excel",
            initialdir=str(self._get_export_dir()),
            initialfile=f"WhoPrint_Attendance_{stamp}.xlsx",
            defaultextension=".xlsx",
            filetypes=[("Excel Workbook", "*.xlsx")],
        )
        if not path:
            return
        try:
            subtitle = (
                f"{self.machine_var.get()} | {self.start_entry.get().strip()} to {self.end_entry.get().strip()}"
            )
            out = self.export_service.export_attendance_excel(
                self._filtered_records, path, report_subtitle=subtitle
            )
            self._notify(f"Exported {len(self._filtered_records)} record(s) to {out}", False)
        except Exception as exc:
            self._notify(f"Excel export failed: {exc}", True)

    def refresh(self) -> None:
        machines = self.machine_service.list_machines()
        prev_id = self._machine_map.get(self.machine_var.get())
        labels, mapping = build_machine_option_list(machines)
        self._machine_map = mapping
        self.machine_dropdown.configure(values=labels)
        restored = next((lbl for lbl, mid in mapping.items() if mid == prev_id), "All Machines")
        self.machine_var.set(restored)

        colleges = ["All Colleges"] + self.machine_service.list_colleges()
        prev_col = self.college_var.get()
        self.college_dropdown.configure(values=colleges)
        self.college_var.set(prev_col if prev_col in colleges else "All Colleges")

        self._sync_date_entries_to_preset()
        self.generate_preview()
