"""Persistent private state: SQLite with FTS5, kept outside every input and release."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Iterable

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs (
  run_id TEXT PRIMARY KEY, started_at TEXT NOT NULL, finished_at TEXT, mode TEXT NOT NULL,
  config_digest TEXT NOT NULL, status TEXT NOT NULL, engine_version TEXT NOT NULL,
  archon_run_id TEXT, candidate_digest TEXT
);
CREATE TABLE IF NOT EXISTS stages (
  run_id TEXT NOT NULL, stage TEXT NOT NULL, status TEXT NOT NULL, started_at TEXT,
  finished_at TEXT, input_digest TEXT, detail TEXT, PRIMARY KEY (run_id, stage)
);
CREATE TABLE IF NOT EXISTS root_scans (
  run_id TEXT NOT NULL, root TEXT NOT NULL, role TEXT NOT NULL, status TEXT NOT NULL,
  files INTEGER NOT NULL DEFAULT 0, dirs INTEGER NOT NULL DEFAULT 0, enum_errors INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (run_id, root)
);
CREATE TABLE IF NOT EXISTS enum_errors (
  run_id TEXT NOT NULL, root TEXT NOT NULL, relpath TEXT NOT NULL, error TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS occurrences (
  run_id TEXT NOT NULL, occ_id TEXT NOT NULL, root TEXT NOT NULL, roles TEXT NOT NULL,
  relpath TEXT NOT NULL, member_path TEXT, parent_occ TEXT, kind TEXT NOT NULL,
  name TEXT NOT NULL, ext TEXT NOT NULL, size INTEGER, mtime TEXT, sha256 TEXT,
  detected_type TEXT, access TEXT NOT NULL, status TEXT NOT NULL, error TEXT,
  PRIMARY KEY (run_id, occ_id)
);
CREATE INDEX IF NOT EXISTS occ_sha ON occurrences (run_id, sha256);
CREATE INDEX IF NOT EXISTS occ_parent ON occurrences (run_id, parent_occ);
CREATE TABLE IF NOT EXISTS member_cache (sha256 TEXT PRIMARY KEY, path TEXT NOT NULL, size INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS extracts (
  sha256 TEXT NOT NULL, extractor_key TEXT NOT NULL, status TEXT NOT NULL, coverage REAL,
  chars INTEGER NOT NULL DEFAULT 0, units INTEGER NOT NULL DEFAULT 0, empty_units INTEGER NOT NULL DEFAULT 0,
  detail TEXT, created_run TEXT NOT NULL, PRIMARY KEY (sha256, extractor_key)
);
CREATE TABLE IF NOT EXISTS extract_events (
  run_id TEXT NOT NULL, sha256 TEXT NOT NULL, extractor_key TEXT NOT NULL, action TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS segments (
  seg_id INTEGER PRIMARY KEY, sha256 TEXT NOT NULL, extractor_key TEXT NOT NULL,
  anchor TEXT NOT NULL, ordinal INTEGER NOT NULL, text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS seg_sha ON segments (sha256, extractor_key);
CREATE VIRTUAL TABLE IF NOT EXISTS segments_fts USING fts5 (
  text, content='segments', content_rowid='seg_id', tokenize='porter unicode61'
);
CREATE TABLE IF NOT EXISTS docs (
  run_id TEXT NOT NULL, sha256 TEXT NOT NULL, doc_id TEXT NOT NULL, title TEXT, doc_type TEXT,
  program TEXT, function TEXT, authority TEXT, lifecycle TEXT, revision TEXT, signed TEXT,
  content_date TEXT, sensitivity TEXT, confidence REAL, title_conflict INTEGER NOT NULL DEFAULT 0,
  ai_status TEXT NOT NULL DEFAULT 'none', evidence TEXT, PRIMARY KEY (run_id, sha256)
);
CREATE TABLE IF NOT EXISTS relations (
  run_id TEXT NOT NULL, a TEXT NOT NULL, b TEXT NOT NULL, kind TEXT NOT NULL, score REAL, evidence TEXT
);
CREATE TABLE IF NOT EXISTS dependencies (
  run_id TEXT NOT NULL, sha256 TEXT NOT NULL, target TEXT NOT NULL, kind TEXT NOT NULL,
  resolved_sha TEXT, status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS placements (
  run_id TEXT NOT NULL, sha256 TEXT NOT NULL, boundary TEXT NOT NULL, dest TEXT NOT NULL,
  naming TEXT NOT NULL, verified INTEGER NOT NULL DEFAULT 0, origin TEXT NOT NULL DEFAULT 'source',
  PRIMARY KEY (run_id, dest)
);
CREATE TABLE IF NOT EXISTS occ_map (
  run_id TEXT NOT NULL, occ_id TEXT NOT NULL, dest TEXT, reason TEXT NOT NULL, PRIMARY KEY (run_id, occ_id)
);
CREATE TABLE IF NOT EXISTS components (
  run_id TEXT NOT NULL, comp_id TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY (run_id, comp_id)
);
CREATE TABLE IF NOT EXISTS findings (
  run_id TEXT NOT NULL, finding_id TEXT NOT NULL, comp_id TEXT NOT NULL, status TEXT NOT NULL,
  program TEXT, data TEXT NOT NULL, PRIMARY KEY (run_id, finding_id)
);
CREATE TABLE IF NOT EXISTS questions (
  run_id TEXT NOT NULL, qid TEXT NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL, ref TEXT,
  impact INTEGER NOT NULL DEFAULT 1, PRIMARY KEY (run_id, qid)
);
CREATE TABLE IF NOT EXISTS exceptions (
  run_id TEXT NOT NULL, stage TEXT NOT NULL, subject TEXT, code TEXT NOT NULL, message TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_queue (
  run_id TEXT NOT NULL, item_id TEXT NOT NULL, kind TEXT NOT NULL, status TEXT NOT NULL,
  batch_id TEXT, input_digest TEXT NOT NULL, result TEXT, PRIMARY KEY (run_id, item_id)
);
CREATE TABLE IF NOT EXISTS research (
  run_id TEXT NOT NULL, rid TEXT NOT NULL, topic TEXT NOT NULL, query TEXT NOT NULL,
  status TEXT NOT NULL, data TEXT, PRIMARY KEY (run_id, rid)
);
CREATE TABLE IF NOT EXISTS usage (
  run_id TEXT NOT NULL, provider TEXT NOT NULL, batches INTEGER NOT NULL, items INTEGER NOT NULL,
  at TEXT NOT NULL
);
"""


def connect(state_dir: Path) -> sqlite3.Connection:
    state_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(state_dir / "ehs-state.sqlite3", timeout=60)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    conn.execute(
        "INSERT OR IGNORE INTO meta (key, value) VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),)
    )
    conn.commit()
    return conn


def dumps(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def loads(text: str | None, default: Any = None) -> Any:
    if text is None:
        return default
    return json.loads(text)


def add_exception(
    conn: sqlite3.Connection, run_id: str, stage: str, subject: str | None, code: str, message: str
) -> None:
    conn.execute(
        "INSERT INTO exceptions (run_id, stage, subject, code, message) VALUES (?, ?, ?, ?, ?)",
        (run_id, stage, subject, code, message[:500]),
    )


def rows(conn: sqlite3.Connection, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
    return [dict(row) for row in conn.execute(sql, tuple(params))]
