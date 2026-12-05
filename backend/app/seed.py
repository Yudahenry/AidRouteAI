import json
import uuid
from functools import lru_cache

import psycopg

from .config import get_settings


@lru_cache
def _seed_rows() -> list[tuple[str, str, str, int]]:
    data = json.loads((get_settings().data_dir / "relief_posts_seed.json").read_text(encoding="utf-8"))
    return [
        (p["name"], p["location_key"], item, qty)
        for p in data["posts"]
        for item, qty in p["stock"].items()
    ]


def ensure_posts_seeded(conn: psycopg.Connection, sid: uuid.UUID) -> None:
    """Lazily seed relief posts for a session. Must run inside a transaction."""
    # Serialize concurrent first requests of the same session so we never double-seed.
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (str(sid),))
    if conn.execute("SELECT 1 FROM relief_posts WHERE session_id = %s LIMIT 1", (sid,)).fetchone():
        return
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO relief_posts (session_id, name, location_key, item, quantity) VALUES (%s, %s, %s, %s, %s)",
            [(sid, *row) for row in _seed_rows()],
        )


def delete_session(conn: psycopg.Connection, sid: uuid.UUID) -> None:
    """Delete every row of one session, children first. Must run inside a transaction."""
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (str(sid),))
    for table in ("agent_traces", "dispatch_plans", "raw_reports", "incident_clusters", "relief_posts"):
        conn.execute(f"DELETE FROM {table} WHERE session_id = %s", (sid,))  # table names are constants
