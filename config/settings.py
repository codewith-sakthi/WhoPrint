"""Application configuration, paths, and UI theme definitions for WhoPrint."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

APP_NAME = "WhoPrint"
APP_VERSION = "1.0.0"
APP_TITLE = "WhoPrint — Multi-Machine Student Attendance Management"
APP_DEVELOPER = "WhoPrint Attendance Systems"
APP_DESCRIPTION = (
    "Desktop biometric attendance management system for eSSL / ZKTeco devices."
)

# Color palette (Light Theme - clean white with dark navy text, default startup)
THEME_LIGHT = {
    "bg_primary": "#FFFFFF",
    "bg_sidebar": "#0B1220",
    "bg_sub_sidebar": "#F1F5F9",
    "bg_card": "#F8FAFC",
    "bg_input": "#FFFFFF",
    "bg_table_header": "#E2E8F0",
    "bg_table_row_alt": "#F1F5F9",
    "bg_hover": "#E2E8F0",
    "border": "#CBD5E1",
    "accent_primary": "#0D9488",
    "accent_primary_hover": "#0F766E",
    "accent_secondary": "#0284C7",
    "accent_secondary_hover": "#0369A1",
    "text_primary": "#0B1220",
    "text_secondary": "#334155",
    "text_muted": "#64748B",
    "text_on_accent": "#FFFFFF",
    "status_success": "#16A34A",
    "status_warning": "#D97706",
    "status_error": "#DC2626",
    "status_info": "#0284C7",
}

# Color palette (Dark Theme)
THEME_DARK = {
    "bg_primary": "#0B1220",
    "bg_sidebar": "#111C2E",
    "bg_sub_sidebar": "#111C2E",
    "bg_card": "#172438",
    "bg_input": "#0F1929",
    "bg_table_header": "#132033",
    "bg_table_row_alt": "#131F32",
    "bg_hover": "#1E304A",
    "border": "#24354F",
    "accent_primary": "#22C7A5",
    "accent_primary_hover": "#1BB091",
    "accent_secondary": "#38BDF8",
    "accent_secondary_hover": "#0EA5E9",
    "text_primary": "#F8FAFC",
    "text_secondary": "#94A3B8",
    "text_muted": "#64748B",
    "text_on_accent": "#06101B",
    "status_success": "#22C7A5",
    "status_warning": "#F59E0B",
    "status_error": "#EF4444",
    "status_info": "#38BDF8",
}

# Initial machine configuration seeded into SQLite ONLY when machines table is empty.
INITIAL_MACHINE_CONFIG = {
    "machine_name": "Main Attendance Machine",
    "college_name": "",
    "model": "eSSL X990",
    "ip_address": "192.168.6.202",
    "subnet_mask": "255.255.255.0",
    "port": 4370,
    "dhcp_enabled": 0,
    "connection_type": "LAN",
    "communication_password": "0",
}

# Classification modes for attendance punches
CLASSIFICATION_MODES = {
    "auto_device_first": "Use device IN/OUT/OT code when reliable, else First-In / Last-Out",
    "first_in_last_out": "First punch = Check-in, Last punch = Check-out (min gap)",
    "device_only": "Strictly use device IN/OUT/OT punch codes only",
    "time_cutoff": "Before cutoff time = Check-in, At/After cutoff = Check-out",
}

MISSING_CHECKOUT_OPTIONS = [
    "Missing Checkout",
    "Checked In (No Out)",
    "Blank (--)",
]

TIME_FORMAT_OPTIONS = [
    "24-hour (HH:MM:SS)",
    "12-hour (hh:mm:ss AM/PM)",
]

DATE_FORMAT_OPTIONS = [
    "DD-MM-YYYY",
    "YYYY-MM-DD",
]

DATE_FILTER_PRESETS = [
    "Today",
    "Yesterday",
    "This Week",
    "This Month",
    "Custom Date Range",
]


def get_project_root() -> Path:
    """Return the root directory for bundled read-only resources."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent


def get_resource_path(relative_path: str) -> Path:
    """Resolve a bundled resource path (assets, schema.sql, migrations)."""
    return get_project_root() / relative_path


def get_app_data_dir() -> Path:
    """Return the persistent writable application data directory.

    Never returns PyInstaller's temporary _MEIPASS directory.
    Falls back gracefully if %LOCALAPPDATA% is not writable.
    """
    candidates: list[Path] = []
    override = os.environ.get("WHOPRINT_DATA_DIR")
    if override:
        candidates.append(Path(override))
    elif os.name == "nt":
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            candidates.append(Path(local_app_data) / APP_NAME)
        else:
            candidates.append(Path.home() / "AppData" / "Local" / APP_NAME)
    else:
        candidates.append(Path.home() / ".local" / "share" / APP_NAME.lower())

    if not getattr(sys, "frozen", False):
        candidates.append(Path(__file__).resolve().parent.parent / "data")
    else:
        candidates.append(Path(sys.executable).resolve().parent / "data")
    candidates.append(Path(tempfile.gettempdir()) / APP_NAME)

    for candidate in candidates:
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            probe = candidate / ".write_test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return candidate
        except OSError:
            continue

    return candidates[-1]


def get_default_db_path() -> Path:
    """Return the default SQLite database file path in persistent storage."""
    data_dir = get_app_data_dir() / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir / "whoprint.db"


def get_default_export_dir() -> Path:
    """Return the default folder for exported CSV and Excel reports."""
    docs = Path.home() / "Documents"
    if docs.exists():
        export_dir = docs / "WhoPrint Exports"
        try:
            export_dir.mkdir(parents=True, exist_ok=True)
            return export_dir
        except OSError:
            pass
    export_dir = get_app_data_dir() / "exports"
    export_dir.mkdir(parents=True, exist_ok=True)
    return export_dir


def get_log_dir() -> Path:
    """Return the persistent log directory."""
    log_dir = get_app_data_dir() / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    return log_dir


def get_default_settings() -> dict[str, str]:
    """Return default application settings persisted in SQLite."""
    return {
        "default_date_filter": "Today",
        "theme_preference": "Light",
        "classification_mode": "auto_device_first",
        "shift_start_time": "09:00",
        "shift_end_time": "17:00",
        "cutoff_time": "12:30",
        "min_checkout_gap_minutes": "15",
        "missing_checkout_handling": "Missing Checkout",
        "time_format": "24-hour (HH:MM:SS)",
        "date_format": "DD-MM-YYYY",
        "machine_timeout_seconds": "10",
        "export_folder": str(get_default_export_dir()),
        "auto_sync_users_on_sync": "false",
        "auto_sync_enabled": "false",
        "sync_interval_minutes": "15",
    }
