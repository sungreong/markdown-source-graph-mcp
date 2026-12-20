from __future__ import annotations

import argparse
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse

from .audit import AuditStore
from .dashboard import dashboard_html
from .hub import create_service
from .pagination import search_page
from .routing import rank_roots, search_roots
from .prompt_library import list_prompts
from .tool_catalog import tool_catalog


READ_ONLY = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)


def service_health(service: Any) -> tuple[dict[str, Any], int]:
    if hasattr(service, "health"):
        return service.health()
    status = service.source_graph_status(service.root.root_id)
    healthy = bool(status["mps_index_present"] and status["supported"] and not status["source_error"])
    payload = {"status": "ok" if healthy else "error", "mode": "single", "root": status}
    if not healthy:
        payload["error"] = (
            status["source_error"]
            or "A supported .mps/source-graph.sqlite was not found in the mounted workspace."
        )
        payload["action"] = "Check MARKDOWN_MOUNT_SOURCE, then initialize Source Graph with Agent Docs."
    return payload, 200 if healthy else 503


def create_server(
    service: Any | None = None,
    host: str = "127.0.0.1",
    port: int = 8811,
) -> FastMCP:
    service = service or create_service()
    audit = AuditStore()
    mcp = FastMCP(
        "markdown-source-graph",
        instructions=(
            "Search and read the local Markdown workspace indexed by Agent Docs for Markdown. "
            "Call list_markdown_roots first when multiple roots are available. Select a root from "
            "its id, description, and public path when the question clearly matches one workspace; "
            "use search_all_markdown when it is ambiguous or spans workspaces. Use search_markdown "
            "before read_markdown and get_markdown_links when link context matters. "
            "For typed wiki relationships use search_markdown_relations. The server is "
            "read-only and never edits Markdown files."
        ),
        host=host,
        port=port,
        json_response=True,
    )

    @mcp.tool(annotations=READ_ONLY)
    async def search_markdown(
        query: str,
        root_id: str | None = None,
        limit: int = 10,
        excerpt_chars: int = 1200,
        modified_from: str | None = None,
        modified_to: str | None = None,
        sort_by: Literal["recent", "relevance"] = "relevance",
    ) -> dict[str, Any]:
        """Search the MPS index; date filters use YYYY-MM-DD."""
        params = {
            "query": query,
            "root_id": root_id,
            "limit": limit,
            "excerpt_chars": excerpt_chars,
            "modified_from": modified_from,
            "modified_to": modified_to,
            "sort_by": sort_by,
        }
        return await run_in_threadpool(
            audit.call,
            "search_markdown",
            params,
            lambda: service.search_markdown(
                query, root_id, limit, excerpt_chars, modified_from, modified_to, sort_by
            ),
        )

    @mcp.tool(annotations=READ_ONLY)
    async def search_all_markdown(
        query: str,
        root_ids: list[str] | None = None,
        limit_per_root: int = 5,
        excerpt_chars: int = 800,
        sort_by: Literal["recent", "relevance"] = "relevance",
    ) -> dict[str, Any]:
        """Search every root, or a selected set, when a question may span workspaces."""
        return await run_in_threadpool(
            audit.call,
            "search_all_markdown",
            {
                "query": query,
                "root_ids": root_ids,
                "limit_per_root": limit_per_root,
                "excerpt_chars": excerpt_chars,
                "sort_by": sort_by,
            },
            lambda: search_roots(service, query, root_ids, limit_per_root, excerpt_chars, sort_by),
        )

    @mcp.tool(annotations=READ_ONLY)
    async def find_relevant_markdown_roots(
        query: str,
        sample_results_per_root: int = 3,
    ) -> dict[str, Any]:
        """Probe every root and return evidence for choosing the best workspace."""
        return await run_in_threadpool(
            audit.call,
            "find_relevant_markdown_roots",
            {"query": query, "sample_results_per_root": sample_results_per_root},
            lambda: rank_roots(service, query, sample_results_per_root),
        )

    @mcp.tool(annotations=READ_ONLY)
    async def read_markdown(
        root_id: str,
        relative_path: str,
        start_line: int = 1,
        max_lines: int = 120,
    ) -> dict[str, Any]:
        """Read a bounded line range from a Markdown search result."""
        return await run_in_threadpool(
            audit.call,
            "read_markdown",
            {
                "root_id": root_id,
                "relative_path": relative_path,
                "start_line": start_line,
                "max_lines": max_lines,
            },
            lambda: service.read_markdown(root_id, relative_path, start_line, max_lines),
        )

    @mcp.tool(annotations=READ_ONLY)
    async def get_markdown_links(
        root_id: str,
        relative_path: str,
        direction: Literal["outgoing", "incoming", "both"] = "both",
        limit: int = 50,
    ) -> dict[str, Any]:
        """Return outgoing links and backlinks recorded in the Source Graph."""
        return await run_in_threadpool(
            audit.call,
            "get_markdown_links",
            {"root_id": root_id, "relative_path": relative_path, "direction": direction, "limit": limit},
            lambda: service.get_markdown_links(root_id, relative_path, direction, limit),
        )

    @mcp.tool(annotations=READ_ONLY)
    async def search_markdown_relations(
        root_id: str,
        query: str,
        relation: Literal["used_in", "has_issue", "related_to"] | None = None,
        direction: Literal["incoming", "outgoing", "both"] = "both",
        limit: int = 50,
    ) -> dict[str, Any]:
        """Find one-hop wiki relations by node ID, label or alias. related_to is symmetric.
        Use incoming for expressions matching a domain or issue. Read endpoint pages for context.
        Requires wiki/*.md with ontology front matter in the selected root.
        """
        params = dict(root_id=root_id, query=query, relation=relation, direction=direction, limit=limit)
        return await run_in_threadpool(
            audit.call, "search_markdown_relations", params, lambda: service.search_markdown_relations(**params)
        )

    @mcp.tool(annotations=READ_ONLY)
    async def list_markdown_roots() -> list[dict[str, Any]]:
        """List mounted roots, descriptions, document counts, and Source Graph freshness."""
        return await run_in_threadpool(audit.call, "list_markdown_roots", {}, service.root_statuses)

    @mcp.tool(annotations=READ_ONLY)
    async def get_source_graph_status(root_id: str = "workspace") -> dict[str, Any]:
        """Show Source Graph compatibility, document count, and cache freshness."""
        return await run_in_threadpool(
            audit.call,
            "get_source_graph_status", {"root_id": root_id}, lambda: service.source_graph_status(root_id)
        )

    @mcp.tool(annotations=READ_ONLY)
    async def refresh_markdown_root(root_id: str = "workspace") -> dict[str, Any]:
        """Re-import the current MPS index into the MCP search cache."""
        return await run_in_threadpool(
            audit.call, "refresh_markdown_root", {"root_id": root_id}, lambda: service.refresh_root(root_id)
        )

    @mcp.custom_route("/healthz", methods=["GET"], include_in_schema=False)
    async def healthz(_: Request) -> JSONResponse:
        payload, status_code = await run_in_threadpool(service_health, service)
        return JSONResponse(payload, status_code=status_code, headers={"Cache-Control": "no-store"})

    @mcp.custom_route("/", methods=["GET"], include_in_schema=False)
    @mcp.custom_route("/dashboard", methods=["GET"], include_in_schema=False)
    async def dashboard(_: Request) -> HTMLResponse:
        return HTMLResponse(
            await run_in_threadpool(dashboard_html),
            headers={
                "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": (
                    "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                    "connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'"
                ),
            },
        )

    @mcp.custom_route("/api/activity", methods=["GET"], include_in_schema=False)
    async def activity(request: Request) -> JSONResponse:
        try:
            page = int(request.query_params.get("page", "1"))
            page_size = int(request.query_params.get("page_size", request.query_params.get("limit", "20")))
        except ValueError:
            page, page_size = 1, 20
        tool = request.query_params.get("tool") or None
        query = request.query_params.get("q") or None
        return JSONResponse(
            await run_in_threadpool(
                audit.dashboard_data, page, page_size, tool, query, request.query_params.get("status")
            ),
            headers={"Cache-Control": "no-store"},
        )

    @mcp.custom_route("/api/patterns", methods=["GET"], include_in_schema=False)
    async def patterns(request: Request) -> JSONResponse:
        try:
            page = int(request.query_params.get("page", "1"))
            page_size = int(request.query_params.get("page_size", "12"))
        except ValueError:
            page, page_size = 1, 12
        return JSONResponse(
            await run_in_threadpool(audit.patterns_data, page, page_size, request.query_params.get("q") or None),
            headers={"Cache-Control": "no-store"},
        )

    @mcp.custom_route("/api/prompts", methods=["GET"], include_in_schema=False)
    async def prompts(_: Request) -> JSONResponse:
        items = await run_in_threadpool(list_prompts)
        return JSONResponse({"prompts": items}, headers={"Cache-Control": "no-store"})

    @mcp.custom_route("/api/tools", methods=["GET"], include_in_schema=False)
    async def tools(_: Request) -> JSONResponse:
        return JSONResponse({"tools": tool_catalog()}, headers={"Cache-Control": "no-store"})

    @mcp.custom_route("/api/wiki", methods=["GET"], include_in_schema=False)
    async def dashboard_wiki(_: Request) -> JSONResponse:
        def collect() -> dict:
            graphs, errors = [], []
            for root_id in service.discover_root_ids():
                try:
                    graph = service.wiki_graph(root_id)
                    if graph:
                        graphs.append({"root_id": root_id, **graph})
                except (OSError, ValueError):
                    errors.append(root_id)
            return {"graphs": graphs, "errors": errors}

        return JSONResponse(await run_in_threadpool(collect), headers={"Cache-Control": "no-store"})

    @mcp.custom_route("/api/search", methods=["GET"], include_in_schema=False)
    async def dashboard_search(request: Request) -> JSONResponse:
        query = (request.query_params.get("q") or "").strip()
        root_id = request.query_params.get("root_id") or None
        try:
            page = max(1, int(request.query_params.get("page", "1")))
            page_size = max(5, min(20, int(request.query_params.get("page_size", "10"))))
        except ValueError:
            page, page_size = 1, 10
        if not query:
            return JSONResponse({"error": "검색어를 입력하세요."}, status_code=400)

        sort_by = request.query_params.get("sort_by", "relevance")
        if sort_by not in {"recent", "relevance"}:
            return JSONResponse({"error": "지원하지 않는 정렬 방식입니다."}, status_code=400)
        indexed_preview = request.query_params.get("preview") == "index"
        payload = await run_in_threadpool(
            audit.call,
            "dashboard_search",
            {"query": query, "root_id": root_id, "page": page, "page_size": page_size, "sort_by": sort_by},
            lambda: search_page(
                service, query, root_id, page, page_size, sort_by, indexed_preview=indexed_preview
            ),
        )
        return JSONResponse(payload, headers={"Cache-Control": "no-store"})

    return mcp


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Agent Docs Source Graph MCP server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8811)
    args = parser.parse_args(argv)
    create_server(host=args.host, port=args.port).run(transport="streamable-http")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
