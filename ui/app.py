"""Main CustomTkinter application window, sidebar navigation, theme toggle, and auto-sync."""

from __future__ import annotations

import tkinter as tk
from typing import Any

import customtkinter as ctk
from PIL import Image

from config.settings import APP_NAME, APP_TITLE, get_resource_path
from database.db_manager import DatabaseManager
from services.attendance_service import AttendanceService
from services.export_service import ExportService
from services.machine_service import MachineService
from services.student_service import StudentService
from services.sync_service import SyncService
from ui.attendance import AttendanceView
from ui.components import get_palette, run_async
from ui.dashboard import DashboardView
from ui.machines import MachinesView
from ui.reports import ReportsView
from ui.settings import SettingsView
from ui.students import StudentsView
from utils.logger import get_logger

logger = get_logger("app")

NAV_ITEMS = [
    ("dashboard", "Dashboard"),
    ("attendance", "Attendance Records"),
    ("machines", "Machine Management"),
    ("students", "Students"),
    ("reports", "Reports"),
    ("settings", "Settings"),
]


class WhoPrintApp(ctk.CTk):
    """Root desktop window hosting WhoPrint navigation, theme toggle, and views."""

    def __init__(self, db: DatabaseManager | None = None) -> None:
        super().__init__()
        self.db = db or DatabaseManager()
        self.machine_service = MachineService(self.db)
        self.student_service = StudentService(self.db)
        self.attendance_service = AttendanceService(self.db)
        self.sync_service = SyncService(self.db, self.machine_service)
        self.export_service = ExportService()

        # Always start with saved preference, defaulting to Light (white background)
        self._theme_name = self.db.get_setting("theme_preference", "Light") or "Light"
        self.palette = get_palette(self._theme_name)
        ctk.set_appearance_mode("Dark" if self._theme_name == "Dark" else "Light")

        self.title(APP_TITLE)
        self.geometry("1280x780")
        self.minsize(1040, 660)
        self._apply_window_icon()

        self._active_page = "dashboard"
        self._nav_buttons: dict[str, ctk.CTkButton] = {}
        self._views: dict[str, Any] = {}
        self._logo_ctk_image: ctk.CTkImage | None = None
        self._auto_sync_after_id: str | None = None
        self._auto_sync_running = False

        self._build_shell()
        self.show_page("dashboard")
        self.reload_auto_sync()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _apply_window_icon(self) -> None:
        ico_path = get_resource_path("assets/logo.ico")
        png_path = get_resource_path("assets/logo.png")
        try:
            if ico_path.exists():
                self.iconbitmap(default=str(ico_path))
        except Exception as exc:
            logger.debug("iconbitmap skipped: %s", exc)
        try:
            if png_path.exists():
                self._tk_icon = tk.PhotoImage(file=str(png_path))
                self.iconphoto(True, self._tk_icon)
        except Exception as exc:
            logger.debug("iconphoto skipped: %s", exc)

    def _load_sidebar_logo(self) -> ctk.CTkImage | None:
        if self._logo_ctk_image is not None:
            return self._logo_ctk_image
        small_path = get_resource_path("assets/logo_small.png")
        if not small_path.exists():
            small_path = get_resource_path("assets/logo.png")
        if small_path.exists():
            img = Image.open(small_path)
            self._logo_ctk_image = ctk.CTkImage(
                light_image=img, dark_image=img, size=(38, 38)
            )
        return self._logo_ctk_image

    def _build_shell(self) -> None:
        for child in self.winfo_children():
            child.destroy()

        p = self.palette
        self.configure(fg_color=p["bg_primary"])

        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=1)

        # Sidebar (Dark Navy for clean contrast)
        self.sidebar = ctk.CTkFrame(
            self, width=230, corner_radius=0, fg_color=p["bg_sidebar"]
        )
        self.sidebar.grid(row=0, column=0, sticky="ns")
        self.sidebar.grid_propagate(False)
        self.sidebar.grid_rowconfigure(8, weight=1)

        brand = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        brand.grid(row=0, column=0, sticky="ew", padx=16, pady=(20, 22))
        logo_img = self._load_sidebar_logo()
        if logo_img is not None:
            ctk.CTkLabel(brand, image=logo_img, text="").pack(side="left", padx=(0, 10))

        title_box = ctk.CTkFrame(brand, fg_color="transparent")
        title_box.pack(side="left", fill="x")
        ctk.CTkLabel(
            title_box,
            text=APP_NAME,
            font=ctk.CTkFont(family="Segoe UI", size=19, weight="bold"),
            text_color="#F8FAFC",
            anchor="w",
        ).pack(anchor="w")
        ctk.CTkLabel(
            title_box,
            text="Biometric Attendance",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color="#94A3B8",
            anchor="w",
        ).pack(anchor="w")

        self._nav_buttons.clear()
        for idx, (key, label) in enumerate(NAV_ITEMS, start=1):
            btn = ctk.CTkButton(
                self.sidebar,
                text=f"  {label}",
                height=42,
                corner_radius=8,
                anchor="w",
                font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
                fg_color="transparent",
                hover_color="#1E2F4A",
                text_color="#CBD5E1",
                command=lambda k=key: self.show_page(k),
            )
            btn.grid(row=idx, column=0, sticky="ew", padx=12, pady=4)
            self._nav_buttons[key] = btn

        # Bottom sidebar device badge
        footer_card = ctk.CTkFrame(
            self.sidebar, fg_color="#172438", corner_radius=10
        )
        footer_card.grid(row=9, column=0, sticky="ew", padx=14, pady=18)
        self.sidebar_status_label = ctk.CTkLabel(
            footer_card,
            text="Devices: 0 connected",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color="#22C7A5",
            anchor="w",
        )
        self.sidebar_status_label.pack(fill="x", padx=12, pady=(10, 2))
        ctk.CTkLabel(
            footer_card,
            text="eSSL / ZKTeco TCP 4370",
            font=ctk.CTkFont(family="Segoe UI", size=10),
            text_color="#94A3B8",
            anchor="w",
        ).pack(fill="x", padx=12, pady=(0, 10))

        # Main workspace container
        main_area = ctk.CTkFrame(self, fg_color=p["bg_primary"], corner_radius=0)
        main_area.grid(row=0, column=1, sticky="nsew")
        main_area.grid_rowconfigure(1, weight=1)
        main_area.grid_columnconfigure(0, weight=1)

        # Top header bar with right-corner Light/Dark toggle
        header = ctk.CTkFrame(
            main_area,
            height=58,
            corner_radius=0,
            fg_color=p["bg_card"],
            border_width=1,
            border_color=p["border"],
        )
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(0, weight=1)

        self.page_title_label = ctk.CTkLabel(
            header,
            text="Dashboard",
            font=ctk.CTkFont(family="Segoe UI", size=18, weight="bold"),
            text_color=p["text_primary"],
            anchor="w",
        )
        self.page_title_label.grid(row=0, column=0, sticky="w", padx=22, pady=14)

        self.status_banner = ctk.CTkLabel(
            header,
            text="Ready",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=p["text_secondary"],
            anchor="e",
        )
        self.status_banner.grid(row=0, column=1, sticky="e", padx=(8, 12), pady=14)

        toggle_label = (
            "Light Theme" if self._theme_name == "Dark" else "Dark Theme"
        )
        self.theme_toggle_btn = ctk.CTkButton(
            header,
            text=toggle_label,
            width=112,
            height=32,
            corner_radius=8,
            fg_color=p["bg_input"],
            hover_color=p["bg_hover"],
            border_width=1,
            border_color=p["border"],
            text_color=p["text_primary"],
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self.toggle_theme,
        )
        self.theme_toggle_btn.grid(row=0, column=2, sticky="e", padx=(0, 18), pady=13)

        # Content stack
        self.content_frame = ctk.CTkFrame(
            main_area, fg_color=p["bg_primary"], corner_radius=0
        )
        self.content_frame.grid(row=1, column=0, sticky="nsew")
        self.content_frame.grid_rowconfigure(0, weight=1)
        self.content_frame.grid_columnconfigure(0, weight=1)

        self._views = {
            "dashboard": DashboardView(
                self.content_frame,
                p,
                self.machine_service,
                self.attendance_service,
                self.sync_service,
                on_navigate=self.show_page,
                on_status_change=self.set_status,
            ),
            "attendance": AttendanceView(
                self.content_frame,
                p,
                self.db,
                self.machine_service,
                self.attendance_service,
                self.student_service,
                self.sync_service,
                on_status_change=self.set_status,
            ),
            "machines": MachinesView(
                self.content_frame,
                p,
                self.machine_service,
                self.sync_service,
                on_status_change=self.set_status,
            ),
            "students": StudentsView(
                self.content_frame,
                p,
                self.student_service,
                on_status_change=self.set_status,
            ),
            "reports": ReportsView(
                self.content_frame,
                p,
                self.db,
                self.machine_service,
                self.attendance_service,
                self.export_service,
                on_status_change=self.set_status,
            ),
            "settings": SettingsView(
                self.content_frame,
                p,
                self.db,
                self.machine_service,
                self.student_service,
                self.attendance_service,
                self.sync_service,
                self.export_service,
                on_theme_changed=self._on_theme_changed,
                on_status_change=self.set_status,
                on_database_restored=self._refresh_active_page,
                on_auto_sync_changed=self.reload_auto_sync,
            ),
        }

        for view in self._views.values():
            view.grid(row=0, column=0, sticky="nsew")

    def toggle_theme(self) -> None:
        """Easily convert between Light and Dark theme from the top-right corner."""
        next_theme = "Dark" if self._theme_name == "Light" else "Light"
        self.db.set_setting("theme_preference", next_theme)
        self._on_theme_changed(next_theme)

    def set_status(self, message: str, is_error: bool = False) -> None:
        color = self.palette["status_error"] if is_error else self.palette["status_success"]
        self.status_banner.configure(text=message, text_color=color)
        self._refresh_sidebar_status()

    def _refresh_sidebar_status(self) -> None:
        machines = self.machine_service.list_machines()
        connected = sum(1 for m in machines if m["connection_status"] == "Connected")
        self.sidebar_status_label.configure(
            text=f"Devices: {connected}/{len(machines)} connected"
        )

    def _refresh_active_page(self) -> None:
        view = self._views.get(self._active_page)
        if view and hasattr(view, "refresh"):
            view.refresh()
        self._refresh_sidebar_status()

    def show_page(self, page_key: str) -> None:
        if page_key not in self._views:
            return
        self._active_page = page_key

        title = dict(NAV_ITEMS).get(page_key, "Dashboard")
        self.page_title_label.configure(text=title)

        for key, btn in self._nav_buttons.items():
            if key == page_key:
                btn.configure(
                    fg_color=self.palette["accent_primary"],
                    hover_color=self.palette["accent_primary_hover"],
                    text_color=self.palette["text_on_accent"],
                )
            else:
                btn.configure(
                    fg_color="transparent",
                    hover_color="#1E2F4A",
                    text_color="#CBD5E1",
                )

        view = self._views[page_key]
        view.tkraise()
        if hasattr(view, "refresh"):
            view.refresh()
        self._refresh_sidebar_status()

    def reload_auto_sync(self) -> None:
        """Cancel any pending auto-sync timer and reschedule if enabled in SQLite."""
        if self._auto_sync_after_id is not None:
            try:
                self.after_cancel(self._auto_sync_after_id)
            except Exception:
                pass
            self._auto_sync_after_id = None

        enabled = self.db.get_setting("auto_sync_enabled", "false") == "true"
        if not enabled:
            return

        try:
            minutes = max(1, int(self.db.get_setting("sync_interval_minutes", "15") or 15))
        except ValueError:
            minutes = 15

        interval_ms = minutes * 60 * 1000
        self._auto_sync_after_id = self.after(interval_ms, self._run_auto_sync_tick)

    def _run_auto_sync_tick(self) -> None:
        self._auto_sync_after_id = None
        if self._auto_sync_running:
            self.reload_auto_sync()
            return
        self._auto_sync_running = True
        self.set_status("Auto-sync running in background...", False)

        def _done(results: list[Any]) -> None:
            self._auto_sync_running = False
            ok = sum(1 for r in results if r.success)
            inserted = sum(r.inserted_count for r in results)
            self.set_status(
                f"Auto-sync: {ok}/{len(results)} machine(s), {inserted} new punch(es).",
                ok == 0 and len(results) > 0,
            )
            self._refresh_active_page()
            self.reload_auto_sync()

        def _err(exc: Exception) -> None:
            self._auto_sync_running = False
            self.set_status(f"Auto-sync error: {exc}", True)
            self.reload_auto_sync()

        run_async(self, self.sync_service.sync_all_machines, _done, _err)

    def _on_theme_changed(self, theme_name: str) -> None:
        self._theme_name = theme_name
        self.palette = get_palette(theme_name)
        ctk.set_appearance_mode("Dark" if theme_name == "Dark" else "Light")
        current = self._active_page
        self._build_shell()
        self.show_page(current)
        self.set_status(f"Switched to {theme_name} theme.", False)

    def _on_close(self) -> None:
        logger.info("Shutting down WhoPrint...")
        if self._auto_sync_after_id is not None:
            try:
                self.after_cancel(self._auto_sync_after_id)
            except Exception:
                pass
        try:
            self.machine_service.disconnect_all()
        except Exception as exc:
            logger.warning("Cleanup warning on exit: %s", exc)
        self.destroy()
