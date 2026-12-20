from __future__ import annotations

from contextlib import closing
from pathlib import Path
from markdown_source_graph_mcp.audit import AuditStore


def test_audit_store_records_parameters_without_document_content(tmp_path: Path):
    audit = AuditStore(
        {
            "MARKDOWN_MCP_AUDIT_ENABLED": "true",
            "MARKDOWN_MCP_AUDIT_MAX_ENTRIES": "100",
            "MARKDOWN_MCP_STATE_DIR": str(tmp_path),
        }
    )
    result = audit.call(
        "search_markdown",
        {"query": "career", "root_id": "career-signal", "limit": 2},
        lambda: {"results": [{"content": "must not be stored"}], "query": "career"},
    )
    assert result["results"][0]["content"] == "must not be stored"
    data = audit.dashboard_data()
    assert data["summary"]["total_calls"] == 1
    assert data["calls"][0]["params"]["root_id"] == "career-signal"
    assert data["calls"][0]["result"] == {"query": "career", "result_count": 1}
    assert data["pagination"] == {"page": 1, "page_size": 20, "total": 1, "pages": 1}
    assert data["tools"] == ["search_markdown"]
    assert audit.patterns_data()["patterns"][0]["uses"] == 1
    assert "must not be stored" not in audit.path.read_text(encoding="utf-8", errors="ignore")


def test_audit_store_paginates_and_filters(tmp_path: Path):
    audit = AuditStore(
        {
            "MARKDOWN_MCP_AUDIT_ENABLED": "true",
            "MARKDOWN_MCP_STATE_DIR": str(tmp_path),
        }
    )
    for index in range(7):
        audit.record("search_markdown", {"query": f"query-{index}"}, "success", 0.01, {}, None)
    second = audit.dashboard_data(page=2, page_size=5)
    assert second["pagination"] == {"page": 2, "page_size": 5, "total": 7, "pages": 2}
    assert len(second["calls"]) == 2
    assert audit.dashboard_data(query="query-6")["pagination"]["total"] == 1


def test_audit_literal_filters_status_and_retention(tmp_path):
    store = AuditStore({"MARKDOWN_MCP_STATE_DIR": str(tmp_path), "MARKDOWN_MCP_AUDIT_MAX_ENTRIES": "100"})
    with closing(store._connect()) as db:
        db.executemany(
            "INSERT INTO calls(called_at,tool,params_json,status,duration_ms,result_json) "
            "VALUES ('2026','test',?,'success',1,'{}')",
            [(f'{{"id":{i}}}',) for i in range(101)],
        )
        db.commit()
    store.record("read_markdown", {"query": "100%_!"}, "error", 0.01, {}, "failed")
    data = store.dashboard_data(status="error")
    assert data["summary"]["total_calls"] == 100
    assert data["pagination"]["total"] == 1
    assert store.dashboard_data(query="%")["pagination"]["total"] == 1
    assert store.patterns_data(query="%_!")["pagination"]["total"] == 1
    assert store.patterns_data(page=10**30)["pagination"]["page"] == 9


def test_disabled_audit_skips_storage(tmp_path):
    store = AuditStore({"MARKDOWN_MCP_STATE_DIR": str(tmp_path), "MARKDOWN_MCP_AUDIT_ENABLED": "false"})
    assert store.call("list_markdown_roots", {}, lambda: []) == []
    assert not store.path.exists()
    assert not store.dashboard_data()["enabled"]
    assert not store.patterns_data()["enabled"]
