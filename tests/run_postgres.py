"""Run the RDS suite in a temporary PostgreSQL cluster, without production access.

Requires initdb, pg_ctl, and psql on PATH. The cluster uses a private Unix socket
and does not listen on TCP. Its files are kept in the OS temporary directory for
diagnosing failures; pg_ctl always stops the server before this script exits.
"""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import quote


def main():
    for executable in ("initdb", "pg_ctl", "psql"):
        if not shutil.which(executable):
            raise SystemExit(f"Missing PostgreSQL executable: {executable}")
    root = Path(__file__).resolve().parents[1]
    temporary = Path(tempfile.mkdtemp(prefix="thesis-rds-tests-"))
    data = temporary / "data"
    log = temporary / "postgres.log"
    print(f"Isolated PostgreSQL files: {temporary}", flush=True)
    subprocess.run([
        "initdb", "-D", str(data), "-U", "postgres", "-A", "trust",
        "--no-locale", "-E", "UTF8",
    ], check=True, stdout=subprocess.DEVNULL)
    try:
        subprocess.run([
            "pg_ctl", "-D", str(data), "-l", str(log),
            "-o", f"-F -k {temporary} -h ''", "-w", "start",
        ], check=True)
        subprocess.run([
            "psql", "-h", str(temporary), "-U", "postgres", "-d", "postgres",
            "-c", "CREATE DATABASE thesis_rds_test_suite",
        ], check=True, stdout=subprocess.DEVNULL)
        environment = dict(os.environ)
        environment["TEST_DATABASE_URL"] = (
            "postgresql+psycopg://postgres@/thesis_rds_test_suite?host="
            + quote(str(temporary), safe="")
        )
        result = subprocess.run([
            sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v",
        ], cwd=root, env=environment)
        return result.returncode
    finally:
        # This data directory was created above; the production server is never
        # passed to pg_ctl, including when startup or the test suite fails.
        subprocess.run(["pg_ctl", "-D", str(data), "-m", "fast", "-w", "stop"], check=False)


if __name__ == "__main__":
    raise SystemExit(main())
