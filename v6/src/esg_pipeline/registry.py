from __future__ import annotations
from pathlib import Path
import sqlite3


class Registry:
    def __init__(self, db_path: Path, ddl_path: Path | None = None):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute('PRAGMA foreign_keys=ON')
        if ddl_path:
            self.init_schema(ddl_path)

    def init_schema(self, ddl_path: Path):
        self.conn.executescript(Path(ddl_path).read_text(encoding='utf-8'))
        self.conn.commit()

    def execute(self, sql: str, params=()):
        cur = self.conn.execute(sql, params)
        self.conn.commit()
        return cur

    def query_one(self, sql: str, params=()):
        return self.conn.execute(sql, params).fetchone()

    def query_all(self, sql: str, params=()):
        return self.conn.execute(sql, params).fetchall()

    def close(self):
        self.conn.close()
