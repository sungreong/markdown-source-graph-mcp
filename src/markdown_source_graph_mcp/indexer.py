import os
import sqlite3
import stat
import threading
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .cache import SearchCache
from .paths import MarkdownRoot

SUPPORTED_INDEX_KINDS = {
    "markdown-agent-docs.source-graph",
    "markdown-pattern-studio.source-graph",
}


class Indexer:
    def __init__(self, root: MarkdownRoot, cache: SearchCache):
        self.root = root
        self.cache = cache
        self._refresh_lock = threading.Lock()
        self._status_lock = threading.Lock()
        self._verified_source: tuple[tuple[int, ...], str] | None = None
        self._source_info: tuple[str, dict[str, str], int] | None = None

    @property
    def source_path(self) -> Path:
        return self.root.path / ".mps" / "source-graph.sqlite"

    def source_graph_status(self, root_id: str) -> dict[str, Any]:
        self.root.require_root(root_id)
        source_meta: dict[str, str] = {}
        document_count = 0
        source_error: str | None = None
        signature = None
        try:
            signature = self._source_signature()
            source_meta, document_count = self._inspect_source(signature)
        except FileNotFoundError:
            pass
        except (sqlite3.Error, OSError, ValueError) as exc:
            source_error = str(exc)
        cached = self.cache.snapshot()
        stale = cached is not None and (
            "source_signature" not in cached.keys()
            or cached["source_signature"] != signature
        )
        return {
            "root_id": self.root.root_id,
            "public_path": self.root.public_path or f"md://{self.root.root_id}",
            "mounted": self.root.path.is_dir(),
            "mps_index_present": signature is not None,
            "source_kind": source_meta.get("kind"),
            "source_updated_at": source_meta.get("updatedAt"),
            "source_documents": document_count,
            "source_error": source_error,
            "supported": not source_error and source_meta.get("kind") in SUPPORTED_INDEX_KINDS,
            "cached": cached is not None,
            "cached_documents": int(cached["document_count"]) if cached else 0,
            "refreshed_at": cached["refreshed_at"] if cached else None,
            "stale": stale,
        }

    def _inspect_source(self, signature: str) -> tuple[dict[str, str], int]:
        # Repeated health probes should not count every document on a read-only mount.
        # Keep the cache snapshot separate: importing a new search cache may take minutes.
        with self._status_lock:
            if self._source_info and self._source_info[0] == signature:
                return self._source_info[1], self._source_info[2]
            with closing(self.source_connection()) as conn:
                meta = self._read_meta(conn)
                if meta.get("schemaVersion") != "1":
                    raise ValueError("Unsupported Source Graph schema version.")
                conn.execute(self._DOCUMENTS_SQL + " LIMIT 0")
                conn.execute(self._HEADINGS_SQL + " LIMIT 0")
                count = int(conn.execute("SELECT count(*) FROM documents").fetchone()[0])
            self._source_info = signature, meta, count
            return meta, count

    def _source_signature(self) -> str:
        # On Docker Desktop each resolve() component crosses the host/VM boundary.
        # Keep the verified path while the same file is mounted. Opening the source
        # always rechecks containment independently in source_connection.
        info = self.source_path.stat()
        fingerprint = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        previous = self._verified_source
        if previous and previous[0] == fingerprint:
            return previous[1]
        path = self.source_path.resolve(strict=True)
        if not path.is_relative_to(self.root.path.resolve()):
            raise ValueError("Source Graph must be inside the configured root.")
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Source Graph must be a file.")
        signature = f"{path}:{info.st_ino}:{info.st_size}:{info.st_mtime_ns}"
        self._verified_source = fingerprint, signature
        return signature

    def ensure_fresh(self) -> None:
        # Recheck after acquiring the lock. Another request may have just finished importing.
        with self._refresh_lock:
            try:
                signature = self._source_signature()
            except FileNotFoundError as exc:
                raise ValueError("Missing .mps/source-graph.sqlite. Initialize Source Graph first.") from exc
            cached = self.cache.snapshot()
            if cached is not None:
                if "source_signature" in cached.keys():
                    if cached["source_signature"] == signature:
                        return
                elif self._upgrade_legacy_cache(cached, signature):
                    return
            self._refresh_locked()

    def _upgrade_legacy_cache(self, cached: sqlite3.Row, signature: str) -> bool:
        """Reuse an unchanged single-root cache without reimporting gigabytes of text."""
        if cached["source_mtime"] != self.source_path.stat().st_mtime:
            return False
        meta, count = self._inspect_source(signature)
        if (meta.get("kind") not in SUPPORTED_INDEX_KINDS
                or not meta.get("updatedAt") or meta["updatedAt"] != cached["source_updated_at"]
                or count != cached["document_count"]):
            return False
        with closing(sqlite3.connect(self.cache.path, timeout=30)) as cache:
            cache.execute("BEGIN IMMEDIATE")
            cache.execute("CREATE INDEX IF NOT EXISTS heading_lookup ON headings(root_id,path,line)")
            cache.execute("ALTER TABLE roots ADD COLUMN source_signature TEXT")
            cache.execute("UPDATE roots SET source_signature=? WHERE root_id=?", (signature, self.root.root_id))
            if signature != self._source_signature():
                return False
            cache.commit()
        return True

    def refresh_root(self, root_id: str) -> dict[str, Any]:
        self.root.require_root(root_id)
        if not self.source_path.is_file():
            raise ValueError("Missing .mps/source-graph.sqlite in the mounted workspace.")
        with self._refresh_lock:
            return self._refresh_locked()

    _DOCUMENTS_SQL = """
        SELECT d.path, d.title, d.snippet, d.mtime_ms,
               COALESCE(NULLIF(sb.text, ''), NULLIF(si.text, ''), d.snippet, '') AS text
        FROM documents d
        LEFT JOIN search_index si ON si.document_id = d.id
        LEFT JOIN search_blobs sb ON sb.id = si.blob_id
    """
    _HEADINGS_SQL = """
        SELECT d.path, h.title, h.depth, h.line, h.slug
        FROM headings h JOIN documents d ON d.id = h.document_id
    """

    def _refresh_locked(self) -> dict[str, Any]:
        temp_path = self.cache.path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
        source: sqlite3.Connection | None = None
        cache: sqlite3.Connection | None = None
        replaced = False
        try:
            signature = self._source_signature()
            source = self.source_connection()
            source.row_factory = sqlite3.Row
            meta = self._read_meta(source)
            if meta.get("schemaVersion") != "1" or meta.get("kind") not in SUPPORTED_INDEX_KINDS:
                raise ValueError(
                    "Unsupported MPS Source Graph schema. Expected schemaVersion=1 and an "
                    "Agent Docs/Markdown Pattern Studio source graph."
                )
            documents = source.execute(self._DOCUMENTS_SQL)
            headings = source.execute(self._HEADINGS_SQL)
            document_count = int(source.execute("SELECT count(*) FROM documents").fetchone()[0])
            self.cache.path.parent.mkdir(parents=True, exist_ok=True)
            temp_path.unlink(missing_ok=True)
            cache = sqlite3.connect(temp_path)
            self.cache.create(cache)
            # The two tables share a document id. Legacy caches inserted both
            # in the same order into empty tables, starting at rowid 1.
            first_id = 1
            while rows := documents.fetchmany(250):
                metadata = [
                    (i, self.root.root_id, row["path"], row["title"], row["snippet"], row["mtime_ms"])
                    for i, row in enumerate(rows, first_id)
                ]
                cache.executemany(
                    "INSERT INTO documents(rowid,root_id,path,title,snippet,source_mtime) VALUES (?,?,?,?,?,?)",
                    metadata,
                )
                cache.executemany(
                    "INSERT INTO documents_fts(rowid,root_id,path,title,text) VALUES (?,?,?,?,?)",
                    [(i, self.root.root_id, row["path"], row["title"], row["text"])
                     for i, row in enumerate(rows, first_id)],
                )
                first_id += len(rows)
            while rows := headings.fetchmany(500):
                cache.executemany(
                    "INSERT INTO headings(root_id,path,title,depth,line,slug) VALUES (?,?,?,?,?,?)",
                    [
                        (self.root.root_id, row["path"], row["title"], row["depth"], row["line"], row["slug"])
                        for row in rows
                    ],
                )
            cache.execute("CREATE INDEX heading_lookup ON headings(root_id, path, line)")
            if self._source_signature() != signature:
                raise ValueError("Source Graph changed during import. Retry the search.")
            refreshed_at = self._now()
            cache.execute(
                "INSERT INTO roots VALUES (?,?,?,?,?,?)",
                (
                    self.root.root_id,
                    self.source_path.stat().st_mtime,
                    meta.get("updatedAt"),
                    refreshed_at,
                    document_count,
                    signature,
                ),
            )
            cache.commit()
            cache.close()
            cache = None
            os.replace(temp_path, self.cache.path)
            replaced = True
            return {
                "root_id": self.root.root_id,
                "status": "refreshed",
                "source_kind": meta.get("kind"),
                "source_updated_at": meta.get("updatedAt"),
                "refreshed_at": refreshed_at,
                "indexed_documents": document_count,
            }
        except sqlite3.Error as exc:
            raise ValueError(f"MPS Source Graph could not be imported: {exc}") from exc
        finally:
            if source is not None:
                source.close()
            if cache is not None:
                cache.close()
            if not replaced:
                temp_path.unlink(missing_ok=True)

    def source_connection(self) -> sqlite3.Connection:
        path = self.source_path.resolve()
        if not path.is_relative_to(self.root.path.resolve()):
            raise ValueError("Source Graph must be inside the configured root.")
        return sqlite3.connect(f"{path.as_uri()}?mode=ro&immutable=1", uri=True)

    @staticmethod
    def _read_meta(conn: sqlite3.Connection) -> dict[str, str]:
        return {str(key): str(value) for key, value in conn.execute("SELECT key,value FROM meta")}

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
