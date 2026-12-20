import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class SearchCache:
    path: Path
    root_id: str

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        return conn

    def snapshot(self) -> sqlite3.Row | None:
        if not self.path.is_file():
            return None
        try:
            with closing(self.connect()) as conn:
                return conn.execute("SELECT * FROM roots WHERE root_id=?", (self.root_id,)).fetchone()
        except sqlite3.Error:
            return None

    @staticmethod
    def create(conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            PRAGMA journal_mode=DELETE;
            PRAGMA synchronous=NORMAL;
            CREATE TABLE roots (
              root_id TEXT PRIMARY KEY, source_mtime REAL NOT NULL, source_updated_at TEXT,
              refreshed_at TEXT NOT NULL, document_count INTEGER NOT NULL, source_signature TEXT NOT NULL
            );
            CREATE TABLE documents (
              root_id TEXT NOT NULL,path TEXT NOT NULL,title TEXT NOT NULL,snippet TEXT NOT NULL,
              source_mtime REAL NOT NULL,PRIMARY KEY(root_id,path)
            );
            CREATE TABLE headings (
              root_id TEXT NOT NULL,path TEXT NOT NULL,title TEXT NOT NULL,depth INTEGER NOT NULL,
              line INTEGER NOT NULL,slug TEXT NOT NULL
            );
            CREATE VIRTUAL TABLE documents_fts USING fts5(
              root_id UNINDEXED,path UNINDEXED,title,text,tokenize='unicode61'
            );
            """
        )
