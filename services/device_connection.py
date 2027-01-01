"""Dedicated TCP/IP biometric device connection manager for eSSL / ZKTeco (pyzk).

Responsibilities:
- Manage live TCP/IP protocol sessions to multiple eSSL X990 devices (default port 4370).
- Prevent simultaneous operations on the same device or IP:port endpoint via per-device
  and per-endpoint locks.
- Verify live sessions with a real protocol probe before reporting Connected.
- Map socket timeouts, invalid IPs, refused ports, network errors, and auth failures to
  clear diagnostic results without mock or fabricated responses.
"""

from __future__ import annotations

import errno
import socket
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Callable, Iterator

from zk import ZK
from zk.exception import ZKError, ZKErrorResponse, ZKNetworkError

from utils.logger import get_logger
from utils.validators import validate_comm_password, validate_ipv4, validate_port

logger = get_logger("device_connection")


class DeviceBusyError(RuntimeError):
    """Raised when a device or IP:port endpoint already has an operation in progress."""

    def __init__(self, message: str, operation: str | None = None) -> None:
        super().__init__(message)
        self.operation = operation


class DeviceConnectionError(ConnectionError):
    """Connection error carrying a classified error kind for UI diagnostics."""

    def __init__(self, message: str, error_kind: str = "network") -> None:
        super().__init__(message)
        self.error_kind = error_kind


@dataclass
class DeviceInfo:
    """Metadata read directly from a biometric device over TCP/IP."""

    firmware_version: str | None = None
    serial_number: str | None = None
    device_name: str | None = None
    platform: str | None = None
    mac: str | None = None
    user_count: int | None = None
    attendance_count: int | None = None


@dataclass
class ConnectionResult:
    """Outcome of a real TCP/IP device connection or connectivity test."""

    success: bool
    message: str
    firmware_version: str | None = None
    serial_number: str | None = None
    device_name: str | None = None
    platform: str | None = None
    mac: str | None = None
    user_count: int | None = None
    attendance_count: int | None = None
    latency_ms: int | None = None
    error_kind: str | None = None


def _clean_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip("\x00 ").strip()
    return text or None


def _classify_os_error(ip_address: str, port: int, exc: OSError, timeout: int) -> DeviceConnectionError:
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return DeviceConnectionError(
            f"Connection timed out reaching {ip_address}:{port} after {timeout}s. "
            "Check device power, LAN cable, IP address, and firewall.",
            error_kind="timeout",
        )
    if isinstance(exc, ConnectionRefusedError):
        return DeviceConnectionError(
            f"Connection refused by {ip_address}:{port}. "
            "Verify TCP port 4370 is open and device is in LAN mode (not ADMS push-only).",
            error_kind="refused",
        )
    if isinstance(exc, socket.gaierror):
        return DeviceConnectionError(
            f"Invalid or unresolvable host '{ip_address}': {exc}.",
            error_kind="invalid_input",
        )

    err_no = getattr(exc, "errno", None)
    win_err = getattr(exc, "winerror", None)
    if err_no in (errno.ETIMEDOUT,) or win_err == 10060:
        return DeviceConnectionError(
            f"Connection timed out reaching {ip_address}:{port} after {timeout}s.",
            error_kind="timeout",
        )
    if err_no in (errno.ECONNREFUSED,) or win_err == 10061:
        return DeviceConnectionError(
            f"Connection refused by {ip_address}:{port}. Check port and device LAN mode.",
            error_kind="refused",
        )
    if win_err == 10054 or err_no in (errno.ECONNRESET,):
        return DeviceConnectionError(
            f"Connection reset by {ip_address}:{port}. Another client may be using the device.",
            error_kind="network",
        )
    if win_err in (10051, 10065) or err_no in (
        getattr(errno, "ENETUNREACH", -1),
        getattr(errno, "EHOSTUNREACH", -1),
    ):
        return DeviceConnectionError(
            f"Network unreachable for {ip_address}:{port}. Verify subnet and routing.",
            error_kind="network",
        )
    return DeviceConnectionError(
        f"Cannot reach {ip_address}:{port} ({exc}).",
        error_kind="network",
    )


def format_connection_status(status: str) -> str:
    """Return clear Online/Offline display text for a stored device status."""
    st = (status or "Disconnected").strip()
    if st == "Connected":
        return "Online (Connected)"
    if st == "Reachable":
        return "Online (Reachable)"
    if st == "Error":
        return "Offline (Error)"
    return "Offline"


def is_online_status(status: str) -> bool:
    """Return True only when the device has a verified online status."""
    return (status or "").strip() in ("Connected", "Reachable")


class DeviceConnectionManager:
    """Thread-safe manager for concurrent eSSL/ZKTeco TCP/IP device sessions."""

    def __init__(self, zk_factory: Callable[..., Any] | None = None) -> None:
        self._zk_factory = zk_factory or ZK
        self._registry_lock = threading.RLock()
        self._active_connections: dict[int, Any] = {}
        self._device_locks: dict[int, threading.Lock] = {}
        self._endpoint_locks: dict[tuple[str, int], threading.Lock] = {}
        self._active_operations: dict[int, str] = {}
        self._endpoint_operations: dict[tuple[str, int], str] = {}

    def _get_device_lock(self, machine_id: int) -> threading.Lock:
        with self._registry_lock:
            lock = self._device_locks.get(machine_id)
            if lock is None:
                lock = threading.Lock()
                self._device_locks[machine_id] = lock
            return lock

    def _get_endpoint_lock(self, ip_address: str, port: int) -> threading.Lock:
        key = (ip_address.strip(), int(port))
        with self._registry_lock:
            lock = self._endpoint_locks.get(key)
            if lock is None:
                lock = threading.Lock()
                self._endpoint_locks[key] = lock
            return lock

    def get_active_operation(self, machine_id: int) -> str | None:
        """Return the name of the operation currently holding this device, if any."""
        with self._registry_lock:
            return self._active_operations.get(machine_id)

    def is_busy(self, machine_id: int) -> bool:
        """Return True if a device operation is currently running."""
        return self.get_active_operation(machine_id) is not None

    def get_busy_map(self) -> dict[int, str]:
        """Return a snapshot of machine_id -> active operation name."""
        with self._registry_lock:
            return dict(self._active_operations)

    def is_live_connected(self, machine_id: int) -> bool:
        """Return True if a live session object is currently tracked for machine_id."""
        with self._registry_lock:
            return machine_id in self._active_connections

    def get_live_device_ids(self) -> list[int]:
        """Return IDs of devices with an active session handle."""
        with self._registry_lock:
            return list(self._active_connections.keys())

    @contextmanager
    def acquire_device(
        self,
        machine_id: int,
        operation: str,
        label: str | None = None,
        blocking: bool = False,
        timeout: float = 0.0,
    ) -> Iterator[None]:
        """Serialize operations on a single device.

        Strict lock order: always acquire device lock BEFORE endpoint lock.
        """
        lock = self._get_device_lock(machine_id)
        if blocking:
            acquired = lock.acquire(timeout=timeout) if timeout > 0 else lock.acquire()
        else:
            acquired = lock.acquire(blocking=False)

        if not acquired:
            current_op = self.get_active_operation(machine_id) or "another operation"
            target = label or f"Device #{machine_id}"
            raise DeviceBusyError(
                f"{target} is currently busy ({current_op}). Please wait and try again.",
                operation=current_op,
            )

        with self._registry_lock:
            self._active_operations[machine_id] = operation
        try:
            yield
        finally:
            with self._registry_lock:
                self._active_operations.pop(machine_id, None)
            lock.release()

    @contextmanager
    def _acquire_endpoint(
        self,
        ip_address: str,
        port: int,
        operation: str,
    ) -> Iterator[None]:
        key = (ip_address.strip(), int(port))
        lock = self._get_endpoint_lock(key[0], key[1])
        if not lock.acquire(blocking=False):
            current_op = self._endpoint_operations.get(key) or "another operation"
            raise DeviceBusyError(
                f"Endpoint {key[0]}:{key[1]} is currently busy ({current_op}). "
                "Please wait and try again.",
                operation=current_op,
            )
        with self._registry_lock:
            self._endpoint_operations[key] = operation
        try:
            yield
        finally:
            with self._registry_lock:
                self._endpoint_operations.pop(key, None)
            lock.release()

    def _safe_call(self, conn: Any, method_name: str) -> Any:
        fn = getattr(conn, method_name, None)
        if not callable(fn):
            return None
        try:
            return fn()
        except Exception:
            return None

    def read_device_info(self, conn: Any, include_counts: bool = False) -> DeviceInfo:
        """Read firmware and hardware metadata with per-command tolerance for X990 firmware."""
        info = DeviceInfo(
            firmware_version=_clean_text(self._safe_call(conn, "get_firmware_version")),
            serial_number=_clean_text(self._safe_call(conn, "get_serialnumber")),
            device_name=_clean_text(self._safe_call(conn, "get_device_name")),
            platform=_clean_text(self._safe_call(conn, "get_platform")),
            mac=_clean_text(self._safe_call(conn, "get_mac")),
        )
        if include_counts:
            read_sizes = getattr(conn, "read_sizes", None)
            if callable(read_sizes):
                try:
                    read_sizes()
                    users_val = getattr(conn, "users", None)
                    records_val = getattr(conn, "records", None)
                    if isinstance(users_val, int):
                        info.user_count = users_val
                    if isinstance(records_val, int):
                        info.attendance_count = records_val
                except Exception:
                    pass
        return info

    def probe_live_session(self, conn: Any) -> tuple[bool, DeviceInfo | None, str | None]:
        """Verify an existing live session with a real hardware round-trip.

        Never swallows errors for the probe call so dead sockets are detected accurately.
        """
        last_exc: Exception | None = None
        probed = False
        for method_name in ("get_firmware_version", "get_serialnumber", "get_device_name"):
            fn = getattr(conn, method_name, None)
            if not callable(fn):
                continue
            probed = True
            try:
                _ = fn()
                info = self.read_device_info(conn, include_counts=False)
                return True, info, None
            except (ConnectionError, OSError, ZKNetworkError) as exc:
                return False, None, str(exc)
            except Exception as exc:
                last_exc = exc

        if not probed:
            return False, None, "Session does not support protocol health probe."
        return False, None, str(last_exc) if last_exc else "Device did not respond to probe."

    def open_session(
        self,
        ip_address: str,
        port: int,
        password: str,
        timeout: int,
    ) -> Any:
        """Open a verified TCP/IP session to an eSSL/ZKTeco biometric device."""
        eff_timeout = max(2, min(60, int(timeout)))
        try:
            pwd_int = int(password or "0")
        except (TypeError, ValueError) as exc:
            raise ValueError("Communication key must be numeric.") from exc

        # Real TCP reachability probe before handing off to pyzk when using default ZK
        if self._zk_factory is ZK:
            try:
                with socket.create_connection((ip_address, port), timeout=eff_timeout):
                    pass
            except OSError as exc:
                raise _classify_os_error(ip_address, port, exc, eff_timeout) from exc

        zk = self._zk_factory(
            ip_address,
            port=port,
            timeout=eff_timeout,
            password=pwd_int,
            force_udp=False,
            ommit_ping=True,
        )
        try:
            conn = zk.connect()
        except ZKErrorResponse as exc:
            msg = str(exc)
            lower = msg.lower()
            if "unauthenticated" in lower or "auth" in lower or "password" in lower:
                raise DeviceConnectionError(
                    f"Authentication rejected by {ip_address}:{port}. Check the Comm Key.",
                    error_kind="auth",
                ) from exc
            raise DeviceConnectionError(
                f"Device protocol error at {ip_address}:{port}: {msg}",
                error_kind="protocol",
            ) from exc
        except (ZKNetworkError, ZKError) as exc:
            raise DeviceConnectionError(
                f"Failed to connect to {ip_address}:{port}: {exc}",
                error_kind="network",
            ) from exc
        except OSError as exc:
            raise _classify_os_error(ip_address, port, exc, eff_timeout) from exc

        if not conn:
            raise DeviceConnectionError(
                f"Device at {ip_address}:{port} did not return an active protocol session.",
                error_kind="protocol",
            )
        return conn

    @staticmethod
    def _format_success_message(
        prefix: str, latency_ms: int, info: DeviceInfo
    ) -> str:
        parts = [f"{prefix} ({latency_ms} ms)"]
        if info.device_name:
            parts.append(f"Device: {info.device_name}")
        if info.serial_number:
            parts.append(f"SN: {info.serial_number}")
        if info.firmware_version:
            parts.append(f"FW: {info.firmware_version}")
        if info.platform:
            parts.append(f"Platform: {info.platform}")
        if info.user_count is not None:
            parts.append(f"Users: {info.user_count}")
        if info.attendance_count is not None:
            parts.append(f"Logs: {info.attendance_count}")
        return " | ".join(parts)

    def test_endpoint(
        self,
        ip_address: str,
        port: str | int,
        password: str,
        timeout: int,
        include_counts: bool = True,
    ) -> ConnectionResult:
        """Perform a real TCP + pyzk handshake test and close the temporary session."""
        ok_ip, ip_val = validate_ipv4(ip_address)
        if not ok_ip:
            return ConnectionResult(False, str(ip_val), error_kind="invalid_input")
        ok_port, port_val = validate_port(port)
        if not ok_port:
            return ConnectionResult(False, str(port_val), error_kind="invalid_input")
        ok_pwd, pwd_val = validate_comm_password(password)
        if not ok_pwd:
            return ConnectionResult(False, str(pwd_val), error_kind="invalid_input")

        eff_timeout = max(2, min(60, int(timeout)))
        started = time.monotonic()
        conn = None
        try:
            with self._acquire_endpoint(str(ip_val), int(port_val), "testing"):
                conn = self.open_session(
                    str(ip_val), int(port_val), str(pwd_val), eff_timeout
                )
                info = self.read_device_info(conn, include_counts=include_counts)
                latency_ms = int((time.monotonic() - started) * 1000)
                return ConnectionResult(
                    success=True,
                    message=self._format_success_message(
                        f"Online: {ip_val}:{port_val}", latency_ms, info
                    ),
                    firmware_version=info.firmware_version,
                    serial_number=info.serial_number,
                    device_name=info.device_name,
                    platform=info.platform,
                    mac=info.mac,
                    user_count=info.user_count,
                    attendance_count=info.attendance_count,
                    latency_ms=latency_ms,
                )
        except DeviceBusyError as exc:
            return ConnectionResult(False, str(exc), error_kind="busy")
        except DeviceConnectionError as exc:
            logger.warning("Test connection failed for %s:%s: %s", ip_val, port_val, exc)
            return ConnectionResult(False, str(exc), error_kind=exc.error_kind)
        except Exception as exc:
            logger.warning("Test connection failed for %s:%s: %s", ip_val, port_val, exc)
            return ConnectionResult(False, str(exc), error_kind="network")
        finally:
            if conn is not None:
                try:
                    conn.disconnect()
                except Exception:
                    pass

    def connect_device(
        self,
        machine_id: int,
        machine_name: str,
        ip_address: str,
        port: int,
        password: str,
        timeout: int,
    ) -> ConnectionResult:
        """Open (or honestly verify) a persistent live session for a device.

        Caller MUST hold ``acquire_device(machine_id, ...)``.
        """
        eff_timeout = max(2, min(60, int(timeout)))
        started = time.monotonic()

        with self._registry_lock:
            existing = self._active_connections.get(machine_id)

        if existing is not None:
            ok, info, err_msg = self.probe_live_session(existing)
            if ok and info is not None:
                latency_ms = int((time.monotonic() - started) * 1000)
                return ConnectionResult(
                    success=True,
                    message=self._format_success_message(
                        f"Already connected to {machine_name}", latency_ms, info
                    ),
                    firmware_version=info.firmware_version,
                    serial_number=info.serial_number,
                    device_name=info.device_name,
                    platform=info.platform,
                    mac=info.mac,
                    latency_ms=latency_ms,
                )
            # Dead session detected — discard and close before reconnecting
            logger.warning(
                "Existing session for machine #%d (%s) failed health probe (%s); reconnecting.",
                machine_id,
                machine_name,
                err_msg,
            )
            with self._registry_lock:
                self._active_connections.pop(machine_id, None)
            try:
                existing.disconnect()
            except Exception:
                pass

        try:
            with self._acquire_endpoint(ip_address, port, f"connecting:{machine_name}"):
                conn = self.open_session(ip_address, port, password, eff_timeout)
                info = self.read_device_info(conn, include_counts=True)
                with self._registry_lock:
                    self._active_connections[machine_id] = conn
                latency_ms = int((time.monotonic() - started) * 1000)
                logger.info(
                    "Connected to machine #%d '%s' (%s:%d, fw=%s, sn=%s)",
                    machine_id,
                    machine_name,
                    ip_address,
                    port,
                    info.firmware_version,
                    info.serial_number,
                )
                return ConnectionResult(
                    success=True,
                    message=self._format_success_message(
                        f"Connected to {machine_name}", latency_ms, info
                    ),
                    firmware_version=info.firmware_version,
                    serial_number=info.serial_number,
                    device_name=info.device_name,
                    platform=info.platform,
                    mac=info.mac,
                    user_count=info.user_count,
                    attendance_count=info.attendance_count,
                    latency_ms=latency_ms,
                )
        except DeviceBusyError as exc:
            return ConnectionResult(False, str(exc), error_kind="busy")
        except DeviceConnectionError as exc:
            logger.error("Failed connecting to machine #%d: %s", machine_id, exc)
            return ConnectionResult(False, str(exc), error_kind=exc.error_kind)
        except Exception as exc:
            logger.error("Failed connecting to machine #%d: %s", machine_id, exc)
            return ConnectionResult(False, str(exc), error_kind="network")

    def get_or_open_session(
        self,
        machine_id: int,
        ip_address: str,
        port: int,
        password: str,
        timeout: int,
    ) -> tuple[Any, bool]:
        """Return ``(conn, opened_temporarily)``. Caller must hold device lock."""
        with self._registry_lock:
            existing = self._active_connections.get(machine_id)

        if existing is not None:
            ok, _info, err_msg = self.probe_live_session(existing)
            if ok:
                return existing, False
            logger.warning(
                "Dropping stale live session for machine #%d: %s", machine_id, err_msg
            )
            with self._registry_lock:
                self._active_connections.pop(machine_id, None)
            try:
                existing.disconnect()
            except Exception:
                pass

        with self._acquire_endpoint(ip_address, port, "syncing"):
            conn = self.open_session(ip_address, port, password, timeout)
            return conn, True

    def promote_session(self, machine_id: int, conn: Any) -> None:
        """Store a verified temporary session as the active live connection."""
        with self._registry_lock:
            prev = self._active_connections.get(machine_id)
            self._active_connections[machine_id] = conn
        if prev is not None and prev is not conn:
            try:
                prev.disconnect()
            except Exception:
                pass

    def drop_session(self, machine_id: int) -> None:
        """Close and remove any tracked live session for machine_id."""
        with self._registry_lock:
            conn = self._active_connections.pop(machine_id, None)
        if conn is not None:
            try:
                conn.disconnect()
            except Exception as exc:
                logger.warning("Disconnect warning for machine #%d: %s", machine_id, exc)

    def disconnect_all(self) -> list[int]:
        """Close all tracked device sessions safely (used on shutdown)."""
        ids = self.get_live_device_ids()
        disconnected: list[int] = []
        for mid in ids:
            try:
                with self.acquire_device(mid, "disconnecting", blocking=True, timeout=3.0):
                    self.drop_session(mid)
                    disconnected.append(mid)
            except DeviceBusyError:
                self.drop_session(mid)
                disconnected.append(mid)
        return disconnected
