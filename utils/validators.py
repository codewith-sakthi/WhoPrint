"""Input validation helpers for machines, students, and date strings."""

from __future__ import annotations

import ipaddress
import re
from datetime import datetime


def validate_ipv4(ip_str: str) -> tuple[bool, str]:
    """Validate an IPv4 address string suitable for a biometric device."""
    value = (ip_str or "").strip()
    if not value:
        return False, "IP address is required."
    try:
        addr = ipaddress.IPv4Address(value)
    except ValueError:
        return False, f"Invalid IPv4 address: '{value}'."
    if addr.is_unspecified:
        return False, "IP address cannot be 0.0.0.0."
    if addr.is_multicast:
        return False, f"Multicast IP address is not allowed: '{value}'."
    if str(addr) == "255.255.255.255":
        return False, "Broadcast IP address is not allowed."
    return True, str(addr)


def validate_device_name(name: str) -> tuple[bool, str]:
    """Validate a biometric device display name."""
    value = (name or "").strip()
    if not value:
        return False, "Device Name is required."
    if len(value) > 100:
        return False, "Device Name must be 100 characters or fewer."
    return True, value


def validate_location(location: str) -> tuple[bool, str]:
    """Validate an optional device physical location label."""
    value = (location or "").strip()
    if len(value) > 120:
        return False, "Location must be 120 characters or fewer."
    return True, value


def validate_subnet_mask(mask_str: str) -> tuple[bool, str]:
    """Validate a dotted-quad IPv4 subnet mask (contiguous leading 1 bits)."""
    value = (mask_str or "").strip()
    if not value:
        return False, "Subnet mask is required."
    try:
        # ipaddress validates contiguous netmask via IPv4Network
        net = ipaddress.IPv4Network(f"0.0.0.0/{value}")
        return True, str(net.netmask)
    except ValueError:
        return False, f"Invalid subnet mask: '{value}'."


def validate_port(port_val: str | int) -> tuple[bool, int | str]:
    """Validate a TCP port number (1-65535)."""
    try:
        port = int(str(port_val).strip())
    except (ValueError, TypeError):
        return False, "TCP port must be a valid integer."
    if 1 <= port <= 65535:
        return True, port
    return False, "TCP port must be between 1 and 65535."


def validate_comm_password(password_val: str) -> tuple[bool, str]:
    """Validate device communication password/key (numeric 0..99999999 or empty->0)."""
    value = (password_val or "").strip()
    if not value:
        return True, "0"
    if not re.fullmatch(r"\d{1,10}", value):
        return False, "Communication key must be numeric (e.g. 0)."
    return True, value


def validate_date_str(date_str: str) -> tuple[bool, str]:
    """Validate and normalize date string in YYYY-MM-DD or DD-MM-YYYY format."""
    value = (date_str or "").strip()
    if not value:
        return False, "Date is required."
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            dt = datetime.strptime(value, fmt)
            return True, dt.strftime("%Y-%m-%d")
        except ValueError:
            continue
    return False, f"Invalid date format '{value}'. Use YYYY-MM-DD or DD-MM-YYYY."


def validate_time_hhmm(time_str: str) -> tuple[bool, str]:
    """Validate a 24-hour HH:MM time string."""
    value = (time_str or "").strip()
    try:
        dt = datetime.strptime(value, "%H:%M")
        return True, dt.strftime("%H:%M")
    except ValueError:
        return False, f"Invalid time '{value}'. Use HH:MM (24-hour)."


def validate_student_id(student_id: str) -> tuple[bool, str]:
    """Validate biometric / student ID."""
    value = (student_id or "").strip()
    if not value:
        return False, "Student ID is required."
    if len(value) > 32:
        return False, "Student ID must be 32 characters or fewer."
    return True, value


def validate_student_name(student_name: str) -> tuple[bool, str]:
    """Validate student name."""
    value = (student_name or "").strip()
    if not value:
        return False, "Student Name is required."
    if len(value) > 120:
        return False, "Student Name must be 120 characters or fewer."
    return True, value
