import json
import os
import sqlite3
import tempfile
from pathlib import Path
from services.ingest.intake import now_iso

_ROOT_DB = Path(__file__).resolve().parent.parent.parent / "data" / "prahari.db"
DB_PATH = (Path(tempfile.gettempdir()) / "prahari.db") if (os.getenv("VERCEL") or os.getenv("AWS_LAMBDA_FUNCTION_NAME")) else _ROOT_DB


class Store:
    def __init__(self, path=None):
        self.path = str(path or DB_PATH)
        self.c = sqlite3.connect(self.path, check_same_thread=False)
        self.c.row_factory = sqlite3.Row
        self.c.executescript(
            """
            CREATE TABLE IF NOT EXISTS audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT, actor TEXT, action TEXT, detail TEXT
            );
            CREATE TABLE IF NOT EXISTS plans (
                id TEXT PRIMARY KEY,
                ts TEXT, status TEXT, reason TEXT, body TEXT
            );
            CREATE TABLE IF NOT EXISTS reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT, source TEXT, kind TEXT, body TEXT
            );
            """
        )
        self.c.commit()

    def audit(self, actor, action, detail):
        self.c.execute(
            "INSERT INTO audit(ts, actor, action, detail) VALUES (?, ?, ?, ?)",
            (now_iso(), actor, action, detail if isinstance(detail, str) else json.dumps(detail)),
        )
        self.c.commit()

    def get_audit(self, n=40):
        rows = self.c.execute("SELECT ts, actor, action, detail FROM audit ORDER BY id DESC LIMIT ?", (n,)).fetchall()
        return [dict(r) for r in rows]

    def save_plan(self, pid, status, body, reason=""):
        self.c.execute(
            "INSERT OR REPLACE INTO plans(id, ts, status, reason, body) VALUES (?, ?, ?, ?, ?)",
            (pid, now_iso(), status, reason, json.dumps(body)),
        )
        self.c.commit()

    def save_report(self, src, kind, body):
        self.c.execute(
            "INSERT INTO reports(ts, source, kind, body) VALUES (?, ?, ?, ?)",
            (now_iso(), src, kind, json.dumps(body)),
        )
        self.c.commit()

    def clear(self):
        self.c.executescript("DELETE FROM audit; DELETE FROM plans; DELETE FROM reports;")
        self.c.commit()
