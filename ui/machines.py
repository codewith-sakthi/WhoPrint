"""Multi-Device Management view for adding, editing, testing, connecting, and syncing eSSL X990 machines."""

from __future__ import annotations

from tkinter import messagebox
from typing import Any, Callable

import customtkinter as ctk

from services.machine_service import DeviceBusyError, MachineService, is_online_status
from services.sync_service import SyncService
from ui.components import BaseModal, DataTable, StatCard, format_device_status_badge, run_async


class MachineFormModal(BaseModal):
    """Modal dialog for adding or editing a biometric device configuration."""

    def __init__(
        self,
        master: Any,
        machine_service: MachineService,
        palette: dict[str, str],
        on_saved: Callable[[], None],
        machine: dict[str, Any] | None = None,
    ) -> None:
        title = "Edit Device" if machine else "Add Biometric Device"
        super().__init__(master, title=title, width=540, height=670, palette=palette)
        self.machine_service = machine_service
        self.on_saved = on_saved
        self.machine = machine
        self._testing = False
        p = self.palette

        card = ctk.CTkFrame(self, fg_color=p["bg_card"], corner_radius=12)
        card.pack(fill="both", expand=True, padx=16, pady=16)
        card.grid_columnconfigure(1, weight=1)

        def _entry(
            row_idx: int,
            label: str,
            default: str,
            placeholder: str = "",
            show: str = "",
        ) -> ctk.CTkEntry:
            ctk.CTkLabel(
                card,
                text=label,
                font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
                text_color=p["text_secondary"],
            ).grid(row=row_idx, column=0, sticky="w", padx=16, pady=6)
            ent = ctk.CTkEntry(
                card,
                placeholder_text=placeholder,
                show=show,
                fg_color=p["bg_input"],
                border_color=p["border"],
                text_color=p["text_primary"],
            )
            if default:
                ent.insert(0, default)
            ent.grid(row=row_idx, column=1, sticky="ew", padx=(4, 16), pady=6)
            return ent

        self.name_ent = _entry(
            0,
            "Device Name*",
            machine["machine_name"] if machine else "",
            placeholder="e.g. Main Block Entrance",
        )
        self.location_ent = _entry(
            1,
            "Location",
            machine.get("location", "") if machine else "",
            placeholder="e.g. Ground Floor, Gate A",
        )
        self.college_ent = _entry(
            2,
            "College / Dept",
            machine.get("college_name", "") if machine else "",
            placeholder="Optional",
        )
        self.model_ent = _entry(
            3, "Model*", machine["model"] if machine else "eSSL X990"
        )
        self.ip_ent = _entry(
            4,
            "IP Address*",
            machine["ip_address"] if machine else "192.168.6.",
            placeholder="e.g. 192.168.6.202",
        )
        self.mask_ent = _entry(
            5, "Subnet Mask*", machine["subnet_mask"] if machine else "255.255.255.0"
        )
        self.port_ent = _entry(
            6, "TCP Port*", str(machine["port"]) if machine else "4370"
        )

        # Protected Comm Key / Password row with show/hide toggle
        ctk.CTkLabel(
            card,
            text="Comm Key / Password",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=p["text_secondary"],
        ).grid(row=7, column=0, sticky="w", padx=16, pady=6)

        pwd_row = ctk.CTkFrame(card, fg_color="transparent")
        pwd_row.grid(row=7, column=1, sticky="ew", padx=(4, 16), pady=6)
        pwd_row.grid_columnconfigure(0, weight=1)

        pwd_placeholder = (
            "Leave blank to keep saved key" if machine else "0 (default)"
        )
        self.pwd_ent = ctk.CTkEntry(
            pwd_row,
            placeholder_text=pwd_placeholder,
            show="•",
            fg_color=p["bg_input"],
            border_color=p["border"],
            text_color=p["text_primary"],
        )
        self.pwd_ent.grid(row=0, column=0, sticky="ew", padx=(0, 6))

        self._show_pwd_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            pwd_row,
            text="Show",
            variable=self._show_pwd_var,
            width=56,
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=p["text_secondary"],
            command=lambda: self.pwd_ent.configure(
                show="" if self._show_pwd_var.get() else "•"
            ),
        ).grid(row=0, column=1, sticky="e")

        if machine:
            key_hint = machine.get("password_display", "Protected")
            ctk.CTkLabel(
                card,
                text=f"Saved key status: {key_hint}  (type 0 to reset to default)",
                font=ctk.CTkFont(family="Segoe UI", size=10),
                text_color=p["text_muted"],
                anchor="w",
            ).grid(row=8, column=1, sticky="w", padx=(4, 16), pady=(0, 4))

        # Connection Type & DHCP
        ctk.CTkLabel(
            card,
            text="Connection Type",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=p["text_secondary"],
        ).grid(row=9, column=0, sticky="w", padx=16, pady=6)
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
        ).grid(row=9, column=1, sticky="w", padx=(4, 16), pady=6)

        ctk.CTkLabel(
            card,
            text="DHCP",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=p["text_secondary"],
        ).grid(row=10, column=0, sticky="w", padx=16, pady=6)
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
        ).grid(row=10, column=1, sticky="w", padx=(4, 16), pady=6)

        self.feedback_label = ctk.CTkLabel(
            card,
            text="Credentials are encrypted at rest with Windows DPAPI.",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=p["text_muted"],
            wraplength=470,
            justify="left",
            anchor="w",
        )
        self.feedback_label.grid(
            row=11, column=0, columnspan=2, sticky="ew", padx=16, pady=(8, 6)
        )

        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.grid(row=12, column=0, columnspan=2, sticky="ew", padx=16, pady=(8, 14))

        self.btn_test = ctk.CTkButton(
            btn_row,
            text="Test Connection",
            width=135,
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
            text="Save Device",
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

    def _effective_password_input(self) -> str | None:
        raw = self.pwd_ent.get().strip()
        if not raw:
            # On edit, blank means keep existing stored password; on add, default "0"
            return None if self.machine else "0"
        return raw

    def _test_conn(self) -> None:
        if self._testing:
            return
        self._testing = True
        self.btn_test.configure(state="disabled")
        self.feedback_label.configure(
            text="Testing TCP/IP connection to device...",
            text_color=self.palette["text_secondary"],
        )
        ip = self.ip_ent.get().strip()
        port = self.port_ent.get().strip()
        pwd = self._effective_password_input()
        mid = int(self.machine["id"]) if self.machine else None

        run_async(
            self,
            lambda: self.machine_service.test_connection_params(
                ip, port, pwd, machine_id=mid
            ),
            lambda res: (
                setattr(self, "_testing", False),
                self.btn_test.configure(state="normal"),
                self.feedback_label.configure(
                    text=res.message,
                    text_color=self.palette["status_success"]
                    if res.success
                    else self.palette["status_error"],
                ),
            ),
            lambda err: (
                setattr(self, "_testing", False),
                self.btn_test.configure(state="normal"),
                self.feedback_label.configure(
                    text=str(err), text_color=self.palette["status_error"]
                ),
            ),
        )

    def _save(self) -> None:
        try:
            dhcp = self.dhcp_var.get() == "Enabled"
            pwd = self._effective_password_input()
            if self.machine:
                self.machine_service.update_machine(
                    machine_id=int(self.machine["id"]),
                    machine_name=self.name_ent.get(),
                    location=self.location_ent.get(),
                    college_name=self.college_ent.get(),
                    ip_address=self.ip_ent.get(),
                    port=self.port_ent.get(),
                    model=self.model_ent.get(),
                    subnet_mask=self.mask_ent.get(),
                    dhcp_enabled=dhcp,
                    connection_type=self.conn_type_var.get(),
                    communication_password=pwd,
                )
            else:
                self.machine_service.add_machine(
                    machine_name=self.name_ent.get(),
                    location=self.location_ent.get(),
                    college_name=self.college_ent.get(),
                    ip_address=self.ip_ent.get(),
                    port=self.port_ent.get(),
                    model=self.model_ent.get(),
                    subnet_mask=self.mask_ent.get(),
                    dhcp_enabled=dhcp,
                    connection_type=self.conn_type_var.get(),
                    communication_password=pwd or "0",
                )
            self.on_saved()
            self.destroy()
        except Exception as exc:
            self.feedback_label.configure(
                text=str(exc), text_color=self.palette["status_error"]
            )


class MachinesView(ctk.CTkFrame):
    """Multi-Machine Device Management page supporting 2–5+ eSSL X990 devices."""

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
        self._busy_machines: set[int] = set()
        self._batch_busy = False

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        self._build_summary_strip()
        self._build_toolbar()
        self._build_table()
        self._build_detail_bar()

    def _build_summary_strip(self) -> None:
        strip = ctk.CTkFrame(self, fg_color="transparent")
        strip.grid(row=0, column=0, sticky="ew", padx=20, pady=(14, 6))
        for col in range(4):
            strip.grid_columnconfigure(col, weight=1, uniform="dev_kpi")

        self.card_total = StatCard(
            strip,
            "Configured Devices",
            "0",
            "Supports 2–5+ eSSL X990 units",
            accent_color=self.p["accent_secondary"],
            palette=self.p,
        )
        self.card_total.grid(row=0, column=0, sticky="nsew", padx=(0, 6))

        self.card_online = StatCard(
            strip,
            "Online",
            "0",
            "Verified TCP/IP response",
            accent_color=self.p["status_success"],
            palette=self.p,
        )
        self.card_online.grid(row=0, column=1, sticky="nsew", padx=6)

        self.card_offline = StatCard(
            strip,
            "Offline",
            "0",
            "Disconnected or unreachable",
            accent_color=self.p["text_muted"],
            palette=self.p,
        )
        self.card_offline.grid(row=0, column=2, sticky="nsew", padx=6)

        self.card_errors = StatCard(
            strip,
            "Errors / Busy",
            "0",
            "Timeout, auth, or active op",
            accent_color=self.p["status_warning"],
            palette=self.p,
        )
        self.card_errors.grid(row=0, column=3, sticky="nsew", padx=(6, 0))

    def _build_toolbar(self) -> None:
        bar = ctk.CTkFrame(
            self,
            fg_color=self.p["bg_card"],
            corner_radius=12,
            border_width=1,
            border_color=self.p["border"],
        )
        bar.grid(row=1, column=0, sticky="ew", padx=20, pady=(4, 10))

        left = ctk.CTkFrame(bar, fg_color="transparent")
        left.pack(side="left", padx=12, pady=9)

        ctk.CTkButton(
            left,
            text="+ Add Device",
            width=112,
            fg_color=self.p["accent_primary"],
            hover_color=self.p["accent_primary_hover"],
            text_color=self.p["text_on_accent"],
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self._add_machine,
        ).pack(side="left", padx=3)

        ctk.CTkButton(
            left,
            text="Edit",
            width=70,
            fg_color=self.p["bg_input"],
            hover_color=self.p["bg_hover"],
            border_width=1,
            border_color=self.p["border"],
            text_color=self.p["text_primary"],
            command=self._edit_selected,
        ).pack(side="left", padx=3)

        ctk.CTkButton(
            left,
            text="Delete",
            width=70,
            fg_color=self.p["bg_input"],
            hover_color="#FEE2E2",
            border_width=1,
            border_color=self.p["border"],
            text_color=self.p["status_error"],
            command=self._delete_selected,
        ).pack(side="left", padx=3)

        right = ctk.CTkFrame(bar, fg_color="transparent")
        right.pack(side="right", padx=12, pady=9)

        self.btn_check_all = ctk.CTkButton(
            right,
            text="Check All",
            width=88,
            fg_color=self.p["bg_input"],
            hover_color=self.p["bg_hover"],
            border_width=1,
            border_color=self.p["border"],
            text_color=self.p["accent_secondary"],
            command=self._check_all_status,
        )
        self.btn_check_all.pack(side="left", padx=3)

        self.btn_test = ctk.CTkButton(
            right,
            text="Test Connection",
            width=120,
            fg_color=self.p["bg_input"],
            hover_color=self.p["bg_hover"],
            border_width=1,
            border_color=self.p["border"],
            text_color=self.p["text_primary"],
            command=self._test_selected,
        )
        self.btn_test.pack(side="left", padx=3)

        self.btn_connect = ctk.CTkButton(
            right,
            text="Connect",
            width=86,
            fg_color=self.p["bg_input"],
            hover_color=self.p["bg_hover"],
            border_width=1,
            border_color=self.p["accent_primary"],
            text_color=self.p["accent_primary"],
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self._connect_selected,
        )
        self.btn_connect.pack(side="left", padx=3)

        self.btn_disconnect = ctk.CTkButton(
            right,
            text="Disconnect",
            width=96,
            fg_color=self.p["bg_input"],
            hover_color=self.p["bg_hover"],
            border_width=1,
            border_color=self.p["border"],
            text_color=self.p["text_primary"],
            command=self._disconnect_selected,
        )
        self.btn_disconnect.pack(side="left", padx=3)

        self.btn_sync = ctk.CTkButton(
            right,
            text="Synchronize",
            width=102,
            fg_color=self.p["accent_secondary"],
            hover_color=self.p["accent_secondary_hover"],
            text_color=self.p["text_on_accent"],
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self._sync_selected,
        )
        self.btn_sync.pack(side="left", padx=3)

        self.btn_sync_all = ctk.CTkButton(
            right,
            text="Sync All",
            width=84,
            fg_color=self.p["bg_input"],
            hover_color=self.p["bg_hover"],
            border_width=1,
            border_color=self.p["border"],
            text_color=self.p["text_primary"],
            command=self._sync_all,
        )
        self.btn_sync_all.pack(side="left", padx=3)

    def _build_table(self) -> None:
        self.table = DataTable(
            self,
            columns=[
                ("id", "ID", 48),
                ("machine_name", "Device Name", 160),
                ("location", "Location", 140),
                ("college_name", "College", 130),
                ("model", "Model", 95),
                ("ip_address", "IP Address", 118),
                ("port", "Port", 58),
                ("status", "Status", 145),
                ("firmware", "Firmware / SN", 150),
                ("last_checked", "Last Checked", 138),
                ("last_sync", "Last Sync", 138),
            ],
            palette=self.p,
            on_select=self._on_row_select,
            on_double_click=lambda _r: self._edit_selected(),
        )
        self.table.grid(row=2, column=0, sticky="nsew", padx=20, pady=(0, 8))

    def _build_detail_bar(self) -> None:
        bar = ctk.CTkFrame(
            self,
            fg_color=self.p["bg_card"],
            corner_radius=10,
            border_width=1,
            border_color=self.p["border"],
        )
        bar.grid(row=3, column=0, sticky="ew", padx=20, pady=(0, 14))
        self.detail_label = ctk.CTkLabel(
            bar,
            text="Select a device to inspect location, firmware, serial number, connection status, and diagnostics.",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=self.p["text_secondary"],
            anchor="w",
            wraplength=980,
            justify="left",
        )
        self.detail_label.pack(fill="x", padx=14, pady=10)

    def _notify(self, msg: str, is_error: bool = False) -> None:
        if self.on_status_change:
            self.on_status_change(msg, is_error)

    def _update_button_states(self, selected: dict[str, Any] | None = None) -> None:
        if selected is None:
            selected = self.table.get_selected_payload()
        sel_id = int(selected["id"]) if selected else None
        sel_busy = bool(sel_id is not None and (sel_id in self._busy_machines or self.machine_service.is_device_busy(sel_id)))
        any_batch = self._batch_busy

        self.btn_check_all.configure(state="disabled" if any_batch else "normal")
        self.btn_sync_all.configure(state="disabled" if any_batch else "normal")

        device_state = "disabled" if (sel_busy or any_batch) else "normal"
        self.btn_test.configure(state=device_state)
        self.btn_connect.configure(state=device_state)
        self.btn_disconnect.configure(state=device_state)
        self.btn_sync.configure(state=device_state)

    def _selected_machine(self) -> dict[str, Any] | None:
        row = self.table.get_selected_payload()
        if not row:
            self._notify("Please select a device from the table first.", True)
        return row

    def _on_row_select(self, row: dict[str, Any] | None) -> None:
        self._update_button_states(row)
        if not row:
            return
        fw = row.get("firmware_version") or "N/A"
        sn = row.get("serial_number") or "N/A"
        loc = row.get("location") or "Not set"
        status_txt = format_device_status_badge(
            row.get("connection_status", "Disconnected"),
            row.get("active_operation"),
        )
        key_state = row.get("password_display", "Protected")
        parts = [
            f"{row['machine_name']} ({row['ip_address']}:{row['port']})",
            f"Location: {loc}",
            f"Status: {status_txt}",
            f"FW: {fw}",
            f"SN: {sn}",
            f"Key: {key_state}",
        ]
        if row.get("last_error"):
            parts.append(f"Last Error: {row['last_error']}")
        self.detail_label.configure(
            text="  |  ".join(parts),
            text_color=self.p["status_error"]
            if row.get("connection_status") == "Error"
            else self.p["text_secondary"],
        )

    def _add_machine(self) -> None:
        MachineFormModal(
            self,
            self.machine_service,
            self.p,
            on_saved=lambda: (
                self._notify("Device added successfully.", False),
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
            "Delete Device",
            f"Delete '{row['machine_name']}' ({row['ip_address']}:{row['port']})?\n\n"
            "Warning: Attendance records belonging to this device will also be removed.",
            parent=self,
        ):
            return
        try:
            self.machine_service.delete_machine(int(row["id"]))
            self._notify(f"Deleted device '{row['machine_name']}'.", False)
            self.refresh()
        except DeviceBusyError as exc:
            self._notify(str(exc), True)
        except Exception as exc:
            self._notify(f"Delete failed: {exc}", True)

    def _run_device_action(
        self,
        row: dict[str, Any],
        pending_msg: str,
        worker: Callable[[int], Any],
        on_result: Callable[[Any], None],
    ) -> None:
        mid = int(row["id"])
        if mid in self._busy_machines or self._batch_busy:
            self._notify(
                f"'{row['machine_name']}' is already busy. Please wait.", True
            )
            return
        self._busy_machines.add(mid)
        self._update_button_states(row)
        self._notify(pending_msg, False)

        def _done(res: Any) -> None:
            self._busy_machines.discard(mid)
            on_result(res)
            self.refresh()

        def _err(exc: Exception) -> None:
            self._busy_machines.discard(mid)
            self._notify(str(exc), True)
            self.refresh()

        run_async(self, lambda: worker(mid), _done, _err)

    def _test_selected(self) -> None:
        row = self._selected_machine()
        if not row:
            return
        self._run_device_action(
            row,
            f"Testing connection to {row['machine_name']} ({row['ip_address']}:{row['port']})...",
            self.machine_service.test_machine_connection,
            lambda res: self._notify(res.message, not res.success),
        )

    def _connect_selected(self) -> None:
        row = self._selected_machine()
        if not row:
            return
        self._run_device_action(
            row,
            f"Connecting to {row['machine_name']} ({row['ip_address']}:{row['port']})...",
            self.machine_service.connect_machine,
            lambda res: self._notify(res.message, not res.success),
        )

    def _disconnect_selected(self) -> None:
        row = self._selected_machine()
        if not row:
            return
        res = self.machine_service.disconnect_machine(int(row["id"]))
        self._notify(res.message, not res.success)
        self.refresh()

    def _sync_selected(self) -> None:
        row = self._selected_machine()
        if not row:
            return
        self._run_device_action(
            row,
            f"Synchronizing attendance from {row['machine_name']}...",
            self.sync_service.sync_machine,
            lambda res: self._notify(res.message, not res.success),
        )

    def _check_all_status(self) -> None:
        if self._batch_busy:
            return
        self._batch_busy = True
        self._update_button_states()
        self._notify("Checking online/offline status across all configured devices...", False)

        def _done(results: list[dict[str, Any]]) -> None:
            self._batch_busy = False
            online = sum(1 for item in results if item["result"].success)
            self._notify(
                f"Status check complete: {online}/{len(results)} device(s) online.",
                online == 0 and len(results) > 0,
            )
            self.refresh()

        def _err(exc: Exception) -> None:
            self._batch_busy = False
            self._notify(str(exc), True)
            self.refresh()

        run_async(self, self.machine_service.check_all_machines_status, _done, _err)

    def _sync_all(self) -> None:
        if self._batch_busy:
            return
        self._batch_busy = True
        self._update_button_states()
        self._notify("Synchronizing all configured devices...", False)

        def _done(results: list[Any]) -> None:
            self._batch_busy = False
            ok = sum(1 for r in results if r.success)
            inserted = sum(r.inserted_count for r in results)
            self._notify(
                f"Sync All complete: {ok}/{len(results)} succeeded, {inserted} new record(s).",
                ok == 0 and len(results) > 0,
            )
            self.refresh()

        def _err(exc: Exception) -> None:
            self._batch_busy = False
            self._notify(str(exc), True)
            self.refresh()

        run_async(self, self.sync_service.sync_all_machines, _done, _err)

    def refresh(self) -> None:
        selected_prev = self.table.get_selected_payload()
        prev_id = int(selected_prev["id"]) if selected_prev else None

        machines = self.machine_service.list_machines()
        summary = self.machine_service.get_device_summary()

        self.card_total.set_value(summary["total"])
        self.card_online.set_value(
            summary["online"],
            f"{summary['connected']} live session(s)",
        )
        self.card_offline.set_value(summary["offline"])
        self.card_errors.set_value(
            summary["errors"] + len(self._busy_machines),
            f"{summary['errors']} error(s), {len(self._busy_machines)} busy",
        )

        def _fmt_fw_sn(m: dict[str, Any]) -> str:
            fw = m.get("firmware_version") or ""
            sn = m.get("serial_number") or ""
            if fw and sn:
                return f"{fw} / {sn}"
            return fw or sn or "--"

        self.table.set_rows(
            machines,
            lambda m: (
                [
                    m["id"],
                    m["machine_name"],
                    m.get("location") or "--",
                    m.get("college_name") or "--",
                    m["model"],
                    m["ip_address"],
                    m["port"],
                    format_device_status_badge(
                        m["connection_status"],
                        m.get("active_operation"),
                    ),
                    _fmt_fw_sn(m),
                    m.get("last_checked_at") or "Never",
                    m["last_sync"] or "Never",
                ],
                ("success",)
                if is_online_status(m["connection_status"])
                else ("error",)
                if m["connection_status"] == "Error"
                else ("warn",)
                if m.get("active_operation")
                else (),
            ),
        )

        if prev_id is not None:
            for iid, payload in self.table._row_payloads.items():
                if int(payload["id"]) == prev_id:
                    self.table.tree.selection_set(iid)
                    self._on_row_select(payload)
                    break
        self._update_button_states()
