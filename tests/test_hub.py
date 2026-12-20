from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from unittest.mock import patch
from pathlib import Path
import pytest
from markdown_source_graph_mcp.hub import ConfiguredRootsService, WorkspaceHubService
from markdown_source_graph_mcp.pagination import search_page
from workspace_factory import make_workspace


def test_hub_discovers_and_switches_workspaces(tmp_path: Path):
    hub = tmp_path / "hub"
    make_workspace(hub / "team" / "wiki")
    service = WorkspaceHubService(
        {
            "MARKDOWN_MCP_HUB_PATH": str(hub),
            "MARKDOWN_MCP_HUB_PUBLIC_PATH": "C:\\knowledge",
            "MARKDOWN_MCP_STATE_DIR": str(tmp_path / "state"),
            "MARKDOWN_MCP_DISCOVERY_MAX_DEPTH": "3",
        }
    )
    assert service.discover_root_ids() == ["team/wiki"]
    assert service.search_markdown("runtime", root_id="team/wiki")["results"][0]["path"].startswith(
        "C:\\knowledge\\team\\wiki"
    )
    payload, status_code = service.health()
    assert status_code == 200
    assert payload["root_count"] == 1
    with pytest.raises(ValueError, match="relative workspace path"):
        service.source_graph_status("../outside")


def test_hub_health_fails_when_no_index_exists(tmp_path: Path):
    hub = tmp_path / "empty"
    hub.mkdir()
    service = WorkspaceHubService({"MARKDOWN_MCP_HUB_PATH": str(hub)})
    payload, status_code = service.health()
    assert status_code == 503
    assert "No supported" in payload["error"]


def test_configured_roots_select_and_describe_separate_mounts(tmp_path: Path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    make_workspace(first)
    make_workspace(second)
    roots_json = (
        f'['
        f'{{"id":"monitoring","path":"{first.as_posix()}","description":"operations"}},'
        f'{{"id":"career","path":"{second.as_posix()}","description":"job research"}}'
        f']'
    )
    service = ConfiguredRootsService(
        {
            "MARKDOWN_MCP_ROOTS_JSON": roots_json,
            "MARKDOWN_MCP_STATE_DIR": str(tmp_path / "state"),
        }
    )
    assert service.discover_root_ids() == ["career", "monitoring"]
    statuses = service.root_statuses()
    assert {item["description"] for item in statuses} == {"operations", "job research"}
    assert service.search_markdown("runtime", root_id="monitoring")["results"][0]["root_id"] == "monitoring"
    assert service.search_markdown("MCP", root_id="career")["results"][0]["root_id"] == "career"
    payload, status_code = service.health()
    assert status_code == 200
    assert payload["root_count"] == 2
    with pytest.raises(ValueError, match="Unknown Markdown root"):
        service.source_graph_status("other")


def test_hub_single_import_and_workspace_named_workspace(tmp_path):
    make_workspace(tmp_path / "workspace")
    hub = WorkspaceHubService({
        "MARKDOWN_MCP_HUB_PATH": str(tmp_path),
        "MARKDOWN_MCP_STATE_DIR": str(tmp_path / "state"),
    })
    svc = hub._service("workspace")
    with patch.object(svc.index, "_refresh_locked", wraps=svc.index._refresh_locked) as refresh:
        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = [pool.submit(hub.search_markdown, "runtime", "workspace") for _ in range(3)]
            assert all(f.result()["results"] for f in futures)
        assert refresh.call_count == 1
    for invalid in [".", "/workspace", "not-discovered", "workspace/.."]:
        with pytest.raises(ValueError):
            hub.read_markdown(invalid, "docs/alpha.md")


def test_schema_errors_partial_results_and_health(tmp_path):
    make_workspace(tmp_path / "a")
    make_workspace(tmp_path / "b")
    hub = WorkspaceHubService({
        "MARKDOWN_MCP_HUB_PATH": str(tmp_path),
        "MARKDOWN_MCP_STATE_DIR": str(tmp_path / "state"),
    })
    for name in ["a", "b"]:
        with closing(sqlite3.connect(tmp_path / name / ".mps/source-graph.sqlite")) as conn:
            conn.execute("DROP TABLE search_blobs")
            conn.commit()
        payload, code = hub.health()
        if name == "a":
            assert code == 200 and payload["status"] == "degraded"
            page = search_page(hub, "runtime", None, 1, 10)
            assert page["results"][0]["root_id"] == "b"
            assert page["errors"][0]["root_id"] == "a"
        else:
            assert code == 503 and payload["error"] and payload["action"]
