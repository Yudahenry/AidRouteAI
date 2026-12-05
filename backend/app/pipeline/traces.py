import uuid

from psycopg.types.json import Jsonb


def write_trace(conn, sid: uuid.UUID, stage: str, *, input: dict, output: dict, latency_ms: float,
                report_id=None, cluster_id=None, model=None, tool_name=None, error=None) -> None:
    conn.execute(
        "INSERT INTO agent_traces (session_id, report_id, cluster_id, stage, model, tool_name,"
        " input, output, latency_ms, error) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (sid, report_id, cluster_id, stage, model, tool_name,
         Jsonb(input), Jsonb(output), max(0, round(latency_ms)), error),
    )
