"""Rooms and per-light settings, stored in SQLite."""

import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS rooms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE
);
CREATE TABLE IF NOT EXISTS lights (
    device_id TEXT PRIMARY KEY,
    room_id INTEGER REFERENCES rooms(id) ON DELETE SET NULL,
    name TEXT
);
"""


class Store:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def rooms(self) -> list[dict]:
        with self._db() as db:
            return [dict(r) for r in db.execute("SELECT id, name FROM rooms ORDER BY name")]

    def light_settings(self) -> dict[str, dict]:
        with self._db() as db:
            return {r["device_id"]: dict(r) for r in db.execute("SELECT * FROM lights")}

    def add_room(self, name: str) -> int:
        with self._db() as db:
            return db.execute("INSERT INTO rooms (name) VALUES (?)", (name,)).lastrowid

    def rename_room(self, room_id: int, name: str) -> bool:
        with self._db() as db:
            return db.execute(
                "UPDATE rooms SET name = ? WHERE id = ?", (name, room_id)).rowcount > 0

    def delete_room(self, room_id: int) -> bool:
        with self._db() as db:
            return db.execute("DELETE FROM rooms WHERE id = ?", (room_id,)).rowcount > 0

    def update_light(self, device_id: str, changes: dict) -> None:
        """`changes` may contain room_id and/or name; None clears the value."""
        with self._db() as db:
            db.execute("INSERT OR IGNORE INTO lights (device_id) VALUES (?)", (device_id,))
            for column in ("room_id", "name"):
                if column in changes:
                    db.execute(f"UPDATE lights SET {column} = ? WHERE device_id = ?",
                               (changes[column], device_id))
