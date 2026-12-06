import json
import os

import psycopg
from psycopg.rows import dict_row

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://agents:agents@postgres:5432/platform")


def db() -> psycopg.Connection:
    return psycopg.connect(DATABASE_URL, autocommit=True, row_factory=dict_row)


def audit(incident: str | None, actor: str, span: str, name: str, /, **detail) -> None:
    with db() as connection:
        connection.execute("INSERT INTO audit (incident, actor, span, name, detail) VALUES (%s, %s, %s, %s, %s)",
                           (incident, actor, span, name, json.dumps(detail, default=str)))


def kill_switch_engaged() -> bool:
    with db() as connection:
        return connection.execute("SELECT engaged FROM kill_switch").fetchone()["engaged"]
