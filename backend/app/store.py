"""SQLite 持久化层。

单用户本地工具，所以只用 sqlite3 标准库，不引入 ORM。
字幕数据量不大（一个纪录片几千个词），整体存 JSON 文本比拆表更省事。
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from .config import DATA_DIR

DB_PATH = DATA_DIR / "docdict.db"

_lock = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id          TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    filename    TEXT NOT NULL,
    media_path  TEXT NOT NULL,
    duration    REAL DEFAULT 0,
    language    TEXT DEFAULT 'en',
    source      TEXT DEFAULT 'asr',
    status      TEXT DEFAULT 'pending',
    error       TEXT,
    progress    TEXT DEFAULT '',
    progress_pct REAL DEFAULT 0,
    segments    TEXT DEFAULT '[]',
    silences    TEXT DEFAULT '[]',
    content_hash TEXT DEFAULT '',
    file_size   INTEGER DEFAULT 0,
    web_media_path TEXT DEFAULT '',
    web_status  TEXT DEFAULT '',
    web_error   TEXT DEFAULT '',
    web_progress_pct REAL DEFAULT 0,
    created_at  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS wordbook (
    doc_id     TEXT NOT NULL,
    word       TEXT NOT NULL,
    context    TEXT DEFAULT '',
    start      REAL DEFAULT 0,
    end        REAL DEFAULT 0,
    misses     INTEGER DEFAULT 1,
    mastered   INTEGER DEFAULT 0,
    updated_at REAL NOT NULL,
    PRIMARY KEY (doc_id, word)
);
"""


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with _lock, _connect() as conn:
        conn.executescript(SCHEMA)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(documents)")}
        # 早期版本没有这些列，补上
        for name, decl in (
            ("progress_pct", "REAL DEFAULT 0"),
            ("content_hash", "TEXT DEFAULT ''"),
            ("file_size", "INTEGER DEFAULT 0"),
            ("web_media_path", "TEXT DEFAULT ''"),
            ("web_status", "TEXT DEFAULT ''"),
            ("web_error", "TEXT DEFAULT ''"),
            ("web_progress_pct", "REAL DEFAULT 0"),
        ):
            if name not in cols:
                conn.execute(f"ALTER TABLE documents ADD COLUMN {name} {decl}")

def _row_to_doc(row: sqlite3.Row) -> dict[str, Any]:
    doc = dict(row)
    doc["segments"] = json.loads(doc["segments"])
    doc["silences"] = json.loads(doc["silences"])
    return doc


def create_document(
    title: str,
    filename: str,
    media_path: Path,
    duration: float = 0.0,
    content_hash: str = "",
    file_size: int = 0,
) -> str:
    doc_id = uuid.uuid4().hex[:12]
    with _lock, _connect() as conn:
        conn.execute(
            "INSERT INTO documents (id, title, filename, media_path, duration, status,"
            " content_hash, file_size, created_at)"
            " VALUES (?, ?, ?, ?, ?, 'pending', ?, ?, ?)",
            (
                doc_id,
                title,
                filename,
                str(media_path),
                duration,
                content_hash,
                file_size,
                time.time(),
            ),
        )
    return doc_id


def find_by_hash(content_hash: str) -> dict[str, Any] | None:
    """按内容指纹找同一部片子，用来避免重复上传、重复转写。"""
    if not content_hash:
        return None
    with _lock, _connect() as conn:
        row = conn.execute(
            "SELECT * FROM documents WHERE content_hash = ?"
            " ORDER BY created_at DESC LIMIT 1",
            (content_hash,),
        ).fetchone()
    return _row_to_doc(row) if row else None


def update_document(doc_id: str, **fields: Any) -> None:
    if not fields:
        return
    if "segments" in fields:
        fields["segments"] = json.dumps(fields["segments"], ensure_ascii=False)
    if "silences" in fields:
        fields["silences"] = json.dumps(fields["silences"], ensure_ascii=False)
    assignments = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [doc_id]
    with _lock, _connect() as conn:
        conn.execute(f"UPDATE documents SET {assignments} WHERE id = ?", values)


def get_document(doc_id: str) -> dict[str, Any] | None:
    with _lock, _connect() as conn:
        row = conn.execute(
            "SELECT * FROM documents WHERE id = ?", (doc_id,)
        ).fetchone()
    return _row_to_doc(row) if row else None


def list_documents() -> list[dict[str, Any]]:
    with _lock, _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM documents ORDER BY created_at DESC"
        ).fetchall()
    return [_row_to_doc(r) for r in rows]


def delete_document(doc_id: str) -> None:
    with _lock, _connect() as conn:
        conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
        conn.execute("DELETE FROM wordbook WHERE doc_id = ?", (doc_id,))


# --------------------------------------------------------------------------
# 生词本
# --------------------------------------------------------------------------

def list_words(doc_id: str) -> list[dict[str, Any]]:
    with _lock, _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM wordbook WHERE doc_id = ? ORDER BY mastered, misses DESC, updated_at DESC",
            (doc_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def add_miss(
    doc_id: str,
    word: str,
    context: str = "",
    start: float = 0.0,
    end: float = 0.0,
) -> None:
    """记一次错词：错次 +1，并从「已掌握」里拉回来。"""
    key = word.lower()
    with _lock, _connect() as conn:
        row = conn.execute(
            "SELECT misses FROM wordbook WHERE doc_id = ? AND word = ?",
            (doc_id, key),
        ).fetchone()
        if row is None:
            conn.execute(
                "INSERT INTO wordbook (doc_id, word, context, start, end, misses, mastered, updated_at)"
                " VALUES (?, ?, ?, ?, ?, 1, 0, ?)",
                (doc_id, key, context, start, end, time.time()),
            )
            return
        conn.execute(
            "UPDATE wordbook SET context = ?, start = ?, end = ?, misses = misses + 1,"
            " mastered = 0, updated_at = ? WHERE doc_id = ? AND word = ?",
            (context, start, end, time.time(), doc_id, key),
        )


def set_word_mastered(doc_id: str, word: str, mastered: bool = True) -> None:
    with _lock, _connect() as conn:
        conn.execute(
            "UPDATE wordbook SET mastered = ?, updated_at = ? WHERE doc_id = ? AND word = ?",
            (1 if mastered else 0, time.time(), doc_id, word.lower()),
        )


def clear_words(doc_id: str) -> None:
    with _lock, _connect() as conn:
        conn.execute("DELETE FROM wordbook WHERE doc_id = ?", (doc_id,))
