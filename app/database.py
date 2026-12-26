"""The database: one SQLite file, data/workspace.db. Nothing to install or configure."""
import sqlite3
from contextlib import contextmanager

from . import config

TABLES = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE, expires REAL NOT NULL);

CREATE TABLE IF NOT EXISTS reset_codes (
    user_id INTEGER PRIMARY KEY REFERENCES users ON DELETE CASCADE, code_hash TEXT NOT NULL, expires REAL NOT NULL);

CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE, name TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS papers (
    id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
    project_id INTEGER REFERENCES projects ON DELETE SET NULL,
    title TEXT NOT NULL, authors TEXT NOT NULL DEFAULT '[]', year INTEGER, venue TEXT DEFAULT '', pages_cited TEXT DEFAULT '',
    doi TEXT DEFAULT '', tags TEXT NOT NULL DEFAULT '[]', filename TEXT NOT NULL, file_hash TEXT NOT NULL,
    pages INTEGER DEFAULT 0, status TEXT NOT NULL DEFAULT 'waiting', problem TEXT DEFAULT '',
    added TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE (user_id, file_hash));

-- Every sentence of every paper, with the page and the position it was printed at.
CREATE TABLE IF NOT EXISTS sentences (
    id INTEGER PRIMARY KEY, paper_id INTEGER NOT NULL REFERENCES papers ON DELETE CASCADE,
    position INTEGER NOT NULL, page INTEGER NOT NULL, section TEXT NOT NULL, text TEXT NOT NULL, boxes TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS sentences_by_paper ON sentences (paper_id, position);

-- A passage is a few neighbouring sentences. Search works on passages.
CREATE TABLE IF NOT EXISTS passages (
    id INTEGER PRIMARY KEY, paper_id INTEGER NOT NULL REFERENCES papers ON DELETE CASCADE,
    section TEXT NOT NULL, page INTEGER NOT NULL, first INTEGER NOT NULL, last INTEGER NOT NULL,
    text TEXT NOT NULL, vector BLOB NOT NULL);
CREATE INDEX IF NOT EXISTS passages_by_paper ON passages (paper_id);
CREATE VIRTUAL TABLE IF NOT EXISTS passage_words USING fts5 (title, section, text, tokenize = 'porter unicode61');
CREATE TRIGGER IF NOT EXISTS forget_words AFTER DELETE ON passages BEGIN
    DELETE FROM passage_words WHERE rowid = old.id; END;

-- The extracted values: research problem, datasets, metrics and so on.
CREATE TABLE IF NOT EXISTS fields (
    id INTEGER PRIMARY KEY, paper_id INTEGER NOT NULL REFERENCES papers ON DELETE CASCADE,
    name TEXT NOT NULL, value TEXT NOT NULL, sentence_ids TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'unverified', made_by TEXT NOT NULL, updated TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (paper_id, name));

CREATE TABLE IF NOT EXISTS summaries (
    id INTEGER PRIMARY KEY, paper_id INTEGER NOT NULL REFERENCES papers ON DELETE CASCADE,
    heading TEXT NOT NULL, points TEXT NOT NULL, made_by TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP);

CREATE TABLE IF NOT EXISTS reference_entries (
    id INTEGER PRIMARY KEY, paper_id INTEGER NOT NULL REFERENCES papers ON DELETE CASCADE,
    position INTEGER NOT NULL, text TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
    paper_id INTEGER REFERENCES papers ON DELETE SET NULL, sentence_id INTEGER REFERENCES sentences ON DELETE SET NULL,
    text TEXT NOT NULL, vector BLOB, updated TEXT DEFAULT CURRENT_TIMESTAMP);

CREATE TABLE IF NOT EXISTS comparisons (
    id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
    name TEXT NOT NULL, paper_ids TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP);

CREATE TABLE IF NOT EXISTS gaps (
    id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
    paper_ids TEXT NOT NULL, text TEXT NOT NULL, evidence TEXT NOT NULL, status TEXT NOT NULL,
    updated TEXT DEFAULT CURRENT_TIMESTAMP);
"""


@contextmanager
def connect():
    """Open the database, save if everything went well, undo if something failed."""
    config.DATA.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(config.DATA / "workspace.db", timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    try:
        with db:
            yield db
    finally:
        db.close()


def create_tables():
    with connect() as db:
        db.execute("PRAGMA journal_mode = WAL")
        db.executescript(TABLES)
