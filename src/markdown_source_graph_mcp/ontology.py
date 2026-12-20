"""Build a typed graph from wiki front matter. Only the offline CLI writes JSON."""

import argparse
import json
import re
import sys
import time
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

import yaml

from .paths import MarkdownRoot

TARGETS = {"used_in": "Domain", "has_issue": "Issue", "related_to": "Expression"}
PREFIX = {"Domain": "domain-", "Issue": "issue-", "Expression": "expr-"}
MAX_HEADER = 32768


class NoOntology(ValueError):
    """A regular Markdown wiki without typed nodes."""


class HeaderLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        mapping = super().construct_mapping(node, deep)
        if len(mapping) != len(node.value):
            raise ValueError("Duplicate key in wiki metadata.")
        return mapping


def _metadata(path: Path, page: str) -> dict | None:
    with path.open("rb") as stream:
        if stream.readline(16).decode("utf-8-sig", errors="replace").strip() != "---":
            return None
        header = stream.read(MAX_HEADER).splitlines()
    try:
        end = header.index(b"---")
        data = yaml.load(b"\n".join(header[:end]), Loader=HeaderLoader)
    except (ValueError, yaml.YAMLError, RecursionError) as exc:
        raise ValueError(f"{page}: invalid YAML or missing closing --- within 32 KiB.") from exc
    if not isinstance(data, dict) or "ontology" not in data:
        return None
    meta = data["ontology"]
    if not isinstance(meta, dict) or set(meta) - {"id", "type", "label", "aliases", *TARGETS}:
        raise ValueError(f"{page}: invalid ontology fields.")
    kind, key, label = meta.get("type"), meta.get("id"), meta.get("label")
    if (not isinstance(kind, str) or kind not in PREFIX or not isinstance(key, str)
            or not re.fullmatch(PREFIX[kind] + r"[a-z0-9]+(?:-[a-z0-9]+)*", key)
            or not isinstance(label, str) or not label.strip()):
        raise ValueError(f"{page}: check ontology type, id prefix and label.")
    for field in ("aliases", *TARGETS):
        values = meta.get(field, [])
        if not isinstance(values, list) or not all(isinstance(v, str) and v.strip() for v in values):
            raise ValueError(f"{page}: {field} must contain a list of strings.")
        if len(values) != len(set(values)):
            raise ValueError(f"{page}: duplicate {field}.")
    return meta


def build_graph(root: MarkdownRoot) -> dict[str, Any]:
    base = root.path.resolve()
    wiki = (base / "wiki").resolve()
    if not wiki.is_relative_to(base) or not wiki.is_dir():
        raise ValueError("No wiki directory inside the selected root.")
    nodes, edges = {}, []
    for path in sorted(wiki.glob("*.md")):
        page = "wiki/" + path.name
        target = root.safe_document_path(page)
        if not target.is_file() or not target.is_relative_to(wiki):
            raise ValueError(f"Invalid wiki page: {page}")
        meta = _metadata(target, page)
        if meta is None:
            continue
        key = meta["id"]
        if key in nodes:
            raise ValueError(f"Duplicate ontology ID: {key}")
        nodes[key] = {
            "id": key, "type": meta["type"], "label": meta["label"],
            "aliases": meta.get("aliases", []), "page": page,
        }
        for relation in TARGETS:
            for dest in meta.get(relation, []):
                edges.append({"from": key, "relation": relation, "to": dest})
    if not nodes:
        raise NoOntology("No ontology metadata found in wiki/*.md.")
    seen = set()
    for edge in edges:
        start, rel, end = edge["from"], edge["relation"], edge["to"]
        if (start == end or nodes[start]["type"] != "Expression"
                or nodes.get(end, {}).get("type") != TARGETS[rel]):
            raise ValueError(f"Invalid ontology edge: {start} {rel} {end}")
        if rel == "related_to":
            pair = frozenset((start, end))
            if pair in seen:
                raise ValueError(f"Duplicate related_to: {start}, {end}")
            seen.add(pair)
    return {"schema_version": "1.0", "scope": "wiki/*.md with ontology metadata",
            "nodes": list(nodes.values()), "edges": edges}


def lookup(root: MarkdownRoot, query: str, relation: str | None = None,
           direction: str = "both", limit: int = 50) -> dict:
    needle = query.strip().casefold()
    if not needle or direction not in {"incoming", "outgoing", "both"}:
        raise ValueError("Provide a query and a valid direction.")
    if relation is not None and relation not in TARGETS:
        raise ValueError("Unknown relation.")
    graph = build_graph(root)
    nodes = {node["id"]: node for node in graph["nodes"]}
    matches = {key for key, n in nodes.items()
               if any(needle in value.casefold() for value in (key, n["label"], *n["aliases"]))}
    if needle in nodes:
        matches = {needle}
    results = []
    for edge in graph["edges"]:
        rel = edge["relation"]
        if relation and rel != relation:
            continue
        a, b = edge["from"], edge["to"]
        symmetric = rel == "related_to"
        if ((a in matches and (direction != "incoming" or symmetric))
                or (b in matches and (direction != "outgoing" or symmetric))):
            results.append({"from": nodes[a], "relation": rel, "to": nodes[b]})
    size = max(1, min(limit, 200))
    return {"root_id": root.root_id, "query": query, "direction": direction, "relation": relation,
            "matches": [nodes[k] for k in nodes if k in matches][:size], "match_count": len(matches),
            "results": results[:size], "total": len(results), "truncated": len(results) > size or len(matches) > size}


def export(root: MarkdownRoot, check: bool) -> None:
    graph = build_graph(root)
    payload = json.dumps(graph, ensure_ascii=False, indent=2) + "\n"
    folder = (root.path / "ontology").resolve()
    if not folder.is_relative_to(root.path.resolve()):
        raise ValueError("Invalid ontology directory.")
    dest = folder / "graph.json"
    if dest.is_symlink():
        raise ValueError("Expected a regular graph.json.")
    if check:
        if not dest.is_file() or dest.read_text(encoding="utf-8") != payload:
            raise ValueError("graph.json is stale. Run markdown-ontology without --check.")
    else:
        folder.mkdir(exist_ok=True)
        with NamedTemporaryFile(dir=folder, delete=False) as stream:
            temp = Path(stream.name)
            stream.write(payload.encode("utf-8"))
        try:
            temp.replace(dest)
        finally:
            temp.unlink(missing_ok=True)
    print(f"{len(graph['nodes'])} nodes, {len(graph['edges'])} edges")


def watch(root: MarkdownRoot) -> None:
    """Publish only complete, validated snapshots as the local wiki changes."""
    last = None
    while True:
        try:
            wiki = (root.path / "wiki").resolve()
            if not wiki.is_relative_to(root.path.resolve()) or not wiki.is_dir():
                raise ValueError("No wiki directory inside the selected root.")
            state = []
            for page in sorted(wiki.glob("*.md")):
                info = root.safe_document_path("wiki/" + page.name).stat()
                state.append((page.name, info.st_mtime_ns, info.st_size, info.st_ino))
            if state != last:
                export(root, False)
                last = state
        except (OSError, ValueError) as exc:
            message = str(exc)
            if last != message:
                print(message, file=sys.stderr)
            last = message
        time.sleep(2)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--watch", action="store_true")
    args = parser.parse_args()
    try:
        root = MarkdownRoot("workspace", args.root, None)
        if args.watch:
            watch(root)
        else:
            export(root, args.check)
    except KeyboardInterrupt:
        return
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
