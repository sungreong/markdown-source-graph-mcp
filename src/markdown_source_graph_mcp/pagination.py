"""Offset-based paging for a round-robin merge of independent FTS indexes."""

import sqlite3
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from typing import Any


# Host mount checks may block. Bound concurrency across all dashboard requests.
_COUNT_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="root-count")


def page_slots(counts: dict[str, int], start: int, size: int) -> list[tuple[str, int]]:
    """Skip complete rounds in logarithmic time, then emit (root, local offset)."""
    low, high = 0, max(counts.values(), default=0)
    while low < high:
        mid = (low + high + 1) // 2
        if sum(min(mid, count) for count in counts.values()) <= start:
            low = mid
        else:
            high = mid - 1
    skip = start - sum(min(low, count) for count in counts.values())
    slots = []
    for offset in range(low, max(counts.values(), default=0)):
        for root, count in counts.items():
            if count <= offset:
                continue
            if skip:
                skip -= 1
                continue
            slots.append((root, offset))
            if len(slots) == size:
                return slots
    return slots


def search_page(
    service: Any, query: str, root_id: str | None, page: int, page_size: int, sort_by: str = "relevance",
    *, indexed_preview: bool = False,
) -> dict[str, Any]:
    counts = {}
    errors = []
    roots = [root_id] if root_id else service.discover_root_ids()
    futures = {root: _COUNT_POOL.submit(service.count_matches, query, root) for root in roots}
    for root, future in futures.items():
        try:
            counts[root] = future.result()
        except (OSError, ValueError, sqlite3.Error) as exc:
            errors.append({"root_id": root, "error": str(exc)})

    total = sum(counts.values())
    pages = max(1, (total + page_size - 1) // page_size)
    page = max(1, min(page, pages))
    slots = page_slots(counts, (page - 1) * page_size, page_size)
    sizes = Counter(root for root, _ in slots)
    results = {}
    for root, offset in slots:
        size = sizes.pop(root, 0)
        if not size:
            continue
        try:
            batch = service.search_markdown(
                query, root, size, 700, sort_by=sort_by, offset=offset, indexed_preview=indexed_preview
            )
            for index, item in enumerate(batch["results"], offset):
                results[root, index] = item
        except (OSError, ValueError, sqlite3.Error) as exc:
            errors.append({"root_id": root, "error": str(exc)})
    return {
        "query": query,
        "root_id": root_id,
        "results": [results[slot] for slot in slots if slot in results],
        "errors": errors,
        "pagination": {"page": page, "page_size": page_size, "total": total, "pages": pages},
    }
