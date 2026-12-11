"""Attendance Records view showing Check-in, Check-out, OT-In, OT-Out, and combined filters."""

from __future__ import annotations

from datetime import date
from typing import Any, Callable

import customtkinter as ctk

from config.settings import DATE_FILTER_PRESETS
from database.db_manager import DatabaseManager
from services.attendance_service import (
    AttendanceService,
    describe_punch_code,
    describe_verify_status,
)
from services.machine_service import MachineService
from services.student_service import StudentService
from services.sync_service import SyncService
from ui.components import (
    DataTable,
    RawPunchesModal,
    build_machine_option_list,
    run_async,
)


class AttendanceView(ctk.CTkFrame):
    """Attendance Records page with Check-in/Out/OT status and combined filters."""

    def __init__(
        self,
        master: Any,
        palette: dict[str, str],
        db: DatabaseManager,
        machine_service: MachineService,
        attendance_service: AttendanceService,
        student_service: StudentService,
        sync_service: SyncService,
        on_status_change: Callable[[str, bool], None] | None = None,
    ) -> None:
        super().__init__(master, fg_color=palette["bg_primary"])
        self.p = palette
        self.db = db
        self.machine_service = machine_service
        self.attendance_service = attendance_service
        self.student_service = student_service
        self.sync_service = sync_service
        self.on_status_change = on_status_change

        self._machine_map: dict[str, int | None] = {"All Machines": None}
        self._current_records: list[dict[str, Any]] = []

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        self._build_filter_panel()
        self._build_table_area()
        self._build_footer_bar()

        default_preset = self.db.get_setting("default_date_filter", "Today") or "Today"
        if default_preset in DATE_FILTER_PRESETS:
            self.date_preset_var.set(default_preset)
        self._toggle_custom_date_controls()

    def _build_filter_panel(self) -> None:
        card = ctk.CTkFrame(
            self,
            fg_color=self.p["bg_card"],
            corner_radius=12,
            border_width=1,
            border_color=self.p["border"],
        )
        card.grid(row=0, column=0, sticky="ew", padx=20, pady=(16, 10))
        for col in range(6):
            card.grid_columnconfigure(col, weight=1 if col in (0, 2, 3) else 0)

        ctk.CTkLabel(
            card,
            text="Machine",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color=self.p["text_secondary"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=(14, 6), pady=(10, 2))
        ctk.CTkLabel(
            card,
            text="Date Filter",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color=self.p["text_secondary"],
            anchor="w",
        ).grid(row=0, column=1, sticky="w", padx=6, pady=(10, 2))
        ctk.CTkLabel(
            card,
            text="Student ID",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color=self.p["text_secondary"],
            anchor="w",
        ).grid(row=0, column=2, sticky="w", padx=6, pady=(10, 2))
        ctk.CTkLabel(
            card,
            text="Student Name",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color=self.p["text_secondary"],
            anchor="w",
        ).grid(row=0, column=3, sticky="w", padx=6, pady=(10, 2))

        self.machine_var = ctk.StringVar(value="All Machines")
        self.machine_dropdown = ctk.CTkOptionMenu(
            card,
            variable=self.machine_var,
            values=["All Machines"],
            width=230,
            fg_color=self.p["bg_input"],
            button_color=self.p["accent_primary"],
            button_hover_color=self.p["accent_primary_hover"],
            text_color=self.p["text_primary"],
            dropdown_fg_color=self.p["bg_card"],
            dropdown_text_color=self.p["text_primary"],
            command=lambda _v: self.apply_filters(),
        )
        self.machine_dropdown.grid(row=1, column=0, sticky="ew", padx=(14, 6), pady=(0, 10))

        self.date_preset_var = ctk.StringVar(value="Today")
        self.date_dropdown = ctk.CTkOptionMenu(
            card,
            variable=self.date_preset_var,
            values=DATE_FILTER_PRESETS,
            width=175,
            fg_color=self.p["bg_input"],
            button_color=self.p["accent_secondary"],
            button_hover_color=self.p["accent_secondary_hover"],
            text_color=self.p["text_primary"],
            dropdown_fg_color=self.p["bg_card"],
            dropdown_text_color=self.p["text_primary"],
            command=self._on_preset_changed,
        )
        self.date_dropdown.grid(row=1, column=1, sticky="ew", padx=6, pady=(0, 10))

        self.student_id_entry = ctk.CTkEntry(
            card,
            placeholder_text="Search ID (e.g. 1025)",
            fg_color=self.p["bg_input"],
            border_color=self.p["border"],
            text_color=self.p["text_primary"],
        )
        self.student_id_entry.grid(row=1, column=2, sticky="ew", padx=6, pady=(0, 10))
        self.student_id_entry.bind("<Return>", lambda _e: self.apply_filters())

        self.student_name_entry = ctk.CTkEntry(
            card,
            placeholder_text="Search Name",
            fg_color=self.p["bg_input"],
            border_color=self.p["border"],
            text_color=self.p["text_primary"],
        )
        self.student_name_entry.grid(row=1, column=3, sticky="ew", padx=6, pady=(0, 10))
        self.student_name_entry.bind("<Return>", lambda _e: self.apply_filters())

        self.btn_search = ctk.CTkButton(
            card,
            text="Apply Filter",
            width=110,
            fg_color=self.p["accent_primary"],
            hover_color=self.p["accent_primary_hover"],
            text_color=self.p["text_on_accent"],
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self.apply_filters,
        )
        self.btn_search.grid(row=1, column=4, padx=6, pady=(0, 10))

        self.btn_sync = ctk.CTkButton(
            card,
            text="Sync Selected",
            width=115,
            fg_color=self.p["bg_input"],
            hover_color=self.p["bg_hover"],
            border_width=1,
            border_color=self.p["border"],
            text_color=self.p["text_primary"],
            command=self._sync_selected_machine,
        )
        self.btn_sync.grid(row=1, column=5, padx=(6, 14), pady=(0, 10))

        self.custom_bar = ctk.CTkFrame(card, fg_color="transparent")
        self.custom_bar.grid(row=2, column=0, columnspan=6, sticky="ew", padx=14, pady=(0, 10))

        today_str = date.today().strftime("%d-%m-%Y")
        ctk.CTkLabel(
            self.custom_bar,
            text="Start Date:",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=self.p["text_secondary"],
        ).pack(side="left", padx=(0, 6))
        self.start_date_entry = ctk.CTkEntry(
            self.custom_bar,
            width=130,
            placeholder_text="DD-MM-YYYY",
            fg_color=self.p["bg_input"],
            border_color=self.p["border"],
            text_color=self.p["text_primary"],
        )
        self.start_date_entry.insert(0, today_str)
        self.start_date_entry.pack(side="left", padx=(0, 12))

        ctk.CTkLabel(
            self.custom_bar,
            text="End Date:",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=self.p["text_secondary"],
        ).pack(side="left", padx=(0, 6))
        self.end_date_entry = ctk.CTkEntry(
            self.custom_bar,
            width=130,
            placeholder_text="DD-MM-YYYY",
            fg_color=self.p["bg_input"],
            border_color=self.p["border"],
            text_color=self.p["text_primary"],
        )
        self.end_date_entry.insert(0, today_str)
        self.end_date_entry.pack(side="left", padx=(0, 12))

        ctk.CTkButton(
            self.custom_bar,
            text="Apply Date Range",
            width=130,
            fg_color=self.p["accent_secondary"],
            hover_color=self.p["accent_secondary_hover"],
            text_color=self.p["text_on_accent"],
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self.apply_filters,
        ).pack(side="left", padx=4)

        ctk.CTkButton(
            self.custom_bar,
            text="Clear Filter",
            width=100,
            fg_color=self.p["bg_input"],
            hover_color=self.p["bg_hover"],
            border_width=1,
            border_color=self.p["border"],
            text_color=self.p["text_primary"],
            command=self.clear_filters,
        ).pack(side="left", padx=6)

        ctk.CTkLabel(
            self.custom_bar,
            text="(DD-MM-YYYY or YYYY-MM-DD)",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=self.p["text_muted"],
        ).pack(side="left", padx=8)

    def _build_table_area(self) -> None:
        self.table = DataTable(
            self,
            columns=[
                ("student_id", "Student ID", 95),
                ("student_name", "Student Name", 160),
                ("date", "Date", 105),
                ("check_in", "Check-in", 100),
                ("check_out", "Check-out", 100),
                ("ot_in", "OT-In", 95),
                ("ot_out", "OT-Out", 95),
                ("machine", "Machine", 155),
                ("status", "Status", 170),
            ],
            palette=self.p,
            on_double_click=self._inspect_row,
        )
        self.table.grid(row=1, column=0, sticky="nsew", padx=20, pady=(0, 10))

    def _build_footer_bar(self) -> None:
        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(row=2, column=0, sticky="ew", padx=20, pady=(0, 16))

        self.summary_label = ctk.CTkLabel(
            footer,
            text="0 attendance records shown",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=self.p["text_secondary"],
        )
        self.summary_label.pack(side="left")

        btn_box = ctk.CTkFrame(footer, fg_color="transparent")
        btn_box.pack(side="right")

        ctk.CTkButton(
            btn_box,
            text="Clear All Filters",
            width=120,
            fg_color=self.p["bg_card"],
            hover_color=self.p["bg_hover"],
            border_width=1,
            border_color=self.p["border"],
            text_color=self.p["text_primary"],
            command=self.clear_filters,
        ).pack(side="left", padx=4)

        ctk.CTkButton(
            btn_box,
            text="Inspect Raw Punches",
            width=155,
            fg_color=self.p["accent_primary"],
            hover_color=self.p["accent_primary_hover"],
            text_color=self.p["text_on_accent"],
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self._inspect_selected,
        ).pack(side="left", padx=(4, 0))

    def _notify(self, msg: str, is_error: bool = False) -> None:
        if self.on_status_change:
            self.on_status_change(msg, is_error)

    def _on_preset_changed(self, _value: str) -> None:
        self._toggle_custom_date_controls()
        if self.date_preset_var.get() != "Custom Date Range":
            self.apply_filters()

    def _toggle_custom_date_controls(self) -> None:
        if self.date_preset_var.get() == "Custom Date Range":
            self.custom_bar.grid()
        else:
            self.custom_bar.grid_remove()

    def clear_filters(self) -> None:
        default_preset = self.db.get_setting("default_date_filter", "Today") or "Today"
        self.machine_var.set("All Machines")
        self.date_preset_var.set(default_preset)
        self.student_id_entry.delete(0, "end")
        self.student_name_entry.delete(0, "end")
        today_str = date.today().strftime("%d-%m-%Y")
        self.start_date_entry.delete(0, "end")
        self.start_date_entry.insert(0, today_str)
        self.end_date_entry.delete(0, "end")
        self.end_date_entry.insert(0, today_str)
        self._toggle_custom_date_controls()
        self.apply_filters()

    def apply_filters(self) -> None:
        preset = self.date_preset_var.get()
        machine_id = self._machine_map.get(self.machine_var.get())
        sid_q = self.student_id_entry.get().strip()
        sname_q = self.student_name_entry.get().strip()
        start_q = self.start_date_entry.get().strip()
        end_q = self.end_date_entry.get().strip()

        try:
            records = self.attendance_service.get_attendance_records(
                date_preset=preset,
                custom_start=start_q,
                custom_end=end_q,
                machine_id=machine_id,
                student_id_query=sid_q,
                student_name_query=sname_q,
            )
        except ValueError as exc:
            self._notify(str(exc), True)
            return

        self._current_records = records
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
                    r["status"],
                ],
                ("error",)
                if "Missing" in r["status"]
                else ("warn",)
                if r["is_unknown_student"]
                else ("success",)
                if "Present" in r["status"]
                else (),
            ),
        )
        self.summary_label.configure(
            text=f"Showing {len(records)} daily attendance record(s)  |  Double-click a row to inspect raw IN/OUT/OT punches"
        )

    def _inspect_selected(self) -> None:
        row = self.table.get_selected_payload()
        if not row:
            self._notify("Select an attendance row first to inspect raw punches.", True)
            return
        self._inspect_row(row)

    def _inspect_row(self, row: dict[str, Any]) -> None:
        RawPunchesModal(
            self,
            student_id=row["student_id"],
            student_name=row["student_name"],
            punch_date=row["date"],
            raw_punches=row.get("raw_punches", []),
            describe_punch_fn=describe_punch_code,
            describe_status_fn=describe_verify_status,
            palette=self.p,
        )

    def _sync_selected_machine(self) -> None:
        machine_id = self._machine_map.get(self.machine_var.get())
        self.btn_sync.configure(state="disabled")
        if machine_id is None:
            self._notify("Syncing all configured machines...", False)
            run_async(
                self,
                self.sync_service.sync_all_machines,
                lambda results: (
                    self.btn_sync.configure(state="normal"),
                    self._notify(
                        f"Synced {sum(1 for r in results if r.success)}/{len(results)} machine(s), "
                        f"{sum(r.inserted_count for r in results)} new punch(es).",
                        sum(1 for r in results if r.success) == 0 and len(results) > 0,
                    ),
                    self.refresh(),
                ),
                lambda err: (
                    self.btn_sync.configure(state="normal"),
                    self._notify(str(err), True),
                ),
            )
        else:
            self._notify("Syncing selected machine...", False)
            run_async(
                self,
                lambda: self.sync_service.sync_machine(machine_id),
                lambda res: (
                    self.btn_sync.configure(state="normal"),
                    self._notify(res.message, not res.success),
                    self.refresh(),
                ),
                lambda err: (
                    self.btn_sync.configure(state="normal"),
                    self._notify(str(err), True),
                ),
            )

    def refresh(self) -> None:
        machines = self.machine_service.list_machines()
        prev_id = self._machine_map.get(self.machine_var.get())
        labels, mapping = build_machine_option_list(machines)
        self._machine_map = mapping
        self.machine_dropdown.configure(values=labels)
        restored = next((lbl for lbl, mid in mapping.items() if mid == prev_id), "All Machines")
        self.machine_var.set(restored)
        self.apply_filters()
