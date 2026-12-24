"""SQLite storage: sources, settings, processed message IDs and logs."""
import os
import sqlite3
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
    username TEXT PRIMARY KEY, channel_id INTEGER NOT NULL,
    title TEXT NOT NULL, last_id INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS processed (
    source_id INTEGER, message_id INTEGER, destination TEXT, at REAL,
    PRIMARY KEY (source_id, message_id, destination));
CREATE TABLE IF NOT EXISTS logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL, level TEXT, text TEXT);
"""


class Storage:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.executescript(SCHEMA)
        if str(path) != ":memory:":
            os.chmod(path, 0o600)

    def _write(self, sql, args=()):
        with self.db:
            self.db.execute(sql, args)

    def get(self, key, default=""):
        row = self.db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def set(self, key, value):
        self._write("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, str(value)))

    def add_source(self, username, channel_id, title):
        self._write("INSERT OR REPLACE INTO sources VALUES (?, ?, ?, 0)",
                    (username, channel_id, title))

    def remove_source(self, username):
        self._write("DELETE FROM sources WHERE username=?", (username,))

    def source(self, username):
        """Return (username, channel_id, title, last_id) or None."""
        return self.db.execute("SELECT * FROM sources WHERE username=?", (username,)).fetchone()

    def sources(self):
        return self.db.execute("SELECT * FROM sources ORDER BY username").fetchall()

    def set_cursor(self, username, last_id):
        self._write("UPDATE sources SET last_id=? WHERE username=?", (last_id, username))

    def seen(self, source_id, message_id, destination):
        return self.db.execute(
            "SELECT 1 FROM processed WHERE source_id=? AND message_id=? AND destination=?",
            (source_id, message_id, destination)).fetchone() is not None

    def mark(self, source_id, message_ids, destination):
        with self.db:
            self.db.executemany(
                "INSERT OR IGNORE INTO processed VALUES (?, ?, ?, ?)",
                [(source_id, m, destination, time.time()) for m in message_ids])

    def log(self, level, text):
        self._write("INSERT INTO logs (at, level, text) VALUES (?, ?, ?)",
                    (time.time(), level, text[:500]))
        self._write("DELETE FROM logs WHERE id <= (SELECT MAX(id) FROM logs) - 500")

    def logs(self, limit, errors_only=False):
        where = "WHERE level='ERROR'" if errors_only else ""
        rows = self.db.execute(
            f"SELECT at, level, text FROM logs {where} ORDER BY id DESC LIMIT ?", (limit,))
        return rows.fetchall()[::-1]
