#!/usr/bin/env python3
"""
lint-brief.py — Deterministic mechanical linter for rendered Hive Mind Crisis Briefs (v4.1).

Checks rendered Markdown briefs (v4.1 2-Part Default + Earned Context/Watch, plus backwards-compatible v4.0):
  1. Zero inline bracket provenance tags ([CONFIRMED]/[REPORTED]/[CLAIMED])
  2. Zero internal pipeline / raw ticker jargon (CBOE ^TNX, leg (b), Cascade Watch, etc.)
  3. Zero parenthetical audit clutter ((reported, two sources))
  4. Story card checks:
     - Every `####` story card contains required `What happened:` (or legacy `What happened today:`)
       and `Why it matters:` bullets; `Context:` and `Watch:` are strictly optional.
     - Zero glue-word cramming (`Simultaneously,`, `Meanwhile,`, `Separately,`) inside What happened
     - Crisp total length (target 1,200–2,100w; WARN >2,250w; FAIL >2,550w)
     - Reasonable per-card length (WARN >165w; FAIL >205w)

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

TOTAL_WORDS_WARN = 2250
TOTAL_WORDS_FAIL = 2550
CARD_WORDS_WARN = 165
CARD_WORDS_FAIL = 205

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
            "detail": f"Brief is {total_words} words (hard cap {TOTAL_WORDS_FAIL}; target 1,200–2,100).",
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
                ("context", "- **Context:**"),
                ("context", "- **The backstory:**"),
                ("what_happened", "- **What happened:**"),
                ("what_happened", "- **What happened today:**"),
                ("why_it_matters", "- **Why it matters:**"),
                ("watch", "- **Watch:**"),
                ("watch", "- **What happens next:**"),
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
                                "detail": f"Glue word `{gm.group(1)}` inside What happened — split unrelated events into separate cards.",
                            })
                    break

    max_card_words = 0
    cards_with_context = 0
    cards_with_watch = 0
    for c in cards:
        max_card_words = max(max_card_words, c["words"])
        if c["parts"].get("context"):
            cards_with_context += 1
        if c["parts"].get("watch"):
            cards_with_watch += 1
        for req in ("what_happened", "why_it_matters"):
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

    if len(cards) >= 5 and cards_with_context > max(4, (len(cards) + 1) // 2):
        warns.append({
            "check": "context_overuse",
            "line": 1,
            "section": "Section I",
            "detail": f"{cards_with_context}/{len(cards)} cards include optional Context (target 2–4).",
        })
    if len(cards) >= 5 and cards_with_watch > 3:
        warns.append({
            "check": "watch_overuse",
            "line": 1,
            "section": "Section I",
            "detail": f"{cards_with_watch}/{len(cards)} cards include optional Watch (target 0–2; dated items belong in Section IV).",
        })

    return {
        "status": "FAIL" if fails else "CLEAN",
        "metrics": {
            "total_words": total_words,
            "story_cards": len(cards),
            "cards_with_context": cards_with_context,
            "cards_with_watch": cards_with_watch,
            "max_card_words": max_card_words,
        },
        "fails": fails,
        "warns": warns,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Lint rendered Hive Mind v4.1 brief Markdown")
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
        print(f"lint-brief (Hive Mind v4.1) — {p}")
        print(
            f"Metrics: {m['total_words']}w total | {m['story_cards']} story cards "
            f"({m['cards_with_context']} context, {m['cards_with_watch']} watch) | max card {m['max_card_words']}w"
        )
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
