from __future__ import annotations

from pathlib import Path
import pytest
from markdown_source_graph_mcp.service import MarkdownSourceGraphService
from workspace_factory import make_workspace


@pytest.fixture
def service(tmp_path: Path) -> MarkdownSourceGraphService:
    root = tmp_path / "workspace"
    make_workspace(root)
    return MarkdownSourceGraphService(
        {
            "MARKDOWN_MCP_ROOT_ID": "workspace",
            "MARKDOWN_MCP_ROOT_PATH": str(root),
            "MARKDOWN_MCP_PUBLIC_PATH": "C:\\notes",
            "MARKDOWN_MCP_STATE_DIR": str(tmp_path / "state"),
        }
    )
