from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from unittest.mock import patch


def test_cache_detects_older_replacement_and_reuses_heading_index(service):
    service.ensure_fresh()
    old = service.source_path.stat().st_mtime - 60
    os.utime(service.source_path, (old, old))
    assert service.source_graph_status("workspace")["stale"]
    service.ensure_fresh()
    assert not service.source_graph_status("workspace")["stale"]
    with closing(service.cache.connect()) as conn:
        assert conn.execute("SELECT name FROM sqlite_master WHERE name='heading_lookup'").fetchone()


def test_health_reuses_source_inspection_until_index_changes(service):
    with patch.object(service.index, "source_connection", wraps=service.index.source_connection) as connect:
        assert service.source_graph_status("workspace")["source_documents"] == 2
        assert service.source_graph_status("workspace")["supported"]
        assert connect.call_count == 1
        with closing(sqlite3.connect(service.source_path)) as db:
            db.execute("DROP TABLE headings")
            db.commit()
        status = service.source_graph_status("workspace")
        assert not status["supported"] and status["source_error"]
        assert connect.call_count == 2


def test_legacy_cache_is_upgraded_without_reimport(service):
    service.ensure_fresh()
    with closing(sqlite3.connect(service.cache_path)) as conn:
        conn.execute("DROP INDEX heading_lookup")
        conn.execute("ALTER TABLE roots DROP COLUMN source_signature")
        conn.commit()
    with patch.object(service.index, "_refresh_locked", side_effect=AssertionError("unnecessary reimport")):
        assert service.count_matches("runtime", "workspace") == 1
        assert service.search_markdown("MCP")["results"][0]["title"] == "Beta"
        assert not service.source_graph_status("workspace")["stale"]


def test_ranking_and_date_filter_match_cache_rows(service):
    query = "runtime MCP"
    assert service.count_matches(query, "workspace") == 2
    hits = service.search_markdown(query, sort_by="recent")["results"]
    assert [h["title"] for h in hits] == ["Beta", "Alpha"]
    assert hits[0]["headings"][0]["slug"] == "beta"
    assert service.search_markdown(query, modified_from="2024-01-01")["results"] == []
    assert len(service.search_markdown(query, modified_to="2023-11-14")["results"]) == 2
