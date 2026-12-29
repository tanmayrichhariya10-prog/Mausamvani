#!/usr/bin/env python3
"""Mausamvani Railway database backup. Saves the admin password in Windows Credential Manager."""
import ctypes
from ctypes import wintypes
import os
import shutil
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from getpass import getpass
from pathlib import Path

BASE_URL = "https://mausamvani-production-97304652.up.railway.app"
BACKUP_DIR = Path(__file__).resolve().parent / "Database_Backups"
KEEP = 30
TARGET = "Mausamvani/RailwayAdminPassword"
CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2

class FILETIME(ctypes.Structure):
    _fields_ = [("low", wintypes.DWORD), ("high", wintypes.DWORD)]

class CREDENTIALW(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
        ("LastWritten", FILETIME), ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p), ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]

def api():
    if os.name != "nt":
        raise RuntimeError("Windows Credential Manager requires Windows.")
    dll = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
    dll.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                              ctypes.POINTER(ctypes.POINTER(CREDENTIALW))]
    dll.CredReadW.restype = wintypes.BOOL
    dll.CredWriteW.argtypes = [ctypes.POINTER(CREDENTIALW), wintypes.DWORD]
    dll.CredWriteW.restype = wintypes.BOOL
    dll.CredFree.argtypes = [ctypes.c_void_p]
    return dll

def read_password():
    dll = api()
    ptr = ctypes.POINTER(CREDENTIALW)()
    if not dll.CredReadW(TARGET, CRED_TYPE_GENERIC, 0, ctypes.byref(ptr)):
        err = ctypes.get_last_error()
        if err == 1168:
            return None
        raise ctypes.WinError(err)
    try:
        c = ptr.contents
        return ctypes.string_at(c.CredentialBlob, c.CredentialBlobSize).decode("utf-16-le")
    finally:
        dll.CredFree(ctypes.cast(ptr, ctypes.c_void_p))

def save_password(password):
    dll = api()
    raw = password.encode("utf-16-le")
    blob = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
    c = CREDENTIALW()
    c.Type = CRED_TYPE_GENERIC
    c.TargetName = TARGET
    c.Comment = "Mausamvani Railway backup password"
    c.CredentialBlobSize = len(raw)
    c.CredentialBlob = ctypes.cast(blob, ctypes.POINTER(ctypes.c_ubyte))
    c.Persist = CRED_PERSIST_LOCAL_MACHINE
    c.UserName = "Mausamvani admin"
    if not dll.CredWriteW(ctypes.byref(c), 0):
        raise ctypes.WinError(ctypes.get_last_error())

def get_password():
    password = read_password()
    if password:
        print("Using password saved in Windows Credential Manager.")
        return password
    if not sys.stdin.isatty():
        raise RuntimeError("No saved password. Run once manually in a terminal to set it up.")
    password = getpass("Enter Railway admin password (hidden): ").strip()
    if not password:
        raise RuntimeError("Password cannot be empty.")
    save_password(password)
    print("Password saved securely in Windows Credential Manager.")
    return password

def verify(path):
    db = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise RuntimeError(f"SQLite integrity check failed: {integrity}")
        exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='weather_snapshots'").fetchone()
        if not exists:
            raise RuntimeError("weather_snapshots table is missing.")
        return db.execute("SELECT COUNT(*) FROM weather_snapshots").fetchone()[0]
    finally:
        db.close()

def cleanup(path):
    for i in range(5):
        try:
            if path.exists():
                path.unlink()
            return
        except PermissionError:
            time.sleep(1)
    if path.exists():
        print(f"Warning: temporary file could not be removed: {path.name}")

def main():
    password = get_password()
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    final = BACKUP_DIR / f"mausamvani_backup_{stamp}.db"
    part = BACKUP_DIR / f"mausamvani_backup_{stamp}.db.part"
    request = urllib.request.Request(
        BASE_URL + "/api/admin/database-backup", data=b"",
        headers={"X-Admin-Password": password, "Content-Type": "application/json",
                 "User-Agent": "Mausamvani-PC-Backup/2.0"}, method="POST")
    try:
        print("Requesting database backup from Railway...")
        with urllib.request.urlopen(request, timeout=180) as response, part.open("wb") as output:
            shutil.copyfileobj(response, output)
        if not part.exists() or not part.stat().st_size:
            raise RuntimeError("Downloaded file is empty.")
        count = verify(part)
        moved = False
        for _ in range(10):
            try:
                os.replace(part, final)
                moved = True
                break
            except PermissionError:
                time.sleep(1)
        if not moved:
            shutil.copy2(part, final)
            if verify(final) != count:
                raise RuntimeError("Fallback copy verification failed.")
            cleanup(part)
        if verify(final) != count:
            raise RuntimeError("Final backup verification failed.")
        print(f"Backup saved: {final}")
        print(f"Weather observations: {count:,}")
        print("SQLite integrity check: OK")
        old = sorted(BACKUP_DIR.glob("mausamvani_backup_*.db"),
                     key=lambda p: p.stat().st_mtime, reverse=True)
        for item in old[KEEP:]:
            try:
                item.unlink()
            except OSError as exc:
                print(f"Warning: could not remove old backup {item.name}: {exc}")
        print(f"Backup complete. The latest {KEEP} successful backups will be retained.")
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Railway HTTP {exc.code}: {exc.read().decode(errors='replace')[:400]}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Could not connect to Railway: {exc}") from exc
    finally:
        cleanup(part)

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"BACKUP FAILED: {exc}")
        sys.exit(1)
