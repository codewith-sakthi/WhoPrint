"""Credential protection helpers for biometric device communication keys.

Uses Windows DPAPI (CryptProtectData / CryptUnprotectData) via the standard
library ``ctypes`` module so secrets are encrypted at rest under the current
Windows user profile with zero extra package dependencies.

Legacy plaintext values (without the ``dpapi:`` prefix) are read transparently
so upgrades and older SQLite backups continue to work seamlessly.
"""

from __future__ import annotations

import base64
import ctypes
import os
from ctypes import wintypes

from utils.logger import get_logger

logger = get_logger("credentials")

DPAPI_PREFIX = "dpapi:"
_CRYPTPROTECT_UI_FORBIDDEN = 0x01


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def is_dpapi_available() -> bool:
    """Return True when Windows DPAPI (crypt32.dll) is available."""
    if os.name != "nt":
        return False
    try:
        _ = ctypes.windll.crypt32.CryptProtectData
        _ = ctypes.windll.crypt32.CryptUnprotectData
        _ = ctypes.windll.kernel32.LocalFree
        return True
    except (AttributeError, OSError):
        return False


def _bytes_to_blob(data: bytes) -> tuple[_DATA_BLOB, ctypes.Array[ctypes.c_char]]:
    buf = ctypes.create_string_buffer(data, len(data))
    blob = _DATA_BLOB(
        cbData=len(data),
        pbData=ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)),
    )
    return blob, buf


def _dpapi_protect(plaintext: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_blob, _in_buf = _bytes_to_blob(plaintext)
    out_blob = _DATA_BLOB()

    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "WhoPrint Device Comm Key",
        None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise ctypes.WinError()
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(ciphertext: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_blob, _in_buf = _bytes_to_blob(ciphertext)
    out_blob = _DATA_BLOB()

    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise ctypes.WinError()
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def is_protected(stored_value: str | None) -> bool:
    """Return True if a stored credential value is DPAPI-encrypted."""
    return bool(stored_value and str(stored_value).startswith(DPAPI_PREFIX))


def protect_secret(plaintext: str | None) -> str:
    """Encrypt a device communication key for storage in SQLite.

    Empty values normalize to ``"0"`` (the standard ZKTeco/eSSL default key).
    Values already prefixed with ``dpapi:`` are returned unchanged.
    """
    raw = (plaintext or "").strip()
    if not raw:
        raw = "0"
    if raw.startswith(DPAPI_PREFIX):
        return raw
    if not is_dpapi_available():
        logger.warning(
            "Windows DPAPI is unavailable; storing device credential without OS encryption."
        )
        return raw
    try:
        encrypted = _dpapi_protect(raw.encode("utf-8"))
        encoded = base64.b64encode(encrypted).decode("ascii")
        return f"{DPAPI_PREFIX}{encoded}"
    except Exception as exc:
        raise RuntimeError(f"Failed to encrypt device credential with DPAPI: {exc}") from exc


def reveal_secret(stored_value: str | None) -> str:
    """Decrypt a stored device communication key for live protocol authentication.

    Transparently returns legacy plaintext values so older databases continue
    working until re-saved or migrated.
    """
    raw = (stored_value or "").strip()
    if not raw:
        return "0"
    if not raw.startswith(DPAPI_PREFIX):
        return raw
    if not is_dpapi_available():
        raise RuntimeError(
            "Cannot decrypt DPAPI-protected device credential on this platform."
        )
    payload_b64 = raw[len(DPAPI_PREFIX) :]
    try:
        ciphertext = base64.b64decode(payload_b64.encode("ascii"))
        return _dpapi_unprotect(ciphertext).decode("utf-8")
    except Exception as exc:
        raise RuntimeError(
            "Failed to decrypt stored device communication key. "
            "Re-enter the key in Device Management."
        ) from exc


def describe_secret_state(stored_value: str | None) -> tuple[bool, bool, str]:
    """Return ``(has_custom_password, is_encrypted, safe_label)`` without leaking secrets."""
    raw = (stored_value or "").strip()
    encrypted = is_protected(raw)
    try:
        plain = reveal_secret(raw) if encrypted else (raw or "0")
    except Exception:
        return True, encrypted, "Protected (re-enter if user changed)"
    has_custom = plain not in ("", "0")
    if has_custom:
        label = "Custom key (encrypted)" if encrypted else "Custom key (saved)"
    else:
        label = "Default (0, encrypted)" if encrypted else "Default (0)"
    return has_custom, encrypted, label
