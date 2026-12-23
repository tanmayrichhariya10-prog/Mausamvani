import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATABASE_PATH = os.getenv("MAUSAMVANI_DB", str(BASE_DIR / "database" / "mausamvani.db"))
REQUEST_TIMEOUT = int(os.getenv("REQUEST_TIMEOUT", "12"))
