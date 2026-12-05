import logging
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

log = logging.getLogger("aidroute.db")

_pool: ConnectionPool | None = None

MIGRATION_LOCK_ID = 7_310_001  # arbitrary constant: serializes migrations across instances


def open_pool(url: str) -> ConnectionPool:
    global _pool
    _pool = ConnectionPool(url, min_size=1, max_size=10, kwargs={"row_factory": dict_row}, open=True)
    return _pool


def close_pool() -> None:
    global _pool
    if _pool:
        _pool.close()
        _pool = None


def pool() -> ConnectionPool:
    if _pool is None:
        raise RuntimeError("DB pool not open")
    return _pool


@contextmanager
def tx() -> Iterator[psycopg.Connection]:
    """One connection, one transaction: commit on success, rollback on any error."""
    with pool().connection() as conn:
        with conn.transaction():
            yield conn


def run_migrations(url: str, migrations_dir: Path) -> list[str]:
    applied: list[str] = []
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("SELECT pg_advisory_lock(%s)", (MIGRATION_LOCK_ID,))
        try:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                " filename text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
            )
            done = {r[0] for r in conn.execute("SELECT filename FROM schema_migrations")}
            for path in sorted(migrations_dir.glob("*.sql")):
                if path.name in done:
                    continue
                with conn.transaction():
                    conn.execute(path.read_text(encoding="utf-8"))
                    conn.execute("INSERT INTO schema_migrations (filename) VALUES (%s)", (path.name,))
                applied.append(path.name)
                log.info("migration applied", extra={"fields": {"file": path.name}})
        finally:
            conn.execute("SELECT pg_advisory_unlock(%s)", (MIGRATION_LOCK_ID,))
    return applied
