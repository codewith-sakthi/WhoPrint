-- WhoPrint SQLite Database Schema
-- Stores biometric machines, student directory, raw attendance punches, and persistent settings.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS machines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    machine_name TEXT NOT NULL,
    college_name TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT 'eSSL X990',
    ip_address TEXT NOT NULL,
    subnet_mask TEXT NOT NULL DEFAULT '255.255.255.0',
    port INTEGER NOT NULL DEFAULT 4370,
    dhcp_enabled INTEGER NOT NULL DEFAULT 0,
    connection_type TEXT NOT NULL DEFAULT 'LAN',
    communication_password TEXT NOT NULL DEFAULT '0',
    connection_status TEXT NOT NULL DEFAULT 'Disconnected',
    last_sync TEXT DEFAULT NULL,
    firmware_version TEXT DEFAULT NULL,
    serial_number TEXT DEFAULT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime')),
    CONSTRAINT uq_machines_ip_port UNIQUE (ip_address, port)
);

CREATE TABLE IF NOT EXISTS students (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id TEXT NOT NULL UNIQUE,
    student_name TEXT NOT NULL,
    department TEXT NOT NULL DEFAULT '',
    college TEXT NOT NULL DEFAULT '',
    year TEXT NOT NULL DEFAULT '',
    section TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS attendance_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    machine_id INTEGER NOT NULL,
    student_id TEXT NOT NULL,
    punch_datetime TEXT NOT NULL,
    punch_date TEXT NOT NULL,
    punch_status TEXT NOT NULL DEFAULT 'UNKNOWN',
    raw_status INTEGER DEFAULT NULL,
    raw_punch INTEGER DEFAULT NULL,
    uid INTEGER DEFAULT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime')),
    FOREIGN KEY (machine_id) REFERENCES machines(id) ON DELETE CASCADE,
    CONSTRAINT uq_attendance_unique_punch UNIQUE (machine_id, student_id, punch_datetime)
);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime'))
);

CREATE INDEX IF NOT EXISTS idx_students_student_id ON students(student_id);
CREATE INDEX IF NOT EXISTS idx_students_department ON students(department);
CREATE INDEX IF NOT EXISTS idx_students_college ON students(college);
CREATE INDEX IF NOT EXISTS idx_machines_college ON machines(college_name);
CREATE INDEX IF NOT EXISTS idx_attendance_machine_id ON attendance_logs(machine_id);
CREATE INDEX IF NOT EXISTS idx_attendance_student_id ON attendance_logs(student_id);
CREATE INDEX IF NOT EXISTS idx_attendance_punch_date ON attendance_logs(punch_date);
CREATE INDEX IF NOT EXISTS idx_attendance_machine_date ON attendance_logs(machine_id, punch_date);
CREATE INDEX IF NOT EXISTS idx_attendance_student_date ON attendance_logs(student_id, punch_date);
