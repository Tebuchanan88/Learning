"""Key/value settings. The model name is the only one so far."""
from __future__ import annotations

import sqlite3

from ..config import DEFAULT_MODEL, Config


def get(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def put(conn: sqlite3.Connection, key: str, value: str | None) -> None:
    if value is None or value == "":
        conn.execute("DELETE FROM settings WHERE key = ?", (key,))
    else:
        conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value", (key, value))


def model(conn: sqlite3.Connection, config: Config) -> tuple[str, str]:
    """(model name, where it came from: 'setting', 'env' or 'default')."""
    saved = get(conn, "model")
    if saved:
        return saved, "setting"
    if config.env_model:
        return config.env_model, "env"
    return DEFAULT_MODEL, "default"
