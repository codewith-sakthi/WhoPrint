"""Minimal 7-section Settings page with inner sidebar navigation and live persistence."""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any, Callable

import customtkinter as ctk

from config.settings import (
    APP_DESCRIPTION,
    APP_DEVELOPER,
    APP_NAME,
    APP_VERSION,
    CLASSIFICATION_MODES,
    DATE_FORMAT_OPTIONS,
    MISSING_CHECKOUT_OPTIONS,
    TIME_FORMAT_OPTIONS,
    get_default_export_dir,
)
from database.db_manager import DatabaseManager
from services.attendance_service import AttendanceService
from services.export_service import ExportService
from services.machine_service import MachineService
from services.student_service import StudentService
from services.sync_service import SyncService
from ui.components import DataTable, format_device_status_badge, run_async
from ui.students import StudentFormModal
from utils.validators import (
    validate_comm_password,
    validate_ipv4,
    validate_port,
    validate_time_hhmm,
)

SETTINGS_SECTIONS = [
    ("device", "1. Device Configuration"),
    ("attendance", "2. Attendance Settings"),
    ("students", "3. Student Management"),
    ("sync", "4. Synchronization Settings"),
    ("backup", "5. Reports & Backup"),
    ("appearance", "6. Appearance"),
    ("about", "7. About Application"),
]


class SettingsView(ctk.CTkFrame):
    """Minimal Settings page with section sidebar and validated SQLite persistence."""

    def __init__(
        self,
        master: Any,
        palette: dict[str, str],
        db: DatabaseManager,
        machine_service: MachineService,
        student_service: StudentService,
        attendance_service: AttendanceService,
        sync_service: SyncService,
        export_service: ExportService,
        on_theme_changed: Callable[[str], None] | None = None,
        on_status_change: Callable[[str, bool], None] | None = None,
        on_database_restored: Callable[[], None] | None = None,
        on_auto_sync_changed: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(master, fg_color=palette["bg_primary"])
        self.p = palette
        self.db = db
        self.machine_service = machine_service
        self.student_service = student_service
        self.attendance_service = attendance_service
        self.sync_service = sync_service
        self.export_service = export_service
        self.on_theme_changed = on_theme_changed
        self.on_status_change = on_status_change
        self.on_database_restored = on_database_restored
        self.on_auto_sync_changed = on_auto_sync_changed

        self._active_section = "device"
        self._section_buttons: dict[str, ctk.CTkButton] = {}
        self._section_frames: dict[str, ctk.CTkFrame] = {}
        self._machine_label_map: dict[str, int] = {}

        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=1)

        self._build_sub_sidebar()
        self._build_right_panel()
        self.show_section("device")

    def _build_sub_sidebar(self) -> None:
        nav = ctk.CTkFrame(
            self,
            width=235,
            corner_radius=12,
            fg_color=self.p["bg_card"],
            border_width=1,
            border_color=self.p["border"],
        )
        nav.grid(row=0, column=0, sticky="ns", padx=(20, 10), pady=16)
        nav.grid_propagate(False)

        ctk.CTkLabel(
            nav,
            text="Settings Sections",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color=self.p["text_primary"],
            anchor="w",
        ).pack(fill="x", padx=14, pady=(14, 10))

        for key, label in SETTINGS_SECTIONS:
            btn = ctk.CTkButton(
                nav,
                text=label,
                height=36,
                corner_radius=8,
                anchor="w",
                font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
                fg_color="transparent",
                hover_color=self.p["bg_hover"],
                text_color=self.p["text_secondary"],
                command=lambda k=key: self.show_section(k),
            )
            btn.pack(fill="x", padx=10, pady=3)
            self._section_buttons[key] = btn

    def _build_right_panel(self) -> None:
        right = ctk.CTkFrame(self, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew", padx=(6, 20), pady=16)
        right.grid_rowconfigure(0, weight=1)
        right.grid_columnconfigure(0, weight=1)

        self._content_stack = ctk.CTkFrame(
            right,
            fg_color=self.p["bg_card"],
            corner_radius=12,
            border_width=1,
            border_color=self.p["border"],
        )
        self._content_stack.grid(row=0, column=0, sticky="nsew")
        self._content_stack.grid_rowconfigure(0, weight=1)
        self._content_stack.grid_columnconfigure(0, weight=1)

        # Inline feedback bar
        self.inline_banner = ctk.CTkLabel(
            right,
            text="",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=self.p["text_secondary"],
            anchor="w",
        )
        self.inline_banner.grid(row=1, column=0, sticky="ew", padx=4, pady=(8, 0))

        self._section_frames["device"] = self._build_device_section()
        self._section_frames["attendance"] = self._build_attendance_section()
        self._section_frames["students"] = self._build_students_section()
        self._section_frames["sync"] = self._build_sync_section()
        self._section_frames["backup"] = self._build_backup_section()
        self._section_frames["appearance"] = self._build_appearance_section()
        self._section_frames["about"] = self._build_about_section()

        for frame in self._section_frames.values():
            frame.grid(row=0, column=0, sticky="nsew", padx=22, pady=18)

    def _section_header(self, parent: ctk.CTkFrame, title: str, desc: str) -> None:
        ctk.CTkLabel(
            parent,
            text=title,
            font=ctk.CTkFont(family="Segoe UI", size=17, weight="bold"),
            text_color=self.p["text_primary"],
            anchor="w",
        ).pack(fill="x", pady=(0, 2))
        ctk.CTkLabel(
            parent,
            text=desc,
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=self.p["text_muted"],
            anchor="w",
        ).pack(fill="x", pady=(0, 14))

    def _form_grid(self, parent: ctk.CTkFrame) -> ctk.CTkFrame:
        grid = ctk.CTkFrame(parent, fg_color="transparent")
        grid.pack(fill="x", pady=4)
        grid.grid_columnconfigure(1, weight=1)
        return grid

    def _label(self, parent: ctk.CTkFrame, row: int, text: str) -> None:
        ctk.CTkLabel(
            parent,
            text=text,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=self.p["text_secondary"],
            anchor="w",
        ).grid(row=row, column=0, sticky="w", padx=(0, 16), pady=7)

    # ------------------------------------------------------------------ 1. Device Configuration
    def _build_device_section(self) -> ctk.CTkFrame:
        frame = ctk.CTkFrame(self._content_stack, fg_color="transparent")
        self._section_header(
            frame,
            "Device Configuration",
            "Edit device IP, TCP port, and communication key. Changing device settings never overwrites attendance logs.",
        )

        g = self._form_grid(frame)
        self._label(g, 0, "Target Machine")
        self.dev_machine_var = ctk.StringVar(value="")
        self.dev_machine_menu = ctk.CTkOptionMenu(
            g,
            variable=self.dev_machine_var,
            values=["No Machines"],
            fg_color=self.p["bg_input"],
            button_color=self.p["accent_secondary"],
            text_color=self.p["text_primary"],
            dropdown_fg_color=self.p["bg_card"],
            dropdown_text_color=self.p["text_primary"],
            command=lambda _v: self._populate_selected_device_fields(),
        )
        self.dev_machine_menu.grid(row=0, column=1, sticky="ew", pady=7)

        self._label(g, 1, "Location")
        self.dev_location_entry = ctk.CTkEntry(
            g,
            placeholder_text="e.g. Main Block Entrance",
            fg_color=self.p["bg_input"],
            border_color=self.p["border"],
            text_color=self.p["text_primary"],
        )
        self.dev_location_entry.grid(row=1, column=1, sticky="ew", pady=7)

        self._label(g, 2, "College Name")
        self.dev_college_entry = ctk.CTkEntry(
            g, fg_color=self.p["bg_input"], border_color=self.p["border"], text_color=self.p["text_primary"]
        )
        self.dev_college_entry.grid(row=2, column=1, sticky="ew", pady=7)

        self._label(g, 3, "Machine IP Address*")
        self.dev_ip_entry = ctk.CTkEntry(
            g, fg_color=self.p["bg_input"], border_color=self.p["border"], text_color=self.p["text_primary"]
        )
        self.dev_ip_entry.grid(row=3, column=1, sticky="ew", pady=7)

        self._label(g, 4, "TCP Port*")
        self.dev_port_entry = ctk.CTkEntry(
            g, width=140, fg_color=self.p["bg_input"], border_color=self.p["border"], text_color=self.p["text_primary"]
        )
        self.dev_port_entry.grid(row=4, column=1, sticky="w", pady=7)

        self._label(g, 5, "Comm Password / Key")
        pwd_box = ctk.CTkFrame(g, fg_color="transparent")
        pwd_box.grid(row=5, column=1, sticky="w", pady=7)
        self.dev_pwd_entry = ctk.CTkEntry(
            pwd_box,
            width=190,
            show="•",
            placeholder_text="Leave blank to keep saved",
            fg_color=self.p["bg_input"],
            border_color=self.p["border"],
            text_color=self.p["text_primary"],
        )
        self.dev_pwd_entry.pack(side="left", padx=(0, 8))
        self._dev_show_pwd_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            pwd_box,
            text="Show",
            variable=self._dev_show_pwd_var,
            width=56,
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=self.p["text_secondary"],
            command=lambda: self.dev_pwd_entry.configure(
                show="" if self._dev_show_pwd_var.get() else "•"
            ),
        ).pack(side="left")

        self._label(g, 6, "Timeout (seconds)")
        self.dev_timeout_entry = ctk.CTkEntry(
            g, width=140, fg_color=self.p["bg_input"], border_color=self.p["border"], text_color=self.p["text_primary"]
        )
        self.dev_timeout_entry.grid(row=6, column=1, sticky="w", pady=7)

        self._label(g, 7, "Connection Status")
        self.dev_status_label = ctk.CTkLabel(
            g,
            text="Offline",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=self.p["text_secondary"],
            anchor="w",
        )
        self.dev_status_label.grid(row=7, column=1, sticky="w", pady=7)

        btns = ctk.CTkFrame(frame, fg_color="transparent")
        btns.pack(fill="x", pady=(16, 0))
        self.btn_dev_test = ctk.CTkButton(
            btns,
            text="Test Connection",
            width=145,
            fg_color=self.p["bg_input"],
            hover_color=self.p["bg_hover"],
            border_width=1,
            border_color=self.p["accent_secondary"],
            text_color=self.p["accent_secondary"],
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self._test_device_settings,
        )
        self.btn_dev_test.pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            btns,
            text="Save Device Settings",
            width=165,
            fg_color=self.p["accent_primary"],
            hover_color=self.p["accent_primary_hover"],
            text_color=self.p["text_on_accent"],
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self._save_device_settings,
        ).pack(side="left")

        return frame

    # ------------------------------------------------------------------ 2. Attendance Settings
    def _build_attendance_section(self) -> ctk.CTkFrame:
        frame = ctk.CTkFrame(self._content_stack, fg_color="transparent")
        self._section_header(
            frame,
            "Attendance Settings",
            "Configure shift hours, punch classification rules, missing checkout behavior, and date/time display formats.",
        )

        g = self._form_grid(frame)
        self._label(g, 0, "Shift Start Time (HH:MM)")
        self.att_shift_start = ctk.CTkEntry(
            g, width=120, fg_color=self.p["bg_input"], border_color=self.p["border"], text_color=self.p["text_primary"]
        )
        self.att_shift_start.grid(row=0, column=1, sticky="w", pady=6)

        self._label(g, 1, "Shift End Time (HH:MM)")
        self.att_shift_end = ctk.CTkEntry(
            g, width=120, fg_color=self.p["bg_input"], border_color=self.p["border"], text_color=self.p["text_primary"]
        )
        self.att_shift_end.grid(row=1, column=1, sticky="w", pady=6)

        self._label(g, 2, "Classification Rule")
        self._mode_label_to_key = {desc: key for key, desc in CLASSIFICATION_MODES.items()}
        self._mode_key_to_label = {key: desc for key, desc in CLASSIFICATION_MODES.items()}
        self.att_mode_var = ctk.StringVar(value=CLASSIFICATION_MODES["auto_device_first"])
        ctk.CTkOptionMenu(
            g,
            variable=self.att_mode_var,
            values=list(CLASSIFICATION_MODES.values()),
            fg_color=self.p["bg_input"],
            button_color=self.p["accent_secondary"],
            text_color=self.p["text_primary"],
            dropdown_fg_color=self.p["bg_card"],
            dropdown_text_color=self.p["text_primary"],
        ).grid(row=2, column=1, sticky="ew", pady=6)

        self._label(g, 3, "First / Last Punch Gap (min)")
        self.att_gap_entry = ctk.CTkEntry(
            g, width=120, fg_color=self.p["bg_input"], border_color=self.p["border"], text_color=self.p["text_primary"]
        )
        self.att_gap_entry.grid(row=3, column=1, sticky="w", pady=6)

        self._label(g, 4, "Missing Checkout Handling")
        self.att_missing_var = ctk.StringVar(value=MISSING_CHECKOUT_OPTIONS[0])
        ctk.CTkOptionMenu(
            g,
            variable=self.att_missing_var,
            values=MISSING_CHECKOUT_OPTIONS,
            width=220,
            fg_color=self.p["bg_input"],
            button_color=self.p["accent_secondary"],
            text_color=self.p["text_primary"],
            dropdown_fg_color=self.p["bg_card"],
            dropdown_text_color=self.p["text_primary"],
        ).grid(row=4, column=1, sticky="w", pady=6)

        self._label(g, 5, "Time Format")
        self.att_time_fmt_var = ctk.StringVar(value=TIME_FORMAT_OPTIONS[0])
        ctk.CTkOptionMenu(
            g,
            variable=self.att_time_fmt_var,
            values=TIME_FORMAT_OPTIONS,
            width=220,
            fg_color=self.p["bg_input"],
            button_color=self.p["accent_secondary"],
            text_color=self.p["text_primary"],
            dropdown_fg_color=self.p["bg_card"],
            dropdown_text_color=self.p["text_primary"],
        ).grid(row=5, column=1, sticky="w", pady=6)

        self._label(g, 6, "Date Format")
        self.att_date_fmt_var = ctk.StringVar(value=DATE_FORMAT_OPTIONS[0])
        ctk.CTkOptionMenu(
            g,
            variable=self.att_date_fmt_var,
            values=DATE_FORMAT_OPTIONS,
            width=220,
            fg_color=self.p["bg_input"],
            button_color=self.p["accent_secondary"],
            text_color=self.p["text_primary"],
            dropdown_fg_color=self.p["bg_card"],
            dropdown_text_color=self.p["text_primary"],
        ).grid(row=6, column=1, sticky="w", pady=6)

        ctk.CTkButton(
            frame,
            text="Save Attendance Settings",
            width=185,
            fg_color=self.p["accent_primary"],
            hover_color=self.p["accent_primary_hover"],
            text_color=self.p["text_on_accent"],
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self._save_attendance_settings,
        ).pack(anchor="w", pady=(16, 0))

        return frame

    # ------------------------------------------------------------------ 3. Student Management
    def _build_students_section(self) -> ctk.CTkFrame:
        frame = ctk.CTkFrame(self._content_stack, fg_color="transparent")
        frame.grid_rowconfigure(2, weight=1)
        frame.grid_columnconfigure(0, weight=1)

        hdr = ctk.CTkFrame(frame, fg_color="transparent")
        hdr.grid(row=0, column=0, sticky="ew")
        self._section_header(
            hdr,
            "Student Management",
            "Add, edit, delete students, import from Excel, and map biometric IDs to student names.",
        )

        bar = ctk.CTkFrame(frame, fg_color="transparent")
        bar.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        bar.grid_columnconfigure(0, weight=1)

        self.set_stu_search = ctk.CTkEntry(
            bar,
            placeholder_text="Search Student ID or Name...",
            fg_color=self.p["bg_input"],
            border_color=self.p["border"],
            text_color=self.p["text_primary"],
        )
        self.set_stu_search.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.set_stu_search.bind("<Return>", lambda _e: self._refresh_students_section())

        for col_idx, (lbl, cmd, color, txt) in enumerate(
            [
                ("Search", self._refresh_students_section, self.p["bg_input"], self.p["text_primary"]),
                ("+ Add", self._settings_add_student, self.p["accent_primary"], self.p["text_on_accent"]),
                ("Edit", self._settings_edit_student, self.p["bg_input"], self.p["text_primary"]),
                ("Delete", self._settings_delete_student, self.p["bg_input"], self.p["status_error"]),
                ("Import Excel", self._settings_import_excel, self.p["bg_input"], self.p["accent_secondary"]),
                ("Map Unknown ID", self._settings_map_unknown, self.p["accent_secondary"], self.p["text_on_accent"]),
            ],
            start=1,
        ):
            ctk.CTkButton(
                bar,
                text=lbl,
                width=95 if lbl not in ("Import Excel", "Map Unknown ID") else 120,
                fg_color=color,
                hover_color=self.p["bg_hover"],
                border_width=1 if color == self.p["bg_input"] else 0,
                border_color=self.p["border"],
                text_color=txt,
                command=cmd,
            ).grid(row=0, column=col_idx, padx=3)

        self.set_students_table = DataTable(
            frame,
            columns=[
                ("student_id", "Student ID", 95),
                ("student_name", "Student Name", 175),
                ("college", "College", 140),
                ("department", "Department", 120),
                ("year", "Year", 65),
                ("section", "Section", 65),
            ],
            palette=self.p,
            height=10,
            on_double_click=lambda _r: self._settings_edit_student(),
        )
        self.set_students_table.grid(row=2, column=0, sticky="nsew")

        self.set_unmapped_label = ctk.CTkLabel(
            frame,
            text="",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=self.p["text_secondary"],
            anchor="w",
        )
        self.set_unmapped_label.grid(row=3, column=0, sticky="ew", pady=(6, 0))
        return frame

    # ------------------------------------------------------------------ 4. Synchronization Settings
    def _build_sync_section(self) -> ctk.CTkFrame:
        frame = ctk.CTkFrame(self._content_stack, fg_color="transparent")
        self._section_header(
            frame,
            "Synchronization Settings",
            "Run manual synchronization or enable scheduled background synchronization across configured machines.",
        )

        g = self._form_grid(frame)
        self._label(g, 0, "Automatic Synchronization")
        self.auto_sync_var = ctk.BooleanVar(value=False)
        ctk.CTkSwitch(
            g,
            text="Enable automatic periodic sync",
            variable=self.auto_sync_var,
            progress_color=self.p["accent_primary"],
            text_color=self.p["text_primary"],
        ).grid(row=0, column=1, sticky="w", pady=8)

        self._label(g, 1, "Sync Interval (minutes)")
        self.sync_interval_entry = ctk.CTkEntry(
            g, width=120, fg_color=self.p["bg_input"], border_color=self.p["border"], text_color=self.p["text_primary"]
        )
        self.sync_interval_entry.grid(row=1, column=1, sticky="w", pady=8)

        self._label(g, 2, "Last Successful Sync")
        self.last_sync_label = ctk.CTkLabel(
            g,
            text="Never",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=self.p["text_primary"],
            anchor="w",
        )
        self.last_sync_label.grid(row=2, column=1, sticky="w", pady=8)

        btns = ctk.CTkFrame(frame, fg_color="transparent")
        btns.pack(fill="x", pady=(16, 0))
        self.btn_manual_sync = ctk.CTkButton(
            btns,
            text="Manual Sync Now",
            width=155,
            fg_color=self.p["accent_secondary"],
            hover_color=self.p["accent_secondary_hover"],
            text_color=self.p["text_on_accent"],
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self._manual_sync_now,
        )
        self.btn_manual_sync.pack(side="left", padx=(0, 10))

        ctk.CTkButton(
            btns,
            text="Save Sync Settings",
            width=155,
            fg_color=self.p["accent_primary"],
            hover_color=self.p["accent_primary_hover"],
            text_color=self.p["text_on_accent"],
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self._save_sync_settings,
        ).pack(side="left")

        return frame

    # ------------------------------------------------------------------ 5. Reports & Backup
    def _build_backup_section(self) -> ctk.CTkFrame:
        frame = ctk.CTkFrame(self._content_stack, fg_color="transparent")
        self._section_header(
            frame,
            "Reports & Database Backup",
            "Choose default export folder, export attendance directly to Excel, and back up or restore your SQLite database.",
        )

        g = self._form_grid(frame)
        self._label(g, 0, "SQLite Database Path")
        ctk.CTkLabel(
            g,
            text=str(self.db.db_path),
            text_color=self.p["text_primary"],
            anchor="w",
        ).grid(row=0, column=1, sticky="ew", pady=7)
        ctk.CTkButton(
            g,
            text="Open Folder",
            width=105,
            fg_color=self.p["bg_input"],
            hover_color=self.p["bg_hover"],
            border_width=1,
            border_color=self.p["border"],
            text_color=self.p["text_primary"],
            command=self._open_db_folder,
        ).grid(row=0, column=2, padx=(8, 0), pady=7)

        self._label(g, 1, "Export Folder")
        self.export_folder_entry = ctk.CTkEntry(
            g, fg_color=self.p["bg_input"], border_color=self.p["border"], text_color=self.p["text_primary"]
        )
        self.export_folder_entry.grid(row=1, column=1, sticky="ew", pady=7)
        ctk.CTkButton(
            g,
            text="Browse...",
            width=105,
            fg_color=self.p["bg_input"],
            hover_color=self.p["bg_hover"],
            border_width=1,
            border_color=self.p["border"],
            text_color=self.p["text_primary"],
            command=self._browse_export_folder,
        ).grid(row=1, column=2, padx=(8, 0), pady=7)

        btns = ctk.CTkFrame(frame, fg_color="transparent")
        btns.pack(fill="x", pady=(18, 0))
        ctk.CTkButton(
            btns,
            text="Save Export Folder",
            width=150,
            fg_color=self.p["accent_primary"],
            hover_color=self.p["accent_primary_hover"],
            text_color=self.p["text_on_accent"],
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self._save_export_folder,
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            btns,
            text="Export Attendance to Excel",
            width=185,
            fg_color=self.p["accent_secondary"],
            hover_color=self.p["accent_secondary_hover"],
            text_color=self.p["text_on_accent"],
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self._export_attendance_excel,
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            btns,
            text="Backup SQLite DB",
            width=140,
            fg_color=self.p["bg_input"],
            hover_color=self.p["bg_hover"],
            border_width=1,
            border_color=self.p["border"],
            text_color=self.p["text_primary"],
            command=self._backup_db,
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            btns,
            text="Restore Backup...",
            width=140,
            fg_color=self.p["bg_input"],
            hover_color="#FEE2E2",
            border_width=1,
            border_color=self.p["border"],
            text_color=self.p["status_error"],
            command=self._restore_db,
        ).pack(side="left")

        return frame

    # ------------------------------------------------------------------ 6. Appearance
    def _build_appearance_section(self) -> ctk.CTkFrame:
        frame = ctk.CTkFrame(self._content_stack, fg_color="transparent")
        self._section_header(
            frame,
            "Appearance",
            "Switch between Light (white) and Dark themes and set date/time formatting.",
        )

        g = self._form_grid(frame)
        self._label(g, 0, "Theme")
        self.app_theme_var = ctk.StringVar(value="Light")
        ctk.CTkSegmentedButton(
            g,
            values=["Light", "Dark"],
            variable=self.app_theme_var,
            selected_color=self.p["accent_primary"],
            selected_hover_color=self.p["accent_primary_hover"],
            text_color=self.p["text_primary"],
        ).grid(row=0, column=1, sticky="w", pady=8)

        self._label(g, 1, "Date Format")
        self.app_date_fmt_var = ctk.StringVar(value=DATE_FORMAT_OPTIONS[0])
        ctk.CTkOptionMenu(
            g,
            variable=self.app_date_fmt_var,
            values=DATE_FORMAT_OPTIONS,
            width=220,
            fg_color=self.p["bg_input"],
            button_color=self.p["accent_secondary"],
            text_color=self.p["text_primary"],
            dropdown_fg_color=self.p["bg_card"],
            dropdown_text_color=self.p["text_primary"],
        ).grid(row=1, column=1, sticky="w", pady=8)

        self._label(g, 2, "Time Format")
        self.app_time_fmt_var = ctk.StringVar(value=TIME_FORMAT_OPTIONS[0])
        ctk.CTkOptionMenu(
            g,
            variable=self.app_time_fmt_var,
            values=TIME_FORMAT_OPTIONS,
            width=220,
            fg_color=self.p["bg_input"],
            button_color=self.p["accent_secondary"],
            text_color=self.p["text_primary"],
            dropdown_fg_color=self.p["bg_card"],
            dropdown_text_color=self.p["text_primary"],
        ).grid(row=2, column=1, sticky="w", pady=8)

        ctk.CTkButton(
            frame,
            text="Apply & Save Appearance",
            width=190,
            fg_color=self.p["accent_primary"],
            hover_color=self.p["accent_primary_hover"],
            text_color=self.p["text_on_accent"],
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self._save_appearance_settings,
        ).pack(anchor="w", pady=(16, 0))

        return frame

    # ------------------------------------------------------------------ 7. About
    def _build_about_section(self) -> ctk.CTkFrame:
        frame = ctk.CTkFrame(self._content_stack, fg_color="transparent")
        self._section_header(
            frame,
            "About Application",
            "Application metadata and technical details.",
        )

        g = self._form_grid(frame)
        for row_idx, (k, v) in enumerate(
            [
                ("Application Name", APP_NAME),
                ("Version", APP_VERSION),
                ("Developer", APP_DEVELOPER),
                ("Purpose", APP_DESCRIPTION),
                ("Protocol Support", "eSSL / ZKTeco TCP/IP Port 4370 (pyzk)"),
                ("Storage", f"Local SQLite ({self.db.db_path})"),
            ]
        ):
            self._label(g, row_idx, k)
            ctk.CTkLabel(
                g,
                text=v,
                text_color=self.p["text_primary"],
                anchor="w",
                wraplength=540,
                justify="left",
            ).grid(row=row_idx, column=1, sticky="w", pady=7)

        return frame

    # ------------------------------------------------------------------ Navigation & Feedback
    def show_section(self, section_key: str) -> None:
        if section_key not in self._section_frames:
            return
        self._active_section = section_key
        for key, btn in self._section_buttons.items():
            if key == section_key:
                btn.configure(
                    fg_color=self.p["accent_primary"],
                    hover_color=self.p["accent_primary_hover"],
                    text_color=self.p["text_on_accent"],
                )
            else:
                btn.configure(
                    fg_color="transparent",
                    hover_color=self.p["bg_hover"],
                    text_color=self.p["text_secondary"],
                )
        self._section_frames[section_key].tkraise()
        if section_key == "students":
            self._refresh_students_section()
        elif section_key == "sync":
            self._refresh_sync_label()

    def _notify(self, msg: str, is_error: bool = False) -> None:
        color = self.p["status_error"] if is_error else self.p["status_success"]
        self.inline_banner.configure(text=msg, text_color=color)
        if self.on_status_change:
            self.on_status_change(msg, is_error)

    # ------------------------------------------------------------------ Actions
    def _populate_selected_device_fields(self) -> None:
        mid = self._machine_label_map.get(self.dev_machine_var.get())
        if mid is None:
            return
        m = self.machine_service.get_machine(mid)
        if not m:
            return
        for ent, val in [
            (self.dev_location_entry, m.get("location", "")),
            (self.dev_college_entry, m.get("college_name", "")),
            (self.dev_ip_entry, m["ip_address"]),
            (self.dev_port_entry, str(m["port"])),
        ]:
            ent.delete(0, "end")
            ent.insert(0, val)
        self.dev_pwd_entry.delete(0, "end")

        st = m["connection_status"]
        col = (
            self.p["status_success"]
            if st in ("Connected", "Reachable")
            else self.p["status_error"]
            if st == "Error"
            else self.p["text_secondary"]
        )
        self.dev_status_label.configure(
            text=format_device_status_badge(st, m.get("active_operation")),
            text_color=col,
        )

    def _test_device_settings(self) -> None:
        ip = self.dev_ip_entry.get().strip()
        port = self.dev_port_entry.get().strip()
        pwd = self.dev_pwd_entry.get().strip()
        ok_ip, ip_msg = validate_ipv4(ip)
        if not ok_ip:
            self._notify(str(ip_msg), True)
            return
        ok_port, port_val = validate_port(port)
        if not ok_port:
            self._notify(str(port_val), True)
            return
        pwd_raw = self.dev_pwd_entry.get().strip()
        pwd_val: str | None = None
        if pwd_raw:
            ok_pwd, validated_pwd = validate_comm_password(pwd_raw)
            if not ok_pwd:
                self._notify(str(validated_pwd), True)
                return
            pwd_val = validated_pwd
        mid = self._machine_label_map.get(self.dev_machine_var.get())
        try:
            timeout_val = int(self.dev_timeout_entry.get().strip())
            if timeout_val < 2 or timeout_val > 60:
                raise ValueError
        except ValueError:
            self._notify("Timeout must be between 2 and 60 seconds.", True)
            return

        self.btn_dev_test.configure(state="disabled")
        self.dev_status_label.configure(text="Testing...", text_color=self.p["text_secondary"])
        self._notify(f"Testing connection to {ip_msg}:{port_val}...", False)
        run_async(
            self,
            lambda: self.machine_service.test_connection_params(
                str(ip_msg), int(port_val), pwd_val, timeout=timeout_val, machine_id=mid
            ),
            lambda res: (
                self.btn_dev_test.configure(state="normal"),
                self.dev_status_label.configure(
                    text="◐ Online (Reachable)" if res.success else "✕ Offline (Error)",
                    text_color=self.p["status_success"] if res.success else self.p["status_error"],
                ),
                self._notify(res.message, not res.success),
            ),
            lambda err: (
                self.btn_dev_test.configure(state="normal"),
                self.dev_status_label.configure(text="Error", text_color=self.p["status_error"]),
                self._notify(str(err), True),
            ),
        )

    def _save_device_settings(self) -> None:
        mid = self._machine_label_map.get(self.dev_machine_var.get())
        if mid is None:
            self._notify("No machine selected.", True)
            return
        m = self.machine_service.get_machine(mid)
        if not m:
            return
        try:
            timeout_val = int(self.dev_timeout_entry.get().strip())
            if timeout_val < 2 or timeout_val > 60:
                raise ValueError
        except ValueError:
            self._notify("Machine timeout must be between 2 and 60 seconds.", True)
            return

        try:
            pwd_raw = self.dev_pwd_entry.get().strip()
            self.machine_service.update_machine(
                machine_id=mid,
                machine_name=m["machine_name"],
                location=self.dev_location_entry.get(),
                college_name=self.dev_college_entry.get(),
                ip_address=self.dev_ip_entry.get(),
                port=self.dev_port_entry.get(),
                model=m["model"],
                subnet_mask=m["subnet_mask"],
                dhcp_enabled=bool(m["dhcp_enabled"]),
                connection_type=m["connection_type"],
                communication_password=pwd_raw if pwd_raw else None,
            )
            self.db.set_setting("machine_timeout_seconds", str(timeout_val))
            self.refresh()
            self._notify("Device settings saved without altering attendance records.", False)
        except Exception as exc:
            self._notify(str(exc), True)

    def _save_attendance_settings(self) -> None:
        ok_s, clean_start = validate_time_hhmm(self.att_shift_start.get())
        if not ok_s:
            self._notify(f"Shift Start Time: {clean_start}", True)
            return
        ok_e, clean_end = validate_time_hhmm(self.att_shift_end.get())
        if not ok_e:
            self._notify(f"Shift End Time: {clean_end}", True)
            return
        try:
            gap_val = int(self.att_gap_entry.get().strip())
            if gap_val < 0 or gap_val > 720:
                raise ValueError
        except ValueError:
            self._notify("First/Last punch gap must be between 0 and 720 minutes.", True)
            return

        mode_key = self._mode_label_to_key.get(
            self.att_mode_var.get(), "auto_device_first"
        )
        self.db.set_setting("shift_start_time", clean_start)
        self.db.set_setting("shift_end_time", clean_end)
        self.db.set_setting("classification_mode", mode_key)
        self.db.set_setting("min_checkout_gap_minutes", str(gap_val))
        self.db.set_setting("missing_checkout_handling", self.att_missing_var.get())
        self.db.set_setting("time_format", self.att_time_fmt_var.get())
        self.db.set_setting("date_format", self.att_date_fmt_var.get())

        # Keep Appearance tab variables synchronized
        self.app_time_fmt_var.set(self.att_time_fmt_var.get())
        self.app_date_fmt_var.set(self.att_date_fmt_var.get())
        self._notify("Attendance settings saved.", False)

    def _refresh_students_section(self) -> None:
        students = self.student_service.list_students(self.set_stu_search.get().strip())
        self.set_students_table.set_rows(
            students,
            lambda s: (
                [
                    s["student_id"],
                    s["student_name"],
                    s.get("college", ""),
                    s["department"],
                    s["year"],
                    s["section"],
                ],
                (),
            ),
        )
        unmapped = self.student_service.get_unmapped_student_ids()
        if unmapped:
            self.set_unmapped_label.configure(
                text=f"Unmapped biometric IDs in logs: {', '.join(unmapped[:8])}",
                text_color=self.p["status_warning"],
            )
        else:
            self.set_unmapped_label.configure(
                text=f"Registered students: {len(students)} | All attendance IDs mapped.",
                text_color=self.p["text_secondary"],
            )

    def _settings_add_student(self) -> None:
        StudentFormModal(
            self,
            self.student_service,
            self.p,
            on_saved=lambda: (
                self._refresh_students_section(),
                self._notify("Student added.", False),
            ),
        )

    def _settings_edit_student(self) -> None:
        row = self.set_students_table.get_selected_payload()
        if not row:
            self._notify("Select a student to edit.", True)
            return
        StudentFormModal(
            self,
            self.student_service,
            self.p,
            on_saved=lambda: (
                self._refresh_students_section(),
                self._notify(f"Updated student '{row['student_id']}'.", False),
            ),
            student=row,
        )

    def _settings_delete_student(self) -> None:
        row = self.set_students_table.get_selected_payload()
        if not row:
            self._notify("Select a student to delete.", True)
            return
        if not messagebox.askyesno(
            "Confirm Student Deletion",
            f"Delete student '{row['student_name']}' (ID: {row['student_id']})?",
            parent=self,
        ):
            return
        self.student_service.delete_student(int(row["id"]))
        self._refresh_students_section()
        self._notify(f"Deleted student '{row['student_id']}'.", False)

    def _settings_import_excel(self) -> None:
        path = filedialog.askopenfilename(
            parent=self,
            title="Import Student List from Excel",
            filetypes=[("Excel files", "*.xlsx *.xls"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            summary = self.student_service.import_excel(path)
            self._refresh_students_section()
            self._notify(
                f"Excel import: {summary['imported']} added, {summary['updated']} updated, {summary['skipped']} skipped.",
                False,
            )
        except Exception as exc:
            self._notify(f"Excel import failed: {exc}", True)

    def _settings_map_unknown(self) -> None:
        unmapped = self.student_service.get_unmapped_student_ids()
        if not unmapped:
            self._notify("No unmapped biometric IDs found.", False)
            return
        StudentFormModal(
            self,
            self.student_service,
            self.p,
            on_saved=lambda: (
                self._refresh_students_section(),
                self._notify(f"Mapped ID '{unmapped[0]}'.", False),
            ),
            prefill_student_id=unmapped[0],
        )

    def _refresh_sync_label(self) -> None:
        latest = self.machine_service.get_latest_sync_time()
        self.last_sync_label.configure(text=latest or "Never")

    def _manual_sync_now(self) -> None:
        self.btn_manual_sync.configure(state="disabled")
        self._notify("Synchronizing all machines...", False)
        run_async(
            self,
            self.sync_service.sync_all_machines,
            lambda results: (
                self.btn_manual_sync.configure(state="normal"),
                self._refresh_sync_label(),
                self._notify(
                    f"Sync complete: {sum(1 for r in results if r.success)}/{len(results)} succeeded, "
                    f"{sum(r.inserted_count for r in results)} new punch(es).",
                    sum(1 for r in results if r.success) == 0 and len(results) > 0,
                ),
            ),
            lambda err: (
                self.btn_manual_sync.configure(state="normal"),
                self._notify(str(err), True),
            ),
        )

    def _save_sync_settings(self) -> None:
        try:
            interval = int(self.sync_interval_entry.get().strip())
            if interval < 1 or interval > 1440:
                raise ValueError
        except ValueError:
            self._notify("Sync interval must be between 1 and 1440 minutes.", True)
            return
        self.db.set_setting(
            "auto_sync_enabled", "true" if self.auto_sync_var.get() else "false"
        )
        self.db.set_setting("sync_interval_minutes", str(interval))
        if self.on_auto_sync_changed:
            self.on_auto_sync_changed()
        self._notify("Synchronization settings saved.", False)

    def _open_db_folder(self) -> None:
        folder = str(self.db.db_path.parent)
        if os.name == "nt":
            os.startfile(folder)
        else:
            self._notify(f"Database folder: {folder}", False)

    def _browse_export_folder(self) -> None:
        folder = filedialog.askdirectory(
            parent=self,
            title="Select Default Export Folder",
            initialdir=self.export_folder_entry.get().strip() or None,
        )
        if folder:
            self.export_folder_entry.delete(0, "end")
            self.export_folder_entry.insert(0, folder)

    def _save_export_folder(self) -> None:
        folder = self.export_folder_entry.get().strip()
        if not folder:
            self._notify("Export folder cannot be empty.", True)
            return
        try:
            Path(folder).mkdir(parents=True, exist_ok=True)
            self.db.set_setting("export_folder", folder)
            self._notify(f"Export folder saved: {folder}", False)
        except OSError as exc:
            self._notify(f"Invalid export folder: {exc}", True)

    def _export_attendance_excel(self) -> None:
        records = self.attendance_service.get_attendance_records(date_preset="All Dates")
        if not records:
            self._notify("No attendance records in database to export.", True)
            return
        folder = self.export_folder_entry.get().strip() or str(get_default_export_dir())
        Path(folder).mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        dest = filedialog.asksaveasfilename(
            parent=self,
            title="Export Attendance to Excel",
            initialdir=folder,
            initialfile=f"WhoPrint_Attendance_{stamp}.xlsx",
            defaultextension=".xlsx",
            filetypes=[("Excel Workbook", "*.xlsx")],
        )
        if not dest:
            return
        try:
            out = self.export_service.export_attendance_excel(
                records, dest, report_subtitle="Full Attendance Export"
            )
            self._notify(f"Exported {len(records)} record(s) to {out}", False)
        except Exception as exc:
            self._notify(f"Excel export failed: {exc}", True)

    def _backup_db(self) -> None:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        dest = filedialog.asksaveasfilename(
            parent=self,
            title="Backup SQLite Database",
            initialdir=str(self.db.db_path.parent),
            initialfile=f"whoprint_backup_{stamp}.db",
            defaultextension=".db",
            filetypes=[("SQLite Database", "*.db"), ("All files", "*.*")],
        )
        if not dest:
            return
        try:
            out = self.db.backup_database(dest)
            self._notify(f"Database backup saved to {out}", False)
        except Exception as exc:
            self._notify(f"Backup failed: {exc}", True)

    def _restore_db(self) -> None:
        src = filedialog.askopenfilename(
            parent=self,
            title="Restore Database from Backup",
            filetypes=[("SQLite Database", "*.db"), ("All files", "*.*")],
        )
        if not src:
            return
        if not messagebox.askyesno(
            "Confirm Database Restore",
            "Restoring from a backup will overwrite the current local database.\n\nProceed?",
            parent=self,
        ):
            return
        try:
            self.db.restore_database(src)
            self.refresh()
            if self.on_database_restored:
                self.on_database_restored()
            self._notify("Database restored successfully.", False)
        except Exception as exc:
            self._notify(f"Restore failed: {exc}", True)

    def _save_appearance_settings(self) -> None:
        prev_theme = self.db.get_setting("theme_preference", "Light") or "Light"
        new_theme = self.app_theme_var.get()
        self.db.set_setting("theme_preference", new_theme)
        self.db.set_setting("date_format", self.app_date_fmt_var.get())
        self.db.set_setting("time_format", self.app_time_fmt_var.get())
        self.att_date_fmt_var.set(self.app_date_fmt_var.get())
        self.att_time_fmt_var.set(self.app_time_fmt_var.get())

        if new_theme != prev_theme and self.on_theme_changed:
            self.on_theme_changed(new_theme)
        else:
            self._notify("Appearance settings saved.", False)

    def refresh(self) -> None:
        """Reload all settings and machine/student state from SQLite."""
        settings = self.db.get_all_settings()

        # Device config
        machines = self.machine_service.list_machines()
        self._machine_label_map.clear()
        labels = []
        for m in machines:
            lbl = f"{m['machine_name']} ({m['ip_address']}:{m['port']})"
            labels.append(lbl)
            self._machine_label_map[lbl] = int(m["id"])
        if labels:
            self.dev_machine_menu.configure(values=labels)
            if self.dev_machine_var.get() not in self._machine_label_map:
                self.dev_machine_var.set(labels[0])
            self._populate_selected_device_fields()
        else:
            self.dev_machine_menu.configure(values=["No Machines"])
            self.dev_machine_var.set("No Machines")

        self.dev_timeout_entry.delete(0, "end")
        self.dev_timeout_entry.insert(0, settings.get("machine_timeout_seconds", "10"))

        # Attendance settings
        self.att_shift_start.delete(0, "end")
        self.att_shift_start.insert(0, settings.get("shift_start_time", "09:00"))
        self.att_shift_end.delete(0, "end")
        self.att_shift_end.insert(0, settings.get("shift_end_time", "17:00"))
        mode_key = settings.get("classification_mode", "auto_device_first")
        self.att_mode_var.set(
            self._mode_key_to_label.get(mode_key, CLASSIFICATION_MODES["auto_device_first"])
        )
        self.att_gap_entry.delete(0, "end")
        self.att_gap_entry.insert(0, settings.get("min_checkout_gap_minutes", "15"))
        self.att_missing_var.set(
            settings.get("missing_checkout_handling", MISSING_CHECKOUT_OPTIONS[0])
        )
        self.att_time_fmt_var.set(settings.get("time_format", TIME_FORMAT_OPTIONS[0]))
        self.att_date_fmt_var.set(settings.get("date_format", DATE_FORMAT_OPTIONS[0]))

        # Sync settings
        self.auto_sync_var.set(settings.get("auto_sync_enabled", "false") == "true")
        self.sync_interval_entry.delete(0, "end")
        self.sync_interval_entry.insert(0, settings.get("sync_interval_minutes", "15"))
        self._refresh_sync_label()

        # Backup & exports
        self.export_folder_entry.delete(0, "end")
        self.export_folder_entry.insert(0, settings.get("export_folder", ""))

        # Appearance
        self.app_theme_var.set(settings.get("theme_preference", "Light"))
        self.app_date_fmt_var.set(settings.get("date_format", DATE_FORMAT_OPTIONS[0]))
        self.app_time_fmt_var.set(settings.get("time_format", TIME_FORMAT_OPTIONS[0]))

        if self._active_section == "students":
            self._refresh_students_section()
