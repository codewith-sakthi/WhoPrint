"""Reusable CustomTkinter UI components, styled Treeview table, and modals."""

from __future__ import annotations

import threading
import tkinter as tk
from tkinter import ttk
from typing import Any, Callable

import customtkinter as ctk

from config.settings import THEME_DARK, THEME_LIGHT


def get_palette(theme_name: str = "Light") -> dict[str, str]:
    """Return color palette dictionary for the requested theme (defaults to Light)."""
    if str(theme_name).strip().lower() == "dark":
        return THEME_DARK
    return THEME_LIGHT


def run_async(
    widget: tk.Misc,
    worker: Callable[[], Any],
    on_success: Callable[[Any], None] | None = None,
    on_error: Callable[[Exception], None] | None = None,
) -> None:
    """Execute blocking work in a daemon thread and dispatch callbacks on the UI thread."""

    def _target() -> None:
        try:
            result = worker()
        except Exception as exc:
            if on_error:
                try:
                    widget.after(0, lambda e=exc: on_error(e))
                except tk.TclError:
                    pass
            return
        if on_success:
            try:
                widget.after(0, lambda res=result: on_success(res))
            except tk.TclError:
                pass

    threading.Thread(target=_target, daemon=True).start()


class StatCard(ctk.CTkFrame):
    """Dashboard KPI statistic card."""

    def __init__(
        self,
        master: Any,
        title: str,
        value: str = "0",
        subtitle: str = "",
        accent_color: str = "#22C7A5",
        palette: dict[str, str] | None = None,
    ) -> None:
        p = palette or THEME_DARK
        super().__init__(
            master,
            fg_color=p["bg_card"],
            corner_radius=12,
            border_width=1,
            border_color=p["border"],
        )
        self._palette = p

        self.grid_columnconfigure(0, weight=1)

        accent_bar = ctk.CTkFrame(
            self, height=3, fg_color=accent_color, corner_radius=2
        )
        accent_bar.grid(row=0, column=0, sticky="ew", padx=14, pady=(12, 8))

        self.title_label = ctk.CTkLabel(
            self,
            text=title,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=p["text_secondary"],
            anchor="w",
        )
        self.title_label.grid(row=1, column=0, sticky="ew", padx=16)

        self.value_label = ctk.CTkLabel(
            self,
            text=value,
            font=ctk.CTkFont(family="Segoe UI", size=28, weight="bold"),
            text_color=p["text_primary"],
            anchor="w",
        )
        self.value_label.grid(row=2, column=0, sticky="ew", padx=16, pady=(4, 2))

        self.subtitle_label = ctk.CTkLabel(
            self,
            text=subtitle,
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=p["text_muted"],
            anchor="w",
        )
        self.subtitle_label.grid(row=3, column=0, sticky="ew", padx=16, pady=(0, 14))

    def set_value(self, value: str | int, subtitle: str | None = None) -> None:
        self.value_label.configure(text=str(value))
        if subtitle is not None:
            self.subtitle_label.configure(text=subtitle)


class DataTable(ctk.CTkFrame):
    """High-performance themed Treeview table inside a CustomTkinter card."""

    def __init__(
        self,
        master: Any,
        columns: list[tuple[str, str, int]],
        palette: dict[str, str] | None = None,
        on_double_click: Callable[[dict[str, Any]], None] | None = None,
        on_select: Callable[[dict[str, Any] | None], None] | None = None,
        height: int = 14,
    ) -> None:
        p = palette or THEME_DARK
        super().__init__(
            master,
            fg_color=p["bg_card"],
            corner_radius=12,
            border_width=1,
            border_color=p["border"],
        )
        self._palette = p
        self._columns = columns
        self._on_double_click = on_double_click
        self._on_select = on_select
        self._row_payloads: dict[str, dict[str, Any]] = {}

        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

        style_name = f"WhoPrint{id(self)}.Treeview"
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        style.configure(
            style_name,
            background=p["bg_card"],
            foreground=p["text_primary"],
            fieldbackground=p["bg_card"],
            borderwidth=0,
            rowheight=32,
            font=("Segoe UI", 10),
        )
        style.map(
            style_name,
            background=[("selected", p["bg_hover"])],
            foreground=[("selected", p["accent_primary"])],
        )
        style.configure(
            f"{style_name}.Heading",
            background=p["bg_table_header"],
            foreground=p["text_secondary"],
            relief="flat",
            borderwidth=0,
            font=("Segoe UI", 10, "bold"),
            padding=(8, 7),
        )
        style.map(
            f"{style_name}.Heading",
            background=[("active", p["bg_hover"])],
        )

        col_ids = [c[0] for c in columns]
        self.tree = ttk.Treeview(
            self,
            columns=col_ids,
            show="headings",
            style=style_name,
            selectmode="browse",
            height=height,
        )

        for col_id, heading, width in columns:
            self.tree.heading(col_id, text=heading, anchor="w")
            self.tree.column(col_id, width=width, minwidth=max(60, width // 2), anchor="w")

        self.tree.tag_configure("odd", background=p["bg_table_row_alt"])
        self.tree.tag_configure("even", background=p["bg_card"])
        self.tree.tag_configure("warn", foreground=p["status_warning"])
        self.tree.tag_configure("success", foreground=p["status_success"])
        self.tree.tag_configure("error", foreground=p["status_error"])

        y_scroll = ctk.CTkScrollbar(self, orientation="vertical", command=self.tree.yview)
        x_scroll = ctk.CTkScrollbar(self, orientation="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=y_scroll.set, xscrollcommand=x_scroll.set)

        self.tree.grid(row=0, column=0, sticky="nsew", padx=(8, 0), pady=(8, 0))
        y_scroll.grid(row=0, column=1, sticky="ns", padx=(2, 6), pady=(8, 0))
        x_scroll.grid(row=1, column=0, sticky="ew", padx=(8, 0), pady=(2, 6))

        self.tree.bind("<Double-1>", self._handle_double_click)
        self.tree.bind("<<TreeviewSelect>>", self._handle_select)

    def _handle_double_click(self, _event: Any) -> None:
        if self._on_double_click:
            item = self.get_selected_payload()
            if item is not None:
                self._on_double_click(item)

    def _handle_select(self, _event: Any) -> None:
        if self._on_select:
            self._on_select(self.get_selected_payload())

    def set_rows(
        self,
        rows: list[dict[str, Any]],
        row_formatter: Callable[[dict[str, Any]], tuple[list[Any], tuple[str, ...]]],
    ) -> None:
        """Populate table rows using a formatter returning (values, extra_tags)."""
        for iid in self.tree.get_children():
            self.tree.delete(iid)
        self._row_payloads.clear()

        for idx, row in enumerate(rows):
            values, extra_tags = row_formatter(row)
            zebra = "even" if idx % 2 == 0 else "odd"
            tags = (zebra, *extra_tags)
            iid = self.tree.insert("", "end", values=values, tags=tags)
            self._row_payloads[iid] = row

    def get_selected_payload(self) -> dict[str, Any] | None:
        sel = self.tree.selection()
        if not sel:
            return None
        return self._row_payloads.get(sel[0])


class BaseModal(ctk.CTkToplevel):
    """Centered modal dialog window."""

    def __init__(
        self,
        master: Any,
        title: str,
        width: int = 500,
        height: int = 520,
        palette: dict[str, str] | None = None,
    ) -> None:
        super().__init__(master)
        self.palette = palette or THEME_DARK
        self.title(title)
        self.configure(fg_color=self.palette["bg_primary"])
        self.resizable(False, False)
        self.transient(master.winfo_toplevel())
        self.grab_set()

        # Center relative to parent
        self.update_idletasks()
        parent = master.winfo_toplevel()
        px = parent.winfo_rootx()
        py = parent.winfo_rooty()
        pw = parent.winfo_width()
        ph = parent.winfo_height()
        x = max(40, px + (pw - width) // 2)
        y = max(40, py + (ph - height) // 2)
        self.geometry(f"{width}x{height}+{x}+{y}")
        self.bind("<Escape>", lambda _e: self.destroy())


class RawPunchesModal(BaseModal):
    """Modal dialog inspecting raw device timestamps and status/punch codes."""

    def __init__(
        self,
        master: Any,
        student_id: str,
        student_name: str,
        punch_date: str,
        raw_punches: list[dict[str, Any]],
        describe_punch_fn: Callable[[int | None], str],
        describe_status_fn: Callable[[int | None], str],
        palette: dict[str, str] | None = None,
    ) -> None:
        super().__init__(
            master,
            title=f"Raw Punches — {student_id} ({punch_date})",
            width=760,
            height=460,
            palette=palette,
        )
        p = self.palette
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        header = ctk.CTkFrame(self, fg_color=p["bg_card"], corner_radius=10)
        header.grid(row=0, column=0, sticky="ew", padx=16, pady=(16, 8))
        ctk.CTkLabel(
            header,
            text=f"Student: {student_name} (ID: {student_id})  |  Date: {punch_date}",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            text_color=p["text_primary"],
        ).pack(anchor="w", padx=14, pady=(10, 2))
        ctk.CTkLabel(
            header,
            text=f"Total raw device punches recorded: {len(raw_punches)}",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=p["text_secondary"],
        ).pack(anchor="w", padx=14, pady=(0, 10))

        table = DataTable(
            self,
            columns=[
                ("timestamp", "Punch Timestamp", 170),
                ("machine", "Machine", 170),
                ("punch_status", "Stored Label", 100),
                ("raw_punch", "Device Punch Code", 140),
                ("raw_status", "Verify Mode", 120),
            ],
            palette=p,
            height=10,
        )
        table.grid(row=1, column=0, sticky="nsew", padx=16, pady=6)
        table.set_rows(
            raw_punches,
            lambda r: (
                [
                    r.get("punch_datetime", ""),
                    r.get("machine_name", ""),
                    r.get("punch_status", ""),
                    describe_punch_fn(r.get("raw_punch")),
                    describe_status_fn(r.get("raw_status")),
                ],
                (),
            ),
        )

        btn_row = ctk.CTkFrame(self, fg_color="transparent")
        btn_row.grid(row=2, column=0, sticky="e", padx=16, pady=(6, 16))
        ctk.CTkButton(
            btn_row,
            text="Close",
            width=100,
            fg_color=p["accent_primary"],
            hover_color=p["accent_primary_hover"],
            text_color=p["text_on_accent"],
            command=self.destroy,
        ).pack()


def format_device_status_badge(status: str, active_operation: str | None = None) -> str:
    """Format a concise Online/Offline status label with indicator symbol."""
    if active_operation:
        return f"⟳ Busy ({active_operation})"
    st = (status or "Disconnected").strip()
    if st == "Connected":
        return "● Online (Connected)"
    if st == "Reachable":
        return "◐ Online (Reachable)"
    if st == "Error":
        return "✕ Offline (Error)"
    return "○ Offline"


def build_machine_option_list(machines: list[dict[str, Any]]) -> tuple[list[str], dict[str, int | None]]:
    """Build dropdown display labels and mapping to machine_id (None = All Machines)."""
    labels = ["All Machines"]
    mapping: dict[str, int | None] = {"All Machines": None}
    for m in machines:
        st = m.get("connection_status")
        if st == "Connected":
            status_icon = "●"
        elif st == "Reachable":
            status_icon = "◐"
        elif st == "Error":
            status_icon = "✕"
        else:
            status_icon = "○"
        label = f"{status_icon} {m['machine_name']} ({m['ip_address']})"
        labels.append(label)
        mapping[label] = int(m["id"])
    return labels, mapping
