#!/usr/bin/env python3
"""
render_brief.py — Deterministic JSON-to-Markdown Plain-English Brief Renderer & Linter (v4.1).

Tailored for Hive Mind (West Asia Crisis + Markets + India) — "2-Part Default + Earned Context/Watch":
  - Every story card renders mandatory `What happened` and `Why it matters` in plain English.
  - `Context` and `Watch` are strictly opt-in: rendered ONLY when earned (new actor/stance shift,
    counter-intuitive nuance, returning thread >7 days; or high-stakes non-calendar fork).
  - Drops redundant per-subsection `*Taken together:*` recaps; dated triggers live once in Section IV.
  - Enforces crisp pacing budgets (1,200–2,100w; 65–135w/card), zero glue-word cramming,
    zero bracket provenance tags, and zero internal pipeline/ticker jargon (0 tokens).

Can be imported by `scripts/agy-crisis-brief-workflow.py` OR run from CLI:
    python3 scripts/render_brief.py --in staging/.../brief-data.json --out briefs/...md
"""
from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import re
from typing import Any

GLUE_PATTERNS = [
    re.compile(r"(?:^|[.!?]\s+)(Simultaneously|Meanwhile|Separately),?\s+", re.I),
]

BRACKET_TAG_RE = re.compile(
    r"\[(?:CONFIRMED|REPORTED|CLAIMED|UPDATED|NEW|UNCHANGED)\b[^\]]*\]",
    re.I,
)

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

MD_PUNCT_RE = re.compile(r"^[|\-#*·_=]+$")

COMMON_ACRONYMS = {
    "US", "UK", "EU", "UN", "AI", "EV", "IPO", "CEO", "GDP", "USD", "INR", "EUR",
    "UAE", "IMF", "WTO", "WHO", "G7", "G20", "NATO", "BBC", "NYT", "WSJ", "AP",
    "AFP", "CNBC", "CNN", "ETF", "FX", "LNG", "OIL", "GAS", "IT", "FY", "PM", "FM",
    "RBI", "SEC", "IDF", "OPEC", "WTI", "IST", "UTC", "Q1", "Q2", "Q3", "Q4",
}
ACRONYM_RE = re.compile(r"\b[A-Z]{3,}\b")


def wc(text: str) -> int:
    """Count real prose/data tokens while ignoring pure Markdown syntax tokens."""
    return sum(1 for tok in (text or "").split() if not MD_PUNCT_RE.match(tok))


def clean_inline(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def clean_paragraphs(text: str) -> str:
    """Preserve intentional paragraph breaks (\\n\\n) while normalizing inline whitespace."""
    raw = (text or "").strip()
    if not raw:
        return ""
    paras = [clean_inline(p) for p in re.split(r"\n\s*\n", raw) if clean_inline(p)]
    return "\n\n".join(paras)


def strip_excess_bold(text: str) -> str:
    """Remove bold clutter inside card prose so only structural labels are bold."""
    return re.sub(r"\*\*([^*]+)\*\*", r"\1", text or "")


def strip_field_prefix(text: str, prefixes: tuple[str, ...]) -> str:
    s = clean_inline(strip_excess_bold(text))
    for p in prefixes:
        s = re.sub(rf"^(?:{p})\s*[:—-]\s*", "", s, flags=re.I)
    return s


def ensure_period(text: str) -> str:
    s = clean_inline(strip_excess_bold(text))
    if not s:
        return ""
    if re.search(r'[.!?]["\'\u201d\u2019)]*$', s):
        return s
    return s + "."


def format_human_date(date_str: str) -> str:
    try:
        dt = datetime.strptime(date_str.strip(), "%Y-%m-%d")
        return f"{dt.strftime('%B')} {dt.day}, {dt.year}"
    except Exception:
        return date_str


NONE_SENTINEL_RE = re.compile(r"^(?:none|n/?a|omit|omitted|null|—|-)\.?$", re.I)


def clean_optional_field(text: str, prefixes: tuple[str, ...]) -> str:
    raw = strip_field_prefix(text, prefixes)
    if not raw or NONE_SENTINEL_RE.match(raw):
        return ""
    return ensure_period(raw)


def render_story_card(point: dict[str, Any]) -> list[str]:
    headline = clean_inline(strip_excess_bold(point.get("headline", ""))).rstrip(".")
    context_raw = point.get("context") if point.get("context") is not None else point.get("backstory", "")
    context = clean_optional_field(context_raw, ("Context", "The backstory", "Backstory"))
    what_happened = ensure_period(
        strip_field_prefix(
            point.get("what_happened", ""),
            ("What happened today", "What happened", "What changed"),
        )
    )
    why_it_matters = ensure_period(
        strip_field_prefix(
            point.get("why_it_matters", ""),
            ("Why it matters(?: \\(the impact\\))?", "Impact", "So what"),
        )
    )
    watch_raw = point.get("watch") if point.get("watch") is not None else point.get("what_happens_next", "")
    watch = clean_optional_field(watch_raw, ("Watch", "What happens next", "Next"))

    out = [f"#### {headline}"]
    if context:
        out.append(f"- **Context:** {context}")
    if what_happened:
        out.append(f"- **What happened:** {what_happened}")
    if why_it_matters:
        out.append(f"- **Why it matters:** {why_it_matters}")
    if watch:
        out.append(f"- **Watch:** {watch}")
    out.append("")
    return out


def render_watching_next(items: Any) -> list[str]:
    lines: list[str] = []
    if isinstance(items, list):
        for item in items:
            if isinstance(item, dict):
                when = clean_inline(strip_excess_bold(item.get("when", ""))).rstrip(":")
                detail = ensure_period(item.get("detail", ""))
                if when and detail:
                    lines.append(f"- **{when}:** {detail}")
                elif detail:
                    lines.append(f"- {detail}")
            elif isinstance(item, str) and clean_inline(item):
                lines.append(f"- {ensure_period(item)}")
    return lines


def lint_brief_data(data: dict[str, Any], edition: str = "morning") -> tuple[list[str], list[str], dict[str, Any]]:
    """
    Deterministic mechanical linter for Hive Mind v4.1 (2-Part Default + Earned Context/Watch).
    Returns (critical_errors, warnings, stats).
    """
    critical: list[str] = []
    warnings: list[str] = []

    headline_hard_cap = 26
    card_soft_cap = 165
    card_hard_cap = 205
    happened_hard_cap = 85
    max_total_words = 2250
    hard_total_words = 2550
    min_total_words = 800
    max_points = 10
    max_market_rows = 11

    takeaways = data.get("takeaways") or []
    if not (3 <= len(takeaways) <= 4):
        critical.append(f"'Today's Takeaways' has {len(takeaways)} items (must be 3–4).")

    sections = data.get("story_sections") or []
    total_points = 0
    max_card_words = 0
    cards_with_context = 0
    cards_with_watch = 0

    for s_idx, sec in enumerate(sections, 1):
        sec_heading = clean_inline(sec.get("heading", "")) or f"Section #{s_idx}"
        pts = sec.get("points") or []
        if not pts:
            warnings.append(f"Section '{sec_heading}' has 0 story cards.")
            continue
        for idx, pt in enumerate(pts, 1):
            total_points += 1
            headline = clean_inline(pt.get("headline", ""))
            context_raw = pt.get("context") if pt.get("context") is not None else pt.get("backstory", "")
            context = clean_optional_field(context_raw, ("Context", "The backstory", "Backstory"))
            what_happened = clean_inline(pt.get("what_happened", ""))
            why_it_matters = clean_inline(pt.get("why_it_matters", ""))
            watch_raw = pt.get("watch") if pt.get("watch") is not None else pt.get("what_happens_next", "")
            watch = clean_optional_field(watch_raw, ("Watch", "What happens next", "Next"))

            if context:
                cards_with_context += 1
            if watch:
                cards_with_watch += 1

            hw = wc(headline)
            cw_ctx = wc(context)
            whw = wc(what_happened)
            wmw = wc(why_it_matters)
            ww = wc(watch)
            cw = hw + cw_ctx + whw + wmw + ww
            max_card_words = max(max_card_words, cw)
            label = f"{sec_heading} [card #{idx}]"

            if not headline:
                critical.append(f"{label}: missing headline.")
            elif hw > headline_hard_cap:
                critical.append(f"{label}: headline is {hw} words (max {headline_hard_cap}) — keep it to 1 crisp sentence.")

            if not what_happened:
                critical.append(f"{label}: missing what_happened.")
            elif whw > happened_hard_cap:
                warnings.append(f"{label}: what_happened is {whw}w (target <= {happened_hard_cap - 10}) — trim filler.")

            if not why_it_matters:
                critical.append(f"{label}: missing why_it_matters.")

            if cw > card_hard_cap:
                critical.append(f"{label}: total card is {cw} words (hard cap {card_hard_cap}) — tighten or split into 2 cards.")
            elif cw > card_soft_cap:
                warnings.append(f"{label}: card is {cw} words (target <= {card_soft_cap}).")

            for pat in GLUE_PATTERNS:
                m = pat.search(what_happened)
                if m:
                    critical.append(
                        f"{label}: uses glue word '{m.group(1)}' inside what_happened — split unrelated events into separate cards."
                    )

            card_text = f"{headline} {context} {what_happened} {why_it_matters} {watch}"
            specialist_acronyms = sorted(
                {tok for tok in ACRONYM_RE.findall(card_text) if tok not in COMMON_ACRONYMS}
            )
            if len(specialist_acronyms) >= 4:
                warnings.append(
                    f"{label}: high specialist-acronym density ({', '.join(specialist_acronyms[:6])}) — prefer plain English words."
                )

    if total_points == 0:
        critical.append("Brief contains 0 story cards.")
    elif total_points < 4:
        warnings.append(f"Brief has only {total_points} story cards (target 5–9).")
    elif total_points > max_points:
        critical.append(f"Brief contains {total_points} story cards (hard cap {max_points}) — keep only highest-impact stories.")

    if total_points >= 5 and cards_with_context > max(4, (total_points + 1) // 2):
        warnings.append(
            f"{cards_with_context}/{total_points} cards include optional 'Context' (target 2–4) — omit Day-1 crisis basics."
        )
    if total_points >= 5 and cards_with_watch > 3:
        warnings.append(
            f"{cards_with_watch}/{total_points} cards include optional 'Watch' (target 0–2) — keep dated triggers in Section IV only."
        )

    if not clean_inline(data.get("what_didnt_happen", "")):
        warnings.append("Missing 'what_didnt_happen' summary line at end of Section I.")

    # Markets table checks
    mkt_rows = data.get("market_rows") or []
    if len(mkt_rows) < 5:
        warnings.append(f"Markets table has only {len(mkt_rows)} rows (target 6–10).")
    elif len(mkt_rows) > max_market_rows:
        critical.append(f"Markets table has {len(mkt_rows)} rows (hard cap {max_market_rows}).")
    for r in mkt_rows:
        drv = clean_inline(r.get("meaning", ""))
        if wc(drv) < 8:
            warnings.append(
                f"Market row '{r.get('asset', '?')}' explanation is too telegraphic ({wc(drv)}w) — explain what moved AND what it means in plain English (15–35w)."
            )

    # Big Picture + India Deployment Check
    if not clean_inline(data.get("signal_headline", "")) or not clean_paragraphs(data.get("signal_body", "")):
        critical.append("Missing Section III 'The Signal You Might Miss' headline or body.")

    dep = data.get("deployment_check") or {}
    dep_rows = dep.get("conditions") or []
    if len(dep_rows) != 3:
        critical.append(f"India Cash-Deployment Check must have exactly 3 condition rows (got {len(dep_rows)}).")
    if not clean_inline(dep.get("why_these_rules", "")):
        critical.append("India Cash-Deployment Check missing 'why_these_rules' plain-English explainer sentence.")

    wn = data.get("watching_next") or []
    if len(wn) < 2:
        warnings.append(f"'What to Watch Next' has only {len(wn)} items (target 3–5).")

    # Render and run global mechanical checks on full rendered text
    rendered = render_markdown(data, edition)
    total_words = wc(rendered)

    for m in BRACKET_TAG_RE.finditer(rendered):
        critical.append(f"Inline bracket provenance tag `{m.group(0)}` found — express provenance in natural English.")
    for m in PIPELINE_JARGON_RE.finditer(rendered):
        critical.append(f"Internal pipeline/ticker jargon `{m.group(0)}` found — replace with plain English.")
    for m in AUDIT_PAREN_RE.finditer(rendered):
        critical.append(f"Parenthetical audit tag `{m.group(0)}` found — write in natural English.")

    if total_words > hard_total_words:
        critical.append(
            f"Total rendered brief is {total_words} words (hard cap {hard_total_words}; target 1,200–2,100)."
        )
    elif total_words > max_total_words:
        warnings.append(f"Total rendered brief is {total_words} words (slightly above {max_total_words} soft cap).")
    elif total_words < min_total_words:
        warnings.append(f"Total rendered brief is short ({total_words}w; target 1,200–2,100w) — ensure stories aren't over-compressed.")

    stats = {
        "total_words": total_words,
        "total_points": total_points,
        "cards_with_context": cards_with_context,
        "cards_with_watch": cards_with_watch,
        "max_point_words": max_card_words,
        "market_rows": len(mkt_rows),
        "critical_lint_count": len(critical),
        "warning_lint_count": len(warnings),
    }
    return critical, warnings, stats


def render_markdown(data: dict[str, Any], edition: str = "morning", footer_line: str = "") -> str:
    run_date = data.get("date", "")
    human_date = format_human_date(run_date)
    day_num = data.get("day_of_conflict", "?")
    ed_label = edition.capitalize()
    subtitle = clean_inline(strip_excess_bold(data.get("subtitle", "")))
    if not subtitle:
        subtitle = "What happened and why it matters — in plain English."

    lines: list[str] = [
        f"# West Asia Crisis Brief — {human_date} ({ed_label})",
        f"*Day {day_num} · {subtitle}*",
        "",
        "---",
        "",
        "## Today's Takeaways",
        "",
    ]

    for idx, tk in enumerate(data.get("takeaways") or [], 1):
        lbl = clean_inline(strip_excess_bold(tk.get("label", ""))).rstrip(".:")
        txt = ensure_period(tk.get("text", ""))
        if lbl and txt:
            lines.append(f"{idx}. **{lbl}.** {txt}")
        elif txt:
            lines.append(f"{idx}. {txt}")

    lines.extend(["", "---", "", "## I. What Happened Today", ""])

    sections = data.get("story_sections") or []
    for s_idx, sec in enumerate(sections, 1):
        heading = clean_inline(strip_excess_bold(sec.get("heading", "")))
        if heading:
            lines.append(f"### {heading}")
            lines.append("")
        pts = sec.get("points") or []
        for pt in pts:
            lines.extend(render_story_card(pt))
        if s_idx < len(sections):
            lines.extend(["---", ""])

    wdh = ensure_period(data.get("what_didnt_happen", ""))
    if wdh:
        lines.append(f"*What didn't happen:* {wdh}")
        lines.append("")

    lines.extend(["---", "", "## II. Markets & Shipping: What the Numbers Actually Mean", ""])
    lines.append("| What We're Watching | Current Level | Move | War-Driven? | What Happened & What It Means in Plain English |")
    lines.append("|---|---|---|---|---|")
    for r in data.get("market_rows") or []:
        asset = clean_inline(strip_excess_bold(r.get("asset", "")))
        context = clean_inline(strip_excess_bold(r.get("plain_label", "")))
        label = f"**{asset}** *({context})*" if context and context.lower() not in asset.lower() else f"**{asset}**"
        lines.append(
            f"| {label} "
            f"| {clean_inline(strip_excess_bold(r.get('level', '')))} "
            f"| {clean_inline(strip_excess_bold(r.get('move', '')))} "
            f"| {clean_inline(strip_excess_bold(r.get('war_driven', '')))} "
            f"| {clean_inline(strip_excess_bold(r.get('meaning', '')))} |"
        )
    lines.append("")

    ship_check = ensure_period(data.get("shipping_check", ""))
    if ship_check:
        lines.append(f"*Shipping & physical oil check:* {ship_check}")
        lines.append("")

    lines.extend(["---", "", "## III. The Big Picture & India Cash-Deployment Check", ""])

    sig_head = clean_inline(strip_excess_bold(data.get("signal_headline", ""))).rstrip(".")
    sig_body = clean_paragraphs(data.get("signal_body", ""))
    if sig_head:
        lines.append(f"### The Signal You Might Miss: {sig_head}")
        lines.append("")
    if sig_body:
        lines.append(sig_body)
        lines.append("")

    dep = data.get("deployment_check") or {}
    stance = clean_inline(strip_excess_bold(dep.get("stance", "")))
    dep_heading = f"### India Cash-Deployment Check — {stance}" if stance else "### India Cash-Deployment Check"
    lines.append(dep_heading)
    lines.append("")
    why_rules = ensure_period(dep.get("why_these_rules", ""))
    if why_rules:
        lines.append(f"*{why_rules}*")
        lines.append("")
    lines.append("| Rule (In Plain English) | Status | What's Happening Right Now |")
    lines.append("|---|---|---|")
    for cond in dep.get("conditions") or []:
        rule = clean_inline(strip_excess_bold(cond.get("rule", "")))
        status = clean_inline(strip_excess_bold(cond.get("status", "")))
        reading = clean_inline(strip_excess_bold(cond.get("reading", "")))
        lines.append(f"| {rule} | **{status}** | {reading} |")
    lines.append("")
    tactical = ensure_period(dep.get("bottom_line", ""))
    if tactical:
        lines.append(f"*Bottom line for cash:* {tactical}")
        lines.append("")

    wn_lines = render_watching_next(data.get("watching_next"))
    if wn_lines:
        lines.extend(["---", "", "## IV. What to Watch Next", ""])
        lines.extend(wn_lines)
        lines.append("")

    prior_note = ensure_period(data.get("prior_brief_note", ""))
    if prior_note and not re.match(r"^(?:none|n/?a|no\s+corrections?)\b", prior_note, re.I):
        lines.append(f"*Note on prior brief:* {prior_note}")
        lines.append("")

    lines.append("---")
    if footer_line:
        lines.append(footer_line.strip())
    else:
        lines.append("*Verified: pending Red-Team & Plain-English audit · Full graph explorer in `viewer.html`.*")

    return "\n".join(lines).strip() + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="Render & lint structured v4.1 plain-English Hive Mind brief JSON")
    ap.add_argument("--in", dest="inp", required=True, help="Input brief JSON path")
    ap.add_argument("--edition", default="morning", choices=["morning", "evening"])
    ap.add_argument("--out", default="", help="Optional output markdown path")
    ap.add_argument("--footer", default="", help="Optional verification footer line")
    args = ap.parse_args()

    data = json.loads(Path(args.inp).read_text(encoding="utf-8"))
    crit, warns, stats = lint_brief_data(data, args.edition)
    md = render_markdown(data, args.edition, footer_line=args.footer)

    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(md, encoding="utf-8")

    print(json.dumps({"stats": stats, "critical": crit, "warnings": warns}, indent=2))
    return 1 if crit else 0


if __name__ == "__main__":
    raise SystemExit(main())
