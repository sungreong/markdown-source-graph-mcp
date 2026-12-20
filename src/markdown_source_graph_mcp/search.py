import re
from contextlib import closing
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from .indexer import Indexer


class MarkdownSearch:
    def __init__(self, index: Indexer):
        self.index = index
        self.root = index.root

    def search_markdown(
        self,
        query: str,
        root_id: str | None = None,
        limit: int = 10,
        excerpt_chars: int = 1200,
        modified_from: str | None = None,
        modified_to: str | None = None,
        sort_by: Literal["recent", "relevance"] = "relevance",
        *,
        offset: int = 0,
        indexed_preview: bool = False,
    ) -> dict[str, Any]:
        self.root.require_root(root_id or self.root.root_id)
        query = query.strip()
        if not query:
            raise ValueError("query is required.")
        if sort_by not in {"recent", "relevance"}:
            raise ValueError("sort_by must be 'recent' or 'relevance'.")
        limit = bounded(limit, 10, 1, 50)
        excerpt_chars = bounded(excerpt_chars, 1200, 100, 3000)
        start = self._parse_date(modified_from, end=False)
        end = self._parse_date(modified_to, end=True)
        if start and end and start > end:
            raise ValueError("modified_from must not be later than modified_to.")
        fts_query = self._fts_query(query)
        if not fts_query:
            return {"query": query, "sort_by": sort_by, "results": []}
        self.index.ensure_fresh()
        # The cache belongs to exactly one root. Reading an UNINDEXED FTS
        # column (including root_id/path) loads the entire content blob per hit.
        # Rank by rowid first and fetch text only for the requested page.
        sql = """
            SELECT documents_fts.rowid AS doc_id, bm25(documents_fts) AS score
            FROM documents_fts
        """
        if sort_by == "recent" or start or end:
            sql += " JOIN documents d ON d.rowid=documents_fts.rowid"
        sql += " WHERE documents_fts MATCH ?"
        values: list[Any] = [fts_query]
        if start:
            sql += " AND d.source_mtime >= ?"
            values.append(start.timestamp() * 1000)
        if end:
            sql += " AND d.source_mtime <= ?"
            values.append(end.timestamp() * 1000)
        order = "d.source_mtime DESC, score" if sort_by == "recent" else "score"
        sql += f" ORDER BY {order}, doc_id LIMIT ? OFFSET ?"
        with closing(self.index.cache.connect()) as cache:
            hits = cache.execute(sql, (*values, limit, max(0, offset))).fetchall()
            selected = []
            for hit in hits:
                row = cache.execute(
                    "SELECT path,title,snippet,source_mtime FROM documents WHERE rowid=? AND root_id=?",
                    (hit["doc_id"], self.root.root_id),
                ).fetchone()
                if row is None:
                    raise ValueError("Inconsistent cache. Run refresh_markdown_root.")
                item = {
                    "root_id": self.root.root_id,
                    "relative_path": row["path"],
                    "path": self.root.document_uri(row["path"]),
                    "title": row["title"],
                    "snippet": row["snippet"],
                    "rank": round(float(hit["score"]), 4),
                    "modified_at": self._mtime_iso(row["source_mtime"]),
                }
                selected.append(item)
                if indexed_preview:
                    self.root.validate_relative_markdown_path(row["path"])
                    body = cache.execute(
                        "SELECT text FROM documents_fts WHERE rowid=?", (hit["doc_id"],)
                    ).fetchone()[0]
                    item["excerpt"] = self._excerpt(body or row["snippet"], query, excerpt_chars)
                    item["readable"] = None  # No filesystem probe in indexed previews.
                    del item["snippet"]
                    continue
                target = self.root.safe_document_path(item["relative_path"])
                try:
                    text = target.read_text(encoding="utf-8", errors="replace")
                    item["readable"] = True
                except OSError:
                    item["readable"] = False
                    text = item["snippet"]
                item["excerpt"] = self._excerpt(text, query, excerpt_chars)
                item["headings"] = [
                    dict(row)
                    for row in cache.execute(
                        "SELECT title,depth,line,slug FROM headings WHERE root_id=? AND path=? ORDER BY line LIMIT 12",
                        (self.root.root_id, item["relative_path"]),
                    )
                ]
                del item["snippet"]
        return {
            "query": query,
            "modified_from": modified_from,
            "modified_to": modified_to,
            "sort_by": sort_by,
            "results": selected,
        }

    @classmethod
    def _fts_query(cls, query: str) -> str:
        return " OR ".join(f'"{term}"' for term in dict.fromkeys(cls._terms(query)))

    def match_counts(self, query: str, root_id: str) -> dict[str, int]:
        """Compare roots using document counts, independent of the evidence sample."""
        self.root.require_root(root_id)
        terms = list(dict.fromkeys(self._terms(query)))
        if not terms:
            return {"match_count": 0, "all_terms_count": 0, "title_match_count": 0}
        self.index.ensure_fresh()
        conjunction = " AND ".join(f'"{term}"' for term in terms)
        with closing(self.index.cache.connect()) as cache:
            cache.execute("BEGIN")

            def count(expression: str) -> int:
                return cache.execute(
                    "SELECT count(*) FROM documents_fts WHERE documents_fts MATCH ?", (expression,)
                ).fetchone()[0]

            total = count(self._fts_query(query))
            return {
                "match_count": total,
                "all_terms_count": total if len(terms) == 1 else count(conjunction),
                "title_match_count": count(f"title : ({conjunction})"),
            }

    def count_matches(self, query: str, root_id: str) -> int:
        self.root.require_root(root_id)
        expression = self._fts_query(query)
        if not expression:
            return 0
        self.index.ensure_fresh()
        with closing(self.index.cache.connect()) as cache:
            return cache.execute(
                "SELECT count(*) FROM documents_fts WHERE documents_fts MATCH ?",
                (expression,),
            ).fetchone()[0]

    @staticmethod
    def _terms(value: str) -> list[str]:
        return [term for term in re.findall(r"[\w가-힣]{2,}", value.casefold()) if term]

    @staticmethod
    def _excerpt(text: str, query: str, limit: int) -> str:
        compact = re.sub(r"\s+", " ", text).strip()
        if len(compact) <= limit:
            return compact
        folded = compact.casefold()
        positions = [folded.find(term) for term in MarkdownSearch._terms(query)]
        start = max(0, min((position for position in positions if position >= 0), default=0) - limit // 4)
        end = min(len(compact), start + limit)
        return ("…" if start else "") + compact[start:end] + ("…" if end < len(compact) else "")

    @staticmethod
    def _parse_date(value: str | None, *, end: bool) -> datetime | None:
        if value is None:
            return None
        try:
            parsed = datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError as exc:
            raise ValueError("Dates must use YYYY-MM-DD.") from exc
        return parsed + timedelta(days=1, microseconds=-1) if end else parsed

    @staticmethod
    def _mtime_iso(value: float | int | None) -> str | None:
        if value is None:
            return None
        return (
            datetime.fromtimestamp(float(value) / 1000, timezone.utc)
            .replace(microsecond=0)
            .isoformat()
            .replace("+00:00", "Z")
        )


def bounded(value: int, default: int, minimum: int, maximum: int) -> int:
    try:
        return max(minimum, min(maximum, int(value)))
    except (TypeError, ValueError):
        return default
