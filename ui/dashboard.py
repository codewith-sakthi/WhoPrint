"""Dashboard view displaying live SQLite KPIs, machine switcher, and recent activity."""

from __future__ import annotations

from typing import Any, Callable

import customtkinter as ctk

from services.attendance_service import AttendanceService, describe_punch_code
from services.machine_service import MachineService, is_online_status
from services.sync_service import SyncService
from ui.components import (
    DataTable,
    StatCard,
    build_machine_option_list,
    format_device_status_badge,
    run_async,
)


class DashboardView(ctk.CTkFrame):
    """Main overview dashboard with SQLite statistics and quick machine actions."""

    def __init__(
        self,
        master: Any,
        palette: dict[str, str],
        machine_service: MachineService,
        attendance_service: AttendanceService,
        sync_service: SyncService,
        on_navigate: Callable[[str], None] | None = None,
        on_status_change: Callable[[str, bool], None] | None = None,
    ) -> None:
        super().__init__(master, fg_color=palette["bg_primary"])
        self.p = palette
        self.machine_service = machine_service
        self.attendance_service = attendance_service
        self.sync_service = sync_service
        self.on_navigate = on_navigate
        self.on_status_change = on_status_change

        self._machine_map: dict[str, int | None] = {"All Machines": None}
        self._busy = False

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        self._build_kpi_row()
        self._build_quick_action_bar()
        self._build_lower_panels()

    def _build_kpi_row(self) -> None:
        kpi_frame = ctk.CTkFrame(self, fg_color="transparent")
        kpi_frame.grid(row=0, column=0, sticky="ew", padx=20, pady=(16, 10))
        for col in range(5):
            kpi_frame.grid_columnconfigure(col, weight=1, uniform="kpi")

        self.card_students = StatCard(
            kpi_frame,
            "Total Students",
            "0",
            "Registered in directory",
            accent_color=self.p["accent_primary"],
            palette=self.p,
        )
        self.card_students.grid(row=0, column=0, sticky="nsew", padx=(0, 8))

        self.card_records = StatCard(
            kpi_frame,
            "Total Attendance Records",
            "0",
            "Stored raw punches",
            accent_color=self.p["accent_secondary"],
            palette=self.p,
        )
        self.card_records.grid(row=0, column=1, sticky="nsew", padx=8)

        self.card_checkins = StatCard(
            kpi_frame,
            "Today's Check-ins",
            "0",
            "Students checked in today",
            accent_color=self.p["status_success"],
            palette=self.p,
        )
        self.card_checkins.grid(row=0, column=2, sticky="nsew", padx=8)

        self.card_checkouts = StatCard(
            kpi_frame,
            "Today's Check-outs",
            "0",
            "Students checked out today",
            accent_color=self.p["accent_secondary"],
            palette=self.p,
        )
        self.card_checkouts.grid(row=0, column=3, sticky="nsew", padx=8)

        self.card_machines = StatCard(
            kpi_frame,
            "Connected Machines",
            "0",
            "Active biometric devices",
            accent_color=self.p["status_warning"],
            palette=self.p,
        )
        self.card_machines.grid(row=0, column=4, sticky="nsew", padx=(8, 0))

    def _build_quick_action_bar(self) -> None:
        bar = ctk.CTkFrame(
            self,
            fg_color=self.p["bg_card"],
            corner_radius=12,
            border_width=1,
            border_color=self.p["border"],
        )
        bar.grid(row=1, column=0, sticky="ew", padx=20, pady=(0, 12))
        bar.grid_columnconfigure(2, weight=1)

        ctk.CTkLabel(
            bar,
            text="Active Machine:",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=self.p["text_secondary"],
        ).grid(row=0, column=0, padx=(16, 8), pady=12)

        self.machine_var = ctk.StringVar(value="All Machines")
        self.machine_dropdown = ctk.CTkOptionMenu(
            bar,
            variable=self.machine_var,
            values=["All Machines"],
            width=280,
            fg_color=self.p["bg_input"],
            button_color=self.p["accent_primary"],
            button_hover_color=self.p["accent_primary_hover"],
            text_color=self.p["text_primary"],
            dropdown_fg_color=self.p["bg_card"],
            dropdown_text_color=self.p["text_primary"],
            command=lambda _v: self._update_selected_indicator(),
        )
        self.machine_dropdown.grid(row=0, column=1, padx=4, pady=12)

        self.conn_indicator = ctk.CTkLabel(
            bar,
            text="Combined view across all configured devices",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=self.p["text_secondary"],
            anchor="w",
        )
        self.conn_indicator.grid(row=0, column=2, sticky="ew", padx=12, pady=12)

        btn_box = ctk.CTkFrame(bar, fg_color="transparent")
        btn_box.grid(row=0, column=3, padx=14, pady=10)

        self.btn_test = ctk.CTkButton(
            btn_box,
            text="Test Connection",
            width=128,
            fg_color=self.p["bg_input"],
            hover_color=self.p["bg_hover"],
            border_width=1,
            border_color=self.p["border"],
            text_color=self.p["text_primary"],
            command=self._handle_test_selected,
        )
        self.btn_test.pack(side="left", padx=4)

        self.btn_sync = ctk.CTkButton(
            btn_box,
            text="Sync Attendance",
            width=134,
            fg_color=self.p["accent_primary"],
            hover_color=self.p["accent_primary_hover"],
            text_color=self.p["text_on_accent"],
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self._handle_sync_selected,
        )
        self.btn_sync.pack(side="left", padx=4)

        self.btn_refresh = ctk.CTkButton(
            btn_box,
            text="Refresh",
            width=90,
            fg_color=self.p["bg_input"],
            hover_color=self.p["bg_hover"],
            border_width=1,
            border_color=self.p["border"],
            text_color=self.p["text_primary"],
            command=self.refresh,
        )
        self.btn_refresh.pack(side="left", padx=(4, 0))

    def _build_lower_panels(self) -> None:
        container = ctk.CTkFrame(self, fg_color="transparent")
        container.grid(row=2, column=0, sticky="nsew", padx=20, pady=(0, 18))
        container.grid_columnconfigure(0, weight=1, uniform="dash_split")
        container.grid_columnconfigure(1, weight=1, uniform="dash_split")
        container.grid_rowconfigure(1, weight=1)

        # Left header
        left_hdr = ctk.CTkFrame(container, fg_color="transparent")
        left_hdr.grid(row=0, column=0, sticky="ew", padx=(0, 8), pady=(0, 6))
        ctk.CTkLabel(
            left_hdr,
            text="Biometric Machines",
            font=ctk.CTkFont(family="Segoe UI", size=15, weight="bold"),
            text_color=self.p["text_primary"],
        ).pack(side="left")
        if self.on_navigate:
            ctk.CTkButton(
                left_hdr,
                text="Manage →",
                width=85,
                height=26,
                fg_color="transparent",
                hover_color=self.p["bg_hover"],
                text_color=self.p["accent_secondary"],
                command=lambda: self.on_navigate("machines"),
            ).pack(side="right")

        self.machines_table = DataTable(
            container,
            columns=[
                ("name", "Device Name", 145),
                ("location", "Location", 110),
                ("ip", "IP : Port", 125),
                ("status", "Status", 130),
                ("last_sync", "Last Sync", 125),
            ],
            palette=self.p,
            on_double_click=lambda _r: self.on_navigate and self.on_navigate("machines"),
        )
        self.machines_table.grid(row=1, column=0, sticky="nsew", padx=(0, 8))

        # Right header
        right_hdr = ctk.CTkFrame(container, fg_color="transparent")
        right_hdr.grid(row=0, column=1, sticky="ew", padx=(8, 0), pady=(0, 6))
        ctk.CTkLabel(
            right_hdr,
            text="Latest Synced Biometric Punches",
            font=ctk.CTkFont(family="Segoe UI", size=15, weight="bold"),
            text_color=self.p["text_primary"],
        ).pack(side="left")
        if self.on_navigate:
            ctk.CTkButton(
                right_hdr,
                text="View All →",
                width=85,
                height=26,
                fg_color="transparent",
                hover_color=self.p["bg_hover"],
                text_color=self.p["accent_secondary"],
                command=lambda: self.on_navigate("attendance"),
            ).pack(side="right")

        self.recent_table = DataTable(
            container,
            columns=[
                ("student_id", "Student ID", 90),
                ("student_name", "Student Name", 150),
                ("datetime", "Timestamp", 140),
                ("machine", "Machine", 130),
                ("code", "Code", 100),
            ],
            palette=self.p,
            on_double_click=lambda _r: self.on_navigate and self.on_navigate("attendance"),
        )
        self.recent_table.grid(row=1, column=1, sticky="nsew", padx=(8, 0))

    def _notify(self, message: str, is_error: bool = False) -> None:
        if self.on_status_change:
            self.on_status_change(message, is_error)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        state = "disabled" if busy else "normal"
        self.btn_test.configure(state=state)
        self.btn_sync.configure(state=state)

    def _update_selected_indicator(self) -> None:
        selected_id = self._machine_map.get(self.machine_var.get())
        if selected_id is None:
            machines = self.machine_service.list_machines()
            connected = sum(1 for m in machines if m["connection_status"] == "Connected")
            self.conn_indicator.configure(
                text=f"All Machines ({connected}/{len(machines)} connected)",
                text_color=self.p["text_secondary"],
            )
            return
        m = self.machine_service.get_machine(selected_id)
        if not m:
            return
        st = m["connection_status"]
        color = (
            self.p["status_success"]
            if is_online_status(st)
            else self.p["status_error"]
            if st == "Error"
            else self.p["text_secondary"]
        )
        self.conn_indicator.configure(
            text=(
                f"{m['model']} | {m.get('location') or 'No location'} | "
                f"{m['ip_address']}:{m['port']} | "
                f"{format_device_status_badge(st, m.get('active_operation'))}"
            ),
            text_color=color,
        )

    def _handle_test_selected(self) -> None:
        if self._busy:
            return
        selected_id = self._machine_map.get(self.machine_var.get())
        self._set_busy(True)
        if selected_id is None:
            self._notify("Testing all configured machines...", False)

            def _worker() -> list[tuple[str, bool, str]]:
                out = []
                for m in self.machine_service.list_machines():
                    res = self.machine_service.test_machine_connection(int(m["id"]))
                    out.append((m["machine_name"], res.success, res.message))
                return out

            def _done(results: list[tuple[str, bool, str]]) -> None:
                self._set_busy(False)
                ok_count = sum(1 for _, ok, _ in results if ok)
                self._notify(
                    f"Tested {len(results)} machine(s): {ok_count} reachable.",
                    ok_count == 0 and len(results) > 0,
                )
                self.refresh()

            run_async(
                self,
                _worker,
                _done,
                lambda err: (self._set_busy(False), self._notify(str(err), True)),
            )
        else:
            self._notify("Testing selected machine...", False)
            run_async(
                self,
                lambda: self.machine_service.test_machine_connection(selected_id),
                lambda res: (
                    self._set_busy(False),
                    self._notify(res.message, not res.success),
                    self.refresh(),
                ),
                lambda err: (self._set_busy(False), self._notify(str(err), True)),
            )

    def _handle_sync_selected(self) -> None:
        if self._busy:
            return
        selected_id = self._machine_map.get(self.machine_var.get())
        self._set_busy(True)
        if selected_id is None:
            self._notify("Synchronizing all machines in background...", False)
            run_async(
                self,
                self.sync_service.sync_all_machines,
                self._on_sync_all_done,
                lambda err: (self._set_busy(False), self._notify(str(err), True)),
            )
        else:
            self._notify("Synchronizing selected machine...", False)
            run_async(
                self,
                lambda: self.sync_service.sync_machine(selected_id),
                lambda res: (
                    self._set_busy(False),
                    self._notify(res.message, not res.success),
                    self.refresh(),
                ),
                lambda err: (self._set_busy(False), self._notify(str(err), True)),
            )

    def _on_sync_all_done(self, results: list[Any]) -> None:
        self._set_busy(False)
        ok = sum(1 for r in results if r.success)
        inserted = sum(r.inserted_count for r in results)
        self._notify(
            f"Sync finished: {ok}/{len(results)} machine(s) succeeded, {inserted} new record(s) saved.",
            ok == 0 and len(results) > 0,
        )
        self.refresh()

    def refresh(self) -> None:
        """Reload all dashboard KPIs and tables from SQLite."""
        stats = self.attendance_service.get_dashboard_stats()
        machines = self.machine_service.list_machines()

        self.card_students.set_value(stats["total_students"])
        self.card_records.set_value(stats["total_records"])
        self.card_checkins.set_value(stats["today_check_ins"])
        self.card_checkouts.set_value(stats["today_check_outs"])
        self.card_machines.set_value(
            f"{stats['connected_machines']} / {len(machines)}",
            f"{len(machines)} configured total",
        )

        # Preserve selection if still present
        prev_id = self._machine_map.get(self.machine_var.get())
        labels, mapping = build_machine_option_list(machines)
        self._machine_map = mapping
        self.machine_dropdown.configure(values=labels)
        restored = next((lbl for lbl, mid in mapping.items() if mid == prev_id), "All Machines")
        self.machine_var.set(restored)
        self._update_selected_indicator()

        self.machines_table.set_rows(
            machines,
            lambda m: (
                [
                    m["machine_name"],
                    m.get("location") or "--",
                    f"{m['ip_address']}:{m['port']}",
                    format_device_status_badge(
                        m["connection_status"], m.get("active_operation")
                    ),
                    m["last_sync"] or "Never",
                ],
                ("success",)
                if is_online_status(m["connection_status"])
                else ("error",)
                if m["connection_status"] == "Error"
                else (),
            ),
        )

        recent = self.attendance_service.get_recent_punches(limit=25)
        self.recent_table.set_rows(
            recent,
            lambda r: (
                [
                    r["student_id"],
                    r["student_name"],
                    r["punch_datetime"],
                    r["machine_name"],
                    describe_punch_code(r.get("raw_punch")),
                ],
                ("warn",) if r["student_name"] == "Unknown Student" else (),
            ),
        )
