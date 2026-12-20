import sqlite3
from contextlib import closing
from threading import Barrier
from unittest.mock import patch

import pytest
from workspace_factory import make_workspace

from markdown_source_graph_mcp.hub import WorkspaceHubService
from markdown_source_graph_mcp.routing import rank_roots, search_roots


@pytest.fixture
def hub(tmp_path):
    for name, count in [("a", 3), ("b", 100)]:
        root = tmp_path / name
        make_workspace(root)
        with closing(sqlite3.connect(root / ".mps/source-graph.sqlite")) as db:
            for i in range(count):
                key = str(i)
                db.execute("INSERT INTO documents(id,path,title,snippet,mtime_ms) VALUES (?,?,?,?,?)",
                           (key, key + ".md", "Guide", "", 0))
                db.execute("INSERT INTO search_index(document_id,text) VALUES (?,?)", (key, "routing"))
            db.commit()
    return WorkspaceHubService({"MARKDOWN_MCP_HUB_PATH": str(tmp_path),
                                "MARKDOWN_MCP_STATE_DIR": str(tmp_path / "state")})


@pytest.mark.parametrize("size", [1, 3, 5])
def test_root_order_independent_of_sample(hub, size):
    result = rank_roots(hub, "routing", size)
    assert not result["errors"]
    assert [(c["root_id"], c["match_count"]) for c in result["candidates"]] == [("b", 100), ("a", 3)]
    assert result["candidates"][0]["sample_match_count"] == size


def test_title_and_term_counts(service):
    assert service.match_counts("Alpha runtime MCP", "workspace") == {
        "match_count": 2, "all_terms_count": 0, "title_match_count": 0,
    }
    assert service.match_counts("Alpha Alpha", "workspace") == {
        "match_count": 1, "all_terms_count": 1, "title_match_count": 1,
    }
    assert rank_roots(service, "unmatched", 3)["candidates"][0]["match_count"] == 0


def test_parallel_search_keeps_order_and_partial_failures(hub):
    barrier = Barrier(2, timeout=5)
    original = hub.search_markdown

    def search(query, root, *args, **kwargs):
        if root != "missing":
            barrier.wait()
        return original(query, root, *args, **kwargs)

    with patch.object(hub, "search_markdown", side_effect=search):
        data = search_roots(hub, "runtime", ["b", "missing", "a", "b"], 1, 500, "relevance")
    assert [row["root_id"] for row in data["results"]] == ["b", "a"]
    assert [e["root_id"] for e in data["errors"]] == ["missing"]


def test_concentrated_evidence_can_outrank_a_large_root(hub):
    with patch.object(hub, "source_graph_status", side_effect=lambda root: {
        "supported": True, "source_documents": {"a": 31, "b": 4932}[root]
    }), patch.object(hub, "match_counts", side_effect=lambda query, root: {
        "title_match_count": 0, "all_terms_count": {"a": 5, "b": 29}[root],
        "match_count": {"a": 5, "b": 29}[root]
    }):
        ranked = rank_roots(hub, "routing", 1)
    assert [c["root_id"] for c in ranked["candidates"]] == ["a", "b"]
