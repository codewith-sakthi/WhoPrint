"""Synchronization service coordinating device log pulls and SQLite transactions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from database.db_manager import DatabaseManager
from services.attendance_service import (
    IN_PUNCH_CODES,
    OT_IN_PUNCH_CODES,
    OT_OUT_PUNCH_CODES,
    OUT_PUNCH_CODES,
)
from services.device_connection import DeviceBusyError
from services.machine_service import DeviceAttendanceLog, MachineService
from utils.logger import get_logger

logger = get_logger("sync_service")


@dataclass
class SyncResult:
    """Outcome summary for synchronizing a single machine."""

    machine_id: int
    machine_name: str
    success: bool
    message: str
    fetched_count: int = 0
    inserted_count: int = 0
    duplicate_count: int = 0
    users_fetched: int = 0
    users_added: int = 0
    synced_at: str | None = None


def _map_punch_status_label(log: DeviceAttendanceLog) -> str:
    if log.punch in IN_PUNCH_CODES:
        return "CHECK_IN"
    if log.punch in OUT_PUNCH_CODES:
        return "CHECK_OUT"
    if log.punch in OT_IN_PUNCH_CODES:
        return "OT_IN"
    if log.punch in OT_OUT_PUNCH_CODES:
        return "OT_OUT"
    return "PUNCH"


class SyncService:
    """Pulls real attendance records from machines into SQLite with duplicate prevention."""

    def __init__(self, db: DatabaseManager, machine_service: MachineService) -> None:
        self.db = db
        self.machine_service = machine_service

    def sync_machine(
        self, machine_id: int, sync_users: bool | None = None
    ) -> SyncResult:
        """Synchronize attendance logs (and optionally machine users) for one machine."""
        machine = self.machine_service.get_machine(machine_id)
        if not machine:
            return SyncResult(
                machine_id=machine_id,
                machine_name=f"Machine #{machine_id}",
                success=False,
                message=f"Machine ID {machine_id} not found.",
            )

        if sync_users is None:
            sync_users = (
                self.db.get_setting("auto_sync_users_on_sync", "false") == "true"
            )

        try:
            with self.machine_service.connection_manager.acquire_device(
                machine_id, "syncing", label=machine["machine_name"]
            ):
                try:
                    logs, users, _fw, _serial = self.machine_service.fetch_attendance_and_users(
                        machine_id, include_users=bool(sync_users), acquire_lock=False
                    )
                except Exception as exc:
                    logger.error(
                        "Sync failed for machine #%d (%s): %s",
                        machine_id,
                        machine["machine_name"],
                        exc,
                    )
                    return SyncResult(
                        machine_id=machine_id,
                        machine_name=machine["machine_name"],
                        success=False,
                        message=str(exc),
                    )

                inserted = 0
                duplicates = 0
                users_added = 0
                synced_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

                with self.db.transaction() as conn:
                    for log in logs:
                        punch_dt_str = log.timestamp.strftime("%Y-%m-%d %H:%M:%S")
                        punch_date_str = log.timestamp.strftime("%Y-%m-%d")
                        punch_label = _map_punch_status_label(log)
                        cur = conn.execute(
                            """
                            INSERT OR IGNORE INTO attendance_logs (
                                machine_id, student_id, punch_datetime, punch_date,
                                punch_status, raw_status, raw_punch, uid
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                machine_id,
                                log.user_id,
                                punch_dt_str,
                                punch_date_str,
                                punch_label,
                                log.status,
                                log.punch,
                                log.uid,
                            ),
                        )
                        if cur.rowcount > 0:
                            inserted += 1
                        else:
                            duplicates += 1

                    if sync_users and users:
                        for u in users:
                            if not u.name:
                                continue
                            cur_u = conn.execute(
                                """
                                INSERT OR IGNORE INTO students (student_id, student_name)
                                VALUES (?, ?)
                                """,
                                (u.user_id, u.name),
                            )
                            if cur_u.rowcount > 0:
                                users_added += 1

                    conn.execute(
                        """
                        UPDATE machines
                        SET last_sync = ?,
                            updated_at = strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime')
                        WHERE id = ?
                        """,
                        (synced_at, machine_id),
                    )
        except DeviceBusyError as exc:
            logger.warning(
                "Skipped sync for busy machine #%d (%s): %s",
                machine_id,
                machine["machine_name"],
                exc,
            )
            return SyncResult(
                machine_id=machine_id,
                machine_name=machine["machine_name"],
                success=False,
                message=str(exc),
            )

        msg = (
            f"Synced {machine['machine_name']}: "
            f"{inserted} new, {duplicates} duplicates skipped (total {len(logs)} on device)."
        )
        if sync_users:
            msg += f" Added {users_added} new student name(s) from device."
        logger.info(msg)

        return SyncResult(
            machine_id=machine_id,
            machine_name=machine["machine_name"],
            success=True,
            message=msg,
            fetched_count=len(logs),
            inserted_count=inserted,
            duplicate_count=duplicates,
            users_fetched=len(users),
            users_added=users_added,
            synced_at=synced_at,
        )

    def sync_all_machines(self, sync_users: bool | None = None) -> list[SyncResult]:
        """Synchronize every configured machine sequentially and return per-machine results."""
        machines = self.machine_service.list_machines()
        results: list[SyncResult] = []
        for m in machines:
            results.append(self.sync_machine(int(m["id"]), sync_users=sync_users))
        return results
