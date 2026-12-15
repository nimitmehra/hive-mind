#!/usr/bin/env python3
"""
lint-brief.py — Deterministic mechanical linter for rendered Hive Mind Crisis Briefs (v4.0).

Checks rendered Markdown briefs (both new v4.0 4-Part Story Cards and legacy v3 briefs):
  1. Zero inline bracket provenance tags ([CONFIRMED]/[REPORTED]/[CLAIMED])
  2. Zero internal pipeline / raw ticker jargon (CBOE ^TNX, leg (b), Cascade Watch, etc.)
  3. Zero parenthetical audit clutter ((reported, two sources))
  4. For v4.0 4-Part Story Cards:
     - Every `####` story card contains all 4 required bullets:
       `The backstory:`, `What happened today:`, `Why it matters:`, `What happens next:`
     - Zero glue-word cramming (`Simultaneously,`, `Meanwhile,`, `Separately,`) inside What happened today
     - Comfortable total length (target 1,400–2,400w; WARN >2,800w; FAIL >3,100w)
     - Reasonable per-card length (WARN >195w; FAIL >245w)

Usage:
    python3 scripts/lint-brief.py briefs/2026-12-07-morning.md
    python3 scripts/lint-brief.py briefs/2026-12-07-morning.md --json

Exit codes:
    0 = CLEAN (no FAILs)
    2 = FAIL findings present
    1 = script/IO error
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
from typing import Any

TOTAL_WORDS_WARN = 2800
TOTAL_WORDS_FAIL = 3100
CARD_WORDS_WARN = 195
CARD_WORDS_FAIL = 245

BRACKET_TAG_RE = re.compile(r"\[(?:CONFIRMED|REPORTED|CLAIMED|UPDATED|NEW|UNCHANGED)\b[^\]]*\]", re.I)
PIPELINE_JARGON_RE = re.compile(
    r"\b(?:leg\s*\([a-z]\)|Cascade Watch|Scorecard on earlier calls|Dated tells|"
    r"For your decision,\s*not applied|ZQZ26|R14|3-night strike-campaign window|"
    r"CBOE\s*\^TNX|\^TNX|\^IRX|\^VIX|BZG27\.NYM|BZ=F|CL=F|NG=F)\b|"
    r"\b(?:semiconductors|helium|gold|brent-crude)\s*(?:->|→)\s*[a-z-]+",
    re.I,
)
AUDIT_PAREN_RE = re.compile(
    r"\((?:reported|confirmed|claimed|our reading|relayed|two sources|single source)[^)]{0,40}\)",
    re.I,
)
GLUE_RE = re.compile(r"(?:^|[.!?]\s+)(Simultaneously|Meanwhile|Separately),?\s+", re.I)
MD_PUNCT_RE = re.compile(r"^[|\-#*·_=]+$")


def wc(text: str) -> int:
    return sum(1 for tok in (text or "").split() if not MD_PUNCT_RE.match(tok))


def lint_brief_text(text: str) -> dict[str, Any]:
    fails: list[dict[str, Any]] = []
    warns: list[dict[str, Any]] = []

    raw_lines = text.splitlines()
    body_lines = [ln for ln in raw_lines if not re.match(r"^\*Verified\b", ln.strip())]
    total_words = wc("\n".join(body_lines))

    if total_words > TOTAL_WORDS_FAIL:
        fails.append({
            "check": "total_word_count",
            "line": 1,
            "section": "Document",
            "detail": f"Brief is {total_words} words (hard cap {TOTAL_WORDS_FAIL}; target 1,400–2,400).",
        })
    elif total_words > TOTAL_WORDS_WARN:
        warns.append({
            "check": "total_word_count",
            "line": 1,
            "section": "Document",
            "detail": f"Brief is {total_words} words (soft cap {TOTAL_WORDS_WARN}).",
        })

    h2_section = ""
    cards: list[dict[str, Any]] = []
    current_card: dict[str, Any] | None = None

    for lineno, raw in enumerate(raw_lines, 1):
        stripped = raw.strip()
        if not stripped or re.fullmatch(r"[-*_]{3,}", stripped) or re.match(r"^\*Verified\b", stripped):
            continue

        for m in BRACKET_TAG_RE.finditer(stripped):
            fails.append({"check": "bracket_provenance_tag", "line": lineno, "section": h2_section, "detail": f"Inline bracket tag `{m.group(0)}` found."})
        for m in PIPELINE_JARGON_RE.finditer(stripped):
            fails.append({"check": "pipeline_jargon", "line": lineno, "section": h2_section, "detail": f"Internal pipeline/ticker jargon `{m.group(0)}` found."})
        for m in AUDIT_PAREN_RE.finditer(stripped):
            fails.append({"check": "audit_parenthetical", "line": lineno, "section": h2_section, "detail": f"Parenthetical audit tag `{m.group(0)}` found."})

        if stripped.startswith("## "):
            h2_section = stripped[3:].strip()
            current_card = None
            continue
        if stripped.startswith("### "):
            current_card = None
            continue
        if stripped.startswith("#### "):
            current_card = {
                "line": lineno,
                "section": h2_section,
                "headline": stripped[5:].strip(),
                "parts": {},
                "words": wc(stripped[5:]),
            }
            cards.append(current_card)
            continue

        if current_card is not None and stripped.startswith("- **"):
            current_card["words"] += wc(stripped)
            for key, prefix in (
                ("backstory", "- **The backstory:**"),
                ("what_happened", "- **What happened today:**"),
                ("why_it_matters", "- **Why it matters:**"),
                ("what_happens_next", "- **What happens next:**"),
            ):
                if stripped.startswith(prefix):
                    body = stripped[len(prefix):].strip()
                    current_card["parts"][key] = body
                    if key == "what_happened":
                        gm = GLUE_RE.search(body)
                        if gm:
                            fails.append({
                                "check": "glue_word_cramming",
                                "line": lineno,
                                "section": current_card["headline"],
                                "detail": f"Glue word `{gm.group(1)}` inside What happened today — split unrelated events into separate cards.",
                            })

    max_card_words = 0
    for c in cards:
        max_card_words = max(max_card_words, c["words"])
        for req in ("backstory", "what_happened", "why_it_matters", "what_happens_next"):
            if not c["parts"].get(req):
                fails.append({
                    "check": f"missing_{req}",
                    "line": c["line"],
                    "section": c["headline"],
                    "detail": f"Story card missing required `{req}` bullet.",
                })
        if c["words"] > CARD_WORDS_FAIL:
            fails.append({
                "check": "card_length",
                "line": c["line"],
                "section": c["headline"],
                "detail": f"Story card is {c['words']}w (hard cap {CARD_WORDS_FAIL}w).",
            })
        elif c["words"] > CARD_WORDS_WARN:
            warns.append({
                "check": "card_length",
                "line": c["line"],
                "section": c["headline"],
                "detail": f"Story card is {c['words']}w (target <= {CARD_WORDS_WARN}w).",
            })

    return {
        "status": "FAIL" if fails else "CLEAN",
        "metrics": {
            "total_words": total_words,
            "story_cards": len(cards),
            "max_card_words": max_card_words,
        },
        "fails": fails,
        "warns": warns,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Lint rendered Hive Mind v4.0 brief Markdown")
    ap.add_argument("brief", help="Path to brief markdown file")
    ap.add_argument("--json", action="store_true", help="Output JSON")
    args = ap.parse_args()

    p = Path(args.brief)
    if not p.exists():
        print(f"ERROR: file not found: {p}", file=sys.stderr)
        return 1

    res = lint_brief_text(p.read_text(encoding="utf-8"))
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        m = res["metrics"]
        print(f"lint-brief (Hive Mind v4.0) — {p}")
        print(f"Metrics: {m['total_words']}w total | {m['story_cards']} story cards | max card {m['max_card_words']}w")
        if res["fails"]:
            print(f"\nFAIL ({len(res['fails'])}):")
            for f in res["fails"]:
                print(f"  [{f['check']}] L{f['line']} ({f['section']}): {f['detail']}")
        else:
            print("\nFAIL: none")
        if res["warns"]:
            print(f"\nWARN ({len(res['warns'])}):")
            for w in res["warns"]:
                print(f"  [{w['check']}] L{w['line']} ({w['section']}): {w['detail']}")
        print(f"\nRESULT: {res['status']}")
    return 2 if res["fails"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
