"""GUI startup, light-default theme toggle, and 7-section settings smoke test."""

from __future__ import annotations

from pathlib import Path

from database.db_manager import DatabaseManager
from ui.app import NAV_ITEMS, WhoPrintApp
from ui.settings import SETTINGS_SECTIONS


def test_gui_startup_navigation_settings_and_theme_toggle(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("WHOPRINT_DATA_DIR", str(tmp_path / "appdata"))
    db = DatabaseManager(db_path=tmp_path / "ui_smoke.db")
    app = WhoPrintApp(db=db)
    try:
        app.update()
        # Must always start in Light (white) theme by default
        assert app._theme_name == "Light"

        for key, _label in NAV_ITEMS:
            app.show_page(key)
            app.update()

        # Navigate all 7 sections inside Settings
        settings_view = app._views["settings"]
        for sec_key, _sec_label in SETTINGS_SECTIONS:
            settings_view.show_section(sec_key)
            app.update()

        # Verify top-right corner easy toggle converts Light -> Dark -> Light
        app.toggle_theme()
        app.update()
        assert app._theme_name == "Dark"
        assert db.get_setting("theme_preference") == "Dark"

        app.toggle_theme()
        app.update()
        assert app._theme_name == "Light"
        assert db.get_setting("theme_preference") == "Light"
    finally:
        app._on_close()
