"""
agy-crisis-brief-workflow.py — Hive Mind Antigravity Brief & Verifier Workflow (v4.1).

"2-Part Default + Earned Context/Watch" Plain-English Crisis Brief Pipeline:
  - Phase 0 (Python, 0x):         Load full research desks (no 2,600-char backstory truncation!),
                                  markets.md, graph-changelog.md, market-data.json, exchange_calendar,
                                  and canonical skills (`skills/reconcile-cos.md`, `skills/write-brief.md`,
                                  `skills/verify-brief.md`).
  - Phase 1 (Selector / CoS):     Select 5–9 distinct single-event stories, resolve conflicts,
                                  exclude roll/script anomalies & single-source noise, verify
                                  Cause -> Effect direction, slice `verified_facts_and_names` and
                                  `why_it_matters`, plus opt-in `context` (only when earned) and
                                  `watch_if_critical` (only for unscheduled high-stakes forks;
                                  all dated checkpoints go once into `watching_next`).
  - Phase 2 (Card Writer):        Reads ONLY the curated shortlist + compact market data + calendar ->
                                  strict JSON 2-Part + Earned Context/Watch cards + internal `desk_ledger_md`.
  - Phase 2B (Python, 0x):        Deterministic `scripts/render_brief.py` renders clean plain-English
                                  Markdown & runs mechanical linter (mandatory What happened + Why it matters,
                                  optional Context/Watch, zero glue words, zero pipeline/ticker jargon,
                                  crisp 1,200–2,100w pacing).
  - Phase 3 (Verifier):           Strong reasoning audit of factual/numeric provenance, roll/yield traps,
                                  epistemic tags, causal economics, deployment rules, AND plain-English
                                  readability + opt-in Context/Watch discipline (hard FAIL gate if >=3
                                  unexplained jargon terms or any critical Python lint error; up to
                                  `max_rewrites` JSON retries).

Usage via Antigravity `run_workflow`:
    Args: {
        "date": "2026-12-06",
        "edition": "morning",
        "mode": "production",
        "writer_model": "inherit",
        "max_rewrites": 2
    }
"""
import importlib.util
import json
import time
from datetime import date
from pathlib import Path

ROOT = Path(WORKSPACES[0]) if WORKSPACES else Path("/Users/nimitmehra/manus/hive-mind")
if not (ROOT / "scripts" / "render_brief.py").exists():
    ROOT = Path("/Users/nimitmehra/manus/hive-mind")

# Load deterministic renderer & mechanical linter (scripts/render_brief.py)
_rb_spec = importlib.util.spec_from_file_location("hive_render_brief", ROOT / "scripts" / "render_brief.py")
render_brief = importlib.util.module_from_spec(_rb_spec)
_rb_spec.loader.exec_module(render_brief)

run_date = (args or {}).get("date") or date.today().isoformat()
edition = (args or {}).get("edition", "morning")
mode = (args or {}).get("mode", "production")
cos_model = (args or {}).get("cos_model", "inherit")
writer_model = (args or {}).get("writer_model", "inherit")
verifier_model = (args or {}).get("verifier_model", "inherit")
max_rewrites = int((args or {}).get("max_rewrites", 2))

staging_dir = ROOT / "staging" / f"{run_date}-{edition}"
if not staging_dir.exists():
    alt = ROOT / "staging" / run_date
    if alt.exists():
        staging_dir = alt

if mode == "production":
    out_dir = Path((args or {}).get("output_dir", str(staging_dir)))
    brief_out = Path((args or {}).get("brief_path", str(ROOT / "briefs" / f"{run_date}-{edition}.md")))
    audit_out = Path((args or {}).get("audit_path", str(staging_dir / "run-audit.md")))
    verify_md_out = Path((args or {}).get("verify_md_path", str(ROOT / "briefs" / f"{run_date}-{edition}-verification.md")))
    verify_json_out = Path((args or {}).get("verify_json_path", str(ROOT / "briefs" / "verifications" / f"{run_date}-{edition}.json")))
else:
    out_dir = Path((args or {}).get("output_dir", str(ROOT / "evals" / f"{run_date}-v4-dryrun")))
    brief_out = Path((args or {}).get("brief_path", str(out_dir / f"brief-{run_date}-{edition}.md")))
    audit_out = Path((args or {}).get("audit_path", str(out_dir / f"run-audit-{run_date}-{edition}.md")))
    verify_md_out = Path((args or {}).get("verify_md_path", str(out_dir / f"verification-{run_date}-{edition}.md")))
    verify_json_out = Path((args or {}).get("verify_json_path", str(out_dir / f"verify-{run_date}-{edition}.json")))

for p in (out_dir, brief_out.parent, audit_out.parent, verify_md_out.parent, verify_json_out.parent):
    p.mkdir(parents=True, exist_ok=True)

t_total = time.monotonic()

OFFLINE_GUARD = (
    "Do NOT call any tools, do NOT search the web, and do NOT modify files directly. "
    "Reason ONLY from the staged ground-truth inputs inside this prompt, and return your "
    "structured JSON via the `finish` tool."
)


def read_opt(path: Path, max_chars: int = 0) -> str:
    if not path.exists():
        return ""
    txt = path.read_text(encoding="utf-8", errors="replace")
    return txt[:max_chars] if max_chars and len(txt) > max_chars else txt


# ---------------------------------------------------------------------------
# Phase 0: Load Canonical Skills & Full Ground-Truth Inputs (Python, 0 tokens)
# ---------------------------------------------------------------------------
phase("0. Load Canonical Skills & Full Staged Ground-Truth Inputs (Python, 0 tokens)")

skill_cos = read_opt(ROOT / "skills" / "reconcile-cos.md")
skill_writer = read_opt(ROOT / "skills" / "write-brief.md")
skill_verify = read_opt(ROOT / "skills" / "verify-brief.md")

meta = json.loads(read_opt(ROOT / "graph" / "meta.json") or "{}")
mkt_json_raw = read_opt(staging_dir / "market-data.json")
mkt_md = read_opt(staging_dir / "markets.md", max_chars=24000)
changelog_md = read_opt(staging_dir / "graph-changelog.md", max_chars=22000)
calendar_txt = read_opt(staging_dir / "calendar.txt", max_chars=3000)
corrections_pending = read_opt(ROOT / "CORRECTIONS_PENDING.md", max_chars=2000)

# Collect full research desk files (up to 14,000 chars each — never clip backstory to 2,600 chars!)
desk_files = sorted((staging_dir / "research").glob("0*.md")) if (staging_dir / "research").exists() else []
if desk_files:
    desk_blocks = [f"=== DESK {p.name} ===\n{read_opt(p, max_chars=14000)}" for p in desk_files]
    desks_full = "\n\n".join(desk_blocks)
else:
    desks_full = read_opt(staging_dir / "intel.md", max_chars=45000)

if not desks_full.strip():
    raise RuntimeError(f"No intel desk files or intel.md found in {staging_dir}")

# Previous brief for continuity/deduplication awareness
prev_briefs = sorted(
    p for p in (ROOT / "briefs").glob("*-morning.md")
    if p.name != f"{run_date}-{edition}.md" and not p.name.endswith("-verification.md")
)
prev_brief_text = read_opt(prev_briefs[-1], max_chars=3000) if prev_briefs else "(None)"

# Compact market-data.json into key assets + macro + alerts
mkt_compact = {}
if mkt_json_raw:
    try:
        md_obj = json.loads(mkt_json_raw)
        mkt_compact = {
            "pulled_ist": md_obj.get("pulled_ist"),
            "macro": md_obj.get("macro", {}),
            "alerts_and_key": [
                {
                    "name": a["name"],
                    "ticker": a["ticker"],
                    "price": round(a["price"], 3) if isinstance(a.get("price"), (int, float)) else a.get("price"),
                    "1d": round(a["delta_1d"], 2) if isinstance(a.get("delta_1d"), (int, float)) else None,
                    "1m": round(a["delta_1m"], 2) if isinstance(a.get("delta_1m"), (int, float)) else None,
                    "date": a.get("date"),
                    "roll_warning": a.get("roll_warning", False),
                }
                for a in md_obj.get("assets", [])
                if a.get("alert")
                or a.get("category") in ("energy", "energy_contract", "bond")
                or a.get("ticker") in (
                    "GC=F", "SI=F", "^GSPC", "^SOX", "^VIX", "^NSEI", "^NSEBANK",
                    "^KS11", "^TWII", "^N255", "^N225", "INR=X", "DX-Y.NYB", "NVDA", "BTC-USD",
                )
            ],
            "errors": md_obj.get("errors", []),
        }
    except Exception:
        mkt_compact = {"raw_note": "market-data.json parse fallback"}

try:
    day_num = (date.fromisoformat(run_date) - date(2026, 2, 28)).days + 1
except Exception:
    day_num = "?"

substance_packet = {
    "date": run_date,
    "edition": edition,
    "day_of_conflict": day_num,
    "graph_meta": meta,
    "exchange_calendar": calendar_txt,
    "corrections_pending": corrections_pending,
    "market_data_compact": mkt_compact,
}
packet_json = json.dumps(substance_packet, indent=2, ensure_ascii=False)
(out_dir / "brief_substance_packet.json").write_text(packet_json, encoding="utf-8")
log(
    f"Inputs loaded: packet={len(packet_json):,} chars | desks={len(desk_files) or 'intel.md'} "
    f"({len(desks_full):,} chars) | markets={len(mkt_md):,} | changelog={len(changelog_md):,} | "
    f"models: selector={cos_model}, writer={writer_model}, verifier={verifier_model}"
)

# ---------------------------------------------------------------------------
# Phase 1: Story Selector & CoS Evidence Slicer
# ---------------------------------------------------------------------------
phase(f"1. Story Selector & CoS Evidence Slicer [{cos_model}]")

SELECTOR_SCHEMA = {
    "type": "object",
    "properties": {
        "cross_desk_conflicts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "topic": {"type": "string"},
                    "side_a": {"type": "string"},
                    "side_b": {"type": "string"},
                    "ruling": {"type": "string"},
                },
                "required": ["topic", "side_a", "side_b", "ruling"],
            },
        },
        "script_anomalies_excluded": {"type": "array", "items": {"type": "string"}},
        "single_source_or_headline_only_excluded": {"type": "array", "items": {"type": "string"}},
        "selected_stories": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "section_group": {"type": "string"},
                    "topic_label": {"type": "string"},
                    "provenance": {"type": "string", "enum": ["CONFIRMED", "REPORTED", "CLAIMED"]},
                    "action_or_rhetoric": {"type": "string", "enum": ["ACTION", "RHETORIC", "PREPARATION", "ABSENCE", "MARKET_DATA"]},
                    "cause_to_effect": {"type": "string"},
                    "context": {"type": "string"},
                    "verified_facts_and_names": {"type": "string"},
                    "why_it_matters": {"type": "string"},
                    "watch_if_critical": {"type": "string"},
                },
                "required": [
                    "section_group",
                    "topic_label",
                    "provenance",
                    "action_or_rhetoric",
                    "cause_to_effect",
                    "context",
                    "verified_facts_and_names",
                    "why_it_matters",
                    "watch_if_critical",
                ],
            },
        },
        "what_didnt_happen": {"type": "string"},
        "shipping_physical_ground_truth": {"type": "string"},
        "deployment_ground_truth": {
            "type": "object",
            "properties": {
                "overall_stance": {"type": "string"},
                "conditions": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "condition_plain": {"type": "string"},
                            "status": {"type": "string", "enum": ["Met", "Not met", "Narrowing"]},
                            "verified_reading": {"type": "string"},
                        },
                        "required": ["condition_plain", "status", "verified_reading"],
                    },
                },
                "tactical_note": {"type": "string"},
            },
            "required": ["overall_stance", "conditions", "tactical_note"],
        },
        "signal_candidate": {"type": "string"},
        "watching_next": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"when": {"type": "string"}, "detail": {"type": "string"}},
                "required": ["when", "detail"],
            },
        },
        "desk_ledger_notes": {"type": "string"},
    },
    "required": [
        "cross_desk_conflicts",
        "script_anomalies_excluded",
        "single_source_or_headline_only_excluded",
        "selected_stories",
        "what_didnt_happen",
        "shipping_physical_ground_truth",
        "deployment_ground_truth",
        "signal_candidate",
        "watching_next",
        "desk_ledger_notes",
    ],
}

t1 = time.monotonic()
shortlist = await agent(
    f"""{OFFLINE_GUARD}

Follow this canonical skill strictly:
{skill_cos}

DATE: {run_date} | EDITION: {edition} | DAY OF CONFLICT: {day_num}

=== PREVIOUS BRIEF (FOR CONTINUITY — READER FOLLOWS THIS CRISIS DAILY) ===
{prev_brief_text}

=== SUBSTANCE PACKET (MARKET DATA + CALENDAR + GRAPH META) ===
{packet_json}

=== FULL RESEARCH DESKS ===
{desks_full}

=== MARKETS.MD ===
{mkt_md}

=== GRAPH CHANGELOG ===
{changelog_md}

Select 5–9 distinct, single-event stories (strict max 10) balanced ~50/50 between war/diplomacy/shipping and energy/markets/India.
Split unrelated events into separate entries in `selected_stories` (never glue 2–3 events into one!).
For every story, verify `cause_to_effect`, preserve exact names/dates/numbers/both sides in `verified_facts_and_names`, and explain `why_it_matters`.
For optional fields, follow the strict "Earn Its Place" rule:
- `context`: Leave as empty string `""` by default. Populate ONLY (target 2–4 stories total) when a regular daily reader would miss a critical nuance: (1) new actor or stance shift, (2) counter-intuitive/technical mechanism explaining a surprising move, or (3) a dormant thread (>7 days quiet) returning. NEVER re-explain Day-1 crisis basics (Hormuz, Houthis, OPEC, US blockade, RBI 2–6% target).
- `watch_if_critical`: Leave as empty string `""` by default. Populate ONLY (target 0–2 stories total) for a high-stakes, unscheduled fork specific to that story. Put all dated checkpoints ONCE in top-level `watching_next` (zero internal graph jargon!).""",
    schema=SELECTOR_SCHEMA,
    role=f"Story Selector & CoS [{cos_model}]",
    model=cos_model,
)
sel_s = round(time.monotonic() - t1, 2)
shortlist_json = json.dumps(shortlist, indent=2, ensure_ascii=False)
(out_dir / "curated-shortlist.json").write_text(shortlist_json + "\n", encoding="utf-8")
# Also keep reconciliation.json for backwards audit compatibility
(out_dir / "reconciliation.json").write_text(shortlist_json + "\n", encoding="utf-8")
log(
    f"Selector [{cos_model}] done in {sel_s}s: {len(shortlist['selected_stories'])} distinct stories | "
    f"shortlist={len(shortlist_json):,} chars | conflicts={len(shortlist['cross_desk_conflicts'])}"
)

# ---------------------------------------------------------------------------
# Phase 2, 2B & 3: Structured Card Writer -> Deterministic Renderer -> Verifier
# ---------------------------------------------------------------------------
CARD_SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "context": {"type": "string"},
        "what_happened": {"type": "string"},
        "why_it_matters": {"type": "string"},
        "watch": {"type": "string"},
    },
    "required": ["headline", "context", "what_happened", "why_it_matters", "watch"],
}

BRIEF_DATA_SCHEMA = {
    "type": "object",
    "properties": {
        "date": {"type": "string"},
        "day_of_conflict": {"type": "integer"},
        "subtitle": {"type": "string"},
        "takeaways": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"label": {"type": "string"}, "text": {"type": "string"}},
                "required": ["label", "text"],
            },
        },
        "story_sections": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "heading": {"type": "string"},
                    "points": {"type": "array", "items": CARD_SCHEMA},
                },
                "required": ["heading", "points"],
            },
        },
        "what_didnt_happen": {"type": "string"},
        "market_rows": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "asset": {"type": "string"},
                    "plain_label": {"type": "string"},
                    "level": {"type": "string"},
                    "move": {"type": "string"},
                    "war_driven": {"type": "string"},
                    "meaning": {"type": "string"},
                },
                "required": ["asset", "plain_label", "level", "move", "war_driven", "meaning"],
            },
        },
        "shipping_check": {"type": "string"},
        "signal_headline": {"type": "string"},
        "signal_body": {"type": "string"},
        "deployment_check": {
            "type": "object",
            "properties": {
                "stance": {"type": "string"},
                "why_these_rules": {"type": "string"},
                "conditions": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "rule": {"type": "string"},
                            "status": {"type": "string"},
                            "reading": {"type": "string"},
                        },
                        "required": ["rule", "status", "reading"],
                    },
                },
                "bottom_line": {"type": "string"},
            },
            "required": ["stance", "why_these_rules", "conditions", "bottom_line"],
        },
        "watching_next": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"when": {"type": "string"}, "detail": {"type": "string"}},
                "required": ["when", "detail"],
            },
        },
        "prior_brief_note": {"type": "string"},
        "desk_ledger_md": {"type": "string"},
    },
    "required": [
        "date",
        "day_of_conflict",
        "subtitle",
        "takeaways",
        "story_sections",
        "what_didnt_happen",
        "market_rows",
        "shipping_check",
        "signal_headline",
        "signal_body",
        "deployment_check",
        "watching_next",
        "prior_brief_note",
        "desk_ledger_md",
    ],
}

VERIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["PASS", "FLAG", "FAIL"]},
        "claims_checked": {"type": "integer"},
        "critical_issues": {"type": "array", "items": {"type": "string"}},
        "minor_issues": {"type": "array", "items": {"type": "string"}},
        "unexplained_jargon": {"type": "array", "items": {"type": "string"}},
        "clarity_score_out_of_10": {"type": "number"},
        "corrected_brief_markdown": {"type": "string"},
        "verification_report_markdown": {"type": "string"},
    },
    "required": [
        "status",
        "claims_checked",
        "critical_issues",
        "minor_issues",
        "unexplained_jargon",
        "clarity_score_out_of_10",
        "corrected_brief_markdown",
        "verification_report_markdown",
    ],
}

market_compact_str = json.dumps(mkt_compact, indent=2, ensure_ascii=False)
verify_history = []
rewrite_feedback = ""
final_brief = ""
final_ledger = ""
final_verify = None
final_stats = {}
rewrite_count = 0

for attempt in range(1, max_rewrites + 2):
    if attempt > 1:
        rewrite_count = attempt - 1
    phase(f"2.{attempt} Plain-English Story Card Writer v4.1 [{writer_model}]")
    fb_block = f"\n\n=== SURGICAL FIXES REQUIRED (ATTEMPT {attempt}) ===\n{rewrite_feedback}" if rewrite_feedback else ""

    t_w = time.monotonic()
    brief_data = await agent(
        f"""{OFFLINE_GUARD}

Follow this canonical skill strictly:
{skill_writer}

DATE: {run_date} | EDITION: {edition} | DAY OF CONFLICT: {day_num}

=== CURATED STAGE-1 STORY SHORTLIST (YOUR ONLY STORY SOURCE) ===
{shortlist_json}

=== COMPACT MARKET DATA (FOR `market_rows`) ===
{market_compact_str}

=== EXCHANGE CALENDAR (SKIP HOLIDAYS!) ===
{calendar_txt}

=== PENDING CORRECTIONS TO PRIOR BRIEF ===
{corrections_pending or "(None)"}
{fb_block}

Fill the structured JSON Story Card schema (v4.1: 2-Part Default + Earned Context/Watch) in crystal-clear, jargon-free English:
- 3–4 numbered plain-English items in `takeaways` (war, markets/energy, India cash-deployment stance).
- 5–9 distinct single-event story cards (hard max 10) grouped into 2–3 clear `story_sections`, paced at 65–135w/card (hard cap 205w/card; total brief target 1,200–2,100w):
  - Mandatory: `headline` (<=22w), `what_happened` (30–65w), `why_it_matters` (20–45w). Fold short definitions inline in 3–5 words instead of writing a separate Context line.
  - Optional `context` (set to `""` on most cards! Target 2–4 cards/brief): Include ONLY for (1) a new actor/stance shift, (2) a counter-intuitive or technical nuance explaining a surprising move, or (3) a dormant thread (>7 days quiet) returning. NEVER re-explain Day-1 crisis basics (Hormuz, Houthis, OPEC, US blockade, RBI 2–6% target).
  - Optional `watch` (set to `""` on most cards! Target 0–2 cards/brief): Include ONLY for a high-stakes, unscheduled fork specific to that story. NEVER duplicate dated items already in `watching_next`, and NEVER write generic "watch whether tensions rise" filler or contrived rolling-clock math.
- ZERO unexplained acronyms, tickers, or insider jargon (`OSP`, `CBOE ^TNX`, `par print`, `HY OAS`, `10-Q`, `SOX`, `FOMC`, `bps`, `3-night strike-campaign window`, `deployment gates`, `leg (b)`). Use everyday English or explain any technical term inline on first use!
- NEVER glue two unrelated events into one card or use `Simultaneously`, `Meanwhile`, or `Separately` inside `what_happened`.
- `market_rows` (6–10 rows): use plain-English asset names + a real 15–35 word plain-English `meaning` explaining both what moved AND why it matters.
- `deployment_check`: MUST explain `why_these_rules` in plain English and provide exact 3 condition rows matching `deployment_ground_truth`.
- Do NOT include `Context:`, `What happened:`, `Why it matters:`, or `Watch:` prefixes or bold markup inside JSON field values (Python renders all labels and formatting cleanly).
- Put operational audit notes (edge weights, roll exclusions, holiday checks) into `desk_ledger_md`, NOT the reader brief.""",
        schema=BRIEF_DATA_SCHEMA,
        role=f"Card Writer v{attempt} [{writer_model}]",
        model=writer_model,
    )
    write_s = round(time.monotonic() - t_w, 2)
    brief_data["date"] = run_date
    brief_data["day_of_conflict"] = day_num if isinstance(day_num, int) else 0
    final_ledger = brief_data.get("desk_ledger_md") or ""
    (out_dir / "brief-data.json").write_text(json.dumps(brief_data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # Phase 2B: Deterministic Python Renderer & Mechanical Linter (0 tokens)
    phase(f"2B.{attempt} Deterministic Python Renderer & Linter")
    crit_lint, warn_lint, stats = render_brief.lint_brief_data(brief_data, edition)
    rendered_md = render_brief.render_markdown(brief_data, edition)
    (out_dir / "brief-draft.md").write_text(rendered_md, encoding="utf-8")
    final_stats = stats
    log(
        f"Rendered v{attempt} ({write_s}s): {stats['total_words']}w | {stats['total_points']} cards "
        f"({stats.get('cards_with_context', 0)} ctx, {stats.get('cards_with_watch', 0)} watch) | "
        f"max_card={stats['max_point_words']}w | py_crit={len(crit_lint)} | py_warn={len(warn_lint)}"
    )

    # Phase 3: Reasoning Red-Team & Plain-English Verifier
    phase(f"3.{attempt} Reasoning Red-Team & Plain-English Verifier [{verifier_model}]")
    lint_report = json.dumps({"stats": stats, "critical_lint_errors": crit_lint, "warnings": warn_lint}, indent=2)
    t_v = time.monotonic()
    ver_res = await agent(
        f"""{OFFLINE_GUARD}

Follow this canonical skill strictly:
{skill_verify}

DATE: {run_date} | EDITION: {edition} | DAY OF CONFLICT: {day_num}

=== RENDERED BRIEF TO AUDIT ===
{rendered_md}

=== DETERMINISTIC PYTHON LINT REPORT (ANY `critical_lint_errors` MUST TRIGGER `FAIL`) ===
{lint_report}

=== STAGE-1 CURATED SHORTLIST (GROUND TRUTH FOR STORIES, PROVENANCE, DEPLOYMENT & CAUSE->EFFECT) ===
{shortlist_json}

=== COMPACT MARKET DATA (GROUND TRUTH FOR NUMBERS) ===
{market_compact_str}

=== EXCHANGE CALENDAR ===
{calendar_txt}

Execute all 6 checks (V1–V6). Be ruthless on:
1. Factual/numeric provenance (no contract-roll errors, no Treasury yield mix-ups, exact calendar dates, no paraphrases in quotes).
2. Causal economics (never confuse bond prices vs yields or invert supply/demand).
3. Epistemic tag discipline & exact 3-condition India Cash-Deployment scoring.
4. Plain-English clarity & opt-in Context/Watch discipline (FAIL if >=3 unexplained acronyms/jargon terms appear anywhere, >=2 cards use opaque wire buzzwords, >=2 cards omit truly needed context on a new actor/counter-intuitive nuance, OR >=4 cards bloat the brief with Day-1 crisis-basics boilerplate or duplicate Section IV dates into card Watch lines). Do NOT demand Context/Watch on routine daily crisis cards where What happened + Why it matters is already crystal clear!

If PASS or FLAG (allowed ONLY when Python `critical_lint_errors` is EMPTY and `unexplained_jargon` has <3 items), apply minor inline polish into `corrected_brief_markdown` and append the canonical verification footer line:
`*Verified ({{STATUS}}): {{N}} claims checked, {{M}} correction(s) applied, clarity {{T}}/10 — report: briefs/{run_date}-{edition}-verification.md*`
If FAIL, list exact surgical JSON fixes for the Card Writer in `critical_issues`.""",
        schema=VERIFY_SCHEMA,
        role=f"Verifier v{attempt} [{verifier_model}]",
        model=verifier_model,
    )
    ver_s = round(time.monotonic() - t_v, 2)

    # Hard code gates: never allow PASS/FLAG if Python linter failed OR >=3 unexplained jargon items remained
    jargon_items = list(ver_res.get("unexplained_jargon") or [])
    if crit_lint and ver_res["status"] in ("PASS", "FLAG"):
        ver_res["status"] = "FAIL"
        ver_res["critical_issues"] = list(crit_lint) + list(ver_res.get("critical_issues") or [])
    if len(jargon_items) >= 3 and ver_res["status"] in ("PASS", "FLAG"):
        ver_res["status"] = "FAIL"
        ver_res["critical_issues"] = list(ver_res.get("critical_issues") or []) + [
            f"Plain-English gate failed: {len(jargon_items)} unexplained acronyms/jargon terms found ({', '.join(jargon_items[:6])}). Replace with plain English or explain clearly on first use."
        ]

    verify_history.append({
        "attempt": attempt,
        "write_s": write_s,
        "verify_s": ver_s,
        "render_stats": stats,
        "py_crit": crit_lint,
        "py_warn": warn_lint,
        "status": ver_res["status"],
        "claims_checked": ver_res["claims_checked"],
        "critical_issues": ver_res["critical_issues"],
        "minor_issues": ver_res["minor_issues"],
        "unexplained_jargon": jargon_items,
        "clarity_score": ver_res["clarity_score_out_of_10"],
    })
    final_verify = ver_res
    log(
        f"Verifier v{attempt} ({ver_s}s): STATUS={ver_res['status']} | checked={ver_res['claims_checked']} | "
        f"critical={len(ver_res['critical_issues'])} | minor={len(ver_res['minor_issues'])} | "
        f"jargon={len(jargon_items)} | clarity={ver_res['clarity_score_out_of_10']}/10"
    )

    if ver_res["status"] in ("PASS", "FLAG"):
        final_brief = (ver_res.get("corrected_brief_markdown") or rendered_md).strip()
        if "*Verified (" not in final_brief:
            footer = (
                f"\n\n---\n*Verified ({ver_res['status']}): {ver_res['claims_checked']} claims checked, "
                f"{len(ver_res['minor_issues'])} correction(s) applied, clarity {ver_res['clarity_score_out_of_10']}/10 "
                f"— report: `briefs/{run_date}-{edition}-verification.md`*"
            )
            final_brief = final_brief.rstrip() + footer
        break

    rewrite_feedback = "\n".join(
        f"- {c}" for c in (list(crit_lint) + list(ver_res["critical_issues"]) + [f"Unexplained jargon: {j}" for j in jargon_items])
    )
    final_brief = rendered_md

# Write final outputs
brief_out.write_text(final_brief.rstrip() + "\n", encoding="utf-8")
audit_out.write_text((final_ledger or shortlist.get("desk_ledger_notes", "")).rstrip() + "\n", encoding="utf-8")
verify_md_out.write_text(final_verify["verification_report_markdown"].rstrip() + "\n", encoding="utf-8")

# Build receipt compatible with scripts/run-crisis-brief-agy.sh (final_verify.status & final_verify.fails)
verify_receipt = {
    "date": run_date,
    "edition": edition,
    "mode": mode,
    "workflow_version": "v4.1-earned-context-cards",
    "models": {"selector": cos_model, "writer": writer_model, "verifier": verifier_model},
    "total_elapsed_s": round(time.monotonic() - t_total, 2),
    "brief_words": render_brief.wc(final_brief),
    "brief_lines": len(final_brief.splitlines()),
    "render_stats": final_stats,
    "rewrites": rewrite_count,
    "final_verify": {
        "status": final_verify["status"],
        "items_checked": final_verify["claims_checked"],
        "fails": final_verify["critical_issues"],
        "flags": final_verify["minor_issues"],
        "unexplained_jargon": final_verify["unexplained_jargon"],
        "editorial_score_1_to_10": final_verify["clarity_score_out_of_10"],
    },
    "history": verify_history,
}
verify_json_out.write_text(json.dumps(verify_receipt, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

log(
    f"DONE in {verify_receipt['total_elapsed_s']}s | STATUS={final_verify['status']} | "
    f"brief={brief_out} ({verify_receipt['brief_words']}w / {verify_receipt['brief_lines']}L) | "
    f"clarity={final_verify['clarity_score_out_of_10']}/10 | verify={verify_json_out}"
)
