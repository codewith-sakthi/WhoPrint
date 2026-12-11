"""Date range resolution and date/time display formatting helpers."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from utils.validators import validate_date_str


def resolve_date_range(
    preset: str,
    custom_start: str | None = None,
    custom_end: str | None = None,
    reference_date: date | None = None,
) -> tuple[str, str]:
    """Resolve a date filter preset into an inclusive (start_date, end_date) ISO tuple.

    Returns:
        (start_date_iso, end_date_iso) in 'YYYY-MM-DD' format.
    """
    today = reference_date or date.today()
    normalized = (preset or "Today").strip()

    if normalized == "Today":
        iso = today.isoformat()
        return iso, iso

    if normalized == "Yesterday":
        yday = today - timedelta(days=1)
        iso = yday.isoformat()
        return iso, iso

    if normalized == "This Week":
        start = today - timedelta(days=today.weekday())
        end = start + timedelta(days=6)
        return start.isoformat(), end.isoformat()

    if normalized == "This Month":
        start = today.replace(day=1)
        if today.month == 12:
            next_month = today.replace(year=today.year + 1, month=1, day=1)
        else:
            next_month = today.replace(month=today.month + 1, day=1)
        end = next_month - timedelta(days=1)
        return start.isoformat(), end.isoformat()

    if normalized == "All Dates":
        return "1970-01-01", "2999-12-31"

    if normalized == "Custom Date Range":
        ok_s, s_val = validate_date_str(custom_start or "")
        ok_e, e_val = validate_date_str(custom_end or "")
        if not ok_s:
            raise ValueError(s_val)
        if not ok_e:
            raise ValueError(e_val)
        if s_val > e_val:
            raise ValueError("Start Date cannot be after End Date.")
        return s_val, e_val

    raise ValueError(f"Unsupported date filter preset: '{preset}'")


def format_display_date(iso_date: str, date_format: str = "DD-MM-YYYY") -> str:
    """Format 'YYYY-MM-DD' according to the user's configured date format."""
    if not iso_date:
        return ""
    if str(date_format).upper() == "YYYY-MM-DD":
        return iso_date
    try:
        parts = iso_date.split("-")
        if len(parts) == 3:
            return f"{parts[2]}-{parts[1]}-{parts[0]}"
    except Exception:
        pass
    return iso_date


def format_display_time(hhmmss: str | None, time_format: str = "24-hour (HH:MM:SS)") -> str:
    """Format 'HH:MM:SS' according to 24-hour or 12-hour preference."""
    if not hhmmss or hhmmss == "--":
        return "--"
    if "12-hour" not in str(time_format):
        return hhmmss
    try:
        t = datetime.strptime(hhmmss, "%H:%M:%S")
        return t.strftime("%I:%M:%S %p")
    except ValueError:
        return hhmmss
