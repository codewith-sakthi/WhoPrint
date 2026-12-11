# WhoPrint — Multi-Machine Student Attendance Management System

**WhoPrint** is a lightweight Windows desktop application built with Python, CustomTkinter, SQLite, and `pyzk` to manage attendance across multiple eSSL / ZKTeco biometric devices over TCP/IP from one unified dashboard.

## Features

- **Multi-Machine IP Management**: Configure, edit, delete, test, connect, disconnect, and synchronize multiple biometric devices (pre-seeded with `Main Attendance Machine`, `eSSL X990`, `192.168.6.202:4370`).
- **Unified & Individual Views**: Switch between **All Machines** (combined register) or individual devices without restarting.
- **Persistent SQLite Storage**: Stored safely in `%LOCALAPPDATA%\WhoPrint\data\whoprint.db` (never inside temporary PyInstaller extraction directories), with transactional sync and unique constraints to prevent duplicate punches.
- **Configurable Attendance Classification**: Respects reliable device IN/OUT punch codes and provides configurable rules (`Auto Device + First-In/Last-Out`, `Device Code Only`, `First-In / Last-Out`, `Time Cutoff`) plus raw punch timestamp & code inspection.
- **Combined Date, Machine & Student Filtering**: Today, Yesterday, This Week, This Month, and Custom Date Range combined with Machine, Student ID, Student Name, and Department filters.
- **Student Directory & ID Mapping**: Add/edit/delete students, CSV import/export, and one-click mapping for unmapped biometric IDs (`Unknown Student`).
- **Filtered Reports & Exports**: Export only currently filtered records to **CSV** or formatted **Excel (.xlsx)**.
- **Settings & Backup**: Theme switching (Dark/Light), device timeout, classification configuration, export folder, and SQLite hot backup/restore.

## Requirements

- Windows 10 or Windows 11
- Python 3.11+ (if running from source)
- Network connectivity to eSSL / ZKTeco biometric devices on TCP Port `4370` (local LAN mode, not ADMS push mode)

## Running From Source

```bat
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

## Running Automated Tests

```bat
.venv\Scripts\pytest.exe -v
```

## Building `WhoPrint.exe`

Run the automated build script:

```bat
build.bat
```

This creates:
- One-folder test build in `dist\WhoPrint\WhoPrint.exe`
- Standalone executable `dist\WhoPrint.exe` (windowed GUI with custom WhoPrint icon and bundled assets)
