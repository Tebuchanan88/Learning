"""SQLite: one file, WAL, foreign keys on, FTS5. No ORM.

Every request and every background job opens its own connection with
`session(path)`; it commits on success and rolls back on any error, so a
failed request leaves nothing half-written.
"""
from __future__ import annotations

import logging
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from . import clock

log = logging.getLogger("starting_line")

MIGRATIONS: list[str] = [
    # 1: the whole first schema
    """
    CREATE TABLE workspace (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        route TEXT NOT NULL DEFAULT '' CHECK (route IN ('', 'A', 'B')),
        product TEXT NOT NULL DEFAULT '',
        audience TEXT NOT NULL DEFAULT '',
        date TEXT NOT NULL DEFAULT '',
        position TEXT NOT NULL DEFAULT '',
        day_one TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        last_seen_at TEXT,
        since_at TEXT
    );
    CREATE TABLE answers (
        item_id TEXT PRIMARY KEY,
        text TEXT NOT NULL DEFAULT '',
        basis TEXT NOT NULL DEFAULT 'guess' CHECK (basis IN ('guess', 'told', 'seen')),
        source TEXT NOT NULL DEFAULT '',
        waiting INTEGER NOT NULL DEFAULT 0,
        waiting_on TEXT NOT NULL DEFAULT '',
        skipped INTEGER NOT NULL DEFAULT 0,
        updated_at TEXT NOT NULL,
        text_changed_at TEXT
    );
    CREATE TABLE answer_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        item_id TEXT NOT NULL,
        text TEXT NOT NULL,
        basis TEXT NOT NULL,
        source TEXT NOT NULL DEFAULT '',
        opened_at TEXT NOT NULL,
        changed_at TEXT NOT NULL
    );
    CREATE INDEX answer_history_item ON answer_history (item_id, id);
    CREATE TABLE seats (
        conv_id TEXT PRIMARY KEY,
        name TEXT NOT NULL DEFAULT '',
        notes TEXT NOT NULL DEFAULT '',
        asked TEXT NOT NULL DEFAULT '[]',
        request TEXT NOT NULL DEFAULT ''
    );
    CREATE TABLE sources (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        kind TEXT NOT NULL DEFAULT 'other' CHECK (kind IN ('strategy', 'meeting', 'email', 'other')),
        author TEXT NOT NULL DEFAULT '',
        occurred_on TEXT NOT NULL DEFAULT '',
        added_at TEXT NOT NULL,
        filename TEXT NOT NULL DEFAULT '',
        text TEXT NOT NULL,
        char_count INTEGER NOT NULL,
        note TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'reading', 'read', 'failed')),
        error TEXT NOT NULL DEFAULT '',
        chunks_total INTEGER NOT NULL DEFAULT 0,
        chunks_done INTEGER NOT NULL DEFAULT 0,
        dropped_count INTEGER NOT NULL DEFAULT 0,
        read_at TEXT
    );
    CREATE TABLE source_chunks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        source_id INTEGER NOT NULL REFERENCES sources (id) ON DELETE CASCADE,
        idx INTEGER NOT NULL,
        start INTEGER NOT NULL,
        "end" INTEGER NOT NULL,
        text TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'read', 'failed')),
        error TEXT NOT NULL DEFAULT '',
        dropped_count INTEGER NOT NULL DEFAULT 0,
        UNIQUE (source_id, idx)
    );
    CREATE TABLE statements (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        source_id INTEGER NOT NULL REFERENCES sources (id) ON DELETE CASCADE,
        quote TEXT NOT NULL,
        start INTEGER NOT NULL,
        "end" INTEGER NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('fact', 'decision', 'commitment', 'request', 'opinion', 'risk', 'question')),
        speaker TEXT NOT NULL DEFAULT '',
        when_text TEXT NOT NULL DEFAULT '',
        due_on TEXT,
        status TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new', 'kept', 'dismissed')),
        created_at TEXT NOT NULL
    );
    CREATE INDEX statements_source ON statements (source_id, start);
    CREATE TABLE statement_items (
        statement_id INTEGER NOT NULL REFERENCES statements (id) ON DELETE CASCADE,
        item_id TEXT NOT NULL,
        PRIMARY KEY (statement_id, item_id)
    );
    CREATE INDEX statement_items_item ON statement_items (item_id);
    CREATE TABLE mentions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        source_id INTEGER NOT NULL REFERENCES sources (id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        UNIQUE (source_id, name)
    );
    CREATE TABLE conflicts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        item_id TEXT NOT NULL,
        a_statement_id INTEGER NOT NULL REFERENCES statements (id) ON DELETE CASCADE,
        b_statement_id INTEGER REFERENCES statements (id) ON DELETE CASCADE,
        b_answer_item_id TEXT,
        status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'settled')),
        settled_note TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        CHECK ((b_statement_id IS NULL) <> (b_answer_item_id IS NULL))
    );
    CREATE TABLE distillations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kind TEXT NOT NULL CHECK (kind IN ('direction', 'roadmap')),
        version INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        model TEXT NOT NULL DEFAULT '',
        content TEXT NOT NULL,
        removed_count INTEGER NOT NULL DEFAULT 0,
        context_note TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'adopted')),
        adopted_at TEXT,
        UNIQUE (kind, version)
    );
    CREATE TABLE chats (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        question TEXT NOT NULL,
        answer TEXT NOT NULL,
        removed_count INTEGER NOT NULL DEFAULT 0,
        context_note TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    );
    CREATE TABLE events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        at TEXT NOT NULL,
        kind TEXT NOT NULL,
        summary TEXT NOT NULL,
        ref TEXT NOT NULL DEFAULT ''
    );
    CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);

    -- One full-text index over statement quotes, source chunks and the PM's answers.
    -- Kept in step by triggers, so no writer can forget it.
    CREATE VIRTUAL TABLE search_index USING fts5 (
        kind UNINDEXED, ref UNINDEXED, source_id UNINDEXED, body,
        tokenize = 'porter unicode61 remove_diacritics 2'
    );
    CREATE TRIGGER statements_ai AFTER INSERT ON statements BEGIN
        INSERT INTO search_index (kind, ref, source_id, body) VALUES ('statement', new.id, new.source_id, new.quote);
    END;
    CREATE TRIGGER statements_ad AFTER DELETE ON statements BEGIN
        DELETE FROM search_index WHERE kind = 'statement' AND ref = old.id;
    END;
    CREATE TRIGGER chunks_ai AFTER INSERT ON source_chunks BEGIN
        INSERT INTO search_index (kind, ref, source_id, body) VALUES ('chunk', new.id, new.source_id, new.text);
    END;
    CREATE TRIGGER chunks_ad AFTER DELETE ON source_chunks BEGIN
        DELETE FROM search_index WHERE kind = 'chunk' AND ref = old.id;
    END;
    CREATE TRIGGER answers_ai AFTER INSERT ON answers BEGIN
        INSERT INTO search_index (kind, ref, source_id, body) VALUES ('answer', new.item_id, NULL, new.text);
    END;
    CREATE TRIGGER answers_au AFTER UPDATE OF text ON answers BEGIN
        DELETE FROM search_index WHERE kind = 'answer' AND ref = old.item_id;
        INSERT INTO search_index (kind, ref, source_id, body) VALUES ('answer', new.item_id, NULL, new.text);
    END;
    CREATE TRIGGER answers_ad AFTER DELETE ON answers BEGIN
        DELETE FROM search_index WHERE kind = 'answer' AND ref = old.item_id;
    END;
    """,
    # 2: what the check for disagreements could not finish after a source was read
    """
    ALTER TABLE sources ADD COLUMN check_note TEXT NOT NULL DEFAULT '';
    """,
    # 3: what the PM set on a line survives a re-read; disagreements remember the answer they were
    #    judged against; dated lines get an outcome; the search index is addressed by rowid.
    """
    ALTER TABLE statements ADD COLUMN outcome TEXT NOT NULL DEFAULT '';
    ALTER TABLE statements ADD COLUMN outcome_note TEXT NOT NULL DEFAULT '';
    ALTER TABLE statements ADD COLUMN seen_gen INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE statements ADD COLUMN filed_by_pm INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE sources ADD COLUMN read_gen INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE sources ADD COLUMN read_note TEXT NOT NULL DEFAULT '';
    ALTER TABLE conflicts ADD COLUMN answer_text TEXT;
    UPDATE conflicts SET answer_text = (SELECT text FROM answers WHERE item_id = conflicts.b_answer_item_id)
     WHERE b_answer_item_id IS NOT NULL;
    -- Questions that gained a line from a source and still wait for the check for disagreements.
    CREATE TABLE source_checks (
        source_id INTEGER NOT NULL REFERENCES sources (id) ON DELETE CASCADE,
        item_id TEXT NOT NULL,
        PRIMARY KEY (source_id, item_id)
    );
    -- What "where you stand" said before something replaced it.
    CREATE TABLE position_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        text TEXT NOT NULL,
        replaced_at TEXT NOT NULL,
        replaced_by TEXT NOT NULL DEFAULT ''
    );

    -- Each row of the search index gets a rowid worked out from the row it indexes
    -- (statement id * 4 + 1, chunk id * 4 + 2, answers rowid * 4 + 3), so removing one
    -- is a lookup by rowid and not a scan of the whole index.
    DROP TRIGGER statements_ai; DROP TRIGGER statements_ad;
    DROP TRIGGER chunks_ai; DROP TRIGGER chunks_ad;
    DROP TRIGGER answers_ai; DROP TRIGGER answers_au; DROP TRIGGER answers_ad;
    DELETE FROM search_index;
    INSERT INTO search_index (rowid, kind, ref, source_id, body) SELECT id * 4 + 1, 'statement', id, source_id, quote FROM statements;
    INSERT INTO search_index (rowid, kind, ref, source_id, body) SELECT id * 4 + 2, 'chunk', id, source_id, text FROM source_chunks;
    INSERT INTO search_index (rowid, kind, ref, source_id, body) SELECT rowid * 4 + 3, 'answer', item_id, NULL, text FROM answers;
    CREATE TRIGGER statements_ai AFTER INSERT ON statements BEGIN
        INSERT INTO search_index (rowid, kind, ref, source_id, body) VALUES (new.id * 4 + 1, 'statement', new.id, new.source_id, new.quote);
    END;
    CREATE TRIGGER statements_ad AFTER DELETE ON statements BEGIN
        DELETE FROM search_index WHERE rowid = old.id * 4 + 1;
    END;
    CREATE TRIGGER chunks_ai AFTER INSERT ON source_chunks BEGIN
        INSERT INTO search_index (rowid, kind, ref, source_id, body) VALUES (new.id * 4 + 2, 'chunk', new.id, new.source_id, new.text);
    END;
    CREATE TRIGGER chunks_ad AFTER DELETE ON source_chunks BEGIN
        DELETE FROM search_index WHERE rowid = old.id * 4 + 2;
    END;
    CREATE TRIGGER answers_ai AFTER INSERT ON answers BEGIN
        INSERT INTO search_index (rowid, kind, ref, source_id, body) VALUES (new.rowid * 4 + 3, 'answer', new.item_id, NULL, new.text);
    END;
    CREATE TRIGGER answers_au AFTER UPDATE OF text ON answers BEGIN
        DELETE FROM search_index WHERE rowid = old.rowid * 4 + 3;
        INSERT INTO search_index (rowid, kind, ref, source_id, body) VALUES (new.rowid * 4 + 3, 'answer', new.item_id, NULL, new.text);
    END;
    CREATE TRIGGER answers_ad AFTER DELETE ON answers BEGIN
        DELETE FROM search_index WHERE rowid = old.rowid * 4 + 3;
    END;
    """,
]

# Every table that holds the PM's data, in an order that is safe to empty.
DATA_TABLES = [
    "conflicts", "statement_items", "statements", "mentions", "source_checks", "source_chunks", "sources",
    "answer_history", "answers", "seats", "distillations", "chats", "events", "settings", "position_history", "workspace",
]


def connect(path: Path | str) -> sqlite3.Connection:
    if not os.path.exists(path):
        # Readable by this account only. SQLite gives the -wal and -shm files the same mode.
        os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
    conn = sqlite3.connect(str(path), timeout=30, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA secure_delete = ON")  # deleted text is overwritten, not left in free pages
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA recursive_triggers = ON")
    return conn


@contextmanager
def session(path: Path | str, write: bool = True) -> Iterator[sqlite3.Connection]:
    """A connection with one transaction around the block. Pass write=False
    for read-only work so it never waits behind a writer."""
    conn = connect(path)
    try:
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def migrate(path: Path | str) -> int:
    """Apply any migrations not yet applied. Returns the schema version."""
    conn = connect(path)
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
        done = conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_version").fetchone()[0]
        for number, script in enumerate(MIGRATIONS, start=1):
            if number <= done:
                continue
            # executescript commits first; BEGIN inside keeps each migration all-or-nothing.
            conn.executescript(
                "BEGIN IMMEDIATE;\n" + script
                + f"\nINSERT INTO schema_version (version, applied_at) VALUES ({number}, '{clock.now()}');\nCOMMIT;"
            )
            done = number
        try:  # the search index overwrites what is deleted from it too (SQLite 3.42 or later)
            conn.execute("INSERT INTO search_index (search_index, rank) VALUES ('secure-delete', 1)")
        except sqlite3.OperationalError:
            pass  # an older SQLite: scrub() below still rebuilds the file after a delete
        return done
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def make_private(data_dir: Path) -> None:
    """The data directory and the files in it are for this account only."""
    for path, mode in [(data_dir, 0o700)] + [(p, 0o600) for p in data_dir.glob("starting-line.db*")]:
        try:
            os.chmod(path, mode)
        except OSError:
            log.warning("could not set permissions on %s", path)


def scrub(path: Path | str) -> bool:
    """After something was deleted: rebuild the file so no deleted text is left in it, and empty the
    write-ahead log. Run with no transaction open. False if another connection was in the way;
    the deleted rows are gone either way, and the next scrub finishes the job."""
    conn = connect(path)
    try:
        conn.execute("INSERT INTO search_index (search_index) VALUES ('optimize')")
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.execute("VACUUM")
        busy = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]
        return not busy
    except sqlite3.OperationalError:
        log.warning("the database could not be compacted after a delete", exc_info=True)
        return False
    finally:
        conn.close()


def rows(cursor) -> list[dict]:
    return [dict(r) for r in cursor.fetchall()]


def one(cursor) -> dict | None:
    r = cursor.fetchone()
    return dict(r) if r else None
