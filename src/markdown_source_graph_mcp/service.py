import os
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any, Literal

from .cache import SearchCache
from .indexer import Indexer
from .ontology import NoOntology, build_graph, lookup
from .paths import MarkdownRoot
from .search import MarkdownSearch, bounded


class MarkdownSourceGraphService:
    """Read one Agent Docs Source Graph and expose safe Markdown operations."""

    def __init__(self, environ: dict[str, str] | None = None):
        env = dict(os.environ if environ is None else environ)
        self.root = MarkdownRoot(
            root_id=env.get("MARKDOWN_MCP_ROOT_ID", "workspace").strip() or "workspace",
            path=Path(env.get("MARKDOWN_MCP_ROOT_PATH", "/workspace")),
            public_path=env.get("MARKDOWN_MCP_PUBLIC_PATH") or None,
        )
        self.state_dir = Path(env.get("MARKDOWN_MCP_STATE_DIR", ".markdown-mcp-state"))
        self.cache = SearchCache(self.state_dir / "source-graph-cache.sqlite", self.root.root_id)
        self.index = Indexer(self.root, self.cache)
        self.search = MarkdownSearch(self.index)

    @property
    def source_path(self) -> Path:
        return self.index.source_path

    @property
    def cache_path(self) -> Path:
        return self.cache.path

    def ensure_fresh(self) -> None:
        self.index.ensure_fresh()

    def refresh_root(self, root_id: str) -> dict[str, Any]:
        return self.index.refresh_root(root_id)

    def source_graph_status(self, root_id: str) -> dict[str, Any]:
        return self.index.source_graph_status(root_id)

    def search_markdown(self, query: str, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return self.search.search_markdown(query, *args, **kwargs)

    def match_counts(self, query: str, root_id: str) -> dict[str, int]:
        return self.search.match_counts(query, root_id)

    def count_matches(self, query: str, root_id: str) -> int:
        return self.search.count_matches(query, root_id)

    def root_statuses(self) -> list[dict[str, Any]]:
        return [self.source_graph_status(self.root.root_id)]

    def discover_root_ids(self) -> list[str]:
        return [self.root.root_id]

    def read_markdown(
        self, root_id: str, relative_path: str, start_line: int = 1, max_lines: int = 120
    ) -> dict[str, Any]:
        self.root.require_root(root_id)
        target = self.root.safe_document_path(relative_path)
        if not target.is_file():
            raise ValueError("Markdown document was not found.")
        start_line = bounded(start_line, 1, 1, 1_000_000)
        max_lines = bounded(max_lines, 120, 1, 500)
        selected = []
        total = 0
        with target.open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                for part in line.splitlines():
                    total += 1
                    if start_line <= total < start_line + max_lines:
                        selected.append(part)
        return {
            "root_id": self.root.root_id,
            "relative_path": relative_path.replace("\\", "/"),
            "path": self.root.document_uri(relative_path),
            "start_line": start_line,
            "end_line": start_line + len(selected) - 1,
            "total_lines": total,
            "content": "\n".join(selected),
        }

    def wiki_graph(self, root_id: str) -> dict[str, Any] | None:
        self.root.require_root(root_id)
        if not (self.root.path / "wiki").is_dir():
            return None
        try:
            return build_graph(self.root)
        except NoOntology:
            return None

    def search_markdown_relations(self, root_id: str, query: str, relation: str | None = None,
                                  direction: str = "both", limit: int = 50) -> dict[str, Any]:
        self.root.require_root(root_id)
        return lookup(self.root, query, relation, direction, limit)

    def get_markdown_links(
        self,
        root_id: str,
        relative_path: str,
        direction: Literal["outgoing", "incoming", "both"] = "both",
        limit: int = 50,
    ) -> dict[str, Any]:
        self.root.require_root(root_id)
        if direction not in {"outgoing", "incoming", "both"}:
            raise ValueError("direction must be 'outgoing', 'incoming', or 'both'.")
        normalized = self.root.validate_relative_markdown_path(relative_path)
        limit = bounded(limit, 50, 1, 200)
        with closing(self.index.source_connection()) as conn:
            conn.row_factory = sqlite3.Row
            document = conn.execute(
                "SELECT id,path,title FROM documents WHERE lower(path)=lower(?)", (normalized,)
            ).fetchone()
            if document is None:
                raise ValueError("Document is not present in the Source Graph index.")
            outgoing: list[dict[str, Any]] = []
            incoming: list[dict[str, Any]] = []
            if direction in {"outgoing", "both"}:
                outgoing = [
                    dict(row)
                    for row in conn.execute(
                        """
                        SELECT l.target_path AS relative_path,COALESCE(d.title,l.label,l.href) AS title,
                               l.href,l.label,l.type,l.status,l.line
                        FROM links l LEFT JOIN documents d ON d.id=l.target_document_id
                        WHERE l.source_document_id=? ORDER BY l.line LIMIT ?
                        """,
                        (document["id"], limit),
                    )
                ]
            if direction in {"incoming", "both"}:
                incoming = [
                    dict(row)
                    for row in conn.execute(
                        """
                        SELECT s.path AS relative_path,s.title,l.href,l.label,l.type,l.status,l.line
                        FROM links l JOIN documents s ON s.id=l.source_document_id
                        WHERE l.target_document_id=? ORDER BY s.path,l.line LIMIT ?
                        """,
                        (document["id"], limit),
                    )
                ]
        for item in outgoing + incoming:
            path = item.get("relative_path")
            item["path"] = self.root.document_uri(path) if path else None
        return {
            "root_id": self.root.root_id,
            "relative_path": document["path"],
            "title": document["title"],
            "direction": direction,
            "outgoing": outgoing,
            "incoming": incoming,
        }
