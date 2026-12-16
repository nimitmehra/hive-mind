#!/usr/bin/env python3
"""
generate-podcast-crisis.py — V2 Two-Host Conversational Audio Brief Generator for Hive Mind
(West Asia Crisis + Energy + Global Markets + India).

V2 Craft & Audio Engineering Architecture (synthesized from NotebookLM Deep Dive audio audits):
  - Adaptive Runtime: Content-driven (~7.5–10.5 min, ~1,250–1,650 words) across 4–5 connected
    narrative acts (~290–350 words each, strictly under Gemini TTS's ~380-word speaker-lock cap).
    Scales cleanly to cover 100% of the brief without rushing or padding.
  - Fact Presentation: Curiosity paradox cold open (no 47s spoiler dump), one causal spine,
    contrast-then-question bridges, everyday plain-English analogies for hard mechanisms,
    audio-friendly number rounding on secondary stats (exact decimals on anchor gauges),
    and de-bulletized 3-rule India Cash-Deployment Check + full upcoming calendar.
  - Conversational Rhythm: Accordion cadence mixing punchy 2–7 word reactions ("Wait—a third?!")
    with 30–55 word mechanism unpacks, spoken contractions, and natural pause punctuation.
  - Voice Modulation & Loudness Range (LRA):
      * Gemini Multi-Speaker TTS (`gemini-2.5-flash-preview-tts`, `Charon` + `Kore`) with
        studio-continuity lock + within-act emotional modulation cues (grave/slower on human
        cost, wry/curious lift on paradoxes, decisive clarity on Cash Check).
      * Proactive >380w turn-boundary split guard + empty-audio split fallback.
      * Pre-TTS phonetic pronunciation normalization (keeps clean spelling in .script.json).
      * 400ms natural breath pauses between acts + gentle inter-act level alignment (±1.5 dB
        preserved so somber acts stay naturally softer) + transparent linear `-16 LUFS` gain
        and peak safety limiter (preserves natural LRA ~4.5–5.5+ LU instead of single-pass
        dynamic loudnorm compression).
  - Zero third-party Python packages (pure stdlib + ffmpeg).

Usage:
    # Generate V2 script + MP3 from a verified brief:
    python3 scripts/generate-podcast-crisis.py \
        --date 2026-12-15 \
        --edition morning \
        --brief briefs/2026-12-15-morning.md \
        --output briefs/audio/2026-12-15-morning-v2.mp3

    # Also deliver to Telegram via sendAudio:
    python3 scripts/generate-podcast-crisis.py ... --send-telegram

    # Reuse an existing script JSON (skips LLM script writing):
    python3 scripts/generate-podcast-crisis.py \
        --date 2026-12-15 \
        --script-json briefs/audio/2026-12-15-morning-v2.script.json \
        --output briefs/audio/2026-12-15-morning-v2.mp3
"""
from __future__ import annotations

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import date as dt_date
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
import tempfile
import time
from typing import Any
import urllib.error
import urllib.request
import wave

REPO = Path(__file__).resolve().parent.parent
DEFAULT_TTS_MODEL = "gemini-2.5-flash-preview-tts"
SPEAKER_LOCK_MAX_WORDS = 380

# Charon (warm, unmistakably male) + Kore (crisp, sharp female) — eliminates Puck/Kore gender-swap bug
ACCENT_PROFILES: dict[str, dict[str, Any]] = {
    "in": {
        "host_a": ("Rohan", "Charon"),
        "host_b": ("Priya", "Kore"),
        "lang_dir": (
            "Perform this two-host geopolitical and markets podcast act in crisp, natural, modern "
            "Indian English — like Acquired FM meets NotebookLM Deep Dive hosted by two sharp "
            "Mumbai/Bengaluru studio peers: Rohan (warm, grounded baritone male, mid-30s) and "
            "Priya (crisp, expressive, inquisitive female, early-to-mid 30s). "
            "Keep the EXACT same close-mic studio presence and vocal warmth throughout. "
            "Deliver rich, genuine vocal modulation and dynamic range: drop quieter and slower with "
            "respectful gravity on human casualties or military strikes; brighten with wry curiosity, "
            "subtle disbelief, and conversational lift on market paradoxes and policy twists; take "
            "real half-second breathing pauses after big numbers, analogies, and punchlines. "
            "Short 2-6 word reactions should land briskly and naturally right off the co-host's line. "
            "NEVER sound like two newsreaders taking metronomic turns, NEVER rush through numbers."
        ),
        "simple_dir": (
            "Perform this natural two-host Indian English podcast conversation between Rohan and Priya "
            "with warm studio chemistry, expressive pitch variation, and natural breathing pauses."
        ),
        "script_lang": (
            "LANGUAGE: Crisp, natural spoken Indian English — two sharp Mumbai/Bengaluru macro and "
            "geopolitics peers talking across a studio mic. Keep Indian terms natural for the ear "
            "(crore, rupee, Nifty 50, RBI, Petronet, GAIL). ALWAYS use spoken contractions "
            "(Let's, It's, That's, Here's, don't, won't, didn't, we'll) — NEVER stiff written "
            "forms like 'Let us' or 'do not'."
        ),
    },
    "intl": {
        "host_a": ("Alex", "Charon"),
        "host_b": ("Maya", "Kore"),
        "lang_dir": (
            "Perform this two-host geopolitical and markets podcast act like NotebookLM Deep Dive "
            "meets The Economist: Alex (warm, grounded baritone male) and Maya (crisp, expressive, "
            "inquisitive female) talking across a studio table. Keep the EXACT same close-mic studio "
            "presence throughout. Deliver rich vocal modulation and dynamic range: drop quieter and "
            "slower on human casualties or kinetic attacks; lift with genuine curiosity and wry humor "
            "on market paradoxes; take brief natural breaths after big revelations and analogies. "
            "Short 2-6 word reactions should snap naturally off the co-host's line."
        ),
        "simple_dir": (
            "Perform this natural two-host podcast conversation between Alex and Maya with warm studio "
            "chemistry, expressive pitch variation, and natural breathing pauses."
        ),
        "script_lang": (
            "LANGUAGE: Crisp, natural spoken international English — two sharp geopolitical and macro "
            "insiders thinking through a puzzle together on mic. Keep Indian figures clear for the ear "
            "(crore, rupee, Nifty 50, RBI). ALWAYS use spoken contractions (Let's, It's, That's, Here's, "
            "don't, won't, we'll) — NEVER stiff written forms like 'Let us'."
        ),
    },
}

# Surgical phonetic normalizations applied ONLY to text sent to Gemini TTS
# (the saved .script.json preserves clean, readable spelling).
TTS_PRONUNCIATION_MAP: tuple[tuple[str, str], ...] = (
    (r"\bPetronet\b", "Petro-net"),
    (r"\bCheniere\b", "Sheh-neer"),
    (r"\bQatarEnergy\b", "Qatar Energy"),
    (r"\bJanta\b", "Jaan-taa"),
    (r"\bShmustar\b", "Shmoos-tar"),
    (r"\bKhasab\b", "Kha-saab"),
    (r"\bLimah\b", "Lee-mah"),
    (r"\bEisenkot\b", "Eye-zen-coat"),
    (r"\bRezaei\b", "Reh-zai"),
    (r"\bBekaa\b", "Beh-kaa"),
    (r"\bHouthi\b", "Hoo-thee"),
    (r"\bHormuz\b", "Hor-mooz"),
)


def prepare_tts_dialogue(dialogue: str) -> str:
    """Apply surgical phonetic hints for TTS clarity without altering stored script JSON."""
    out = dialogue
    for pattern, repl in TTS_PRONUNCIATION_MAP:
        out = re.sub(pattern, repl, out)
    return out


def sanitize_dialogue(dialogue: str, host_a: str, host_b: str) -> str:
    """Strip stray markdown or bracketed stage tags that Gemini TTS could read aloud."""
    text = dialogue.replace("**", "").replace("__", "").replace("`", "")
    text = re.sub(r"\s*\[[A-Za-z][A-Za-z0-9 ,\-]{0,30}\]", "", text)
    lines = []
    for raw_ln in text.splitlines():
        ln = raw_ln.strip()
        if not ln:
            continue
        ln = re.sub(rf"^({re.escape(host_a)}|{re.escape(host_b)})\s*:\s*", r"\1: ", ln)
        lines.append(ln)
    return "\n".join(lines)


def build_script_schema(host_a: str, host_b: str) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "episode_title": {"type": "string"},
            "paradox_hook": {
                "type": "string",
                "description": (
                    "The single sharpest contradiction or curiosity hook in today's brief "
                    "to open the episode cold in 15–25 seconds (NO full summary spoiler)."
                ),
            },
            "causal_spine": {
                "type": "string",
                "description": (
                    "1–2 sentences tracing the connecting thread linking today's kinetic/geopolitical "
                    "headlines, energy supply mechanics, global market shock, and India's impact."
                ),
            },
            "analogies": {
                "type": "array",
                "minItems": 2,
                "maxItems": 4,
                "items": {"type": "string"},
                "description": (
                    "2–4 crisp, sticky plain-English analogies/mental models unpacking the hardest "
                    "economic or supply-chain mechanisms in today's brief (e.g., storage 'savings account', "
                    "specialized LNG cooling terminals vs. crude tankers, 5% US Treasury capital magnet)."
                ),
            },
            "covered_headlines": {
                "type": "array",
                "items": {"type": "string"},
                "description": (
                    "List of EVERY #### story headline from Section I covered in the script "
                    "(must include 100% of them — zero omissions)."
                ),
            },
            "chapters": {
                "type": "array",
                "minItems": 4,
                "maxItems": 5,
                "items": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string"},
                        "energy_cue": {
                            "type": "string",
                            "description": (
                                "1–2 sentence within-act vocal modulation note (keep the exact same "
                                "close-mic studio voices; specify where to soften/slow for serious "
                                "human cost vs. brighten with wry curiosity or pause before punchlines)."
                            ),
                        },
                        "dialogue": {
                            "type": "string",
                            "description": (
                                f"Two-host conversational transcript (~290–350 words; HARD CAP 360 words) "
                                f"using ONLY '{host_a}:' and '{host_b}:' prefixes. ACCORDION RHYTHM: "
                                "mix 20–35% short punchy reactions (2–7 words like 'Wait—a third?!', "
                                "'Over Riyadh.', 'Right, here's why.') with fuller 30–55 word mechanism "
                                "explanations (never >65 words in one turn). Spoken contractions only "
                                "(never 'Let us'). Use natural '—' and '...' for studio breathing pauses. "
                                "Zero markdown, zero bracketed stage tags."
                            ),
                        },
                    },
                    "required": ["title", "energy_cue", "dialogue"],
                },
            },
        },
        "required": [
            "episode_title",
            "paradox_hook",
            "causal_spine",
            "analogies",
            "covered_headlines",
            "chapters",
        ],
    }


def get_api_key() -> str:
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if key:
        return key.strip()
    candidates = [
        REPO / "google_api_key.txt",
        REPO / "gemini_api_key.txt",
        REPO / ".env",
        REPO / ".notifications.env",
        REPO.parent / "NSE-Tracker" / "google_api_key.txt",
        REPO.parent / "US-Stock-Tracker" / ".notifications.env",
        REPO.parent / "US-Stock-Tracker" / ".env",
    ]
    for p in candidates:
        if not p.exists():
            continue
        txt = p.read_text(encoding="utf-8", errors="replace").strip()
        if not txt:
            continue
        if p.name.endswith("_key.txt"):
            return txt.splitlines()[0].strip()
        for ln in txt.splitlines():
            ln = ln.strip()
            if ln.startswith(("GEMINI_API_KEY=", "GOOGLE_API_KEY=")):
                val = ln.split("=", 1)[1].strip().strip('"').strip("'")
                if val:
                    return val
    raise RuntimeError(
        "GEMINI_API_KEY / GOOGLE_API_KEY not found in env, google_api_key.txt, or .env"
    )


def extract_brief_headlines(brief_txt: str) -> list[str]:
    return [m.group(1).strip() for m in re.finditer(r"^####\s+(.+)$", brief_txt, re.MULTILINE)]


def unwrap_agy_script(parsed: Any) -> dict[str, Any]:
    """Unwrap agy --output-format json envelopes (structured_output / response / result)."""
    cur = parsed
    for _ in range(4):
        if isinstance(cur, str):
            cur = json.loads(cur)
        if not isinstance(cur, dict):
            break
        if "chapters" in cur and isinstance(cur["chapters"], list):
            return cur
        for key in ("structured_output", "result", "response"):
            if key in cur and cur[key]:
                cur = cur[key]
                break
        else:
            break
    return cur if isinstance(cur, dict) else {}


def audit_script(
    script_data: dict[str, Any],
    expected_headlines: list[str],
    host_a: str,
    host_b: str,
) -> tuple[dict[str, Any], list[str]]:
    """Run deterministic quality, rhythm, contraction, and coverage checks on the script."""
    chapters = [
        c for c in (script_data.get("chapters") or [])
        if isinstance(c, dict) and (c.get("dialogue") or "").strip()
    ]
    turn_words: list[int] = []
    act_words: list[int] = []
    full_text_parts: list[str] = []
    for ch in chapters:
        clean = sanitize_dialogue(ch["dialogue"], host_a, host_b)
        ch["dialogue"] = clean
        full_text_parts.append(clean)
        lines = [ln for ln in clean.splitlines() if ln.strip()]
        w_act = 0
        for ln in lines:
            body = ln.split(":", 1)[1].strip() if ":" in ln else ln
            wc = len(body.split())
            turn_words.append(wc)
            w_act += wc
        act_words.append(w_act)

    full_text = "\n".join(full_text_parts)
    total_words = sum(act_words)
    short_turns = sum(1 for w in turn_words if w <= 7)
    unpack_turns = sum(1 for w in turn_words if w >= 30)
    short_pct = round(100.0 * short_turns / len(turn_words), 1) if turn_words else 0.0
    stdev_w = round(statistics.stdev(turn_words), 1) if len(turn_words) > 1 else 0.0
    let_us_count = len(re.findall(r"\bLet us\b", full_text, re.I))
    stiff_count = len(re.findall(r"\b(?:Let us|we will|do not|cannot|It is not)\b", full_text))
    covered = script_data.get("covered_headlines") or []

    metrics = {
        "acts": len(chapters),
        "act_words": act_words,
        "total_words": total_words,
        "est_minutes": round(total_words / 160.0, 1),
        "total_turns": len(turn_words),
        "short_turns_le7w": short_turns,
        "short_pct": short_pct,
        "unpack_turns_ge30w": unpack_turns,
        "turn_stdev": stdev_w,
        "let_us_count": let_us_count,
        "stiff_uncontracted": stiff_count,
        "covered_headlines_logged": len(covered),
        "expected_headlines": len(expected_headlines),
    }

    issues: list[str] = []
    if len(chapters) < 4:
        issues.append(f"Too few acts ({len(chapters)}; expected 4–5).")
    if expected_headlines and len(covered) < len(expected_headlines):
        issues.append(
            f"Only {len(covered)}/{len(expected_headlines)} headlines logged in covered_headlines — must cover ALL."
        )
    if short_pct < 15.0:
        issues.append(
            f"Too metronomic: only {short_pct}% short reaction turns (<=7w); need 20–35% for Accordion Rhythm."
        )
    if unpack_turns < 4:
        issues.append(
            f"Too choppy: only {unpack_turns} fuller mechanism turns (>=30w); need at least 5–8 to unpack analogies cleanly."
        )
    if let_us_count > 0:
        issues.append(f"Found {let_us_count} stiff 'Let us' phrases — replace all with spoken contractions ('Let's').")
    if any(w > 375 for w in act_words):
        issues.append(f"Act word counts {act_words} exceed 375w cap (risks Gemini TTS speaker drift).")

    return metrics, issues


def build_script_prompt(
    brief_txt: str,
    headlines: list[str],
    run_date: str,
    edition: str,
    accent: str,
    retry_feedback: str = "",
) -> str:
    profile = ACCENT_PROFILES[accent]
    host_a = profile["host_a"][0]
    host_b = profile["host_b"][0]
    checklist_lines = "\n".join(f"  {i}. {h}" for i, h in enumerate(headlines, 1))
    try:
        spoken_date = dt_date.fromisoformat(run_date).strftime("%B %-d, %Y")
    except ValueError:
        spoken_date = run_date

    retry_block = (
        f"\nCRITICAL FIXES REQUIRED FROM PREVIOUS DRAFT AUDIT:\n{retry_feedback}\n"
        if retry_feedback
        else ""
    )

    return f"""Turn the verified West Asia Crisis Brief below ({spoken_date}, {edition} edition) into an addictive, deeply listenable, NotebookLM-caliber two-host podcast script that keeps **100% of our journalistic rigor, grounding, and India focus**.

TARGET RUNTIME & ADAPTIVE STRUCTURE:
- Let the content set the exact pace inside a natural **~7.5–10.5 minute** window (**~1,250–1,650 words total**): tighter on quieter news days, slightly roomier on dense days — NEVER speed-read to hit a rigid clock, and NEVER pad with fluff.
- Split into **4 connected narrative acts** (or **5 acts** if today's brief is unusually packed so every act stays comfortably inside **~290–350 words; HARD CAP 360 words per act**).

{profile['script_lang']}

MANDATORY 100% COVERAGE CHECKLIST — DO NOT DROP ANY ITEM:
Every single one of these {len(headlines)} stories MUST be covered cleanly:
{checklist_lines}
PLUS ALL OF THESE:
  - **What Didn't Happen** (quiet streaks / restraint / zero-clash baselines)
  - **Key Market Moves & War-Driven vs. Non-War split** (oil, gold, US 10Y yield, chips/VIX, tankers, Nifty 50, rupee)
  - **The Signal You Might Miss** (the non-obvious cross-asset thesis tying the day together)
  - **De-bulletized 3-Rule India Cash-Deployment Check** (all 3 conditions + exact Met/Not met/Narrowing statuses + tactical cash call + the 1-line *why* behind each safeguard)
  - **Every single upcoming dated checkpoint from Section IV** (and NEVER drop a cold concept in the calendar — if a date references an air-campaign window or safety clock, anchor its setup earlier in Act 1!)

CRAFT, PRESENTATION & VOICE-MODULATION RULES (THE NOTEBOOKLM UPGRADE):
1. **Curiosity Cold Open — NO 47-Second Spoiler Dump:**
   - Open Act 1 *in media res* with 3–4 punchy turns (~20 seconds) framing today's core paradox (`paradox_hook`) and teasing the stakes so the listener leans in immediately.
   - Do NOT recite all 8 stories and 9 stats in the first minute (that causes boring triple-repetition!). Let each story land freshly where it belongs in the causal arc, and save the concise bottom-line synthesis for the closing Act.
2. **Accordion Rhythm (KILL THE METRONOMIC PING-PONG!):**
   - **20–35% of all turns MUST be crisp, natural 2–7 word reactions, echoes, or skeptical prompts:** e.g., *"Wait—a third?!"*, *"Over Riyadh."*, *"Because of garlic?!"*, *"Zero clashes."*, *"Wait, really?"*, *"Right—and here's why."*
   - **Mix those with 30–55 word mechanism turns** whenever a host unpacks *how* or *why* something works (never >65 words in one turn).
   - Swap roles organically: one host drives the narrative beat while the other plays the curious listener-proxy asking the blunt question (*"Wait, if Hormuz is choked, why isn't oil at $120?"*), then flip roles on the next act.
3. **Narrative Glue & Contrast-Then-Question Bridges:**
   - NEVER use robotic newsletter transitions like *"Let us talk energy"* or *"Now let us look at global markets."*
   - Connect every Act via tension or paradox (*"So if oil traders are shrugging off ballistic missiles... why did Indian gas utilities just get hammered?"* / *"India looks shielded by that US trade deal—so why is the RBI's hands completely tied?"*).
4. **Sticky Everyday Analogies & Plain-English Mechanics:**
   - Include **2–4 vivid, grounded analogies** (`analogies`) to make complex mechanics unforgettable for the ear — e.g., drawing from storage as *"draining the savings account"*, LNG cooling terminals vs. crude tankers, semiconductor curbs pinching a *"digital nervous system"*, or a 5% US Treasury acting as a *"risk-free capital magnet."*
   - Translate specialist concepts inline in one natural breath (*"force majeure — basically an act-of-God clause letting a supplier pause deliveries"*).
5. **Write for Vocal Modulation & Real Breathing Room:**
   - **ALWAYS use spoken contractions** (`Let's`, `It's`, `That's`, `Here's`, `don't`, `won't`, `didn't`, `we'll`). ZERO stiff `"Let us"` or `"do not"`.
   - Use **em-dashes (`—`), ellipses (`...`), and crisp standalone sentences** right before twists, paradox reveals, and serious beats so Gemini TTS naturally modulates pitch and pauses to breathe.
   - **Calibrate gravity with care:** On missing sailors, vessel attacks, or civilian alerts, slow the cadence, drop into calm, respectful phrasing, and NEVER mix jokey metaphors into the same beat. On oil paradoxes, trade twists, and garlic blocking rate cuts, let genuine intellectual curiosity and wry lightness shine.
6. **Audio-Friendly Numbers (Keep Anchors Exact, Round Secondary Print Noise):**
   - Keep **exact figures** for the 4–5 anchor gauges and thresholds (`$85`, `4.86%`, `6.17%`, `₹92.18`, `24.61` / `<25`, `17%` tariff, `6.00%` repo, `2.75%` ECB, `₹33,000 crore`).
   - Make secondary movers effortless for the ear (*"nearly seventy-eight dollars"*, *"down over seven percent"*, *"just over three percent"*, *"around twenty-five thousand nine hundred"*, *"roughly seventeen hundred forty crore"*). Spell numbers naturally for speech (`eighty-five dollars`, `four point eight six percent`, `twenty twenty-seven`).
7. **100% Grounded Facts & Audio-First Hedging:**
   - Stick strictly to facts, numbers, names, causality, and dates in the brief. NEVER fabricate triggers, invert chronology (e.g., check exact dates of central-bank hikes vs. data releases!), or exaggerate.
   - Put hedges **BEFORE** reported/disputed claims (*"Reuters and CNBC reported, citing two sources..."*, *"Iran claimed mine blasts, though US Central Command flatly denied it"*).
   - Zero SEBI disclaimer, zero markdown (`**`, `*`), zero bullet points, zero bracketed stage cues (`[laughs]`, `[pause]`) inside `dialogue`. Prefix every turn strictly with `{host_a}:` or `{host_b}:`.
8. **4-Act Causal Blueprint (expand to 5 acts only if needed to stay ≤350w/act):**
   - **Act 1 — Curiosity Cold Open & *The Loud Noise* (Kinetic, Shipping, Regional Moves & *What Didn't Happen*):** 20s paradox cold open → maritime strikes, missing sailors (with real gravity), blacklist, mine denial, <10% Hormuz traffic & 5-day clock → Riyadh missile & Aramco intact → Israel/Lebanon strike → Rezaei threat vs. zero clashes → *What Didn't Happen* (quiet streaks, including the 25 strike-free nights on mainland Iran so Act 4's air-campaign date lands cleanly!).
   - **Act 2 — *The Oil Paradox vs. The Physical Gas Squeeze*:** Bridge from Act 1's kinetic noise to Brent holding calm near `$85` → Saudi wellhead cut vs. rising storage deliveries (analogy!) + 2027 surplus + Brent–WTI spread under `$10` + Frontline drop → sharp contrast pivot into QatarEnergy's one-third 2027 gas cut to Petronet, *force majeure* & why LNG isn't crude (analogy!), Petronet/GAIL drops + JPMorgan downgrade, and Cheniere's overnight gain.
   - **Act 3 — *The Real Market Shock, India's Trade Cushion & The Domestic Catch*:** Bridge into *The Signal You Might Miss* (Gold mild haven bid vs. Nvidia's *reported* China AI chip halt, `$35B` orders, US chips/VIX/Korea/Taiwan sell-off — analogy!) → sharp contrast pivot into India's Nifty holding nearly flat thanks to the Miami interim US trade pact (Goyal/Greer, `17%` tariff, duty-free generics, dairy/farm protected, `$500B` non-binding, FII inflows, rupee `₹92.18`) → cliffhanger pivot into India's `6.17%` Nov CPI (`9.04%` food/onions & garlic) keeping RBI on hold at `6.00%` through early 2027 after its Dec 4 hike.
   - **Act 4 — *De-Bulletized India Cash Check, Full Watchlist & Bookend Closer*:** Walk conversationally through all 3 cash-deployment rules (explaining *why* each safeguard matters — especially why a 5% US Treasury pulls foreign capital out of India — plus `Met` / `Met` / `Narrowing`, shutdown averted, flat high-yield bonds, VIX `<25`) → tactical bottom line (gradual dips, avoid gas utilities, pace around rates) → crisp, cleanly grouped run through ALL 5 upcoming dates from Section IV → 1-line full-circle punchline tying back to the cold open + warm sign-off.
{retry_block}
=== VERIFIED WEST ASIA CRISIS BRIEF ({run_date}, {edition}) ===
{brief_txt}
"""


def generate_script_via_agy(
    brief_path: Path,
    run_date: str,
    edition: str,
    accent: str,
    script_out: Path,
    effort: str = "medium",
) -> dict[str, Any]:
    brief_txt = brief_path.read_text(encoding="utf-8")
    headlines = extract_brief_headlines(brief_txt)
    profile = ACCENT_PROFILES[accent]
    host_a = profile["host_a"][0]
    host_b = profile["host_b"][0]
    schema = build_script_schema(host_a, host_b)
    agy = os.environ.get("AGY", "/Users/nimitmehra/.local/bin/agy")

    def _run_once(retry_feedback: str = "") -> dict[str, Any]:
        prompt = build_script_prompt(
            brief_txt, headlines, run_date, edition, accent, retry_feedback=retry_feedback
        )
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as sf:
            json.dump(schema, sf)
            schema_path = sf.name
        try:
            cmd = [
                agy,
                "--dangerously-skip-permissions",
                "--effort",
                effort,
                "--output-format",
                "json",
                "--json-schema",
                schema_path,
                f"-p={prompt}",
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, cwd=str(REPO))
            if proc.returncode != 0:
                raise RuntimeError(
                    f"agy exited {proc.returncode}: {(proc.stderr or proc.stdout)[:700]}"
                )
            return unwrap_agy_script(json.loads(proc.stdout.strip()))
        finally:
            Path(schema_path).unlink(missing_ok=True)

    parsed = _run_once()
    metrics, issues = audit_script(parsed, headlines, host_a, host_b)
    print(f"[podcast] Draft 1 audit: {json.dumps(metrics)}", flush=True)
    if issues:
        print(f"[podcast] Draft 1 polish needed: {'; '.join(issues)}", flush=True)
        parsed2 = _run_once("\n".join(f"- {x}" for x in issues))
        metrics2, issues2 = audit_script(parsed2, headlines, host_a, host_b)
        print(f"[podcast] Draft 2 audit: {json.dumps(metrics2)}", flush=True)
        if len(issues2) <= len(issues) and (parsed2.get("chapters") or []):
            parsed, metrics, issues = parsed2, metrics2, issues2
        if issues:
            print(f"[podcast] WARN remaining soft notes: {'; '.join(issues)}", flush=True)

    script_out.parent.mkdir(parents=True, exist_ok=True)
    script_out.write_text(json.dumps(parsed, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return parsed


def _call_gemini_tts_once(
    text_prompt: str,
    api_key: str,
    host_a: tuple[str, str],
    host_b: tuple[str, str],
    model: str,
    temperature: float,
) -> tuple[bytes, str, str]:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": text_prompt}]}],
        "generationConfig": {
            "temperature": temperature,
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "multiSpeakerVoiceConfig": {
                    "speakerVoiceConfigs": [
                        {
                            "speaker": host_a[0],
                            "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": host_a[1]}},
                        },
                        {
                            "speaker": host_b[0],
                            "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": host_b[1]}},
                        },
                    ]
                }
            },
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=240) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    cand = (data.get("candidates") or [{}])[0]
    finish_reason = str(cand.get("finishReason") or "")
    parts = (cand.get("content") or {}).get("parts") or []
    pcm_bytes = b""
    mime = ""
    for part in parts:
        inline = part.get("inlineData") or part.get("inline_data")
        if inline and inline.get("data"):
            pcm_bytes += base64.b64decode(inline["data"])
            mime = inline.get("mimeType") or inline.get("mime_type") or mime
    return pcm_bytes, mime, finish_reason


def _concat_wavs(wav_paths: list[Path], out_wav: Path) -> None:
    with wave.open(str(wav_paths[0]), "rb") as w0:
        params = w0.getparams()
    with wave.open(str(out_wav), "wb") as out:
        out.setparams(params)
        for p in wav_paths:
            with wave.open(str(p), "rb") as wi:
                out.writeframes(wi.readframes(wi.getnframes()))


def synthesize_chapter_gemini(
    dialogue: str,
    api_key: str,
    wav_out: Path,
    accent: str = "in",
    model: str = DEFAULT_TTS_MODEL,
    energy_cue: str = "",
    allow_split: bool = True,
) -> float:
    profile = ACCENT_PROFILES[accent]
    host_a = profile["host_a"]
    host_b = profile["host_b"]
    clean_dialogue = prepare_tts_dialogue(sanitize_dialogue(dialogue, host_a[0], host_b[0]))
    cue_line = (
        f" ACT VOCAL ARC (keep exact same studio mic proximity & voices; apply dynamic nuance inside this act): {energy_cue}"
        if energy_cue
        else ""
    )

    t0 = time.time()

    # Proactive split guard: Gemini 2.5 Flash TTS can drift/swap voices past ~380 words.
    words = clean_dialogue.split()
    if allow_split and len(words) > SPEAKER_LOCK_MAX_WORDS:
        turns = [ln for ln in clean_dialogue.splitlines() if ln.strip()]
        if len(turns) >= 4:
            target = len(words) // 2
            acc = 0
            split_idx = len(turns) // 2
            for i, t in enumerate(turns):
                acc += len(t.split())
                if acc >= target and 1 <= i < len(turns) - 2:
                    split_idx = i + 1
                    break
            part_a = "\n".join(turns[:split_idx])
            part_b = "\n".join(turns[split_idx:])
            print(
                f"[podcast]   Proactive split ({len(words)}w > {SPEAKER_LOCK_MAX_WORDS}w) -> "
                f"{len(part_a.split())}w + {len(part_b.split())}w for speaker lock...",
                flush=True,
            )
            wav_a = wav_out.with_name(wav_out.stem + "_a.wav")
            wav_b = wav_out.with_name(wav_out.stem + "_b.wav")
            synthesize_chapter_gemini(part_a, api_key, wav_a, accent, model, energy_cue, allow_split=True)
            synthesize_chapter_gemini(part_b, api_key, wav_b, accent, model, energy_cue, allow_split=True)
            _concat_wavs([wav_a, wav_b], wav_out)
            wav_a.unlink(missing_ok=True)
            wav_b.unlink(missing_ok=True)
            return round(time.time() - t0, 1)

    attempts = [
        (profile["lang_dir"] + cue_line, 0.75),
        (profile["lang_dir"] + cue_line, 0.85),
        (profile["simple_dir"], 0.7),
    ]
    last_err: Exception | None = None
    pcm_bytes = b""
    mime = ""

    for idx_att, (dir_txt, temp) in enumerate(attempts):
        try:
            pcm_bytes, mime, finish_reason = _call_gemini_tts_once(
                text_prompt=dir_txt + "\n\n" + clean_dialogue,
                api_key=api_key,
                host_a=host_a,
                host_b=host_b,
                model=model,
                temperature=temp,
            )
            if pcm_bytes:
                last_err = None
                break
            last_err = RuntimeError(f"Gemini TTS returned no audio (finishReason={finish_reason})")
            if idx_att < len(attempts) - 1:
                time.sleep(2 * (idx_att + 1))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")[:800]
            last_err = RuntimeError(f"Gemini TTS HTTP {e.code}: {body}")
            if e.code in (429, 500, 502, 503, 504) and idx_att < len(attempts) - 1:
                time.sleep(3 * (idx_att + 1))
                continue
            raise last_err from e
        except Exception as e:
            last_err = e
            if idx_att < len(attempts) - 1:
                time.sleep(2 * (idx_att + 1))
                continue
            raise

    # Auto-split recovery if Gemini TTS returned empty/OTHER on a full act
    if not pcm_bytes and allow_split:
        turns = [ln for ln in clean_dialogue.splitlines() if ln.strip()]
        if len(turns) >= 4:
            mid = len(turns) // 2
            print(
                f"[podcast]   Split-fallback triggered ({last_err}); synthesizing {mid}+{len(turns)-mid} turns...",
                flush=True,
            )
            wav_a = wav_out.with_name(wav_out.stem + "_a.wav")
            wav_b = wav_out.with_name(wav_out.stem + "_b.wav")
            synthesize_chapter_gemini("\n".join(turns[:mid]), api_key, wav_a, accent, model, energy_cue, allow_split=False)
            synthesize_chapter_gemini("\n".join(turns[mid:]), api_key, wav_b, accent, model, energy_cue, allow_split=False)
            _concat_wavs([wav_a, wav_b], wav_out)
            wav_a.unlink(missing_ok=True)
            wav_b.unlink(missing_ok=True)
            return round(time.time() - t0, 1)

    if last_err is not None or not pcm_bytes:
        raise last_err or RuntimeError("Gemini TTS returned empty audio")

    sample_rate = 24000
    if "rate=" in mime:
        try:
            sample_rate = int(mime.split("rate=")[1].split(";")[0])
        except ValueError:
            pass
    with wave.open(str(wav_out), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return round(time.time() - t0, 1)


def _measure_loudness(audio_path: Path) -> dict[str, float]:
    """Measure integrated LUFS, LRA, and true peak using ffmpeg ebur128/loudnorm JSON pass."""
    proc = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-i", str(audio_path),
            "-af", "loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json",
            "-f", "null", "-",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", proc.stderr, re.S)
    if not m:
        return {}
    raw = json.loads(m.group(0))
    out: dict[str, float] = {}
    for k in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset"):
        try:
            out[k] = float(raw[k])
        except (KeyError, ValueError, TypeError):
            pass
    return out


def stitch_to_mp3(
    wav_files: list[Path],
    mp3_out: Path,
    title: str,
    normalize: bool = True,
    act_pause_s: float = 0.40,
) -> tuple[float, dict[str, float]]:
    """
    Stitch act WAVs with natural 400ms breaths, gently rein in extreme API-level loudness outliers
    (>±1.5 dB from median act LUFS) while preserving natural loud/soft act contrast, and apply
    transparent linear -16 LUFS gain + peak safety limiter so natural LRA is NOT crushed.
    """
    mp3_out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)

        # 1. Measure per-act loudness & align only extreme (>1.5 dB) inter-act API variance
        act_stats = [_measure_loudness(w) for w in wav_files]
        act_lufs = [s["input_i"] for s in act_stats if "input_i" in s]
        aligned_wavs: list[Path] = []
        if len(act_lufs) == len(wav_files) and len(wav_files) > 1:
            med_i = statistics.median(act_lufs)
            for idx, (w, st) in enumerate(zip(wav_files, act_stats)):
                diff = st["input_i"] - med_i
                # Preserve natural ±1.5 dB act dynamics; only correct larger accidental API shifts
                if abs(diff) > 1.5:
                    target_diff = 1.5 if diff > 0 else -1.5
                    gain_db = round(target_diff - diff, 2)
                    adj = td_path / f"aligned_{idx:02d}.wav"
                    subprocess.run(
                        [
                            "ffmpeg", "-y", "-loglevel", "error", "-i", str(w),
                            "-af", f"volume={gain_db}dB", str(adj),
                        ],
                        check=True,
                    )
                    aligned_wavs.append(adj)
                else:
                    aligned_wavs.append(w)
        else:
            aligned_wavs = list(wav_files)

        # 2. Concat acts with clean 400ms breath gaps into a master WAV
        silence_wav = td_path / "silence.wav"
        with wave.open(str(silence_wav), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(24000)
            wf.writeframes(b"\x00\x00" * int(24000 * act_pause_s))

        concat_txt = td_path / "concat.txt"
        lines = []
        for i, w in enumerate(aligned_wavs):
            lines.append(f"file '{w.resolve()}'")
            if i < len(aligned_wavs) - 1:
                lines.append(f"file '{silence_wav.resolve()}'")
        concat_txt.write_text("\n".join(lines) + "\n", encoding="utf-8")

        stitched_wav = td_path / "stitched.wav"
        subprocess.run(
            [
                "ffmpeg", "-y", "-loglevel", "error",
                "-f", "concat", "-safe", "0", "-i", str(concat_txt),
                str(stitched_wav),
            ],
            check=True,
        )

        # 3. Transparent linear normalization to -16 LUFS (preserves full natural LRA!)
        af_chain: list[str] = []
        if normalize:
            pre = _measure_loudness(stitched_wav)
            if "input_i" in pre:
                gain_db = max(-12.0, min(12.0, round(-16.0 - pre["input_i"], 2)))
                # Linear gain + transparent true-peak limiter (-1.5 dBFS ≈ 0.841) -> zero dynamic crushing
                af_chain.append(f"volume={gain_db}dB")
                af_chain.append("alimiter=limit=0.841:level=false:attack=5:release=60")

        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(stitched_wav)]
        if af_chain:
            cmd += ["-af", ",".join(af_chain)]
        cmd += [
            "-c:a", "libmp3lame", "-b:a", "128k",
            "-metadata", f"title={title}",
            "-metadata", "artist=Hive Mind Crisis Brief",
            str(mp3_out),
        ]
        subprocess.run(cmd, check=True)

    probe = subprocess.run(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(mp3_out),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        dur_s = round(float(probe.stdout.strip()), 1)
    except Exception:
        dur_s = 0.0
    final_stats = _measure_loudness(mp3_out)
    return dur_s, final_stats


def send_telegram_audio(mp3_path: Path, title: str, caption: str) -> None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token and (REPO / "telegram_bot_token.txt").exists():
        token = (REPO / "telegram_bot_token.txt").read_text(encoding="utf-8").strip()
    if not chat_id and (REPO / "telegram_chat_id.txt").exists():
        chat_id = (REPO / "telegram_chat_id.txt").read_text(encoding="utf-8").strip()
    if not token or not chat_id:
        raise RuntimeError(
            f"Telegram credentials not found in {REPO}/telegram_bot_token.txt or telegram_chat_id.txt"
        )
    last_err = ""
    for attempt in range(1, 4):
        proc = subprocess.run(
            [
                "curl", "-sS", "--max-time", "120", "-w", "\n%{http_code}", "-X", "POST",
                f"https://api.telegram.org/bot{token}/sendAudio",
                "-F", f"chat_id={chat_id}",
                "-F", f"title={title}",
                "-F", "performer=Hive Mind Crisis Brief",
                "-F", f"caption={caption[:1000]}",
                "-F", f"audio=@{mp3_path}",
            ],
            capture_output=True,
            text=True,
        )
        lines = proc.stdout.rsplit("\n", 1)
        body = lines[0] if len(lines) == 2 else proc.stdout
        code = lines[1].strip() if len(lines) == 2 else ""
        if proc.returncode == 0 and code == "200" and '"ok":true' in body:
            return
        last_err = f"attempt {attempt}/3 exit={proc.returncode} http={code} body={body[:300]} stderr={proc.stderr.strip()}"
        if code.startswith("4") and code != "429":
            break
        if attempt < 3:
            time.sleep(attempt * 3)
    raise RuntimeError(f"Telegram sendAudio failed: {last_err}")


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Generate a V2 NotebookLM-caliber 2-host podcast MP3 from a Hive Mind crisis brief."
    )
    ap.add_argument("--date", required=True, help="Brief date YYYY-MM-DD")
    ap.add_argument("--edition", default="morning", choices=["morning", "evening"])
    ap.add_argument("--accent", default="in", choices=["in", "intl"], help="Voice/language style: in (Rohan/Priya) or intl (Alex/Maya)")
    ap.add_argument("--brief", type=Path, help="Path to verified brief markdown")
    ap.add_argument("--script-json", type=Path, help="Path to pre-written chaptered script JSON")
    ap.add_argument("--output", type=Path, required=True, help="Output MP3 file path")
    ap.add_argument("--script-only", action="store_true", help="Generate and save script JSON only (skip TTS)")
    ap.add_argument("--effort", default="medium", choices=["low", "medium", "high"], help="agy script reasoning effort (default: medium)")
    ap.add_argument("--tts-model", default=DEFAULT_TTS_MODEL, help=f"Gemini TTS model (default: {DEFAULT_TTS_MODEL})")
    ap.add_argument("--max-workers", type=int, default=5, help="Parallel TTS workers (default: 5)")
    ap.add_argument("--no-normalize", action="store_true", help="Skip linear -16 LUFS normalization")
    ap.add_argument("--acts-dir", type=Path, default=None, help="Optional directory to cache/reuse per-act WAV files (re-rolls only missing WAVs)")
    ap.add_argument("--send-telegram", action="store_true", help="Deliver generated MP3 to Telegram via sendAudio")
    args = ap.parse_args()

    t_start = time.time()
    profile = ACCENT_PROFILES[args.accent]
    host_a = profile["host_a"][0]
    host_b = profile["host_b"][0]

    if args.script_json and args.script_json.exists():
        script_data = unwrap_agy_script(json.loads(args.script_json.read_text(encoding="utf-8")))
        print(f"[podcast] Loaded script JSON: {args.script_json}", flush=True)
    elif args.brief and args.brief.exists():
        script_out = args.script_json or args.output.with_suffix(".script.json")
        print(f"[podcast] Generating V2 {args.accent.upper()} adaptive narrative script from {args.brief}...", flush=True)
        script_data = generate_script_via_agy(
            args.brief, args.date, args.edition, args.accent, script_out, effort=args.effort
        )
        if not (script_data.get("chapters") or []):
            print("[podcast] WARN: 0 chapters returned; retrying script generation once...", flush=True)
            script_data = generate_script_via_agy(
                args.brief, args.date, args.edition, args.accent, script_out, effort=args.effort
            )
        print(f"[podcast] Script saved: {script_out}", flush=True)
    else:
        ap.error("Provide either an existing --script-json or --brief")

    chapters = [
        c for c in (script_data.get("chapters") or [])
        if isinstance(c, dict) and (c.get("dialogue") or "").strip()
    ]
    if not chapters:
        raise RuntimeError(f"Podcast script for {args.date} contains 0 usable chapters")

    expected_headlines = extract_brief_headlines(args.brief.read_text(encoding="utf-8")) if (args.brief and args.brief.exists()) else []
    metrics, _ = audit_script(script_data, expected_headlines, host_a, host_b)
    title = script_data.get("episode_title") or f"West Asia Crisis Brief — {args.date} ({args.edition.capitalize()})"
    print(
        f"[podcast] '{title}' | {metrics['acts']} acts | {metrics['total_words']}w "
        f"(~{metrics['est_minutes']}m) | short<=7w={metrics['short_pct']}% | "
        f"unpack>=30w={metrics['unpack_turns_ge30w']} | stdev={metrics['turn_stdev']} | "
        f"stories={metrics['covered_headlines_logged']}",
        flush=True,
    )
    if args.script_only:
        return

    api_key = get_api_key()
    with tempfile.TemporaryDirectory() as td:
        td_path = args.acts_dir if args.acts_dir is not None else Path(td)
        td_path.mkdir(parents=True, exist_ok=True)
        wavs = [td_path / f"act_{i:02d}.wav" for i in range(len(chapters))]

        def _synth(idx: int) -> tuple[int, float, int]:
            ch = chapters[idx]
            if args.acts_dir is not None and wavs[idx].exists() and wavs[idx].stat().st_size > 10000:
                sz = wavs[idx].stat().st_size
                print(
                    f"[podcast]   Act {idx + 1}/{len(chapters)} '{ch.get('title', '')}' "
                    f"reused cached WAV ({sz:,} bytes)",
                    flush=True,
                )
                return idx, 0.0, sz
            dt = synthesize_chapter_gemini(
                dialogue=ch["dialogue"],
                api_key=api_key,
                wav_out=wavs[idx],
                accent=args.accent,
                model=args.tts_model,
                energy_cue=ch.get("energy_cue", ""),
            )
            sz = wavs[idx].stat().st_size
            print(
                f"[podcast]   Act {idx + 1}/{len(chapters)} '{ch.get('title', '')}' "
                f"({len(ch['dialogue'].split())}w) done in {dt}s ({sz:,} bytes)",
                flush=True,
            )
            return idx, dt, sz

        with ThreadPoolExecutor(max_workers=min(args.max_workers, len(chapters))) as pool:
            list(pool.map(_synth, range(len(chapters))))

        dur_s, final_stats = stitch_to_mp3(
            wavs, args.output, title, normalize=not args.no_normalize
        )

    mins, secs = divmod(int(round(dur_s)), 60)
    size_mb = round(args.output.stat().st_size / (1024 * 1024), 2)
    wall_s = round(time.time() - t_start, 1)
    lufs_str = f"{final_stats.get('input_i', 0.0):.1f} LUFS" if final_stats else "?"
    lra_str = f"{final_stats.get('input_lra', 0.0):.1f} LU" if final_stats else "?"
    print(
        f"[podcast] DONE: {args.output} | {mins}m {secs:02d}s | {size_mb} MB | "
        f"{lufs_str} | LRA={lra_str} | wall={wall_s}s",
        flush=True,
    )

    if args.send_telegram:
        caption = f"🎧 {title} ({mins}m {secs:02d}s)"
        send_telegram_audio(args.output, title, caption)
        print("[podcast] Sent MP3 to Telegram.", flush=True)


if __name__ == "__main__":
    main()
