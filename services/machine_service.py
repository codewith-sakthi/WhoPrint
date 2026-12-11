"""Machine configuration CRUD and eSSL/ZKTeco TCP/IP communication service."""

from __future__ import annotations

import socket
import threading
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable

from zk import ZK
from zk.exception import ZKError, ZKErrorResponse, ZKNetworkError

from database.db_manager import DatabaseManager
from utils.logger import get_logger
from utils.validators import (
    validate_comm_password,
    validate_ipv4,
    validate_port,
    validate_subnet_mask,
)

logger = get_logger("machine_service")


@dataclass
class DeviceTestResult:
    """Result of testing or connecting to a biometric attendance device."""

    success: bool
    message: str
    firmware_version: str | None = None
    serial_number: str | None = None
    device_name: str | None = None
    user_count: int | None = None
    attendance_count: int | None = None
    latency_ms: int | None = None


@dataclass
class DeviceUser:
    """Normalized user record read from a biometric machine."""

    uid: int
    user_id: str
    name: str
    privilege: int


@dataclass
class DeviceAttendanceLog:
    """Normalized raw attendance punch read from a biometric machine."""

    uid: int
    user_id: str
    timestamp: datetime
    status: int
    punch: int


class MachineService:
    """Manages biometric machine records and live ZKTeco/eSSL TCP connections."""

    def __init__(
        self,
        db: DatabaseManager,
        zk_factory: Callable[..., Any] | None = None,
    ) -> None:
        self.db = db
        self._zk_factory = zk_factory or ZK
        self._conn_lock = threading.RLock()
        self._active_connections: dict[int, Any] = {}

    def _get_timeout(self) -> int:
        raw = self.db.get_setting("machine_timeout_seconds", "10")
        try:
            return max(2, min(60, int(raw or 10)))
        except ValueError:
            return 10

    def list_machines(self) -> list[dict[str, Any]]:
        """Return all configured machines ordered by ID."""
        with self.db.connection() as conn:
            rows = conn.execute(
                """
                SELECT id, machine_name, college_name, model, ip_address, subnet_mask, port,
                       dhcp_enabled, connection_type, communication_password,
                       connection_status, last_sync, firmware_version,
                       serial_number, created_at, updated_at
                FROM machines
                ORDER BY id ASC
                """
            ).fetchall()
        result = []
        with self._conn_lock:
            for row in rows:
                item = dict(row)
                item["is_live_connected"] = item["id"] in self._active_connections
                result.append(item)
        return result

    def get_machine(self, machine_id: int) -> dict[str, Any] | None:
        """Fetch a single machine configuration by ID."""
        with self.db.connection() as conn:
            row = conn.execute(
                """
                SELECT id, machine_name, college_name, model, ip_address, subnet_mask, port,
                       dhcp_enabled, connection_type, communication_password,
                       connection_status, last_sync, firmware_version,
                       serial_number, created_at, updated_at
                FROM machines
                WHERE id = ?
                """,
                (machine_id,),
            ).fetchone()
        if not row:
            return None
        item = dict(row)
        with self._conn_lock:
            item["is_live_connected"] = machine_id in self._active_connections
        return item

    def list_colleges(self) -> list[str]:
        """Return distinct non-empty college names across configured machines and students."""
        with self.db.connection() as conn:
            rows = conn.execute(
                """
                SELECT DISTINCT TRIM(college_name) AS col FROM machines WHERE TRIM(college_name) != ''
                UNION
                SELECT DISTINCT TRIM(college) AS col FROM students WHERE TRIM(college) != ''
                UNION
                SELECT DISTINCT TRIM(department) AS col FROM students WHERE TRIM(department) != ''
                ORDER BY col ASC
                """
            ).fetchall()
        return [row["col"] for row in rows if row["col"]]

    def get_latest_sync_time(self) -> str | None:
        """Return the most recent last_sync timestamp across all machines."""
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT MAX(last_sync) AS latest FROM machines WHERE last_sync IS NOT NULL"
            ).fetchone()
        return row["latest"] if row and row["latest"] else None

    def _validate_machine_fields(
        self,
        machine_name: str,
        model: str,
        ip_address: str,
        subnet_mask: str,
        port: str | int,
        communication_password: str,
    ) -> dict[str, Any]:
        name = (machine_name or "").strip()
        if not name:
            raise ValueError("Machine Name is required.")
        model_clean = (model or "eSSL X990").strip() or "eSSL X990"

        ok_ip, ip_val = validate_ipv4(ip_address)
        if not ok_ip:
            raise ValueError(str(ip_val))

        ok_mask, mask_val = validate_subnet_mask(subnet_mask or "255.255.255.0")
        if not ok_mask:
            raise ValueError(str(mask_val))

        ok_port, port_val = validate_port(port)
        if not ok_port:
            raise ValueError(str(port_val))

        ok_pwd, pwd_val = validate_comm_password(communication_password)
        if not ok_pwd:
            raise ValueError(str(pwd_val))

        return {
            "machine_name": name,
            "model": model_clean,
            "ip_address": ip_val,
            "subnet_mask": mask_val,
            "port": int(port_val),
            "communication_password": pwd_val,
        }

    def add_machine(
        self,
        machine_name: str,
        ip_address: str,
        port: str | int = 4370,
        model: str = "eSSL X990",
        subnet_mask: str = "255.255.255.0",
        dhcp_enabled: bool = False,
        connection_type: str = "LAN",
        communication_password: str = "0",
        college_name: str = "",
    ) -> int:
        """Validate and insert a new biometric machine into SQLite."""
        clean = self._validate_machine_fields(
            machine_name, model, ip_address, subnet_mask, port, communication_password
        )
        conn_type = (connection_type or "LAN").strip() or "LAN"
        college = (college_name or "").strip()

        with self.db.transaction() as conn:
            existing = conn.execute(
                "SELECT id FROM machines WHERE ip_address = ? AND port = ?",
                (clean["ip_address"], clean["port"]),
            ).fetchone()
            if existing:
                raise ValueError(
                    f"A machine with {clean['ip_address']}:{clean['port']} already exists."
                )
            cursor = conn.execute(
                """
                INSERT INTO machines (
                    machine_name, college_name, model, ip_address, subnet_mask, port,
                    dhcp_enabled, connection_type, communication_password,
                    connection_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'Disconnected')
                """,
                (
                    clean["machine_name"],
                    college,
                    clean["model"],
                    clean["ip_address"],
                    clean["subnet_mask"],
                    clean["port"],
                    1 if dhcp_enabled else 0,
                    conn_type,
                    clean["communication_password"],
                ),
            )
            machine_id = int(cursor.lastrowid)

        logger.info(
            "Added machine #%d '%s' (%s:%d)",
            machine_id,
            clean["machine_name"],
            clean["ip_address"],
            clean["port"],
        )
        return machine_id

    def update_machine(
        self,
        machine_id: int,
        machine_name: str,
        ip_address: str,
        port: str | int = 4370,
        model: str = "eSSL X990",
        subnet_mask: str = "255.255.255.0",
        dhcp_enabled: bool = False,
        connection_type: str = "LAN",
        communication_password: str = "0",
        college_name: str | None = None,
    ) -> None:
        """Update an existing machine configuration without altering attendance records."""
        clean = self._validate_machine_fields(
            machine_name, model, ip_address, subnet_mask, port, communication_password
        )
        conn_type = (connection_type or "LAN").strip() or "LAN"

        # Disconnect active socket if connection params changed
        current = self.get_machine(machine_id)
        if not current:
            raise ValueError(f"Machine ID {machine_id} not found.")
        college = (
            current.get("college_name", "")
            if college_name is None
            else str(college_name).strip()
        )
        if (
            current["ip_address"] != clean["ip_address"]
            or int(current["port"]) != clean["port"]
            or str(current["communication_password"]) != clean["communication_password"]
        ):
            self.disconnect_machine(machine_id)

        with self.db.transaction() as conn:
            dup = conn.execute(
                "SELECT id FROM machines WHERE ip_address = ? AND port = ? AND id != ?",
                (clean["ip_address"], clean["port"], machine_id),
            ).fetchone()
            if dup:
                raise ValueError(
                    f"Another machine already uses {clean['ip_address']}:{clean['port']}."
                )
            conn.execute(
                """
                UPDATE machines
                SET machine_name = ?,
                    college_name = ?,
                    model = ?,
                    ip_address = ?,
                    subnet_mask = ?,
                    port = ?,
                    dhcp_enabled = ?,
                    connection_type = ?,
                    communication_password = ?,
                    updated_at = strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime')
                WHERE id = ?
                """,
                (
                    clean["machine_name"],
                    college,
                    clean["model"],
                    clean["ip_address"],
                    clean["subnet_mask"],
                    clean["port"],
                    1 if dhcp_enabled else 0,
                    conn_type,
                    clean["communication_password"],
                    machine_id,
                ),
            )
        logger.info("Updated machine #%d '%s'", machine_id, clean["machine_name"])

    def delete_machine(self, machine_id: int) -> None:
        """Disconnect and remove a machine (cascades its raw attendance logs)."""
        self.disconnect_machine(machine_id)
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM machines WHERE id = ?", (machine_id,))
        logger.info("Deleted machine #%d", machine_id)

    def _set_status(
        self,
        machine_id: int,
        status: str,
        firmware_version: str | None = None,
        serial_number: str | None = None,
    ) -> None:
        with self.db.transaction() as conn:
            if firmware_version is not None or serial_number is not None:
                conn.execute(
                    """
                    UPDATE machines
                    SET connection_status = ?,
                        firmware_version = COALESCE(?, firmware_version),
                        serial_number = COALESCE(?, serial_number),
                        updated_at = strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime')
                    WHERE id = ?
                    """,
                    (status, firmware_version, serial_number, machine_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE machines
                    SET connection_status = ?,
                        updated_at = strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime')
                    WHERE id = ?
                    """,
                    (status, machine_id),
                )

    def mark_last_sync(self, machine_id: int, timestamp_str: str | None = None) -> str:
        """Persist the latest successful synchronization timestamp."""
        ts = timestamp_str or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE machines
                SET last_sync = ?,
                    updated_at = strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime')
                WHERE id = ?
                """,
                (ts, machine_id),
            )
        return ts

    def _open_zk_session(
        self, ip_address: str, port: int, password: str, timeout: int
    ) -> Any:
        """Establish a ZKTeco/eSSL TCP session (with clean error mapping)."""
        pwd_int = int(password or "0")
        # Fast TCP availability probe unless using a custom test factory
        if self._zk_factory is ZK:
            try:
                with socket.create_connection((ip_address, port), timeout=min(timeout, 5)):
                    pass
            except socket.timeout as exc:
                raise ConnectionError(
                    f"Connection timed out reaching {ip_address}:{port}."
                ) from exc
            except OSError as exc:
                raise ConnectionError(
                    f"Cannot reach {ip_address}:{port} ({exc})."
                ) from exc

        zk = self._zk_factory(
            ip_address,
            port=port,
            timeout=timeout,
            password=pwd_int,
            force_udp=False,
            ommit_ping=True,
        )
        try:
            conn = zk.connect()
            return conn
        except ZKErrorResponse as exc:
            msg = str(exc)
            if "Unauthenticated" in msg or "auth" in msg.lower():
                raise PermissionError(
                    f"Authentication rejected by {ip_address}:{port}. Check Comm Key."
                ) from exc
            raise ConnectionError(f"Device error at {ip_address}:{port}: {msg}") from exc
        except (ZKNetworkError, ZKError, OSError) as exc:
            raise ConnectionError(
                f"Failed to connect to {ip_address}:{port}: {exc}"
            ) from exc

    def _safe_read_device_metadata(self, conn: Any) -> tuple[str | None, str | None, str | None]:
        fw = serial = name = None
        for attr, setter in (
            ("get_firmware_version", "fw"),
            ("get_serialnumber", "serial"),
            ("get_device_name", "name"),
        ):
            fn = getattr(conn, attr, None)
            if callable(fn):
                try:
                    val = fn()
                    if val is not None:
                        text = str(val).strip("\x00 ").strip()
                        if setter == "fw":
                            fw = text or None
                        elif setter == "serial":
                            serial = text or None
                        else:
                            name = text or None
                except Exception:
                    pass
        return fw, serial, name

    def test_connection_params(
        self,
        ip_address: str,
        port: str | int = 4370,
        communication_password: str = "0",
        timeout: int | None = None,
    ) -> DeviceTestResult:
        """Test connectivity and protocol handshake against IP:port without saving."""
        ok_ip, ip_val = validate_ipv4(ip_address)
        if not ok_ip:
            return DeviceTestResult(False, str(ip_val))
        ok_port, port_val = validate_port(port)
        if not ok_port:
            return DeviceTestResult(False, str(port_val))
        ok_pwd, pwd_val = validate_comm_password(communication_password)
        if not ok_pwd:
            return DeviceTestResult(False, str(pwd_val))

        eff_timeout = timeout or self._get_timeout()
        started = datetime.now()
        conn = None
        try:
            conn = self._open_zk_session(
                str(ip_val), int(port_val), str(pwd_val), eff_timeout
            )
            fw, serial, dev_name = self._safe_read_device_metadata(conn)
            latency_ms = int((datetime.now() - started).total_seconds() * 1000)
            parts = [f"Connected to {ip_val}:{port_val} ({latency_ms} ms)"]
            if dev_name:
                parts.append(f"Device: {dev_name}")
            if serial:
                parts.append(f"SN: {serial}")
            if fw:
                parts.append(f"FW: {fw}")
            return DeviceTestResult(
                success=True,
                message=" | ".join(parts),
                firmware_version=fw,
                serial_number=serial,
                device_name=dev_name,
                latency_ms=latency_ms,
            )
        except Exception as exc:
            logger.warning("Test connection failed for %s:%s: %s", ip_val, port_val, exc)
            return DeviceTestResult(False, str(exc))
        finally:
            if conn is not None:
                try:
                    conn.disconnect()
                except Exception:
                    pass

    def test_machine_connection(self, machine_id: int) -> DeviceTestResult:
        """Test connectivity to a stored machine and update its DB metadata if reachable."""
        machine = self.get_machine(machine_id)
        if not machine:
            return DeviceTestResult(False, f"Machine ID {machine_id} not found.")

        result = self.test_connection_params(
            machine["ip_address"],
            machine["port"],
            machine["communication_password"],
        )
        if result.success:
            # Update metadata; keep live status accurate
            with self._conn_lock:
                status = (
                    "Connected"
                    if machine_id in self._active_connections
                    else "Reachable"
                )
            self._set_status(
                machine_id,
                status,
                firmware_version=result.firmware_version,
                serial_number=result.serial_number,
            )
        else:
            with self._conn_lock:
                self._active_connections.pop(machine_id, None)
            self._set_status(machine_id, "Error")
        return result

    def connect_machine(self, machine_id: int) -> DeviceTestResult:
        """Open and retain a live protocol session to a machine."""
        machine = self.get_machine(machine_id)
        if not machine:
            return DeviceTestResult(False, f"Machine ID {machine_id} not found.")

        with self._conn_lock:
            existing = self._active_connections.get(machine_id)
            if existing is not None:
                try:
                    fw, serial, dev_name = self._safe_read_device_metadata(existing)
                    self._set_status(machine_id, "Connected", fw, serial)
                    return DeviceTestResult(
                        True,
                        f"Already connected to {machine['machine_name']} ({machine['ip_address']}:{machine['port']}).",
                        firmware_version=fw,
                        serial_number=serial,
                        device_name=dev_name,
                    )
                except Exception:
                    self._active_connections.pop(machine_id, None)

        timeout = self._get_timeout()
        started = datetime.now()
        try:
            conn = self._open_zk_session(
                machine["ip_address"],
                int(machine["port"]),
                machine["communication_password"],
                timeout,
            )
            fw, serial, dev_name = self._safe_read_device_metadata(conn)
            with self._conn_lock:
                self._active_connections[machine_id] = conn
            self._set_status(machine_id, "Connected", fw, serial)
            latency_ms = int((datetime.now() - started).total_seconds() * 1000)
            logger.info(
                "Connected to machine #%d (%s:%s)",
                machine_id,
                machine["ip_address"],
                machine["port"],
            )
            return DeviceTestResult(
                success=True,
                message=f"Connected to {machine['machine_name']} ({latency_ms} ms)",
                firmware_version=fw,
                serial_number=serial,
                device_name=dev_name,
                latency_ms=latency_ms,
            )
        except Exception as exc:
            self._set_status(machine_id, "Error")
            logger.error("Failed connecting to machine #%d: %s", machine_id, exc)
            return DeviceTestResult(False, str(exc))

    def disconnect_machine(self, machine_id: int) -> None:
        """Safely disconnect an active machine session and update status."""
        with self._conn_lock:
            conn = self._active_connections.pop(machine_id, None)
        if conn is not None:
            try:
                conn.disconnect()
            except Exception as exc:
                logger.warning("Disconnect warning for machine #%d: %s", machine_id, exc)

        if self.get_machine(machine_id) is not None:
            self._set_status(machine_id, "Disconnected")
        logger.info("Disconnected machine #%d", machine_id)

    def disconnect_all(self) -> None:
        """Disconnect all open device sessions (called during app shutdown)."""
        with self._conn_lock:
            ids = list(self._active_connections.keys())
        for mid in ids:
            self.disconnect_machine(mid)

    def _get_or_open_session(self, machine_id: int) -> tuple[Any, bool]:
        """Return (conn, opened_temporarily). Reuses live session if connected."""
        with self._conn_lock:
            existing = self._active_connections.get(machine_id)
            if existing is not None:
                return existing, False

        machine = self.get_machine(machine_id)
        if not machine:
            raise ValueError(f"Machine ID {machine_id} not found.")

        conn = self._open_zk_session(
            machine["ip_address"],
            int(machine["port"]),
            machine["communication_password"],
            self._get_timeout(),
        )
        return conn, True

    def fetch_attendance_and_users(
        self, machine_id: int, include_users: bool = True
    ) -> tuple[list[DeviceAttendanceLog], list[DeviceUser], str | None, str | None]:
        """Retrieve real attendance logs and optionally user directory from a device."""
        conn, temporary = self._get_or_open_session(machine_id)
        disabled = False
        try:
            fw, serial, _ = self._safe_read_device_metadata(conn)
            try:
                conn.disable_device()
                disabled = True
            except Exception:
                disabled = False

            raw_logs = conn.get_attendance() or []
            logs: list[DeviceAttendanceLog] = []
            for item in raw_logs:
                ts = getattr(item, "timestamp", None)
                user_id = str(getattr(item, "user_id", "")).strip()
                if not user_id or ts is None:
                    continue
                logs.append(
                    DeviceAttendanceLog(
                        uid=int(getattr(item, "uid", 0) or 0),
                        user_id=user_id,
                        timestamp=ts,
                        status=int(getattr(item, "status", 0) or 0),
                        punch=int(getattr(item, "punch", 0) or 0),
                    )
                )

            users: list[DeviceUser] = []
            if include_users:
                raw_users = conn.get_users() or []
                for u in raw_users:
                    uid_str = str(getattr(u, "user_id", "")).strip()
                    if not uid_str:
                        continue
                    users.append(
                        DeviceUser(
                            uid=int(getattr(u, "uid", 0) or 0),
                            user_id=uid_str,
                            name=str(getattr(u, "name", "") or "").strip(),
                            privilege=int(getattr(u, "privilege", 0) or 0),
                        )
                    )

            self._set_status(
                machine_id,
                "Connected",
                firmware_version=fw,
                serial_number=serial,
            )
            if temporary:
                with self._conn_lock:
                    self._active_connections[machine_id] = conn
            return logs, users, fw, serial
        except Exception:
            if temporary:
                try:
                    conn.disconnect()
                except Exception:
                    pass
                self._set_status(machine_id, "Error")
            raise
        finally:
            if disabled:
                try:
                    conn.enable_device()
                except Exception:
                    pass

    def get_connected_count(self) -> int:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM machines WHERE connection_status = 'Connected'"
            ).fetchone()
            return int(row[0]) if row else 0
