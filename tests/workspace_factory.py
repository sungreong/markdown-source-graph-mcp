from __future__ import annotations

import sqlite3
from pathlib import Path


SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE documents (
 id TEXT PRIMARY KEY,path TEXT,title TEXT,source_hash TEXT,mtime_ms REAL,size INTEGER,
 line_count INTEGER,word_count INTEGER,heading_count INTEGER,outgoing_count INTEGER,
 incoming_count INTEGER,snippet TEXT
);
CREATE TABLE headings (id TEXT PRIMARY KEY,document_id TEXT,slug TEXT,title TEXT,depth INTEGER,line INTEGER);
CREATE TABLE links (
 id TEXT PRIMARY KEY,source_document_id TEXT,target_document_id TEXT,source_path TEXT,
 target_path TEXT,href TEXT,label TEXT,type TEXT,line INTEGER,status TEXT,anchor TEXT
);
CREATE TABLE search_index (document_id TEXT PRIMARY KEY,path TEXT,title TEXT,text TEXT,blob_id TEXT);
CREATE TABLE search_blobs (id TEXT PRIMARY KEY,text TEXT);
"""


def make_workspace(root: Path, kind: str = "markdown-agent-docs.source-graph") -> None:
    (root / ".mps").mkdir(parents=True)
    (root / "docs").mkdir()
    (root / "docs" / "alpha.md").write_text("# Alpha\nAgent runtime notes.\n[Beta](beta.md)\n", encoding="utf-8")
    (root / "docs" / "beta.md").write_text("# Beta\nMCP search details.\n", encoding="utf-8")
    conn = sqlite3.connect(root / ".mps" / "source-graph.sqlite")
    conn.executescript(SCHEMA)
    conn.executemany(
        "INSERT INTO meta VALUES (?,?)",
        [("schemaVersion", "1"), ("kind", kind), ("updatedAt", "2026-09-24T00:00:00Z")],
    )
    docs = [
        ("a", "docs/alpha.md", "Alpha", "", 1_700_000_000_000, 1, 3, 4, 1, 1, 0, "Agent runtime notes"),
        ("b", "docs/beta.md", "Beta", "", 1_700_000_100_000, 1, 2, 3, 1, 0, 1, "MCP search details"),
    ]
    conn.executemany("INSERT INTO documents VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", docs)
    conn.executemany(
        "INSERT INTO headings VALUES (?,?,?,?,?,?)",
        [("ha", "a", "alpha", "Alpha", 1, 1), ("hb", "b", "beta", "Beta", 1, 1)],
    )
    conn.execute(
        "INSERT INTO links VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        ("l1", "a", "b", "docs/alpha.md", "docs/beta.md", "beta.md", "Beta", "link", 3, "resolved", ""),
    )
    conn.executemany("INSERT INTO search_blobs VALUES (?,?)", [("ba", "agent runtime notes"), ("bb", "mcp search details")])
    conn.executemany(
        "INSERT INTO search_index VALUES (?,?,?,?,?)",
        [("a", "docs/alpha.md", "Alpha", "", "ba"), ("b", "docs/beta.md", "Beta", "", "bb")],
    )
    conn.commit()
    conn.close()
