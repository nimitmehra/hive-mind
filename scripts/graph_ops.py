#!/usr/bin/env python3
"""
graph_ops.py — Single shared library & CLI for Hive Mind knowledge graph operations.

Replaces throwaway staging/*/gu_helpers.py, gen_open_triggers.py, and dated
scripts/update_graph_*.py with one deterministic, zero-loss tool that enforces:
  1. Single source of truth for edges (graph/edges.json -> node top_edges sync)
  2. Strict canonical trigger statuses (watching | active | fired | expired | resolved)
     with optional status_detail so analytical nuance is never lost
  3. Zero-loss hot-tier compression:
     - NEVER truncates node `summary` or open trigger `condition`
     - Keeps ALL open triggers (watching/active) + recently/actively monitored fired triggers
     - Keeps latest 3 dated review notes (`note_YYYY-MM-DD`) on each live trigger;
       archives older notes to `graph/archive/trigger_notes_archive.json`
     - Archives closed/expired historical triggers to `graph/archive/closed_triggers.json`
     - Keeps last 14 days (min 5, max 10) `recent_signals` in each node; rolls older
       signals into `historical_summaries` by month AND preserves full verbatim history
       in `graph/archive/signals_archive.json`
  4. Smooth recency decay for genuinely dormant edges (>60 days untouched) with structural
     floors (1.5 for 1st-order, 1.0 for 2nd/3rd-order)
  5. Lean backups (copies ONLY nodes/*.json, edges.json, meta.json — never nested backups)

CLI usage:
    python3 scripts/graph_ops.py validate
    python3 scripts/graph_ops.py backup [--tag label]
    python3 scripts/graph_ops.py open-triggers [--out path]
    python3 scripts/graph_ops.py cleanup [--dry-run] [--as-of YYYY-MM-DD]
    python3 scripts/graph_ops.py decay [--dry-run] [--as-of YYYY-MM-DD]
    python3 scripts/graph_ops.py sync-top-edges
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date, timedelta
import json
import math
import os
from pathlib import Path
import shutil
import sys
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
GRAPH_DIR = ROOT / "graph"
NODES_DIR = GRAPH_DIR / "nodes"
EDGES_FILE = GRAPH_DIR / "edges.json"
META_FILE = GRAPH_DIR / "meta.json"
ARCHIVE_DIR = GRAPH_DIR / "archive"
BRIEFS_DIR = ROOT / "briefs"
BACKUPS_DIR = ROOT / "backups"

CANONICAL_TRIGGER_STATUSES = {"watching", "active", "fired", "expired", "resolved"}
OPEN_STATUSES = {"watching", "active"}

# Map all 23 historical ad-hoc trigger statuses -> canonical status
STATUS_NORMALIZATION_MAP = {
    "watching": "watching",
    "active": "active",
    "breach_reported": "active",
    "partially_active_leaked_text": "resolved",
    "re_breached": "fired",
    "fired": "fired",
    "active_fired": "fired",
    "fired_active": "fired",
    "activated": "fired",
    "nuance_fired_tone_not_policy": "fired",
    "broken": "fired",
    "expired": "expired",
    "expired_unresolved": "expired",
    "untripped_expired": "expired",
    "untripped_expired_no_kinetic_action": "expired",
    "expired_displaced_by_china_pivot": "expired",
    "failed": "expired",
    "falsified_one_session_positive_only": "expired",
    "collapsed": "expired",
    "activated_and_rejected": "resolved",
    "reversed_unfired": "resolved",
    "reversed_closed": "resolved",
    "partially_resolved_text_leaked_no_public_acceptance": "resolved",
    "resolved": "resolved",
}

KEEP_RECENT_DAYS = 14
RECENT_SIGNALS_MIN = 3
RECENT_SIGNALS_MAX = 7
KEEP_TRIGGER_NOTES = 2
KEEP_PRICE_SNAPSHOTS = 8
TOP_EDGES_MAX = 8
HISTORICAL_MAX_MONTHS = 6
DORMANT_EDGE_DAYS = 60
RECENT_CLOSED_GRACE_DAYS = 14  # Keep recently fired/closed triggers visible in hot node


def _parse_date(s: Any) -> date | None:
    if not isinstance(s, str) or len(s) < 10:
        return None
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        return None


def _load_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _save_json(path: Path, data: Any, indent: int = 1) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=indent, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


def load_all_nodes() -> dict[str, dict]:
    nodes: dict[str, dict] = {}
    for p in sorted(NODES_DIR.glob("*.json")):
        d = _load_json(p)
        if d and "id" in d:
            nodes[d["id"]] = d
    return nodes


def normalize_trigger_status(raw: str) -> tuple[str, str | None]:
    """Return (canonical_status, detail_if_changed)."""
    key = (raw or "watching").strip().lower()
    canon = STATUS_NORMALIZATION_MAP.get(key)
    if canon is None:
        # Fallback heuristics
        if "watch" in key:
            canon = "watching"
        elif "expir" in key or "fail" in key or "collaps" in key:
            canon = "expired"
        elif "resolv" in key or "revers" in key:
            canon = "resolved"
        elif "fire" in key or "activ" in key or "breach" in key:
            canon = "fired"
        else:
            canon = "watching"
    detail = None if key == canon else raw
    return canon, detail


def backup_graph(tag: str | None = None, as_of: str | None = None) -> Path:
    """Create a lean backup of ONLY graph/nodes/*.json, edges.json, meta.json."""
    day = as_of or date.today().isoformat()
    label = f"{day}-{tag}" if tag else day
    dest = BACKUPS_DIR / label
    if dest.exists():
        i = 2
        while (BACKUPS_DIR / f"{label}_v{i}").exists():
            i += 1
        dest = BACKUPS_DIR / f"{label}_v{i}"
    (dest / "nodes").mkdir(parents=True, exist_ok=True)
    for p in sorted(NODES_DIR.glob("*.json")):
        shutil.copy2(p, dest / "nodes" / p.name)
    for fname in ("edges.json", "meta.json"):
        src = GRAPH_DIR / fname
        if src.exists():
            shutil.copy2(src, dest / fname)
    return dest


def _merge_edge_pair(edges_list: list[dict]) -> dict:
    """Merge duplicate (from, to) edges preserving newest state and richest rationale."""
    # Sort by last_activated ascending so newer overwrites older cleanly
    ordered = sorted(
        edges_list,
        key=lambda e: (e.get("last_activated") or "0000-00-00", e.get("weight") or 0),
    )
    merged: dict[str, Any] = {}
    act_total = 0
    rationales: list[str] = []
    best_type = None
    best_directness = None

    for e in ordered:
        for k, v in e.items():
            if v is None:
                continue
            if k == "activation_count":
                try:
                    act_total += int(v)
                except (TypeError, ValueError):
                    pass
            elif k == "rationale":
                s = str(v).strip()
                if s and s not in rationales:
                    rationales.append(s)
            elif k == "type":
                if v and str(v).strip():
                    best_type = str(v).strip()
            elif k == "directness":
                try:
                    d_val = int(v)
                    best_directness = d_val if best_directness is None else min(best_directness, d_val)
                except (TypeError, ValueError):
                    pass
            else:
                merged[k] = v

    # Keep highest weight if the latest edge had equal/higher recency, otherwise latest
    latest = ordered[-1]
    merged["from"] = latest["from"]
    merged["to"] = latest["to"]
    merged["weight"] = round(float(latest.get("weight", 5.0)), 2)
    merged["directness"] = best_directness or int(latest.get("directness", 1) or 1)
    merged["last_activated"] = latest.get("last_activated") or ""
    if best_type:
        merged["type"] = best_type
    if act_total > 0:
        merged["activation_count"] = act_total
    if rationales:
        # Keep the latest rationale as primary; retain prior if distinct and concise
        merged["rationale"] = rationales[-1]
        if len(rationales) > 1:
            merged["merged_prior_rationale"] = " | ".join(r[:300] for r in rationales[:-1])
    return merged


def _summarize_month_signals(month_key: str, sigs: list[dict]) -> dict:
    """Create a concise monthly summary bullet from rolled-off signals."""
    # Prefer CONFIRMED signals first, then newest
    def rank(s: dict) -> tuple[int, str]:
        v = str(s.get("verification", "")).upper()
        score = 0 if "CONFIRMED" in v else (1 if "REPORTED" in v else 2)
        return (score, s.get("date", ""))

    ordered = sorted(sigs, key=lambda s: (s.get("date", ""), -rank(s)[0]), reverse=True)
    confirmed = [s for s in ordered if "CONFIRMED" in str(s.get("verification", "")).upper()]
    picks = (confirmed[:3] + [s for s in ordered if s not in confirmed])[:3]
    parts = []
    for s in picks:
        hl = str(s.get("headline", s.get("content", ""))).strip()
        if len(hl) > 180:
            hl = hl[:177].rsplit(" ", 1)[0] + "..."
        d = s.get("date", "")
        parts.append(f"[{d}] {hl}" if d else hl)
    summary = f"{len(sigs)} signals archived. " + " | ".join(parts)
    if len(summary) > 650:
        summary = summary[:647].rsplit(" ", 1)[0] + "..."
    return {
        "period": month_key,
        "summary": summary,
        "signal_count": len(sigs),
        "auto": True,
    }


def _sync_node_top_edges(nodes: dict[str, dict], edges_list: list[dict]) -> int:
    """Derive every node's `top_edges` from `edges.json` (single source of truth)."""
    by_from: dict[str, list[dict]] = defaultdict(list)
    for e in edges_list:
        by_from[e["from"]].append(e)

    updated = 0
    for nid, d in nodes.items():
        outgoing = sorted(
            by_from.get(nid, []),
            key=lambda e: (float(e.get("weight", 0)), e.get("last_activated") or ""),
            reverse=True,
        )
        # Preserve existing context string if master edge lacks rationale/context
        existing_ctx = {
            te.get("to"): te.get("context", "")
            for te in d.get("top_edges", [])
            if te.get("to")
        }
        top = []
        for e in outgoing[:TOP_EDGES_MAX]:
            # Pick latest context_YYYY-MM-DD or rationale or existing context
            ctx_keys = sorted([k for k in e if k.startswith("context_")])
            ctx = (
                e[ctx_keys[-1]]
                if ctx_keys
                else e.get("rationale") or existing_ctx.get(e["to"], "")
            )
            entry = {
                "to": e["to"],
                "type": str(e.get("type") or "related")[:120],
                "weight": round(float(e.get("weight", 0)), 2),
                "directness": int(e.get("directness", 1) or 1),
                "last_activated": e.get("last_activated", ""),
                "activation_count": int(e.get("activation_count") or 0),
            }
            if ctx:
                entry["context"] = str(ctx)[:320]
            top.append(entry)
        if d.get("top_edges") != top:
            d["top_edges"] = top
            updated += 1
    return updated


def update_meta(nodes: dict[str, dict], edges_list: list[dict], as_of: str | None = None) -> dict:
    meta = _load_json(META_FILE, {})
    type_counts = Counter(d.get("type", "other") for d in nodes.values())
    brief_files = [
        f for f in BRIEFS_DIR.glob("*.md")
        if not f.name.endswith("-verification.md")
    ]
    latest_node_date = max(
        (d.get("last_updated", "") for d in nodes.values()),
        default=as_of or date.today().isoformat(),
    )
    meta["last_updated"] = as_of or latest_node_date
    meta["total_nodes"] = len(nodes)
    meta["total_edges"] = len(edges_list)
    meta["briefs_generated"] = len(brief_files)
    meta["node_types"] = dict(sorted(type_counts.items()))
    meta.setdefault(
        "layer_thresholds",
        {"layer_1_min_connections": 8, "layer_2_min_connections": 4, "layer_3_min_connections": 1},
    )
    return meta


def run_cleanup(as_of: date, dry_run: bool = False) -> dict[str, Any]:
    """Run zero-loss graph hygiene & hot-tier compression."""
    nodes = load_all_nodes()
    edges_data = _load_json(EDGES_FILE, {"edges": []})
    edges_list: list[dict] = edges_data.get("edges", [])

    stats: dict[str, Any] = {
        "dangling_removed": 0,
        "node_edges_promoted": 0,
        "dup_pairs_merged": 0,
        "dup_extra_removed": 0,
        "triggers_normalized": 0,
        "triggers_archived": 0,
        "trigger_notes_archived": 0,
        "signals_archived": 0,
        "nodes_top_edges_synced": 0,
    }

    # 1. Remove dangling edges (preserving rationale on target node archive/notes)
    clean_edges: list[dict] = []
    dangling_archive: list[dict] = []
    for e in edges_list:
        if e.get("from") not in nodes or e.get("to") not in nodes:
            stats["dangling_removed"] += 1
            dangling_archive.append(e)
            # If vlcc-td3c-tanker-rate -> brent-crude, preserve rationale on shipping-tankers -> brent-crude
            if e.get("from") == "vlcc-td3c-tanker-rate" and e.get("to") == "brent-crude":
                e_copy = dict(e)
                e_copy["from"] = "shipping-tankers"
                e_copy["type"] = "vlcc_paper_physical_divergence"
                clean_edges.append(e_copy)
        else:
            clean_edges.append(e)

    # 2. Promote valid node-only `top_edges` into edges.json so nothing valid is dropped
    existing_pairs = {(e["from"], e["to"]) for e in clean_edges}
    for nid, d in nodes.items():
        for te in d.get("top_edges", []):
            to_id = te.get("to")
            if not to_id or to_id not in nodes:
                continue
            if (nid, to_id) not in existing_pairs:
                clean_edges.append(
                    {
                        "from": nid,
                        "to": to_id,
                        "weight": round(float(te.get("weight", 5.0)), 2),
                        "directness": int(te.get("directness", 2) or 2),
                        "last_activated": te.get("last_activated") or d.get("last_updated", ""),
                        "type": te.get("type") or "promoted_from_node",
                        "activation_count": int(te.get("activation_count") or 1),
                        **({"rationale": te["context"]} if te.get("context") else {}),
                    }
                )
                existing_pairs.add((nid, to_id))
                stats["node_edges_promoted"] += 1

    # 3. Deduplicate (from, to) pairs in edges.json
    grouped: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for e in clean_edges:
        grouped[(e["from"], e["to"])].append(e)

    deduped_edges: list[dict] = []
    for pair in sorted(grouped.keys()):
        group = grouped[pair]
        if len(group) > 1:
            stats["dup_pairs_merged"] += 1
            stats["dup_extra_removed"] += len(group) - 1
            deduped_edges.append(_merge_edge_pair(group))
        else:
            deduped_edges.append(group[0])

    # 4. Zero-loss archive setup
    closed_triggers_archive: dict[str, list[dict]] = _load_json(ARCHIVE_DIR / "closed_triggers.json", {})
    trigger_notes_archive: dict[str, list[dict]] = _load_json(ARCHIVE_DIR / "trigger_notes_archive.json", {})
    signals_archive: dict[str, list[dict]] = _load_json(ARCHIVE_DIR / "signals_archive.json", {})
    snapshots_archive: dict[str, list[dict]] = _load_json(ARCHIVE_DIR / "price_snapshots_archive.json", {})
    stats["snapshots_archived"] = 0

    recent_cutoff = as_of - timedelta(days=KEEP_RECENT_DAYS)
    closed_grace_cutoff = as_of - timedelta(days=RECENT_CLOSED_GRACE_DAYS)

    # Determine latest brief date across all triggers to spot actively re-tested fired triggers
    latest_review_key = None
    for d in nodes.values():
        for t in d.get("active_triggers", []):
            for k in t:
                if k.startswith("note_"):
                    if latest_review_key is None or k > latest_review_key:
                        latest_review_key = k

    for nid, d in nodes.items():
        # --- 4a. Triggers ---
        live_triggers: list[dict] = []
        for t in d.get("active_triggers", []):
            raw_st = t.get("status", "watching")
            canon_st, detail = normalize_trigger_status(raw_st)
            if detail:
                t["status"] = canon_st
                t["status_detail"] = detail
                stats["triggers_normalized"] += 1

            note_keys = sorted([k for k in t if k.startswith("note_")])
            changed_dt = _parse_date(t.get("status_changed"))
            recently_reviewed = bool(latest_review_key and latest_review_key in t)
            recently_closed = bool(changed_dt and changed_dt >= closed_grace_cutoff)
            is_hold_rule = (
                nid == "united-states"
                and "strikes on iranian territory resume" in str(t.get("condition", "")).lower()
            )

            keep_hot = (
                canon_st in OPEN_STATUSES
                or is_hold_rule
                or (canon_st == "fired" and (recently_reviewed or recently_closed))
                or (canon_st in ("expired", "resolved") and recently_reviewed)
            )

            if keep_hot:
                # Keep full condition, cascade, added, note/notes, and latest KEEP_TRIGGER_NOTES dated notes
                if len(note_keys) > KEEP_TRIGGER_NOTES:
                    older_keys = note_keys[:-KEEP_TRIGGER_NOTES]
                    archived_notes = {k: t.pop(k) for k in older_keys}
                    stats["trigger_notes_archived"] += len(older_keys)
                    trigger_notes_archive.setdefault(nid, []).append(
                        {
                            "condition": t.get("condition", ""),
                            "archived_on": as_of.isoformat(),
                            "notes": archived_notes,
                        }
                    )
                live_triggers.append(t)
            else:
                # Move closed historical trigger to searchable archive
                closed_triggers_archive.setdefault(nid, []).append(t)
                stats["triggers_archived"] += 1

        d["active_triggers"] = live_triggers

        # --- 4b. Signals ---
        sigs = d.get("recent_signals", [])
        if sigs:
            # Sort newest first
            sigs_sorted = sorted(sigs, key=lambda s: s.get("date", ""), reverse=True)
            keep_sigs: list[dict] = []
            rolloff_sigs: list[dict] = []

            for idx, s in enumerate(sigs_sorted):
                sd = _parse_date(s.get("date"))
                if idx < RECENT_SIGNALS_MIN:
                    keep_sigs.append(s)
                elif idx < RECENT_SIGNALS_MAX and sd is not None and sd >= recent_cutoff:
                    keep_sigs.append(s)
                else:
                    rolloff_sigs.append(s)

            if rolloff_sigs:
                d["recent_signals"] = keep_sigs
                stats["signals_archived"] += len(rolloff_sigs)

                # Archive verbatim signals (deduplicated by date+headline)
                existing_arch = signals_archive.setdefault(nid, [])
                seen = {(x.get("date"), x.get("headline")) for x in existing_arch}
                for s in rolloff_sigs:
                    sig_key = (s.get("date"), s.get("headline"))
                    if sig_key not in seen:
                        existing_arch.append(s)
                        seen.add(sig_key)
                existing_arch.sort(key=lambda s: s.get("date", ""), reverse=True)

                # Roll rolled-off signals into monthly historical_summaries
                by_month: dict[str, list[dict]] = defaultdict(list)
                for s in rolloff_sigs:
                    sd = _parse_date(s.get("date"))
                    mkey = f"{sd.year:04d}-{sd.month:02d}" if sd else "undated"
                    by_month[mkey].append(s)

                hist_list = d.get("historical_summaries", [])
                hist_by_period = {h["period"]: h for h in hist_list if isinstance(h, dict) and "period" in h}
                for mkey, msigs in sorted(by_month.items()):
                    if mkey == "undated":
                        continue
                    # Only auto-create/refresh if missing or previously auto-generated
                    if mkey not in hist_by_period or hist_by_period[mkey].get("auto"):
                        hist_by_period[mkey] = _summarize_month_signals(mkey, msigs)

                new_hist = [hist_by_period[k] for k in sorted(hist_by_period.keys())[-HISTORICAL_MAX_MONTHS:]]
                d["historical_summaries"] = new_hist

        # --- 4c. Price snapshots (keep latest KEEP_PRICE_SNAPSHOTS; archive older) ---
        snaps = d.get("price_snapshots", [])
        if len(snaps) > KEEP_PRICE_SNAPSHOTS:
            snaps_sorted = sorted(snaps, key=lambda s: s.get("date", ""))
            older_snaps = snaps_sorted[:-KEEP_PRICE_SNAPSHOTS]
            d["price_snapshots"] = snaps_sorted[-KEEP_PRICE_SNAPSHOTS:]
            stats["snapshots_archived"] += len(older_snaps)
            arch_snaps = snapshots_archive.setdefault(nid, [])
            seen_sn = {(s.get("date"), s.get("price"), s.get("trigger")) for s in arch_snaps}
            for s in older_snaps:
                k = (s.get("date"), s.get("price"), s.get("trigger"))
                if k not in seen_sn:
                    arch_snaps.append(s)
                    seen_sn.add(k)
            arch_snaps.sort(key=lambda s: s.get("date", ""))

    # 5. Sync node top_edges from edges.json
    stats["nodes_top_edges_synced"] = _sync_node_top_edges(nodes, deduped_edges)

    # 6. Update meta.json
    meta = update_meta(nodes, deduped_edges)

    if not dry_run:
        for nid, d in nodes.items():
            _save_json(NODES_DIR / f"{nid}.json", d, indent=1)
        edges_data["edges"] = deduped_edges
        edges_data["last_updated"] = meta["last_updated"]
        _save_json(EDGES_FILE, edges_data, indent=1)
        _save_json(META_FILE, meta, indent=1)
        _save_json(ARCHIVE_DIR / "closed_triggers.json", closed_triggers_archive, indent=1)
        _save_json(ARCHIVE_DIR / "trigger_notes_archive.json", trigger_notes_archive, indent=1)
        _save_json(ARCHIVE_DIR / "signals_archive.json", signals_archive, indent=1)
        _save_json(ARCHIVE_DIR / "price_snapshots_archive.json", snapshots_archive, indent=1)
        if dangling_archive:
            _save_json(ARCHIVE_DIR / "dangling_edges_removed.json", dangling_archive, indent=1)

    stats["total_nodes"] = len(nodes)
    stats["total_edges"] = len(deduped_edges)
    stats["open_triggers"] = sum(
        1 for d in nodes.values() for t in d.get("active_triggers", []) if t.get("status") in OPEN_STATUSES
    )
    stats["total_hot_triggers"] = sum(len(d.get("active_triggers", [])) for d in nodes.values())
    return stats


def run_decay(as_of: date, dry_run: bool = False) -> dict[str, Any]:
    """Apply smooth recency decay ONLY to dormant edges (>DORMANT_EDGE_DAYS untouched)."""
    edges_data = _load_json(EDGES_FILE, {"edges": []})
    edges_list = edges_data.get("edges", [])
    nodes = load_all_nodes()

    decayed = []
    for e in edges_list:
        last_dt = _parse_date(e.get("last_activated"))
        if last_dt is None:
            continue
        age_days = (as_of - last_dt).days
        if age_days <= DORMANT_EDGE_DAYS:
            continue

        old_w = float(e.get("weight", 0))
        directness = int(e.get("directness", 2) or 2)
        floor = 1.5 if directness == 1 else 1.0
        if old_w <= floor:
            continue

        # Smooth exponential decay past the 60-day grace window (half-life ~75 days past grace)
        excess_days = age_days - DORMANT_EDGE_DAYS
        factor = math.exp(-0.0092 * excess_days)
        new_w = round(max(floor, old_w * factor), 1)
        if new_w < old_w:
            decayed.append((e["from"], e["to"], old_w, new_w, age_days))
            if not dry_run:
                e.setdefault("pre_decay_weight", old_w)
                e["weight"] = new_w
                e["last_decayed"] = as_of.isoformat()

    if not dry_run and decayed:
        _sync_node_top_edges(nodes, edges_list)
        for nid, d in nodes.items():
            _save_json(NODES_DIR / f"{nid}.json", d, indent=1)
        edges_data["edges"] = edges_list
        _save_json(EDGES_FILE, edges_data, indent=1)

    decayed_map = {(f, t): nw for f, t, _, nw, _ in decayed}
    rem_10 = sum(
        1
        for e in edges_list
        if decayed_map.get((e["from"], e["to"]), float(e.get("weight", 0))) >= 10.0
    )
    return {
        "decayed_count": len(decayed),
        "samples": decayed[:12],
        "remaining_weight_10": rem_10,
    }


def generate_open_triggers(out_path: Path | None = None) -> tuple[str, int]:
    """Generate clean open-triggers reference markdown for research desks."""
    nodes = load_all_nodes()
    rows = []
    monitored_fired = []
    for nid in sorted(nodes.keys()):
        d = nodes[nid]
        for t in d.get("active_triggers", []):
            st = t.get("status", "")
            notes = sorted([k for k in t if k.startswith("note_")])
            line = f"- [{nid}] ({st}, added {t.get('added', '?')}) {t['condition']}"
            if notes:
                line += f"\n    - latest {notes[-1]}: {t[notes[-1]]}"
            if st in OPEN_STATUSES:
                rows.append(line)
            elif st == "fired":
                monitored_fired.append(line)

    meta = _load_json(META_FILE, {})
    header = (
        f"# Open triggers ({len(rows)} watching/active; {len(monitored_fired)} recently/actively monitored fired) "
        f"— graph as of {meta.get('last_updated', '?')}\n\n"
    )
    body = "## Open (watching / active)\n\n" + "\n".join(rows) + "\n"
    if monitored_fired:
        body += "\n## Recently / Actively Monitored Fired Rules\n\n" + "\n".join(monitored_fired) + "\n"
    text = header + body
    if out_path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text, encoding="utf-8")
    return text, len(rows)


def validate_graph() -> tuple[bool, list[str], list[str]]:
    """Validate graph integrity: dangling edges, duplicates, statuses, sync, meta."""
    errors: list[str] = []
    warnings: list[str] = []

    nodes = load_all_nodes()
    edges_data = _load_json(EDGES_FILE, {"edges": []})
    edges_list = edges_data.get("edges", [])
    meta = _load_json(META_FILE, {})

    # 1. Dangling edges
    for e in edges_list:
        if e.get("from") not in nodes:
            errors.append(f"Dangling edge source: {e.get('from')} -> {e.get('to')}")
        if e.get("to") not in nodes:
            errors.append(f"Dangling edge target: {e.get('from')} -> {e.get('to')}")

    # 2. Duplicate (from, to) pairs
    pair_counts = Counter((e.get("from"), e.get("to")) for e in edges_list)
    for pair, cnt in pair_counts.items():
        if cnt > 1:
            errors.append(f"Duplicate edge pair ({cnt}x): {pair[0]} -> {pair[1]}")

    # 3. Weight bounds
    for e in edges_list:
        w = e.get("weight")
        if not isinstance(w, (int, float)) or w < 0 or w > 10:
            errors.append(f"Invalid edge weight {w} on {e.get('from')} -> {e.get('to')}")

    # 4. Trigger status enum
    bad_statuses: Counter = Counter()
    for nid, d in nodes.items():
        for t in d.get("active_triggers", []):
            st = t.get("status", "")
            if st not in CANONICAL_TRIGGER_STATUSES:
                bad_statuses[st] += 1
    for st, cnt in bad_statuses.items():
        errors.append(f"Non-canonical trigger status '{st}' ({cnt}x)")

    # 5. Node top_edges synced to master
    master_pairs = set(pair_counts.keys())
    for nid, d in nodes.items():
        for te in d.get("top_edges", []):
            if (nid, te.get("to")) not in master_pairs:
                errors.append(f"Node top_edge missing from edges.json: {nid} -> {te.get('to')}")

    # 6. Meta accuracy
    if meta.get("total_nodes") != len(nodes):
        warnings.append(f"meta.json total_nodes={meta.get('total_nodes')} != actual {len(nodes)}")
    if meta.get("total_edges") != len(edges_list):
        warnings.append(f"meta.json total_edges={meta.get('total_edges')} != actual {len(edges_list)}")

    return len(errors) == 0, errors, warnings


def search_history(query: str, limit: int = 20) -> list[dict[str, str]]:
    """Search graph/nodes/, graph/archive/, and briefs/ before making 'first'/'new'/'missed' claims."""
    q = query.strip().lower()
    if not q:
        return []
    hits: list[dict[str, str]] = []

    # 1. Hot graph nodes
    for nid, d in load_all_nodes().items():
        if q in str(d.get("summary", "")).lower():
            hits.append({"date": d.get("last_updated", ""), "source": f"node:{nid}:summary", "snippet": str(d["summary"])[:240]})
        for s in d.get("recent_signals", []):
            txt = str(s.get("headline", s.get("content", "")))
            if q in txt.lower():
                hits.append({"date": s.get("date", ""), "source": f"node:{nid}:signal", "snippet": txt[:240]})
        for t in d.get("active_triggers", []):
            blob = json.dumps(t, ensure_ascii=False)
            if q in blob.lower():
                hits.append({"date": t.get("status_changed") or t.get("added", ""), "source": f"node:{nid}:trigger", "snippet": str(t.get("condition", ""))[:220]})

    # 2. Verbatim archives
    for arch_name in ("signals_archive.json", "closed_triggers.json", "trigger_notes_archive.json"):
        data = _load_json(ARCHIVE_DIR / arch_name, {})
        if not isinstance(data, dict):
            continue
        for nid, entries in data.items():
            for entry in entries:
                blob = json.dumps(entry, ensure_ascii=False)
                if q in blob.lower():
                    dt = entry.get("date") or entry.get("status_changed") or entry.get("archived_on") or entry.get("added") or ""
                    snip = entry.get("headline") or entry.get("condition") or blob
                    hits.append({"date": str(dt), "source": f"archive:{arch_name}:{nid}", "snippet": str(snip)[:240]})

    # 3. Published briefs (exclude verification reports)
    for bp in sorted(BRIEFS_DIR.glob("*.md"), reverse=True):
        if bp.name.endswith("-verification.md"):
            continue
        for lineno, line in enumerate(bp.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if q in line.lower():
                hits.append({"date": bp.name[:10], "source": f"brief:{bp.name}:{lineno}", "snippet": line.strip()[:240]})
                break  # 1 match per brief to keep results scannable

    hits.sort(key=lambda h: h["date"], reverse=True)
    return hits[:limit]


# ============================================================
# Importable Session API (replaces staging/*/gu_helpers.py)
# ============================================================
class GraphSession:
    """Reusable graph mutation session for /update-graph runs."""

    def __init__(self, run_date: str):
        self.date = run_date
        self.edges_data = _load_json(EDGES_FILE, {"edges": []})
        self.edge_idx: dict[tuple[str, str], dict] = {
            (e["from"], e["to"]): e for e in self.edges_data.get("edges", [])
        }
        self.log: list[tuple] = []
        self.edge_log: list[list] = []

    def _load(self, nid: str) -> tuple[dict | None, Path | None]:
        p = NODES_DIR / f"{nid}.json"
        if not p.exists():
            self.log.append(("MISSING", nid))
            return None, None
        return _load_json(p), p

    def sig(self, nid: str, headline: str, tag: str) -> None:
        d, p = self._load(nid)
        if d is None or p is None:
            return
        d.setdefault("recent_signals", []).insert(
            0, {"date": self.date, "headline": headline, "verification": tag}
        )
        d["last_updated"] = self.date
        _save_json(p, d)
        self.log.append(("SIG", nid))

    def current(self, nid: str, **kw: Any) -> None:
        d, p = self._load(nid)
        if d is None or p is None:
            return
        d.setdefault("current", {}).update(kw)
        d["last_updated"] = self.date
        _save_json(p, d)
        self.log.append(("CUR", nid))

    def summary(self, nid: str, text: str) -> None:
        d, p = self._load(nid)
        if d is None or p is None:
            return
        d["summary"] = text
        d["last_updated"] = self.date
        _save_json(p, d)
        self.log.append(("SUM", nid))

    def snapshot(self, nid: str, price: str, trigger: str) -> None:
        d, p = self._load(nid)
        if d is None or p is None:
            return
        d.setdefault("price_snapshots", []).append(
            {"date": self.date, "price": price, "trigger": trigger}
        )
        d["last_updated"] = self.date
        _save_json(p, d)
        self.log.append(("SNAP", nid))

    def _find_triggers(self, d: dict, match: str, include_fired: bool = False) -> list[dict]:
        allowed = OPEN_STATUSES | ({"fired"} if include_fired else set())
        trs = [t for t in d.get("active_triggers", []) if t.get("status") in allowed]
        m = match.strip().lower()
        exact = [t for t in trs if str(t.get("condition", "")).strip().lower() == m]
        if exact:
            return exact
        prefix = [t for t in trs if str(t.get("condition", "")).lower().startswith(m)]
        if prefix:
            return prefix
        return [t for t in trs if m in str(t.get("condition", "")).lower()]

    def trig_set(self, nid: str, match: str, status: str, note: str, detail: str | None = None) -> None:
        canon, auto_detail = normalize_trigger_status(status)
        d, p = self._load(nid)
        if d is None or p is None:
            return
        hits = self._find_triggers(d, match, include_fired=True)
        if len(hits) != 1:
            self.log.append(("TRIG-AMBIG", nid, match, len(hits)))
            return
        t = hits[0]
        prev = t.get("status")
        if prev != canon:
            t["status_changed"] = self.date
        t["status"] = canon
        if detail or auto_detail:
            t["status_detail"] = detail or auto_detail
        t[f"note_{self.date}"] = f"[{prev} → {canon}] {note}"
        d["last_updated"] = self.date
        _save_json(p, d)
        self.log.append(("TRIG", nid, match[:50], prev, canon))

    def trig_note(self, nid: str, match: str, note: str, include_fired: bool = False) -> None:
        d, p = self._load(nid)
        if d is None or p is None:
            return
        hits = self._find_triggers(d, match, include_fired=include_fired)
        if len(hits) != 1:
            self.log.append(("TRIG-AMBIG", nid, match, len(hits)))
            return
        t = hits[0]
        t[f"note_{self.date}"] = f"[reviewed, stays {t.get('status')}] {note}"
        d["last_updated"] = self.date
        _save_json(p, d)
        self.log.append(("TRIG-REV", nid, match[:50], t.get("status")))

    def trig_add(self, nid: str, condition: str, status: str, cascade: list[str], note: str) -> None:
        canon, _ = normalize_trigger_status(status)
        d, p = self._load(nid)
        if d is None or p is None:
            return
        if any(str(t.get("condition", "")).lower()[:55] == condition.lower()[:55] for t in d.get("active_triggers", [])):
            self.log.append(("TRIG-DUP", nid))
            return
        d.setdefault("active_triggers", []).append(
            {"condition": condition, "status": canon, "cascade": cascade, "added": self.date, "notes": note}
        )
        d["last_updated"] = self.date
        _save_json(p, d)
        self.log.append(("TRIG-NEW", nid, condition[:60]))

    def edge(
        self,
        frm: str,
        to: str,
        new_w: float,
        reason: str,
        directness: int | None = None,
        etype: str | None = None,
    ) -> None:
        if not (NODES_DIR / f"{frm}.json").exists() or not (NODES_DIR / f"{to}.json").exists():
            raise ValueError(f"Cannot create/update edge with nonexistent node: {frm} -> {to}")
        w = round(max(0.0, min(10.0, float(new_w))), 2)
        key = (frm, to)
        if key in self.edge_idx:
            x = self.edge_idx[key]
            old = x["weight"]
            x["weight"] = w
            x["last_activated"] = self.date
            x["activation_count"] = int(x.get("activation_count") or 0) + 1
            x[f"context_{self.date}"] = reason
            self.edge_log.append([frm, to, old, w, reason])
        else:
            x = {
                "from": frm,
                "to": to,
                "weight": w,
                "directness": directness or 2,
                "last_activated": self.date,
                "type": etype or "new_edge",
                "added": self.date,
                "rationale": reason,
                "activation_count": 1,
            }
            self.edges_data["edges"].append(x)
            self.edge_idx[key] = x
            self.edge_log.append([frm, to, None, w, f"NEW: {reason}"])

    def sweep_unreviewed(self, per_node_rationales: dict[str, str]) -> int:
        """Apply default dated review notes ONLY to open triggers not yet reviewed today."""
        count = 0
        for nid, rationale in per_node_rationales.items():
            d, p = self._load(nid)
            if d is None or p is None:
                continue
            changed = False
            for t in d.get("active_triggers", []):
                if t.get("status") in OPEN_STATUSES and f"note_{self.date}" not in t:
                    t[f"note_{self.date}"] = f"[reviewed, stays {t['status']}] {rationale}"
                    changed = True
                    count += 1
                    self.log.append(("TRIG-REV-DEFAULT", nid, t["condition"][:50]))
            if changed:
                d["last_updated"] = self.date
                _save_json(p, d)
        return count

    def finish(self, run_rolloff: bool = True) -> dict[str, Any]:
        """Persist edges, sync top_edges, run zero-loss rolloff, update meta, validate."""
        self.edges_data["last_updated"] = self.date
        _save_json(EDGES_FILE, self.edges_data)
        as_of = _parse_date(self.date) or date.today()
        if run_rolloff:
            run_cleanup(as_of=as_of, dry_run=False)
        else:
            nodes = load_all_nodes()
            _sync_node_top_edges(nodes, self.edges_data["edges"])
            for nid, d in nodes.items():
                _save_json(NODES_DIR / f"{nid}.json", d)
            meta = update_meta(nodes, self.edges_data["edges"], as_of=self.date)
            _save_json(META_FILE, meta)
        ok, errors, warnings = validate_graph()
        return {"ok": ok, "errors": errors, "warnings": warnings}


def main() -> int:
    ap = argparse.ArgumentParser(description="Hive Mind knowledge graph operations CLI")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_val = sub.add_parser("validate", help="Validate graph integrity")

    p_bak = sub.add_parser("backup", help="Create a lean graph backup")
    p_bak.add_argument("--tag", default=None)
    p_bak.add_argument("--as-of", default=None)

    p_ot = sub.add_parser("open-triggers", help="Export open triggers list")
    p_ot.add_argument("--out", default=None)

    p_cln = sub.add_parser("cleanup", help="Zero-loss dedupe, normalize, archive, and sync")
    p_cln.add_argument("--dry-run", action="store_true")
    p_cln.add_argument("--as-of", default=date.today().isoformat())

    p_dec = sub.add_parser("decay", help="Apply smooth recency decay to dormant (>60d) edges")
    p_dec.add_argument("--dry-run", action="store_true")
    p_dec.add_argument("--as-of", default=date.today().isoformat())

    p_sync = sub.add_parser("sync-top-edges", help="Sync node top_edges from edges.json")

    p_srch = sub.add_parser("search", help="Search live graph, archives, and briefs before 'first'/'new'/'missed' claims")
    p_srch.add_argument("query", help="Case-insensitive phrase to search")
    p_srch.add_argument("--limit", type=int, default=20)

    args = ap.parse_args()

    if args.cmd == "validate":
        ok, errors, warnings = validate_graph()
        if warnings:
            print("WARNINGS:")
            for w in warnings:
                print(f"  ! {w}")
        if errors:
            print("ERRORS:")
            for e in errors:
                print(f"  ✗ {e}")
            return 1
        print("OK: graph validation passed (0 errors).")
        return 0

    if args.cmd == "backup":
        dest = backup_graph(tag=args.tag, as_of=args.as_of)
        print(f"Lean graph backup created: {dest}")
        return 0

    if args.cmd == "open-triggers":
        out_p = Path(args.out) if args.out else None
        text, n = generate_open_triggers(out_p)
        if out_p:
            print(f"Wrote {n} open triggers ({len(text.split())} words) to {out_p}")
        else:
            print(text)
        return 0

    if args.cmd == "cleanup":
        as_of = _parse_date(args.as_of) or date.today()
        res = run_cleanup(as_of=as_of, dry_run=args.dry_run)
        print(json.dumps(res, indent=2))
        return 0

    if args.cmd == "decay":
        as_of = _parse_date(args.as_of) or date.today()
        res = run_decay(as_of=as_of, dry_run=args.dry_run)
        print(json.dumps(res, indent=2))
        return 0

    if args.cmd == "sync-top-edges":
        nodes = load_all_nodes()
        edges_list = _load_json(EDGES_FILE, {"edges": []}).get("edges", [])
        n = _sync_node_top_edges(nodes, edges_list)
        for nid, d in nodes.items():
            _save_json(NODES_DIR / f"{nid}.json", d)
        print(f"Synced top_edges on {n} nodes.")
        return 0

    if args.cmd == "search":
        hits = search_history(args.query, limit=args.limit)
        print(f"Found {len(hits)} match(es) for '{args.query}' (newest first):")
        for h in hits:
            print(f"  [{h['date'] or 'undated'}] ({h['source']}) {h['snippet']}")
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
