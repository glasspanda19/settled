"""Start an isolated, disposable local PostgreSQL cluster for tests and demos."""

import os
import socket
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path
import psycopg2
from apply_schema import postgres_schema

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def temporary_database(sample=True):
    if "PGBIN" in os.environ:
        binary = Path(os.environ["PGBIN"])
    else:
        import pgserver

        binary = Path(pgserver.__file__).parent / "pginstall/bin"
    with tempfile.TemporaryDirectory() as d:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]

        def command(name, *args):
            subprocess.run(
                [binary / name, "-D", Path(d) / "pg", *args],
                check=True,
                stdout=subprocess.DEVNULL,
            )

        command("initdb", "-E", "UTF8", "--locale=C", "-U", "qa", "-A", "trust")
        command(
            "pg_ctl",
            "-l",
            Path(d) / "pg.log",
            "-o",
            f"-p {port} -c unix_socket_directories='' -h 127.0.0.1",
            "-w",
            "start",
        )
        before = os.environ.get("DATABASE_URL")
        try:
            os.environ["DATABASE_URL"] = f"postgresql://qa@127.0.0.1:{port}/postgres"
            conn = psycopg2.connect(os.environ["DATABASE_URL"])
            try:
                with conn, conn.cursor() as cur:
                    schema = postgres_schema((ROOT / "schema.sql").read_text())
                    if not sample:
                        schema = schema.split("-- Sample rows from", 1)[0]
                    cur.execute(schema)
                    cur.execute((ROOT / "upgrade.sql").read_text())
                yield conn
            finally:
                conn.close()
        finally:
            if before is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = before
            command("pg_ctl", "-m", "fast", "-w", "stop")
