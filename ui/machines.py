"""Machine Management view for adding, editing, testing, connecting, and syncing devices."""

from __future__ import annotations

from tkinter import messagebox
from typing import Any, Callable

import customtkinter as ctk

from services.machine_service import MachineService
from services.sync_service import SyncService
from ui.components import BaseModal, DataTable, run_async


class MachineFormModal(BaseModal):
    """Modal dialog for adding or editing a biometric machine configuration."""

    def __init__(
        self,
        master: Any,
        machine_service: MachineService,
        palette: dict[str, str],
        on_saved: Callable[[], None],
        machine: dict[str, Any] | None = None,
    ) -> None:
        title = "Edit Machine" if machine else "Add Biometric Machine"
        super().__init__(master, title=title, width=520, height=600, palette=palette)
        self.machine_service = machine_service
        self.on_saved = on_saved
        self.machine = machine
        p = self.palette

        card = ctk.CTkFrame(self, fg_color=p["bg_card"], corner_radius=12)
        card.pack(fill="both", expand=True, padx=16, pady=16)
        card.grid_columnconfigure(1, weight=1)

        def _entry(row_idx: int, label: str, default: str) -> ctk.CTkEntry:
            ctk.CTkLabel(
                card,
                text=label,
                font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
                text_color=p["text_secondary"],
            ).grid(row=row_idx, column=0, sticky="w", padx=16, pady=7)
            ent = ctk.CTkEntry(
                card,
                fg_color=p["bg_input"],
                border_color=p["border"],
                text_color=p["text_primary"],
            )
            ent.insert(0, default)
            ent.grid(row=row_idx, column=1, sticky="ew", padx=(4, 16), pady=7)
            return ent

        self.name_ent = _entry(
            0, "Machine Name*", machine["machine_name"] if machine else ""
        )
        self.college_ent = _entry(
            1, "College Name", machine.get("college_name", "") if machine else ""
        )
        self.model_ent = _entry(
            2, "Model*", machine["model"] if machine else "eSSL X990"
        )
        self.ip_ent = _entry(
            3, "IP Address*", machine["ip_address"] if machine else "192.168.6."
        )
        self.mask_ent = _entry(
            4, "Subnet Mask*", machine["subnet_mask"] if machine else "255.255.255.0"
        )
        self.port_ent = _entry(
            5, "TCP Port*", str(machine["port"]) if machine else "4370"
        )
        self.pwd_ent = _entry(
            6,
            "Comm Key / Password",
            str(machine["communication_password"]) if machine else "0",
        )

        # Connection Type & DHCP
        ctk.CTkLabel(
            card,
            text="Connection Type",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=p["text_secondary"],
        ).grid(row=7, column=0, sticky="w", padx=16, pady=7)
        self.conn_type_var = ctk.StringVar(
            value=machine["connection_type"] if machine else "LAN"
        )
        ctk.CTkOptionMenu(
            card,
            variable=self.conn_type_var,
            values=["LAN", "WAN", "VPN"],
            fg_color=p["bg_input"],
            button_color=p["accent_secondary"],
            text_color=p["text_primary"],
            dropdown_fg_color=p["bg_card"],
            dropdown_text_color=p["text_primary"],
        ).grid(row=7, column=1, sticky="w", padx=(4, 16), pady=7)

        ctk.CTkLabel(
            card,
            text="DHCP",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=p["text_secondary"],
        ).grid(row=8, column=0, sticky="w", padx=16, pady=7)
        self.dhcp_var = ctk.StringVar(
            value="Enabled" if (machine and machine["dhcp_enabled"]) else "Disabled"
        )
        ctk.CTkOptionMenu(
            card,
            variable=self.dhcp_var,
            values=["Disabled", "Enabled"],
            fg_color=p["bg_input"],
            button_color=p["accent_secondary"],
            text_color=p["text_primary"],
            dropdown_fg_color=p["bg_card"],
            dropdown_text_color=p["text_primary"],
        ).grid(row=8, column=1, sticky="w", padx=(4, 16), pady=7)

        self.feedback_label = ctk.CTkLabel(
            card,
            text="",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=p["text_secondary"],
            wraplength=460,
            justify="left",
        )
        self.feedback_label.grid(
            row=9, column=0, columnspan=2, sticky="ew", padx=16, pady=(6, 6)
        )

        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.grid(row=10, column=0, columnspan=2, sticky="ew", padx=16, pady=(8, 14))

        self.btn_test = ctk.CTkButton(
            btn_row,
            text="Test Connection",
            width=130,
            fg_color=p["bg_input"],
            hover_color=p["bg_hover"],
            border_width=1,
            border_color=p["border"],
            text_color=p["accent_secondary"],
            command=self._test_conn,
        )
        self.btn_test.pack(side="left")

        ctk.CTkButton(
            btn_row,
            text="Save Machine",
            width=125,
            fg_color=p["accent_primary"],
            hover_color=p["accent_primary_hover"],
            text_color=p["text_on_accent"],
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self._save,
        ).pack(side="right", padx=(6, 0))

        ctk.CTkButton(
            btn_row,
            text="Cancel",
            width=90,
            fg_color=p["bg_input"],
            hover_color=p["bg_hover"],
            text_color=p["text_primary"],
            command=self.destroy,
        ).pack(side="right")

    def _test_conn(self) -> None:
        self.btn_test.configure(state="disabled")
        self.feedback_label.configure(
            text="Testing connection to device...", text_color=self.palette["text_secondary"]
        )
        ip = self.ip_ent.get().strip()
        port = self.port_ent.get().strip()
        pwd = self.pwd_ent.get().strip()

        run_async(
            self,
            lambda: self.machine_service.test_connection_params(ip, port, pwd),
            lambda res: (
                self.btn_test.configure(state="normal"),
                self.feedback_label.configure(
                    text=res.message,
                    text_color=self.palette["status_success"]
                    if res.success
                    else self.palette["status_error"],
                ),
            ),
            lambda err: (
                self.btn_test.configure(state="normal"),
                self.feedback_label.configure(
                    text=str(err), text_color=self.palette["status_error"]
                ),
            ),
        )

    def _save(self) -> None:
        try:
            dhcp = self.dhcp_var.get() == "Enabled"
            if self.machine:
                self.machine_service.update_machine(
                    machine_id=int(self.machine["id"]),
                    machine_name=self.name_ent.get(),
                    college_name=self.college_ent.get(),
                    ip_address=self.ip_ent.get(),
                    port=self.port_ent.get(),
                    model=self.model_ent.get(),
                    subnet_mask=self.mask_ent.get(),
                    dhcp_enabled=dhcp,
                    connection_type=self.conn_type_var.get(),
                    communication_password=self.pwd_ent.get(),
                )
            else:
                self.machine_service.add_machine(
                    machine_name=self.name_ent.get(),
                    college_name=self.college_ent.get(),
                    ip_address=self.ip_ent.get(),
                    port=self.port_ent.get(),
                    model=self.model_ent.get(),
                    subnet_mask=self.mask_ent.get(),
                    dhcp_enabled=dhcp,
                    connection_type=self.conn_type_var.get(),
                    communication_password=self.pwd_ent.get(),
                )
            self.on_saved()
            self.destroy()
        except Exception as exc:
            self.feedback_label.configure(
                text=str(exc), text_color=self.palette["status_error"]
            )


class MachinesView(ctk.CTkFrame):
    """Multi-Machine Management page."""

    def __init__(
        self,
        master: Any,
        palette: dict[str, str],
        machine_service: MachineService,
        sync_service: SyncService,
        on_status_change: Callable[[str, bool], None] | None = None,
    ) -> None:
        super().__init__(master, fg_color=palette["bg_primary"])
        self.p = palette
        self.machine_service = machine_service
        self.sync_service = sync_service
        self.on_status_change = on_status_change
        self._busy = False

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        self._build_toolbar()
        self._build_table()
        self._build_detail_bar()

    def _build_toolbar(self) -> None:
        bar = ctk.CTkFrame(
            self,
            fg_color=self.p["bg_card"],
            corner_radius=12,
            border_width=1,
            border_color=self.p["border"],
        )
        bar.grid(row=0, column=0, sticky="ew", padx=20, pady=(16, 10))

        left = ctk.CTkFrame(bar, fg_color="transparent")
        left.pack(side="left", padx=12, pady=10)

        ctk.CTkButton(
            left,
            text="+ Add Machine",
            width=120,
            fg_color=self.p["accent_primary"],
            hover_color=self.p["accent_primary_hover"],
            text_color=self.p["text_on_accent"],
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self._add_machine,
        ).pack(side="left", padx=4)

        ctk.CTkButton(
            left,
            text="Edit",
            width=80,
            fg_color=self.p["bg_input"],
            hover_color=self.p["bg_hover"],
            border_width=1,
            border_color=self.p["border"],
            text_color=self.p["text_primary"],
            command=self._edit_selected,
        ).pack(side="left", padx=4)

        ctk.CTkButton(
            left,
            text="Delete",
            width=80,
            fg_color=self.p["bg_input"],
            hover_color="#FEE2E2",
            border_width=1,
            border_color=self.p["border"],
            text_color=self.p["status_error"],
            command=self._delete_selected,
        ).pack(side="left", padx=4)

        right = ctk.CTkFrame(bar, fg_color="transparent")
        right.pack(side="right", padx=12, pady=10)

        self._action_buttons: list[ctk.CTkButton] = []

        for text, cmd, accent in [
            ("Test Connection", self._test_selected, False),
            ("Connect", self._connect_selected, False),
            ("Disconnect", self._disconnect_selected, False),
            ("Synchronize", self._sync_selected, True),
            ("Sync All", self._sync_all, False),
        ]:
            btn = ctk.CTkButton(
                right,
                text=text,
                width=112 if text != "Test Connection" else 128,
                fg_color=self.p["accent_secondary"] if accent else self.p["bg_input"],
                hover_color=self.p["accent_secondary_hover"] if accent else self.p["bg_hover"],
                border_width=0 if accent else 1,
                border_color=self.p["border"],
                text_color=self.p["text_on_accent"] if accent else self.p["text_primary"],
                font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold" if accent else "normal"),
                command=cmd,
            )
            btn.pack(side="left", padx=4)
            self._action_buttons.append(btn)

    def _build_table(self) -> None:
        self.table = DataTable(
            self,
            columns=[
                ("id", "ID", 50),
                ("machine_name", "Machine Name", 170),
                ("college_name", "College Name", 150),
                ("model", "Model", 100),
                ("ip_address", "IP Address", 120),
                ("port", "Port", 60),
                ("subnet_mask", "Subnet Mask", 110),
                ("dhcp", "DHCP", 75),
                ("conn_type", "Type", 60),
                ("status", "Status", 100),
                ("last_sync", "Last Successful Sync", 145),
                ("created_at", "Created Date", 140),
            ],
            palette=self.p,
            on_select=self._on_row_select,
            on_double_click=lambda _r: self._edit_selected(),
        )
        self.table.grid(row=1, column=0, sticky="nsew", padx=20, pady=(0, 10))

    def _build_detail_bar(self) -> None:
        bar = ctk.CTkFrame(
            self,
            fg_color=self.p["bg_card"],
            corner_radius=10,
            border_width=1,
            border_color=self.p["border"],
        )
        bar.grid(row=2, column=0, sticky="ew", padx=20, pady=(0, 16))
        self.detail_label = ctk.CTkLabel(
            bar,
            text="Select a machine to view details, test connectivity, or synchronize attendance.",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=self.p["text_secondary"],
            anchor="w",
        )
        self.detail_label.pack(fill="x", padx=14, pady=10)

    def _notify(self, msg: str, is_error: bool = False) -> None:
        if self.on_status_change:
            self.on_status_change(msg, is_error)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        state = "disabled" if busy else "normal"
        for btn in self._action_buttons:
            btn.configure(state=state)

    def _selected_machine(self) -> dict[str, Any] | None:
        row = self.table.get_selected_payload()
        if not row:
            self._notify("Please select a machine from the table first.", True)
        return row

    def _on_row_select(self, row: dict[str, Any] | None) -> None:
        if not row:
            return
        fw = row.get("firmware_version") or "N/A"
        sn = row.get("serial_number") or "N/A"
        college = row.get("college_name") or "Not set"
        self.detail_label.configure(
            text=(
                f"Selected: {row['machine_name']} | College: {college} | "
                f"{row['ip_address']}:{row['port']} | Status: {row['connection_status']} | "
                f"Serial: {sn} | Firmware: {fw}"
            )
        )

    def _add_machine(self) -> None:
        MachineFormModal(
            self,
            self.machine_service,
            self.p,
            on_saved=lambda: (
                self._notify("Machine added successfully.", False),
                self.refresh(),
            ),
        )

    def _edit_selected(self) -> None:
        row = self._selected_machine()
        if not row:
            return
        MachineFormModal(
            self,
            self.machine_service,
            self.p,
            on_saved=lambda: (
                self._notify(f"Updated '{row['machine_name']}'.", False),
                self.refresh(),
            ),
            machine=row,
        )

    def _delete_selected(self) -> None:
        row = self._selected_machine()
        if not row:
            return
        if not messagebox.askyesno(
            "Delete Machine",
            f"Delete '{row['machine_name']}' ({row['ip_address']}:{row['port']})?\n\n"
            "Warning: Attendance records belonging to this machine will also be removed.",
            parent=self,
        ):
            return
        self.machine_service.delete_machine(int(row["id"]))
        self._notify(f"Deleted machine '{row['machine_name']}'.", False)
        self.refresh()

    def _test_selected(self) -> None:
        if self._busy:
            return
        row = self._selected_machine()
        if not row:
            return
        mid = int(row["id"])
        self._set_busy(True)
        self._notify(f"Testing connection to {row['ip_address']}:{row['port']}...", False)
        run_async(
            self,
            lambda: self.machine_service.test_machine_connection(mid),
            lambda res: (
                self._set_busy(False),
                self._notify(res.message, not res.success),
                self.refresh(),
            ),
            lambda err: (self._set_busy(False), self._notify(str(err), True)),
        )

    def _connect_selected(self) -> None:
        if self._busy:
            return
        row = self._selected_machine()
        if not row:
            return
        mid = int(row["id"])
        self._set_busy(True)
        self._notify(f"Connecting to {row['machine_name']}...", False)
        run_async(
            self,
            lambda: self.machine_service.connect_machine(mid),
            lambda res: (
                self._set_busy(False),
                self._notify(res.message, not res.success),
                self.refresh(),
            ),
            lambda err: (self._set_busy(False), self._notify(str(err), True)),
        )

    def _disconnect_selected(self) -> None:
        row = self._selected_machine()
        if not row:
            return
        self.machine_service.disconnect_machine(int(row["id"]))
        self._notify(f"Disconnected '{row['machine_name']}'.", False)
        self.refresh()

    def _sync_selected(self) -> None:
        if self._busy:
            return
        row = self._selected_machine()
        if not row:
            return
        mid = int(row["id"])
        self._set_busy(True)
        self._notify(f"Synchronizing attendance from {row['machine_name']}...", False)
        run_async(
            self,
            lambda: self.sync_service.sync_machine(mid),
            lambda res: (
                self._set_busy(False),
                self._notify(res.message, not res.success),
                self.refresh(),
            ),
            lambda err: (self._set_busy(False), self._notify(str(err), True)),
        )

    def _sync_all(self) -> None:
        if self._busy:
            return
        self._set_busy(True)
        self._notify("Synchronizing all configured machines...", False)
        run_async(
            self,
            self.sync_service.sync_all_machines,
            lambda results: (
                self._set_busy(False),
                self._notify(
                    f"Sync All complete: {sum(1 for r in results if r.success)}/{len(results)} succeeded, "
                    f"{sum(r.inserted_count for r in results)} new record(s).",
                    sum(1 for r in results if r.success) == 0 and len(results) > 0,
                ),
                self.refresh(),
            ),
            lambda err: (self._set_busy(False), self._notify(str(err), True)),
        )

    def refresh(self) -> None:
        machines = self.machine_service.list_machines()
        self.table.set_rows(
            machines,
            lambda m: (
                [
                    m["id"],
                    m["machine_name"],
                    m.get("college_name") or "--",
                    m["model"],
                    m["ip_address"],
                    m["port"],
                    m["subnet_mask"],
                    "Enabled" if m["dhcp_enabled"] else "Disabled",
                    m["connection_type"],
                    m["connection_status"],
                    m["last_sync"] or "Never",
                    m["created_at"],
                ],
                ("success",)
                if m["connection_status"] == "Connected"
                else ("error",)
                if m["connection_status"] == "Error"
                else (),
            ),
        )
