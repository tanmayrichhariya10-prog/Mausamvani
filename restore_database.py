"""Safely restore a Mausamvani SQLite database from a validated backup.

Run from the Mausamvani project folder:
    python restore_database.py
Stop the Flask application before running this utility.
"""
from datetime import datetime
from pathlib import Path
import os
import sqlite3
import sys

from config import DATABASE_PATH

REQUIRED_TABLES = {"search_history", "weather_snapshots"}


def _connect_readonly(path: Path):
    return sqlite3.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True)


def validate_database(path: Path):
    """Return (valid, message); require SQLite integrity and core app tables."""
    path = Path(path)
    if not path.is_file():
        return False, "File does not exist."
    try:
        with _connect_readonly(path) as conn:
            integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                return False, f"SQLite integrity check failed: {integrity}"
            tables = {row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )}
            missing = REQUIRED_TABLES - tables
            if missing:
                return False, "Missing required tables: " + ", ".join(sorted(missing))
        return True, "Database integrity and required tables verified."
    except (sqlite3.Error, OSError) as exc:
        return False, f"Could not validate database: {exc}"


def create_sqlite_backup(source: Path, destination: Path):
    """Create a transactionally consistent SQLite backup using SQLite's backup API."""
    source, destination = Path(source), Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise FileExistsError(f"Refusing to overwrite existing backup: {destination}")
    src = sqlite3.connect(str(source), timeout=30)
    dst = sqlite3.connect(str(destination), timeout=30)
    try:
        src.backup(dst)
        dst.commit()
    finally:
        dst.close()
        src.close()
    valid, message = validate_database(destination)
    if not valid:
        destination.unlink(missing_ok=True)
        raise RuntimeError(f"New backup did not pass validation: {message}")
    return destination


def restore_database(backup_path: Path, database_path: Path):
    """Validate source, snapshot current DB, then atomically replace via temp file."""
    backup_path, database_path = Path(backup_path), Path(database_path)
    if backup_path.resolve() == database_path.resolve():
        raise ValueError("The selected backup is the active database.")
    valid, message = validate_database(backup_path)
    if not valid:
        raise ValueError(f"Selected backup is not safe to restore: {message}")

    database_path.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safety_dir = database_path.parent / "backups"
    safety_path = safety_dir / f"{database_path.stem}_before_restore_{stamp}{database_path.suffix}"
    if database_path.exists():
        create_sqlite_backup(database_path, safety_path)

    temp_path = database_path.with_name(f".{database_path.name}.{stamp}.restore.tmp")
    try:
        create_sqlite_backup(backup_path, temp_path)
        # Ensure all bytes are flushed before the atomic replacement.
        with open(temp_path, "rb") as handle:
            os.fsync(handle.fileno())
        os.replace(temp_path, database_path)
    finally:
        temp_path.unlink(missing_ok=True)

    valid, message = validate_database(database_path)
    if not valid:
        raise RuntimeError(
            "Restored database failed post-restore validation. "
            f"A pre-restore safety backup is available at {safety_path if safety_path.exists() else 'N/A'}. "
            f"Details: {message}"
        )
    return safety_path if safety_path.exists() else None


def main():
    database_path = Path(DATABASE_PATH).resolve()
    if not database_path.exists():
        print(f"Active database not found: {database_path}")
        return 1

    backup_candidates = []
    for folder in (database_path.parent, database_path.parent / "backups"):
        if folder.exists():
            backup_candidates.extend(
                p for p in folder.glob("*.db") if p.resolve() != database_path
            )
    backup_candidates = sorted(set(backup_candidates), key=lambda p: p.stat().st_mtime, reverse=True)
    if not backup_candidates:
        print("No backup .db files were found.")
        return 1

    print("\nMausamvani Database Restore Utility")
    print("=" * 38)
    print(f"Active database: {database_path}")
    print("\nAvailable backups:")
    valid_candidates = []
    for candidate in backup_candidates:
        valid, message = validate_database(candidate)
        status = "VALID" if valid else f"INVALID — {message}"
        print(f"  {len(valid_candidates) + 1 if valid else '-'}: {candidate.name} [{status}]")
        if valid:
            valid_candidates.append(candidate)
    if not valid_candidates:
        print("No valid backups are available to restore.")
        return 1

    choice = input("\nEnter the number of the backup to restore (or Q to cancel): ").strip()
    if choice.casefold() == "q":
        print("Restore cancelled. No database changes were made.")
        return 0
    if not choice.isdigit() or not 1 <= int(choice) <= len(valid_candidates):
        print("Invalid selection. No database changes were made.")
        return 1

    selected = valid_candidates[int(choice) - 1]
    print(f"\nSelected: {selected.name}")
    print("A separate safety backup of the current database will be created first.")
    confirmation = input("Type RESTORE to confirm (anything else cancels): ").strip()
    if confirmation != "RESTORE":
        print("Restore cancelled. No database changes were made.")
        return 0

    try:
        safety_path = restore_database(selected, database_path)
        print("\nSUCCESS: Database restored and validated.")
        if safety_path:
            print(f"Previous database safety backup: {safety_path}")
        print("Restart Mausamvani to use the restored database.")
        return 0
    except Exception as exc:
        print(f"\nRESTORE FAILED: {exc}")
        print("Do not delete any backup files. Check the message above before restarting.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
