"""Production WSGI entry point for Render/Gunicorn."""
from app import app
from database.db import init_db

# Flask's development-only __main__ block is not executed by Gunicorn.
init_db()
