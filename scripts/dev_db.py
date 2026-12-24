"""Run a private PostgreSQL for this project, without Docker.

    python scripts/dev_db.py start
    python scripts/dev_db.py stop
    python scripts/dev_db.py status

`start` creates it the first time, then starts it on port 5441. The data
is kept in ~/.tidebill/pgdata, away from synced folders such as
OneDrive. It does not touch any other PostgreSQL on this computer.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PORT = "5441"
HOME = Path(os.environ.get("TIDEBILL_DEV_HOME", Path.home() / ".tidebill"))
DATA = HOME / "pgdata"
INIT_SQL = Path(__file__).resolve().parent.parent / "db" / "init.sql"
SUPERUSER_PASSWORD = "dev_super"


def tool(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    for folder in sorted(
        Path("C:/Program Files/PostgreSQL").glob("*/bin"), reverse=True
    ):
        if (folder / f"{name}.exe").exists():
            return str(folder / f"{name}.exe")
    sys.exit(f"{name} was not found. Install PostgreSQL 16 or later.")


def running() -> bool:
    return (
        subprocess.run(
            [tool("pg_ctl"), "-D", str(DATA), "status"], capture_output=True
        ).returncode
        == 0
    )


def psql(*args: str) -> subprocess.CompletedProcess:
    command = [
        tool("psql"),
        "-h",
        "127.0.0.1",
        "-p",
        PORT,
        "-U",
        "postgres",
        "-v",
        "ON_ERROR_STOP=1",
        "-qtA",
        *args,
    ]
    env = os.environ | {"PGPASSWORD": SUPERUSER_PASSWORD}
    return subprocess.run(command, env=env, capture_output=True, text=True)


def start() -> None:
    if not DATA.exists():
        HOME.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as folder:
            password_file = Path(folder) / "password"
            password_file.write_text(SUPERUSER_PASSWORD)
            subprocess.run(
                [
                    tool("initdb"),
                    "-D",
                    str(DATA),
                    "-U",
                    "postgres",
                    "-A",
                    "scram-sha-256",
                    f"--pwfile={password_file}",
                    "-E",
                    "UTF8",
                    "--locale=C",
                ],
                check=True,
                stdout=subprocess.DEVNULL,
            )
    if not running():
        subprocess.run(
            [
                tool("pg_ctl"),
                "-D",
                str(DATA),
                "-l",
                str(HOME / "postgres.log"),
                "-w",
                "-o",
                f"-p {PORT} -c listen_addresses=127.0.0.1",
                "start",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )
    if (
        psql(
            "-c", "SELECT 1 FROM pg_roles WHERE rolname = 'tidebill'"
        ).stdout.strip()
        != "1"
    ):
        result = psql("-f", str(INIT_SQL))
        if result.returncode:
            sys.exit(result.stderr)
    print(f"PostgreSQL is running on 127.0.0.1:{PORT}")


def stop() -> None:
    if running():
        subprocess.run(
            [tool("pg_ctl"), "-D", str(DATA), "-m", "fast", "stop"],
            check=True,
            stdout=subprocess.DEVNULL,
        )
    print("PostgreSQL is stopped")


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else "status"
    if action == "start":
        start()
    elif action == "stop":
        stop()
    else:
        print("running" if DATA.exists() and running() else "stopped")
