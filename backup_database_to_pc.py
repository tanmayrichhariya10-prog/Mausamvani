#!/usr/bin/env python3
"""Download and verify Mausamvani backups; supports unattended Windows Task Scheduler runs."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import getpass
import json
import os
import shutil
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from datetime import datetime
from pathlib import Path

DEFAULT_BASE_URL = "https://mausamvani-production-97304652.up.railway.app"
BACKUP_DIR = Path(__file__).resolve().parent / "Database_Backups"
KEEP_BACKUPS = 30
TIMEOUT_SECONDS = 180
CREDENTIAL_TARGET = "Mausamvani_Automatic_Database_Backup"


def credential_api():
    if os.name != "nt":
        raise RuntimeError("Windows Credential Manager is available only on Windows.")
    class CREDENTIALW(ctypes.Structure):
        _fields_ = [
            ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
            ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
            ("LastWritten", wintypes.FILETIME), ("CredentialBlobSize", wintypes.DWORD),
            ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
            ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD),
            ("Attributes", ctypes.c_void_p), ("TargetAlias", wintypes.LPWSTR),
            ("UserName", wintypes.LPWSTR),
        ]
    advapi = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
    advapi.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                 ctypes.POINTER(ctypes.POINTER(CREDENTIALW))]
    advapi.CredReadW.restype = wintypes.BOOL
    advapi.CredWriteW.argtypes = [ctypes.POINTER(CREDENTIALW), wintypes.DWORD]
    advapi.CredWriteW.restype = wintypes.BOOL
    advapi.CredFree.argtypes = [ctypes.c_void_p]
    return advapi, CREDENTIALW


def read_saved_password() -> str | None:
    advapi, CREDENTIALW = credential_api()
    pointer = ctypes.POINTER(CREDENTIALW)()
    if not advapi.CredReadW(CREDENTIAL_TARGET, 1, 0, ctypes.byref(pointer)):
        return None
    try:
        item = pointer.contents
        raw = ctypes.string_at(item.CredentialBlob, item.CredentialBlobSize)
        return raw.decode("utf-16-le").rstrip("\x00")
    finally:
        advapi.CredFree(pointer)


def save_password(password: str) -> None:
    advapi, CREDENTIALW = credential_api()
    encoded = (password + "\x00").encode("utf-16-le")
    blob = (ctypes.c_ubyte * len(encoded)).from_buffer_copy(encoded)
    item = CREDENTIALW()
    item.Type = 1  # CRED_TYPE_GENERIC
    item.TargetName = CREDENTIAL_TARGET
    item.Comment = "Mausamvani scheduled PC database backup"
    item.CredentialBlobSize = len(encoded)
    item.CredentialBlob = ctypes.cast(blob, ctypes.POINTER(ctypes.c_ubyte))
    item.Persist = 2  # CRED_PERSIST_LOCAL_MACHINE
    item.UserName = "Mausamvani admin"
    if not advapi.CredWriteW(ctypes.byref(item), 0):
        raise ctypes.WinError(ctypes.get_last_error())


def verify_database(path: Path) -> int:
    uri = path.resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True, timeout=30) as connection:
        result = connection.execute("PRAGMA integrity_check").fetchone()
        if not result or result[0] != "ok":
            raise RuntimeError(f"SQLite integrity check failed: {result!r}")
        tables = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        if "weather_snapshots" not in tables:
            raise RuntimeError("Backup is missing the weather_snapshots table.")
        return int(connection.execute(
            "SELECT COUNT(*) FROM weather_snapshots").fetchone()[0])


def prune_old_backups() -> None:
    backups = sorted(BACKUP_DIR.glob("mausamvani_backup_*.db"),
                     key=lambda item: item.stat().st_mtime, reverse=True)
    for old_file in backups[KEEP_BACKUPS:]:
        try:
            old_file.unlink()
            print(f"Removed expired backup: {old_file.name}")
        except OSError as exc:
            print(f"Warning: could not remove {old_file.name}: {exc}")


def get_password() -> str:
    saved = read_saved_password()
    if saved:
        return saved
    if not sys.stdin.isatty():
        raise RuntimeError(
            "No Mausamvani password is saved in Windows Credential Manager. "
            "Run this script once manually to save it, then retry the scheduled task."
        )
    print("No saved password found. Enter it once to store it securely in Windows Credential Manager.")
    password = getpass.getpass("Mausamvani admin password (input hidden): ")
    if not password:
        raise RuntimeError("No password entered.")
    save_password(password)
    print("Password saved in Windows Credential Manager.")
    return password


def main() -> int:
    try:
        # Never wait for input when launched by Task Scheduler.
        base_url = DEFAULT_BASE_URL
        if sys.stdin.isatty():
            entered = input(f"Mausamvani URL [{DEFAULT_BASE_URL}]: ").strip()
            if entered:
                base_url = entered.rstrip("/")
        # The admin password is sent in a request header. Restrict the
        # destination to the official production host so a mistyped or
        # malicious URL cannot receive the saved credential.
        parsed_url = urlsplit(base_url)
        expected_host = urlsplit(DEFAULT_BASE_URL).hostname
        if (
            parsed_url.scheme != "https"
            or parsed_url.hostname != expected_host
            or parsed_url.port not in (None, 443)
            or parsed_url.username is not None
            or parsed_url.password is not None
            or parsed_url.path not in ("", "/")
            or parsed_url.query
            or parsed_url.fragment
        ):
            raise RuntimeError(
                "The backup URL must be the official Mausamvani Railway HTTPS address."
            )
        base_url = DEFAULT_BASE_URL

        password = get_password()
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().astimezone().strftime("%Y%m%d_%H%M%S")
        final_path = BACKUP_DIR / f"mausamvani_backup_{stamp}.db"
        partial_path = final_path.with_suffix(final_path.suffix + ".part")
        request = urllib.request.Request(
            base_url + "/api/admin/database-backup", data=b"{}",
            headers={
                "X-Admin-Password": password,
                "Content-Type": "application/json",
                "Accept": "application/vnd.sqlite3",
                "User-Agent": "Mausamvani-PC-Backup/1.1",
            }, method="POST")
        password = ""
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            if response.headers.get_content_type() != "application/vnd.sqlite3":
                body = response.read(2000).decode("utf-8", errors="replace")
                raise RuntimeError(f"Unexpected server response: {body}")
            with partial_path.open("wb") as output:
                shutil.copyfileobj(response, output, length=1024 * 1024)

        count = verify_database(partial_path)
        moved = False
        last_error = None
        for _ in range(10):
            try:
                os.replace(partial_path, final_path)
                moved = True
                break
            except PermissionError as exc:
                last_error = exc
                time.sleep(1)
        if not moved:
            with partial_path.open("rb") as source, final_path.open("xb") as target:
                shutil.copyfileobj(source, target, length=1024 * 1024)
                target.flush()
                os.fsync(target.fileno())
            verify_database(final_path)
            try:
                partial_path.unlink()
            except OSError:
                print("Warning: temporary .part file could not be removed.")

        print(f"Backup saved: {final_path}")
        print(f"Weather observations: {count:,}")
        print("SQLite integrity check: OK")
        prune_old_backups()
        print(f"Backup complete. Latest {KEEP_BACKUPS} successful backups retained.")
        return 0
    except urllib.error.HTTPError as exc:
        detail = exc.read(2000).decode("utf-8", errors="replace")
        try:
            message = json.loads(detail).get("error", detail)
        except (ValueError, AttributeError):
            message = detail
        print(f"Server rejected backup request (HTTP {exc.code}): {message}")
    except (urllib.error.URLError, TimeoutError, OSError, RuntimeError,
            sqlite3.Error) as exc:
        print(f"Backup failed: {exc}")
    finally:
        try:
            if 'partial_path' in locals() and partial_path.exists():
                partial_path.unlink()
        except OSError:
            pass
    return 1


if __name__ == "__main__":
    sys.exit(main())
