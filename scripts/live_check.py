"""Run the built app with live settings, on http://localhost:8040.

    cd web && npm run build
    python scripts/live_check.py

Activate the server's Python environment first. It uses its own
database, tidebill_live, so your development data is not touched. The
live server uses gunicorn, which does not run on Windows, so this uses
Django's built-in server in its place.
"""

import os
import subprocess
import sys
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
DATABASE = "postgres://tidebill:dev_tidebill@127.0.0.1:5441/"

with psycopg.connect(f"{DATABASE}tidebill", autocommit=True) as connection:
    if not connection.execute(
        "SELECT 1 FROM pg_database WHERE datname = 'tidebill_live'"
    ).fetchone():
        connection.execute("CREATE DATABASE tidebill_live")

env = os.environ | {
    "DEBUG": "false",
    "SECRET_KEY": (
        "local-check-only-local-check-only-local-check-only-1234567890"
    ),
    "DATABASE_URL": f"{DATABASE}tidebill_live",
    "ALLOWED_HOSTS": "localhost",
    "SITE_URL": "http://localhost:8040",
    "CSRF_TRUSTED_ORIGINS": "http://localhost:8040",
    "REGISTRATION_OPEN": "true",
    "CONTACT_EMAIL": "help@example.com",
    # Emails, with their links, are printed in this terminal.
    "EMAIL_URL": "consolemail://",
    "BREVO_API_KEY": "",
    "ADMIN_ENABLED": "false",
    "SECURE_SSL_REDIRECT": "false",
    # server/.env may hold the stand-in, which live settings refuse.
    "PAYSTACK_SECRET_KEY": "",
    # Nothing from this computer is reported.
    "SENTRY_DSN": "",
    "PAYSTACK_URL": "https://api.paystack.co",
}
manage = [sys.executable, "-B", str(ROOT / "server" / "manage.py")]
subprocess.run(
    [*manage, "collectstatic", "--noinput", "-v0"], env=env, check=True
)
subprocess.run([*manage, "prepare_live"], env=env, check=True)
subprocess.run([*manage, "runserver", "--noreload", "127.0.0.1:8040"], env=env)
