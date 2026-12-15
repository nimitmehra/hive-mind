#!/usr/bin/env python3
"""
Rebuild viewer.html by re-embedding graph data from graph/ directory.
Run after updating any node, edge, or meta file.

Usage:
    python3 scripts/rebuild-viewer.py
"""
from __future__ import annotations

import glob
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
NODE_DIR = ROOT / "graph" / "nodes"
EDGES_FILE = ROOT / "graph" / "edges.json"
META_FILE = ROOT / "graph" / "meta.json"
VIEWER_FILE = ROOT / "viewer.html"
README_FILE = ROOT / "README.md"
BRIEFS_DIR = ROOT / "briefs"


def main() -> int:
    # Load nodes
    nodes: dict[str, dict] = {}
    for fp in sorted(NODE_DIR.glob("*.json")):
        with open(fp, encoding="utf-8") as f:
            node = json.load(f)
        nodes[node["id"]] = node

    # Load edges and meta
    with open(EDGES_FILE, encoding="utf-8") as f:
        edges = json.load(f)
    with open(META_FILE, encoding="utf-8") as f:
        meta = json.load(f)

    # Guard: warn/filter any dangling edges so viewer never throws in Cytoscape
    valid_edges = []
    dangling = []
    for e in edges.get("edges", []):
        if e.get("from") in nodes and e.get("to") in nodes:
            valid_edges.append(e)
        else:
            dangling.append(f"{e.get('from')} -> {e.get('to')}")
    if dangling:
        print(f"WARNING: skipped {len(dangling)} dangling edge(s): {', '.join(dangling[:5])}", file=sys.stderr)
    edges_payload = dict(edges)
    edges_payload["edges"] = valid_edges

    # Compact JSON cuts viewer.html download size dramatically (~3-5x smaller)
    data_json = json.dumps(
        {"nodes": nodes, "edges": edges_payload, "meta": meta},
        ensure_ascii=False,
        separators=(",", ":"),
    )

    html = VIEWER_FILE.read_text(encoding="utf-8")

    # Update timestamp comment if present
    html = re.sub(
        r"// Last updated: .*",
        f"// Last updated: {meta.get('last_updated', '')}",
        html,
        count=1,
    )

    # Replace the data block between markers
    pattern = r"const GRAPH_DATA = \{[\s\S]*?\};\s*\n\s*// ={3,} END GRAPH DATA"
    replacement = f"const GRAPH_DATA = {data_json};\n\n// ============ END GRAPH DATA"
    html_new, n_subs = re.subn(pattern, lambda m: replacement, html, count=1)

    if n_subs == 0:
        print("ERROR: GRAPH_DATA pattern not matched in viewer.html.", file=sys.stderr)
        return 1

    VIEWER_FILE.write_text(html_new, encoding="utf-8")
    size_kb = VIEWER_FILE.stat().st_size / 1024
    print(f"viewer.html updated: {len(nodes)} nodes, {len(valid_edges)} edges, {size_kb:.1f} KB")

    # --- Auto-update README.md Numbers table ---
    if README_FILE.exists():
        update_readme_stats(nodes, valid_edges, meta)

    return 0


def update_readme_stats(nodes: dict[str, dict], valid_edges: list[dict], meta: dict) -> None:
    readme = README_FILE.read_text(encoding="utf-8")

    type_counts: dict[str, int] = {}
    open_triggers = 0
    for node in nodes.values():
        t = node.get("type", "other")
        type_counts[t] = type_counts.get(t, 0) + 1
        for tp in node.get("active_triggers", []):
            if tp.get("status") in ("watching", "active"):
                open_triggers += 1

    plural = {
        "country": "countries",
        "institution": "institutions",
        "commodity": "commodities",
        "sector": "sectors",
        "index": "indices",
        "person": "persons",
        "company": "companies",
        "trade_route": "trade routes",
    }
    type_parts = [
        f"{cnt} {plural.get(k, k)}"
        for k, cnt in sorted(type_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    brief_files = sorted(
        f.name for f in BRIEFS_DIR.glob("*.md") if not f.name.endswith("-verification.md")
    )
    verif_files = sorted(BRIEFS_DIR.glob("*-verification.md"))
    brief_dates = sorted({name[:10] for name in brief_files if len(name) >= 10})
    first_date = brief_dates[0] if brief_dates else "?"
    last_date = brief_dates[-1] if brief_dates else meta.get("last_updated", "?")

    try:
        commits = subprocess.run(
            ["git", "-C", str(ROOT), "rev-list", "--count", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.strip()
    except Exception:
        commits = "?"

    new_numbers_block = "\n".join(
        [
            "## Numbers",
            "",
            f"As of {meta.get('last_updated', last_date)} (last run {last_date}):",
            "",
            "| | |",
            "|---|---|",
            f"| Nodes | {len(nodes)}: {', '.join(type_parts)} |",
            f"| Weighted edges | {len(valid_edges)} (in `graph/edges.json`) |",
            f"| Open trigger points | {open_triggers} watching/active across all nodes |",
            f"| Brief files | {len(brief_files)} (morning, evening and special editions) on {len(brief_dates)} dates, {first_date} to {last_date} |",
            f"| Verification reports | {len(verif_files)} |",
            "| Market assets tracked | 62+ (yfinance + US Treasury par yields + FRED HY OAS) |",
            f"| Commits | {commits} |",
        ]
    )

    updated, n = re.subn(
        r"## Numbers\n[\s\S]*?(?=\n## )",
        lambda m: new_numbers_block + "\n",
        readme,
        count=1,
    )
    if n > 0:
        README_FILE.write_text(updated, encoding="utf-8")
        print(f"README.md updated: {len(nodes)} nodes, {len(valid_edges)} edges, {open_triggers} open triggers, {len(brief_files)} briefs")
    else:
        print("WARN: README.md '## Numbers' section not matched — skipped README stats update.")


if __name__ == "__main__":
    sys.exit(main())
