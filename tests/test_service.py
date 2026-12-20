from __future__ import annotations

from pathlib import Path
import pytest
from markdown_source_graph_mcp.service import MarkdownSourceGraphService
from workspace_factory import make_workspace


def test_refresh_search_read_and_links(service: MarkdownSourceGraphService):
    refreshed = service.refresh_root("workspace")
    assert refreshed["indexed_documents"] == 2
    result = service.search_markdown("runtime")
    assert result["results"][0]["relative_path"] == "docs/alpha.md"
    assert result["results"][0]["path"] == "C:\\notes\\docs\\alpha.md"
    assert service.read_markdown("workspace", "docs/alpha.md")["content"].startswith("# Alpha")
    links = service.get_markdown_links("workspace", "docs/beta.md")
    assert links["incoming"][0]["relative_path"] == "docs/alpha.md"


def test_legacy_markdown_pattern_studio_kind_is_supported(tmp_path: Path):
    root = tmp_path / "legacy"
    make_workspace(root, "markdown-pattern-studio.source-graph")
    service = MarkdownSourceGraphService(
        {"MARKDOWN_MCP_ROOT_PATH": str(root), "MARKDOWN_MCP_STATE_DIR": str(tmp_path / "state")}
    )
    assert service.refresh_root("workspace")["source_kind"] == "markdown-pattern-studio.source-graph"


def test_path_traversal_is_rejected(service: MarkdownSourceGraphService):
    with pytest.raises(ValueError, match="relative Markdown path"):
        service.read_markdown("workspace", "../secret.md")


def test_skip_invalid_search_before_import(service):
    with pytest.raises(ValueError):
        service.search_markdown(" ")
    assert service.search_markdown("!!!")["results"] == []
    assert not service.cache_path.exists()


def test_streamed_line_range_and_totals(service):
    (service.root.path / "docs/alpha.md").write_bytes(b"a\r\nb\rc\n\nlast")
    result = service.read_markdown("workspace", "docs/alpha.md", 2, 3)
    assert result["total_lines"] == 5
    assert result["content"] == "b\nc\n"
    assert service.read_markdown("workspace", "docs/alpha.md", 10)["content"] == ""
