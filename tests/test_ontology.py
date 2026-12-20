import json

import pytest
import yaml

from markdown_source_graph_mcp.ontology import build_graph, export
from markdown_source_graph_mcp.server import create_server
from markdown_source_graph_mcp.tool_catalog import tool_catalog


def write_node(root, key, kind="Expression", **fields):
    page = root.path / "wiki" / (key + ".md")
    meta = {"id": key, "type": kind, "label": key, **fields}
    page.write_text("---\n" + yaml.safe_dump({"ontology": meta}) + "---\n# Example", encoding="utf-8")
    return page


@pytest.fixture
def wiki(service):
    root = service.root
    (root.path / "wiki").mkdir()
    write_node(root, "issue-style", "Issue", label="번역투")
    write_node(root, "domain-tech", "Domain")
    write_node(root, "expr-first", aliases=["enable"], has_issue=["issue-style"],
               used_in=["domain-tech"], related_to=["expr-second"])
    write_node(root, "expr-second")
    return service


def test_live_graph_and_offline_snapshot(wiki):
    root = wiki.root
    export(root, False)
    export(root, True)
    file = root.path / "ontology/graph.json"
    before = file.read_bytes()
    assert len(json.loads(before)["edges"]) == 3
    write_node(root, "expr-second", has_issue=["issue-style"])
    data = wiki.search_markdown_relations("workspace", "번역투", "has_issue", "incoming", 1)
    assert data["total"] == 2 and data["truncated"] and len(data["results"]) == 1
    assert file.read_bytes() == before
    with pytest.raises(ValueError, match="stale"):
        export(root, True)


def test_query_direction_alias_and_scope(wiki):
    query = wiki.search_markdown_relations
    assert query("workspace", "ENABLE", "used_in")["results"][0]["to"]["id"] == "domain-tech"
    assert query("workspace", "expr-second", "related_to", "outgoing")["total"] == 1
    assert query("workspace", "issue-style", "has_issue", "outgoing")["total"] == 0
    assert query("workspace", "absent")["matches"] == []
    with pytest.raises(ValueError):
        query("other", "enable")


@pytest.mark.parametrize("fields", [
    {"has_issue": ["issue-missing"]}, {"used_in": ["issue-style"]},
    {"related_to": ["expr-first"]}, {"related_to": ["expr-second"]},
    {"used_in": ["domain-tech", "domain-tech"]}, {"aliases": "wrong"},
])
def test_invalid_relationships(wiki, fields):
    write_node(wiki.root, "expr-second", **fields)
    with pytest.raises(ValueError):
        build_graph(wiki.root)


def test_duplicate_id(wiki):
    folder = wiki.root.path / "wiki"
    (folder / "copy.md").write_bytes((folder / "expr-first.md").read_bytes())
    with pytest.raises(ValueError, match="Duplicate ontology ID"):
        build_graph(wiki.root)


def test_missing_wiki(service):
    with pytest.raises(ValueError, match="wiki"):
        service.search_markdown_relations("workspace", "enable")


@pytest.mark.anyio
@pytest.mark.parametrize("anyio_backend", ["asyncio"])
async def test_mcp_contract(wiki, monkeypatch, anyio_backend):
    monkeypatch.setenv("MARKDOWN_MCP_AUDIT_ENABLED", "false")
    server = create_server(wiki)
    assert {t.name for t in await server.list_tools()} == {t["name"] for t in tool_catalog()}
    _, data = await server.call_tool("search_markdown_relations",
                                     {"root_id": "workspace", "query": "enable", "relation": "has_issue"})
    assert data["results"][0]["to"]["label"] == "번역투"


def test_watch_updates_only_on_change(wiki, monkeypatch):
    from markdown_source_graph_mcp.ontology import watch

    root = wiki.root
    checks = []

    def tick(_):
        file = root.path / "ontology/graph.json"
        checks.append(len(json.loads(file.read_bytes())["edges"]))
        if len(checks) == 1:
            write_node(root, "expr-second", used_in=["domain-tech"])
        elif len(checks) == 2:
            write_node(root, "expr-second", used_in=["domain-invalid"])
        else:
            raise KeyboardInterrupt

    monkeypatch.setattr("markdown_source_graph_mcp.ontology.time.sleep", tick)
    with pytest.raises(KeyboardInterrupt):
        watch(root)
    assert checks == [3, 4, 4]
