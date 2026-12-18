from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Optional


SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
  event_id TEXT PRIMARY KEY,
  v INTEGER NOT NULL,
  agent TEXT NOT NULL,
  session_id TEXT NOT NULL,
  turn_id TEXT NOT NULL,
  event TEXT NOT NULL,
  ts TEXT NOT NULL,
  project_alias TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS turns (
  agent TEXT NOT NULL,
  session_id TEXT NOT NULL,
  turn_id TEXT NOT NULL,
  project_alias TEXT NOT NULL,
  state TEXT NOT NULL,
  evidence_ts TEXT NOT NULL,
  PRIMARY KEY (agent, session_id, turn_id)
);
"""


class Store:
    """只保存白名单列。打开时把上次进程留下的进行中回合标成状态未知。"""

    def __init__(self, path: str, boot_id: str):
        self.path = path
        self.boot_id = boot_id
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.execute(
            "UPDATE turns SET state = 'unknown' WHERE state = 'running'"
        )

    def close(self) -> None:
        self.conn.close()

    def has_event(self, event_id: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM events WHERE event_id = ?", (event_id,)
        ).fetchone()
        return row is not None

    def insert_event(self, event: dict) -> None:
        self.conn.execute(
            """
            INSERT INTO events (
              event_id, v, agent, session_id, turn_id, event, ts, project_alias
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event["event_id"],
                event["v"],
                event["agent"],
                event["session_id"],
                event["turn_id"],
                event["event"],
                event["ts"],
                event["project_alias"],
            ),
        )

    def get_turn(self, agent: str, session_id: str, turn_id: str) -> Optional[dict]:
        row = self.conn.execute(
            """
            SELECT agent, session_id, turn_id, project_alias, state, evidence_ts
            FROM turns
            WHERE agent = ? AND session_id = ? AND turn_id = ?
            """,
            (agent, session_id, turn_id),
        ).fetchone()
        if row is None:
            return None
        return dict(row)

    def upsert_turn(self, event: dict, state: str) -> None:
        self.conn.execute(
            """
            INSERT INTO turns (
              agent, session_id, turn_id, project_alias, state, evidence_ts
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(agent, session_id, turn_id) DO UPDATE SET
              project_alias = excluded.project_alias,
              state = excluded.state,
              evidence_ts = excluded.evidence_ts
            """,
            (
                event["agent"],
                event["session_id"],
                event["turn_id"],
                event["project_alias"],
                state,
                event["ts"],
            ),
        )

    def turns(self) -> list:
        rows = self.conn.execute(
            """
            SELECT agent, session_id, turn_id, project_alias, state, evidence_ts
            FROM turns
            ORDER BY evidence_ts, agent, session_id, turn_id
            """
        ).fetchall()
        return [dict(row) for row in rows]
