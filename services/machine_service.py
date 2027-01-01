"""Machine configuration CRUD and multi-device eSSL/ZKTeco orchestration service."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable

from database.db_manager import DatabaseManager
from services.device_connection import (
    ConnectionResult,
    DeviceBusyError,
    DeviceConnectionManager,
    format_connection_status,
    is_online_status,
)
from utils.credentials import describe_secret_state, protect_secret, reveal_secret
from utils.logger import get_logger
from utils.validators import (
    validate_comm_password,
    validate_device_name,
    validate_ipv4,
    validate_location,
    validate_port,
    validate_subnet_mask,
)

logger = get_logger("machine_service")

__all__ = [
    "DeviceAttendanceLog",
    "DeviceBusyError",
    "DeviceTestResult",
    "DeviceUser",
    "MachineService",
    "format_connection_status",
    "is_online_status",
]


@dataclass
class DeviceTestResult:
    """Result of testing or connecting to a biometric attendance device."""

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


def _to_test_result(res: ConnectionResult) -> DeviceTestResult:
    return DeviceTestResult(
        success=res.success,
        message=res.message,
        firmware_version=res.firmware_version,
        serial_number=res.serial_number,
        device_name=res.device_name,
        platform=res.platform,
        mac=res.mac,
        user_count=res.user_count,
        attendance_count=res.attendance_count,
        latency_ms=res.latency_ms,
        error_kind=res.error_kind,
    )


class MachineService:
    """Manages biometric machine records and delegates live TCP sessions safely."""

    _MACHINE_PUBLIC_COLUMNS = (
        "id, machine_name, location, college_name, model, ip_address, subnet_mask, port, "
        "dhcp_enabled, connection_type, communication_password, connection_status, "
        "last_sync, last_checked_at, last_error, firmware_version, serial_number, "
        "created_at, updated_at"
    )

    def __init__(
        self,
        db: DatabaseManager,
        zk_factory: Callable[..., Any] | None = None,
    ) -> None:
        self.db = db
        self.connection_manager = DeviceConnectionManager(zk_factory=zk_factory)

    def _get_timeout(self) -> int:
        raw = self.db.get_setting("machine_timeout_seconds", "10")
        try:
            return max(2, min(60, int(raw or 10)))
        except ValueError:
            return 10

    def _serialize_machine_row(self, row: Any) -> dict[str, Any]:
        raw = dict(row)
        stored_secret = raw.pop("communication_password", "0")
        has_custom, is_enc, secret_label = describe_secret_state(stored_secret)
        mid = int(raw["id"])
        status = raw.get("connection_status") or "Disconnected"
        raw["has_password"] = has_custom
        raw["password_protected"] = is_enc
        raw["password_display"] = secret_label
        raw["online_state"] = "Online" if is_online_status(status) else "Offline"
        raw["status_display"] = format_connection_status(status)
        raw["is_live_connected"] = self.connection_manager.is_live_connected(mid)
        raw["active_operation"] = self.connection_manager.get_active_operation(mid)
        return raw

    def _get_machine_secret(self, machine_id: int) -> tuple[dict[str, Any] | None, str]:
        """Internal helper returning (public_machine_dict, decrypted_comm_password)."""
        with self.db.connection() as conn:
            row = conn.execute(
                f"SELECT {self._MACHINE_PUBLIC_COLUMNS} FROM machines WHERE id = ?",
                (machine_id,),
            ).fetchone()
        if not row:
            return None, "0"
        stored_secret = row["communication_password"]
        public = self._serialize_machine_row(row)
        plain_secret = reveal_secret(stored_secret)
        return public, plain_secret

    def list_machines(self) -> list[dict[str, Any]]:
        """Return all configured machines ordered by ID (without plaintext passwords)."""
        with self.db.connection() as conn:
            rows = conn.execute(
                f"SELECT {self._MACHINE_PUBLIC_COLUMNS} FROM machines ORDER BY id ASC"
            ).fetchall()
        return [self._serialize_machine_row(row) for row in rows]

    def get_machine(self, machine_id: int) -> dict[str, Any] | None:
        """Fetch a single machine configuration by ID (without plaintext password)."""
        with self.db.connection() as conn:
            row = conn.execute(
                f"SELECT {self._MACHINE_PUBLIC_COLUMNS} FROM machines WHERE id = ?",
                (machine_id,),
            ).fetchone()
        if not row:
            return None
        return self._serialize_machine_row(row)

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

    def get_device_summary(self) -> dict[str, int]:
        """Return aggregate device status counts for UI summary cards."""
        machines = self.list_machines()
        total = len(machines)
        online = sum(1 for m in machines if is_online_status(m["connection_status"]))
        connected = sum(1 for m in machines if m["connection_status"] == "Connected")
        errors = sum(1 for m in machines if m["connection_status"] == "Error")
        busy = sum(1 for m in machines if m["active_operation"] is not None)
        return {
            "total": total,
            "online": online,
            "connected": connected,
            "offline": total - online,
            "errors": errors,
            "busy": busy,
        }

    def is_device_busy(self, machine_id: int) -> bool:
        return self.connection_manager.is_busy(machine_id)

    def get_active_operation(self, machine_id: int) -> str | None:
        return self.connection_manager.get_active_operation(machine_id)

    def _validate_machine_fields(
        self,
        machine_name: str,
        model: str,
        ip_address: str,
        subnet_mask: str,
        port: str | int,
        communication_password: str | None,
        location: str = "",
    ) -> dict[str, Any]:
        ok_name, name_val = validate_device_name(machine_name)
        if not ok_name:
            raise ValueError(name_val)

        ok_loc, loc_val = validate_location(location)
        if not ok_loc:
            raise ValueError(loc_val)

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

        pwd_val: str | None = None
        if communication_password is not None:
            ok_pwd, validated_pwd = validate_comm_password(communication_password)
            if not ok_pwd:
                raise ValueError(str(validated_pwd))
            pwd_val = validated_pwd

        return {
            "machine_name": name_val,
            "location": loc_val,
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
        location: str = "",
    ) -> int:
        """Validate and insert a new biometric machine into SQLite with encrypted key."""
        clean = self._validate_machine_fields(
            machine_name,
            model,
            ip_address,
            subnet_mask,
            port,
            communication_password if communication_password is not None else "0",
            location=location,
        )
        conn_type = (connection_type or "LAN").strip() or "LAN"
        college = (college_name or "").strip()
        protected_pwd = protect_secret(clean["communication_password"] or "0")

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
                    machine_name, location, college_name, model, ip_address, subnet_mask, port,
                    dhcp_enabled, connection_type, communication_password,
                    connection_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Disconnected')
                """,
                (
                    clean["machine_name"],
                    clean["location"],
                    college,
                    clean["model"],
                    clean["ip_address"],
                    clean["subnet_mask"],
                    clean["port"],
                    1 if dhcp_enabled else 0,
                    conn_type,
                    protected_pwd,
                ),
            )
            machine_id = int(cursor.lastrowid)

        logger.info(
            "Added machine #%d '%s' (%s:%d, location='%s')",
            machine_id,
            clean["machine_name"],
            clean["ip_address"],
            clean["port"],
            clean["location"],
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
        communication_password: str | None = None,
        college_name: str | None = None,
        location: str | None = None,
    ) -> None:
        """Update a machine configuration without altering attendance records.

        Pass ``communication_password=None`` to keep the existing saved password.
        """
        current, current_plain_pwd = self._get_machine_secret(machine_id)
        if not current:
            raise ValueError(f"Machine ID {machine_id} not found.")

        effective_location = (
            current.get("location", "") if location is None else str(location)
        )
        clean = self._validate_machine_fields(
            machine_name,
            model,
            ip_address,
            subnet_mask,
            port,
            communication_password,
            location=effective_location,
        )
        conn_type = (connection_type or "LAN").strip() or "LAN"
        college = (
            current.get("college_name", "")
            if college_name is None
            else str(college_name).strip()
        )
        new_plain_pwd = (
            current_plain_pwd
            if clean["communication_password"] is None
            else clean["communication_password"]
        )
        connection_changed = (
            current["ip_address"] != clean["ip_address"]
            or int(current["port"]) != clean["port"]
            or current_plain_pwd != new_plain_pwd
        )

        # Validate duplicate IP:port before touching live session
        with self.db.connection() as conn:
            dup = conn.execute(
                "SELECT id FROM machines WHERE ip_address = ? AND port = ? AND id != ?",
                (clean["ip_address"], clean["port"], machine_id),
            ).fetchone()
            if dup:
                raise ValueError(
                    f"Another machine already uses {clean['ip_address']}:{clean['port']}."
                )

        if connection_changed:
            with self.connection_manager.acquire_device(
                machine_id, "updating", label=current["machine_name"]
            ):
                self.connection_manager.drop_session(machine_id)
                self._apply_machine_update(
                    machine_id,
                    clean,
                    college,
                    conn_type,
                    dhcp_enabled,
                    new_plain_pwd,
                    reset_status=True,
                )
        else:
            self._apply_machine_update(
                machine_id,
                clean,
                college,
                conn_type,
                dhcp_enabled,
                new_plain_pwd if communication_password is not None else None,
                reset_status=False,
            )

        logger.info("Updated machine #%d '%s'", machine_id, clean["machine_name"])

    def _apply_machine_update(
        self,
        machine_id: int,
        clean: dict[str, Any],
        college: str,
        conn_type: str,
        dhcp_enabled: bool,
        plain_password_to_save: str | None,
        reset_status: bool,
    ) -> None:
        with self.db.transaction() as conn:
            if plain_password_to_save is not None:
                protected_pwd = protect_secret(plain_password_to_save)
                if reset_status:
                    conn.execute(
                        """
                        UPDATE machines
                        SET machine_name = ?,
                            location = ?,
                            college_name = ?,
                            model = ?,
                            ip_address = ?,
                            subnet_mask = ?,
                            port = ?,
                            dhcp_enabled = ?,
                            connection_type = ?,
                            communication_password = ?,
                            connection_status = 'Disconnected',
                            last_error = NULL,
                            updated_at = strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime')
                        WHERE id = ?
                        """,
                        (
                            clean["machine_name"],
                            clean["location"],
                            college,
                            clean["model"],
                            clean["ip_address"],
                            clean["subnet_mask"],
                            clean["port"],
                            1 if dhcp_enabled else 0,
                            conn_type,
                            protected_pwd,
                            machine_id,
                        ),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE machines
                        SET machine_name = ?,
                            location = ?,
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
                            clean["location"],
                            college,
                            clean["model"],
                            clean["ip_address"],
                            clean["subnet_mask"],
                            clean["port"],
                            1 if dhcp_enabled else 0,
                            conn_type,
                            protected_pwd,
                            machine_id,
                        ),
                    )
            else:
                conn.execute(
                    """
                    UPDATE machines
                    SET machine_name = ?,
                        location = ?,
                        college_name = ?,
                        model = ?,
                        ip_address = ?,
                        subnet_mask = ?,
                        port = ?,
                        dhcp_enabled = ?,
                        connection_type = ?,
                        updated_at = strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime')
                    WHERE id = ?
                    """,
                    (
                        clean["machine_name"],
                        clean["location"],
                        college,
                        clean["model"],
                        clean["ip_address"],
                        clean["subnet_mask"],
                        clean["port"],
                        1 if dhcp_enabled else 0,
                        conn_type,
                        machine_id,
                    ),
                )

    def delete_machine(self, machine_id: int) -> None:
        """Safely disconnect and remove a machine (cascades its raw attendance logs)."""
        machine = self.get_machine(machine_id)
        if not machine:
            raise ValueError(f"Machine ID {machine_id} not found.")
        with self.connection_manager.acquire_device(
            machine_id, "deleting", label=machine["machine_name"]
        ):
            self.connection_manager.drop_session(machine_id)
            with self.db.transaction() as conn:
                conn.execute("DELETE FROM machines WHERE id = ?", (machine_id,))
        logger.info("Deleted machine #%d '%s'", machine_id, machine["machine_name"])

    def _set_status(
        self,
        machine_id: int,
        status: str,
        firmware_version: str | None = None,
        serial_number: str | None = None,
        last_error: str | None = None,
        update_checked_at: bool = False,
        clear_error: bool = False,
    ) -> None:
        checked_at = (
            datetime.now().strftime("%Y-%m-%d %H:%M:%S") if update_checked_at else None
        )
        with self.db.transaction() as conn:
            if clear_error:
                err_sql = "last_error = NULL"
                err_params: list[Any] = []
            elif last_error is not None:
                err_sql = "last_error = ?"
                err_params = [str(last_error)[:500]]
            else:
                err_sql = "last_error = last_error"
                err_params = []

            if checked_at is not None:
                conn.execute(
                    f"""
                    UPDATE machines
                    SET connection_status = ?,
                        firmware_version = COALESCE(?, firmware_version),
                        serial_number = COALESCE(?, serial_number),
                        last_checked_at = ?,
                        {err_sql},
                        updated_at = strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime')
                    WHERE id = ?
                    """,
                    [status, firmware_version, serial_number, checked_at, *err_params, machine_id],
                )
            else:
                conn.execute(
                    f"""
                    UPDATE machines
                    SET connection_status = ?,
                        firmware_version = COALESCE(?, firmware_version),
                        serial_number = COALESCE(?, serial_number),
                        {err_sql},
                        updated_at = strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime')
                    WHERE id = ?
                    """,
                    [status, firmware_version, serial_number, *err_params, machine_id],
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

    def test_connection_params(
        self,
        ip_address: str,
        port: str | int = 4370,
        communication_password: str | None = "0",
        timeout: int | None = None,
        machine_id: int | None = None,
    ) -> DeviceTestResult:
        """Test connectivity and protocol handshake against IP:port without saving.

        When ``communication_password`` is None and ``machine_id`` is supplied, the
        device's stored (encrypted) key is used internally without exposing it to UI.
        """
        effective_pwd = communication_password
        if effective_pwd is None:
            if machine_id is not None:
                _m, stored_plain = self._get_machine_secret(machine_id)
                effective_pwd = stored_plain
            else:
                effective_pwd = "0"

        eff_timeout = timeout if timeout is not None else self._get_timeout()
        res = self.connection_manager.test_endpoint(
            ip_address=ip_address,
            port=port,
            password=effective_pwd,
            timeout=eff_timeout,
            include_counts=True,
        )
        return _to_test_result(res)

    def test_machine_connection(self, machine_id: int) -> DeviceTestResult:
        """Test connectivity to a stored machine without colliding with active operations."""
        machine, plain_pwd = self._get_machine_secret(machine_id)
        if not machine:
            return DeviceTestResult(False, f"Machine ID {machine_id} not found.", error_kind="invalid_input")

        try:
            with self.connection_manager.acquire_device(
                machine_id, "testing", label=machine["machine_name"]
            ):
                # If already holding a live session, probe it directly instead of opening a second socket
                if self.connection_manager.is_live_connected(machine_id):
                    conn_res = self.connection_manager.connect_device(
                        machine_id=machine_id,
                        machine_name=machine["machine_name"],
                        ip_address=machine["ip_address"],
                        port=int(machine["port"]),
                        password=plain_pwd,
                        timeout=self._get_timeout(),
                    )
                    if conn_res.success:
                        self._set_status(
                            machine_id,
                            "Connected",
                            firmware_version=conn_res.firmware_version,
                            serial_number=conn_res.serial_number,
                            update_checked_at=True,
                            clear_error=True,
                        )
                    else:
                        self._set_status(
                            machine_id,
                            "Error",
                            last_error=conn_res.message,
                            update_checked_at=True,
                        )
                    return _to_test_result(conn_res)

                conn_res = self.connection_manager.test_endpoint(
                    ip_address=machine["ip_address"],
                    port=int(machine["port"]),
                    password=plain_pwd,
                    timeout=self._get_timeout(),
                    include_counts=True,
                )
                if conn_res.success:
                    self._set_status(
                        machine_id,
                        "Reachable",
                        firmware_version=conn_res.firmware_version,
                        serial_number=conn_res.serial_number,
                        update_checked_at=True,
                        clear_error=True,
                    )
                else:
                    self.connection_manager.drop_session(machine_id)
                    self._set_status(
                        machine_id,
                        "Error",
                        last_error=conn_res.message,
                        update_checked_at=True,
                    )
                return _to_test_result(conn_res)
        except DeviceBusyError as exc:
            return DeviceTestResult(False, str(exc), error_kind="busy")

    def check_all_machines_status(self, max_workers: int = 5) -> list[dict[str, Any]]:
        """Probe all configured machines concurrently (bounded pool) and return outcomes."""
        machines = self.list_machines()
        if not machines:
            return []

        results: dict[int, dict[str, Any]] = {}
        workers = max(1, min(max_workers, len(machines)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            future_map = {
                pool.submit(self.test_machine_connection, int(m["id"])): m
                for m in machines
            }
            for future in as_completed(future_map):
                m = future_map[future]
                mid = int(m["id"])
                try:
                    res = future.result()
                except Exception as exc:
                    res = DeviceTestResult(False, str(exc), error_kind="network")
                results[mid] = {
                    "machine_id": mid,
                    "machine_name": m["machine_name"],
                    "result": res,
                }
        return [results[int(m["id"])] for m in machines]

    def connect_machine(self, machine_id: int) -> DeviceTestResult:
        """Open and retain a verified live protocol session to a machine."""
        machine, plain_pwd = self._get_machine_secret(machine_id)
        if not machine:
            return DeviceTestResult(False, f"Machine ID {machine_id} not found.", error_kind="invalid_input")

        try:
            with self.connection_manager.acquire_device(
                machine_id, "connecting", label=machine["machine_name"]
            ):
                conn_res = self.connection_manager.connect_device(
                    machine_id=machine_id,
                    machine_name=machine["machine_name"],
                    ip_address=machine["ip_address"],
                    port=int(machine["port"]),
                    password=plain_pwd,
                    timeout=self._get_timeout(),
                )
                if conn_res.success:
                    self._set_status(
                        machine_id,
                        "Connected",
                        firmware_version=conn_res.firmware_version,
                        serial_number=conn_res.serial_number,
                        update_checked_at=True,
                        clear_error=True,
                    )
                else:
                    self._set_status(
                        machine_id,
                        "Error",
                        last_error=conn_res.message,
                        update_checked_at=True,
                    )
                return _to_test_result(conn_res)
        except DeviceBusyError as exc:
            return DeviceTestResult(False, str(exc), error_kind="busy")

    def disconnect_machine(self, machine_id: int) -> DeviceTestResult:
        """Safely disconnect an active machine session and update status."""
        machine = self.get_machine(machine_id)
        if not machine:
            return DeviceTestResult(False, f"Machine ID {machine_id} not found.", error_kind="invalid_input")
        try:
            with self.connection_manager.acquire_device(
                machine_id, "disconnecting", label=machine["machine_name"]
            ):
                self.connection_manager.drop_session(machine_id)
                self._set_status(machine_id, "Disconnected", clear_error=True)
            logger.info("Disconnected machine #%d '%s'", machine_id, machine["machine_name"])
            return DeviceTestResult(True, f"Disconnected '{machine['machine_name']}'.")
        except DeviceBusyError as exc:
            return DeviceTestResult(False, str(exc), error_kind="busy")

    def disconnect_all(self) -> None:
        """Disconnect all open device sessions (called during app shutdown)."""
        ids = self.connection_manager.disconnect_all()
        for mid in ids:
            if self.get_machine(mid) is not None:
                self._set_status(mid, "Disconnected")

    def _fetch_from_device_locked(
        self, machine_id: int, machine: dict[str, Any], plain_pwd: str, include_users: bool
    ) -> tuple[list[DeviceAttendanceLog], list[DeviceUser], str | None, str | None]:
        conn, temporary = self.connection_manager.get_or_open_session(
            machine_id=machine_id,
            ip_address=machine["ip_address"],
            port=int(machine["port"]),
            password=plain_pwd,
            timeout=self._get_timeout(),
        )
        disabled = False
        try:
            info = self.connection_manager.read_device_info(conn, include_counts=False)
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

            if temporary:
                self.connection_manager.promote_session(machine_id, conn)

            self._set_status(
                machine_id,
                "Connected",
                firmware_version=info.firmware_version,
                serial_number=info.serial_number,
                update_checked_at=True,
                clear_error=True,
            )
            return logs, users, info.firmware_version, info.serial_number
        except Exception as exc:
            if temporary:
                try:
                    conn.disconnect()
                except Exception:
                    pass
            else:
                self.connection_manager.drop_session(machine_id)
            self._set_status(
                machine_id,
                "Error",
                last_error=str(exc),
                update_checked_at=True,
            )
            raise
        finally:
            if disabled:
                try:
                    conn.enable_device()
                except Exception:
                    pass

    def fetch_attendance_and_users(
        self,
        machine_id: int,
        include_users: bool = True,
        acquire_lock: bool = True,
    ) -> tuple[list[DeviceAttendanceLog], list[DeviceUser], str | None, str | None]:
        """Retrieve real attendance logs and optionally user directory from a device."""
        machine, plain_pwd = self._get_machine_secret(machine_id)
        if not machine:
            raise ValueError(f"Machine ID {machine_id} not found.")

        if acquire_lock:
            with self.connection_manager.acquire_device(
                machine_id, "syncing", label=machine["machine_name"]
            ):
                return self._fetch_from_device_locked(
                    machine_id, machine, plain_pwd, include_users
                )
        return self._fetch_from_device_locked(
            machine_id, machine, plain_pwd, include_users
        )

    def get_connected_count(self) -> int:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM machines WHERE connection_status = 'Connected'"
            ).fetchone()
            return int(row[0]) if row else 0
