from __future__ import annotations

import pytest
from markdown_source_graph_mcp.dashboard import dashboard_html


def test_dashboard_contains_health_monitoring_ui():
    html = dashboard_html()
    assert "Markdown Knowledge Hub" in html
    assert "./healthz" in html
    assert "검색 가능한 문서" in html
    assert "지식 검색" in html
    assert "질문 패턴" in html
    assert "바로 쓰는 프롬프트" in html
    assert "MCP 도구 안내" in html


def test_dashboard_assets_are_embedded():
    html = dashboard_html()
    assert "function renderResults" in html and ".network" in html
    assert "/* dashboard." not in html
    assert "<script src=" not in html and "stylesheet" not in html


@pytest.mark.anyio
@pytest.mark.parametrize("anyio_backend", ["asyncio"])
async def test_http_routes_and_failed_scope(service, tmp_path, monkeypatch, anyio_backend):
    from httpx import ASGITransport, AsyncClient

    from markdown_source_graph_mcp.server import create_server

    monkeypatch.setenv("MARKDOWN_MCP_STATE_DIR", str(tmp_path / "audit"))
    monkeypatch.setenv("MARKDOWN_MCP_AUDIT_ENABLED", "true")
    app = create_server(service).streamable_http_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1:8811") as client:
        assert (await client.get("/healthz")).status_code == 200
        assert "Markdown Knowledge Hub" in (await client.get("/dashboard")).text
        assert (await client.get("/api/search?q=runtime&sort_by=bad")).status_code == 400
        response = await client.get("/api/search?q=runtime&sort_by=recent&page=7")
        assert response.json()["pagination"]["page"] == 1
        assert response.json()["results"][0]["readable"]
        scoped = (await client.get("/api/search?q=runtime&root_id=missing")).json()
        assert scoped["errors"] and not scoped["results"]
        failures = (await client.get("/api/activity?status=error")).json()
        assert failures["pagination"]["total"] == 1
        assert failures["calls"][0]["params"]["root_id"] == "missing"
        assert "Agent runtime notes" not in (await client.get("/api/activity")).text
        assert (await client.get("/api/patterns")).json()["pagination"]["total"] == 2
        service.source_path.unlink()
        response = await client.get("/healthz")
        assert response.status_code == 503
        assert response.json()["error"] and response.json()["action"]


@pytest.mark.anyio
@pytest.mark.parametrize("anyio_backend", ["asyncio"])
async def test_wiki_api(service, monkeypatch, anyio_backend):
    from httpx import ASGITransport, AsyncClient
    from markdown_source_graph_mcp.server import create_server

    monkeypatch.setenv("MARKDOWN_MCP_AUDIT_ENABLED", "false")
    app = create_server(service).streamable_http_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1:8811") as client:
        assert (await client.get("/api/wiki")).json() == {"graphs": [], "errors": []}
        folder = service.root.path / "wiki"
        folder.mkdir()
        page = folder / "entry.md"
        page.write_text("# Plain wiki")
        assert (await client.get("/api/wiki")).json() == {"graphs": [], "errors": []}
        page.write_text("---\nontology: {id: expr-demo, type: Expression, label: Demo}\n---\nprivate text")
        response = await client.get("/api/wiki")
        assert response.json()["graphs"][0]["nodes"][0]["id"] == "expr-demo"
        assert "private text" not in response.text
        page.write_text("---\nontology: {}\n---")
        assert (await client.get("/api/wiki")).json()["errors"] == ["workspace"]
