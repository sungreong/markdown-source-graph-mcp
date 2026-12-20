from __future__ import annotations

import sqlite3
from contextlib import closing
from unittest.mock import patch
import pytest
from markdown_source_graph_mcp.pagination import page_slots, search_page


@pytest.mark.parametrize("counts", [{"a": 1, "b": 11, "c": 4}, {}, {"a": 0, "b": 6}, {"a": 101, "b": 203}])
def test_pagination_matches_round_robin(counts):
    expected = [
        (root, index)
        for index in range(max(counts.values(), default=0))
        for root, count in counts.items()
        if index < count
    ]
    for start in range(len(expected) + 2):
        assert page_slots(counts, start, 7) == expected[start:start + 7]


def test_latest_across_all_matches_and_deep_pages(service):
    with closing(sqlite3.connect(service.source_path)) as db:
        db.executemany(
            "INSERT INTO documents(id,path,title,snippet,mtime_ms) VALUES (?,?,?,?,?)",
            [(str(i), f"{i:04}.md", "guide guide", "guide", i) for i in range(510)]
            + [("last", "latest.md", "guide", "other " * 50, 999)],
        )
        db.commit()
    with patch("markdown_source_graph_mcp.paths.MarkdownRoot.safe_document_path", wraps=service.root.safe_document_path) as read:
        page = search_page(service, "guide", None, 1, 10, "recent")
        assert read.call_count == 10
        assert page["results"][0]["relative_path"] == "latest.md"
        assert not page["results"][0]["readable"]
        last = search_page(service, "guide", None, 999, 10, "recent")
        assert read.call_count == 11
        assert last["pagination"] == {"page": 52, "page_size": 10, "total": 511, "pages": 52}
        assert last["results"][0]["relative_path"] == "0000.md"


def test_index_preview_uses_cached_text_without_opening_markdown(service):
    service.ensure_fresh()
    with patch("markdown_source_graph_mcp.paths.MarkdownRoot.safe_document_path", side_effect=AssertionError("unexpected file I/O")):
        page = search_page(service, "runtime", None, 1, 10, indexed_preview=True)
        assert not page["errors"]
        assert page["pagination"]["total"] == 1
        hit = page["results"][0]
        assert hit["relative_path"] == "docs/alpha.md"
        assert "runtime notes" in hit["excerpt"]
        assert hit["readable"] is None
    assert service.search_markdown("runtime")["results"][0]["readable"]
