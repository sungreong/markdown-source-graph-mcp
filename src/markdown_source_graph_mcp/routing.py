"""Search independent roots concurrently, preserving discovery order on collection."""

import sqlite3
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from math import sqrt
from typing import Any

_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="markdown-root")


def _collect(roots: list[str], operation: Callable) -> tuple[list, list]:
    pending = {root: _POOL.submit(operation, root) for root in roots}
    values, errors = [], []
    for root, future in pending.items():
        try:
            values.append(future.result())
        except (OSError, ValueError, sqlite3.Error) as exc:
            errors.append({"root_id": root, "error": str(exc)})
    return values, errors


def search_roots(service: Any, query: str, root_ids: list[str] | None,
                 limit: int, excerpt_chars: int, sort_by: str) -> dict[str, Any]:
    selected = list(dict.fromkeys(root_ids or service.discover_root_ids()))

    def search(root: str) -> list:
        return service.search_markdown(
            query, root, limit, excerpt_chars, sort_by=sort_by
        )["results"]

    batches, errors = _collect(selected, search)
    results = [hit for batch in batches for hit in batch]
    return {
        "query": query, "roots_searched": selected, "result_count": len(results),
        "results": results, "errors": errors,
    }


def rank_roots(service: Any, query: str, sample_size: int) -> dict[str, Any]:
    def probe(root: str) -> dict:
        status = service.source_graph_status(root)
        if not status.get("supported"):
            raise ValueError(status.get("source_error") or status.get("error") or "Unsupported root.")
        counts = service.match_counts(query, root)
        hits = service.search_markdown(
            query, root, sample_size, 500, sort_by="relevance", indexed_preview=True
        )["results"] if counts["match_count"] else []
        return {
            "root_id": root,
            "description": status.get("description"),
            "public_path": status.get("public_path"),
            "source_documents": status.get("source_documents"),
            **counts,
            "sample_match_count": len(hits),
            "sample_matches": [
                {key: hit[key] for key in ("relative_path", "title", "excerpt", "rank")}
                for hit in hits
            ],
        }

    candidates, errors = _collect(service.discover_root_ids(), probe)

    def ranking(candidate: dict) -> tuple:
        # Normalize each count by the L2 norm of the root's document membership
        # vector. This balances evidence volume and concentration across roots.
        scale = sqrt(max(1, candidate["source_documents"] or 0))
        return (
            -candidate["title_match_count"] / scale,
            -candidate["all_terms_count"] / scale,
            -candidate["match_count"] / scale,
            candidate["root_id"],
        )

    candidates.sort(key=ranking)
    return {"query": query, "candidates": candidates, "errors": errors}
