from __future__ import annotations

from pathlib import Path
from markdown_source_graph_mcp.prompt_library import list_prompts
from markdown_source_graph_mcp.tool_catalog import tool_catalog


def test_prompt_library_groups_markdown_files(tmp_path: Path):
    prompt = tmp_path / "codex" / "install.md"
    prompt.parent.mkdir()
    prompt.write_text("# Codex Install\n\nDo the setup.\n", encoding="utf-8")
    items = list_prompts({"MARKDOWN_MCP_PROMPT_DIR": str(tmp_path)})
    assert items == [
        {
            "id": "codex/install.md",
            "category": "codex",
            "title": "Codex Install",
            "content": "# Codex Install\n\nDo the setup.\n",
        }
    ]


def test_tool_catalog_documents_every_mcp_tool():
    tools = tool_catalog()
    assert len(tools) == 9
    assert {item["name"] for item in tools} >= {
        "list_markdown_roots",
        "search_markdown",
        "search_all_markdown",
        "read_markdown",
        "search_markdown_relations",
    }
