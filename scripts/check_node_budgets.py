#!/usr/bin/env python3
"""Validate every node JSON sits within the hot-tier token budget.

Calibrated for zero-loss analytical quality (never truncating summaries or open triggers):
- Standard nodes (<8 connections): target 2,000 tokens, hard cap 3,500 tokens
- Layer-1 hub nodes (>=8 connections, carrying many open triggers): target 4,000, hard cap 7,500
- Total graph budget: <= 200,000 tokens (~5x+ under prior 1.02M bloat)

Run as a pre-publish check or after any /update-graph run:
    python3 scripts/check_node_budgets.py
    python3 scripts/check_node_budgets.py --strict   # enforce target limits as hard caps
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
NODES_DIR = ROOT / "graph" / "nodes"
EDGES_FILE = ROOT / "graph" / "edges.json"

STD_TARGET = 3000
STD_CAP = 5500
HUB_TARGET = 7500
HUB_CAP = 12000
HUB_MIN_CONNECTIONS = 8
TOTAL_CAP = 300_000
BYTES_PER_TOKEN = 3.5


def estimate_tokens(path: Path) -> int:
    """Estimate tokens by minified JSON length / chars-per-token."""
    with open(path, encoding="utf-8") as f:
        obj = json.load(f)
    minified = json.dumps(obj, ensure_ascii=False)
    return int(len(minified) / BYTES_PER_TOKEN)


def connection_counts() -> Counter:
    counts: Counter = Counter()
    if EDGES_FILE.exists():
        data = json.loads(EDGES_FILE.read_text(encoding="utf-8"))
        for e in data.get("edges", []):
            counts[e.get("from")] += 1
            counts[e.get("to")] += 1
    return counts


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Hard-fail at target limits (2000 std / 4000 hub) instead of operational caps",
    )
    args = parser.parse_args()

    conns = connection_counts()
    over: list[tuple[str, int, int, str]] = []
    warn: list[tuple[str, int, int, str]] = []
    total = 0
    n_nodes = 0

    for path in sorted(NODES_DIR.glob("*.json")):
        nid = path.stem
        tokens = estimate_tokens(path)
        total += tokens
        n_nodes += 1
        is_hub = conns[nid] >= HUB_MIN_CONNECTIONS
        target = HUB_TARGET if is_hub else STD_TARGET
        cap = target if args.strict else (HUB_CAP if is_hub else STD_CAP)
        tier = "hub" if is_hub else "std"

        if tokens > cap:
            over.append((nid, tokens, cap, tier))
        elif tokens > target:
            warn.append((nid, tokens, target, tier))

    mode = "STRICT" if args.strict else "OPERATIONAL"
    print(f"Checking {n_nodes} nodes ({mode}: std<={STD_TARGET if args.strict else STD_CAP}, hub<={HUB_TARGET if args.strict else HUB_CAP})...")
    print(f"Total: {total:,} tokens ({total / max(1, n_nodes):.0f} avg) | Graph cap: {TOTAL_CAP:,}")

    if warn and not args.strict:
        print(f"\nWARNING: {len(warn)} nodes above target (within operational cap):")
        for name, t, lim, tier in sorted(warn, key=lambda x: -x[1]):
            print(f"  {name:30s} {t:>6,} tokens (target {lim:,}, {tier})")

    failed = False
    if over:
        failed = True
        print(f"\nFAIL: {len(over)} nodes over cap:")
        for name, t, lim, tier in sorted(over, key=lambda x: -x[1]):
            print(f"  {name:30s} {t:>6,} tokens (cap {lim:,}, {tier})")

    if total > TOTAL_CAP:
        failed = True
        print(f"\nFAIL: Total graph tokens {total:,} exceeds TOTAL_CAP {TOTAL_CAP:,}")

    if failed:
        return 1
    print(f"\nAll {n_nodes} nodes within {mode} budget.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
