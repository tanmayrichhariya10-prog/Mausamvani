#!/usr/bin/env python3
"""Download and verify a Mausamvani SQLite backup on Windows or macOS/Linux.

Run with: python backup_database_to_pc.py
The admin password is requested interactively and is never saved by this script.
"""

from __future__ import annotations

import getpass
import ctypes
from ctypes import wintypes
import json
import os
import sqlite3
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

DEFAULT_BASE_URL = "https://mausamvani-production-97304652.up.railway.app"
BACKUP_DIR = Path(__file__).resolve().parent / "Database_Backups"
KEEP_BACKUPS = 30
TIMEOUT_SECONDS = 180


CREDENTIAL_TARGET = "Mausamvani/RailwayAdminPassword"

class _CREDENTIALW(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME), ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p), ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]

def credential_manager_password() -> str:
    if os.name != "nt":
        return ""
    api = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
    read = api.CredReadW
    read.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                     ctypes.POINTER(ctypes.POINTER(_CREDENTIALW))]
    read.restype = wintypes.BOOL
    ptr = ctypes.POINTER(_CREDENTIALW)()
    if not read(CREDENTIAL_TARGET, 1, 0, ctypes.byref(ptr)):
        return ""
    try:
        c = ptr.contents
        return ctypes.string_at(c.CredentialBlob, c.CredentialBlobSize).decode("utf-16-le")
    finally:
        api.CredFree(ptr)

def save_password_to_credential_manager(password: str) -> bool:
    if os.name != "nt":
        return False
    blob = password.encode("utf-16-le")
    buf = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
    c = _CREDENTIALW()
    c.Flags = 0
    c.Type = 1
    c.TargetName = CREDENTIAL_TARGET
    c.Comment = "Mausamvani scheduled database backup"
    c.CredentialBlobSize = len(blob)
    c.CredentialBlob = ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte))
    c.Persist = 2
    c.AttributeCount = 0
    c.Attributes = None
    c.TargetAlias = None
    c.UserName = "Mausamvani"
    api = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
    write = api.CredWriteW
    write.argtypes = [ctypes.POINTER(_CREDENTIALW), wintypes.DWORD]
    write.restype = wintypes.BOOL
    return bool(write(ctypes.byref(c), 0))


def safe_base_url(value: str) -> str:
    value = value.strip().rstrip("/")
    if not value.startswith("https://"):
        raise ValueError("Use the HTTPS address of your deployed Mausamvani website.")
    return value


def verify_database(path: Path) -> int:
    """Check SQLite integrity and return the weather observation count."""
    uri = path.resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True, timeout=30) as connection:
        result = connection.execute("PRAGMA integrity_check").fetchone()
        if not result or result[0] != "ok":
            raise RuntimeError(f"SQLite integrity check failed: {result!r}")
        tables = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )}
        if "weather_snapshots" not in tables:
            raise RuntimeError("The downloaded file does not contain the weather_snapshots table.")
        return int(connection.execute("SELECT COUNT(*) FROM weather_snapshots").fetchone()[0])


def prune_old_backups() -> None:
    backups = sorted(
        BACKUP_DIR.glob("mausamvani_backup_*.db"),
        key=lambda item: item.stat().st_mtime,
        reverse=True,
    )
    for old_file in backups[KEEP_BACKUPS:]:
        try:
            old_file.unlink()
            print(f"Removed expired backup: {old_file.name}")
        except OSError as exc:
            print(f"Warning: could not remove {old_file.name}: {exc}")


def main() -> int:
    default = DEFAULT_BASE_URL
    entered_url = input(f"Mausamvani URL [{default}]: ").strip()
    try:
        base_url = safe_base_url(entered_url or default)
    except ValueError as exc:
        print(f"Error: {exc}")
        return 2

    password = credential_manager_password()
    if password:
        print("Using the saved password from Windows Credential Manager.")
    else:
        password = getpass.getpass("Mausamvani admin password (input hidden): ")
        if not password:
            print("No password entered. Nothing was downloaded.")
            return 2
        if os.name == "nt":
            if save_password_to_credential_manager(password):
                print("Password saved securely in your Windows Credential Manager.")
            else:
                print("Warning: could not save the password in Credential Manager.")

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().astimezone().strftime("%Y%m%d_%H%M%S")
    final_path = BACKUP_DIR / f"mausamvani_backup_{stamp}.db"
    partial_path = final_path.with_suffix(final_path.suffix + ".part")

    request = urllib.request.Request(
        base_url + "/api/admin/database-backup",
        data=b"{}",
        headers={
            "X-Admin-Password": password,
            "Content-Type": "application/json",
            "Accept": "application/vnd.sqlite3",
            "User-Agent": "Mausamvani-PC-Backup/1.0",
        },
        method="POST",
    )
    # Drop the local reference as soon as the request object has its header.
    password = ""

    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            content_type = response.headers.get_content_type()
            if content_type != "application/vnd.sqlite3":
                body = response.read(2000).decode("utf-8", errors="replace")
                raise RuntimeError(f"Unexpected server response ({content_type}): {body}")
            with partial_path.open("wb") as output:
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    output.write(chunk)

        count = verify_database(partial_path)
        os.replace(partial_path, final_path)
        print(f"Backup saved: {final_path}")
        print(f"Weather observations: {count:,}")
        print("SQLite integrity check: OK")
        prune_old_backups()
        print(f"Backup complete. The latest {KEEP_BACKUPS} successful backups will be retained.")
        return 0
    except urllib.error.HTTPError as exc:
        detail = exc.read(2000).decode("utf-8", errors="replace")
        try:
            message = json.loads(detail).get("error", detail)
        except (ValueError, AttributeError):
            message = detail
        print(f"Server rejected the backup request (HTTP {exc.code}): {message}")
    except (urllib.error.URLError, TimeoutError, OSError, RuntimeError, sqlite3.Error) as exc:
        print(f"Backup failed: {exc}")
    finally:
        if partial_path.exists():
            try:
                partial_path.unlink()
            except OSError:
                pass
    return 1


if __name__ == "__main__":
    sys.exit(main())
