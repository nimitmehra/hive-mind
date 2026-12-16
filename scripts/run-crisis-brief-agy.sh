#!/bin/bash
# ============================================================================
# Hive Mind — Antigravity (agy) Daily Crisis Brief Orchestrator (v2)
# ============================================================================
# Runs the empirically-verified Pareto model stack (evals/2026-11-23-model-opt):
#   Step 0  (Python, 0x):       Lean graph backup + official RSS/FRED/Treasury
#                               pre-sweep + batched market-data (--contracts) +
#                               open-triggers export + NSE/NYSE calendar dates
#   Step 1  (Neon Low):         6 parallel live-search research desks (4-of-6 tol)
#   Step 2  (Python + Neon Low):Single-mutator /update-graph via graph_ops.py +
#                               validate + check_node_budgets + rebuild-viewer
#   Step 3-4 (Workflow v4.1):   Story Selector [inherit] -> Plain-English 2-Part
#                               + Earned Context/Watch Cards [inherit] -> Python render_brief.py ->
#                               Reasoning + Plain-English Verifier [inherit]
#                               + up to 2 surgical JSON retry loops
#   Step 5  (Gated Publish):    Verifier-gated git commit/push + Telegram/iMessage
#                               + V2 2-host audio podcast (Telegram sendAudio)
#
# Zero Neon Medium, zero Neon High, and zero Pro needed in daily runs.
#
# Usage:
#   scripts/run-crisis-brief-agy.sh [options]
#
# Options:
#   --date YYYY-MM-DD       Override date (default: today IST)
#   --edition morning|evening  Override edition (default: <13:00 IST morning, else evening)
#   --desk-model MODEL      Research desk model (default: gemini-4-neon-low)
#   --graph-model MODEL     Graph update model (default: gemini-4-neon-low)
#   --writer-cli-model MDL  Brief workflow host/writer model (default: gemini-4-hydrogen-medium)
#   --desk-effort LEVEL     Fallback effort if --desk-model is empty (default: low)
#   --graph-effort LEVEL    Fallback effort if --graph-model is empty (default: low)
#   --writer-effort LEVEL   Fallback effort if --writer-cli-model is empty (default: medium)
#   --writer-model TIER     Workflow writer tier: inherit|flash (default: inherit -> Hydrogen Medium)
#   --skip-preflight        Skip Step 0 network pulls (reuse existing staging files)
#   --skip-intel            Reuse existing staging/{date}-{edition}/research/0*.md
#   --skip-graph            Skip Step 2 /update-graph (brief-only mode)
#   --publish               Git add/commit/push on PASS (or FLAG with --allow-flag-publish)
#   --allow-flag-publish    Allow publish when verifier returns STATUS=FLAG (0 FAILs)
#   --notify                Deliver brief via scripts/deliver-brief.py (Telegram + iMessage)
#                           and generate/deliver the V2 audio podcast (unless --skip-podcast)
#   --podcast               Force V2 audio podcast generation (sends to Telegram if --notify)
#   --skip-podcast          Skip Step 5C audio podcast generation
#   --podcast-accent ACC    Podcast accent: in (Rohan/Priya, default) or intl (Alex/Maya)
#   --dry-run               Print resolved config without executing
#   -h, --help              Show this help
# ============================================================================

if [ -z "${AGY_CAFFEINATED:-}" ] && command -v caffeinate >/dev/null 2>&1; then
  export AGY_CAFFEINATED=1
  exec caffeinate -i -s "$0" "$@"
fi

ulimit -n 65536 2>/dev/null || true

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DIR="${DIR:-$(cd "$SCRIPT_DIR/.." && pwd)}"
AGY="${AGY:-/Users/nimitmehra/.local/bin/agy}"
PYTHON="${PYTHON:-$(command -v python3)}"

DATE="${AGY_DATE:-$(TZ=Asia/Kolkata date +%Y-%m-%d)}"
HOUR_IST="$(TZ=Asia/Kolkata date +%H)"
if [ -n "${AGY_EDITION:-}" ]; then
  EDITION="$AGY_EDITION"
elif [ "$HOUR_IST" -lt 13 ]; then
  EDITION="morning"
else
  EDITION="evening"
fi

# Empirically-verified Pareto defaults (NO Neon Medium / NO Neon High / NO Pro)
DESK_MODEL="${AGY_DESK_MODEL:-gemini-4-neon-low}"              # 11/12 live-search recall, 88s, 36K tok
GRAPH_MODEL="${AGY_GRAPH_MODEL:-gemini-4-neon-low}"            # Fast graph triage + Python graph_ops.py
WRITER_CLI_MODEL="${AGY_WRITER_CLI_MODEL:-gemini-4-hydrogen-medium}" # 44s, 9/10 tone, 0 Pass-1 FAILs
WRITER_WORKFLOW_MODEL="${AGY_WRITER_MODEL:-inherit}"           # Inherits WRITER_CLI_MODEL inside run_workflow

DESK_EFFORT="${AGY_DESK_EFFORT:-low}"
GRAPH_EFFORT="${AGY_GRAPH_EFFORT:-low}"
WRITER_EFFORT="${AGY_WRITER_EFFORT:-medium}"

DESK_TIMEOUT="${AGY_DESK_TIMEOUT:-1500s}"
GRAPH_TIMEOUT="${AGY_GRAPH_TIMEOUT:-1200s}"
BRIEF_TIMEOUT="${AGY_BRIEF_TIMEOUT:-1200s}"
MAX_REWRITES="${AGY_MAX_REWRITES:-2}"

SKIP_PREFLIGHT="${AGY_SKIP_PREFLIGHT:-0}"
SKIP_INTEL="${AGY_SKIP_INTEL:-0}"
SKIP_GRAPH="${AGY_SKIP_GRAPH:-0}"
DO_PUBLISH="${AGY_PUBLISH:-0}"
ALLOW_FLAG_PUBLISH="${AGY_ALLOW_FLAG_PUBLISH:-1}"
DO_NOTIFY="${AGY_NOTIFY:-0}"
DO_PODCAST="${AGY_PODCAST:-auto}"
PODCAST_ACCENT="${AGY_PODCAST_ACCENT:-in}"
DRY_RUN=0

usage() {
  sed -n '20,43p' "$0" | sed 's/^# \{0,1\}//'
}

while [ $# -gt 0 ]; do
  case "$1" in
    --date)               DATE="$2"; shift ;;
    --edition)            EDITION="$2"; shift ;;
    --desk-model)         DESK_MODEL="$2"; shift ;;
    --graph-model)        GRAPH_MODEL="$2"; shift ;;
    --writer-cli-model)   WRITER_CLI_MODEL="$2"; shift ;;
    --desk-effort)        DESK_EFFORT="$2"; shift ;;
    --graph-effort)       GRAPH_EFFORT="$2"; shift ;;
    --writer-effort)      WRITER_EFFORT="$2"; shift ;;
    --writer-model)       WRITER_WORKFLOW_MODEL="$2"; shift ;;
    --skip-preflight)     SKIP_PREFLIGHT=1 ;;
    --skip-intel)         SKIP_INTEL=1 ;;
    --skip-graph)         SKIP_GRAPH=1 ;;
    --publish)            DO_PUBLISH=1 ;;
    --allow-flag-publish) ALLOW_FLAG_PUBLISH=1 ;;
    --notify)             DO_NOTIFY=1 ;;
    --podcast)            DO_PODCAST=1 ;;
    --skip-podcast)       DO_PODCAST=0 ;;
    --podcast-accent)     PODCAST_ACCENT="$2"; shift ;;
    --dry-run)            DRY_RUN=1 ;;
    -h|--help)            usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

case "$DATE" in
  [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]) ;;
  *) echo "FATAL: --date must be YYYY-MM-DD (got '$DATE')" >&2; exit 2 ;;
esac
case "$EDITION" in
  morning|evening) ;;
  *) echo "FATAL: --edition must be morning or evening (got '$EDITION')" >&2; exit 2 ;;
esac

cd "$DIR" || { echo "FATAL: cannot cd to $DIR" >&2; exit 1; }

STAGING="$DIR/staging/$DATE-$EDITION"
RESEARCH_DIR="$STAGING/research"
LOG="$DIR/logs/agy-crisis-$DATE-$EDITION.log"
mkdir -p "$DIR/logs" "$RESEARCH_DIR" "$DIR/briefs/verifications"

log() {
  printf '[%s] %s\n' "$(TZ=Asia/Kolkata date '+%Y-%m-%d %H:%M:%S IST')" "$*" | tee -a "$LOG"
}

if [ "$DO_PODCAST" = "auto" ]; then
  DO_PODCAST="$DO_NOTIFY"
fi

if [ "$DRY_RUN" = "1" ]; then
  cat <<EOF
DRY RUN — Hive Mind Antigravity Pipeline (v2)
  DIR            : $DIR
  AGY            : $AGY
  PYTHON         : $PYTHON
  DATE / EDITION : $DATE / $EDITION
  STAGING        : $STAGING
  LOG            : $LOG
  MODELS         : desk=${DESK_MODEL:-effort:$DESK_EFFORT} | graph=${GRAPH_MODEL:-effort:$GRAPH_EFFORT} | writer=${WRITER_CLI_MODEL:-effort:$WRITER_EFFORT}
  WORKFLOW STACK : selector=$WRITER_WORKFLOW_MODEL | writer=$WRITER_WORKFLOW_MODEL | verifier=$WRITER_WORKFLOW_MODEL (max_rewrites=$MAX_REWRITES)
  FLAGS          : skip_preflight=$SKIP_PREFLIGHT skip_intel=$SKIP_INTEL skip_graph=$SKIP_GRAPH
  PUBLISH/NOTIFY : publish=$DO_PUBLISH allow_flag_publish=$ALLOW_FLAG_PUBLISH notify=$DO_NOTIFY podcast=$DO_PODCAST (accent=$PODCAST_ACCENT)
EOF
  exit 0
fi

if [ ! -x "$AGY" ]; then
  log "FATAL: agy binary not found at $AGY"
  exit 1
fi

run_agy_stage() {
  local model_val="$1"
  local effort_val="$2"
  local timeout_val="$3"
  local stage_log="$4"
  local prompt_text="$5"

  local cmd=("$AGY" "--dangerously-skip-permissions" "--print-timeout" "$timeout_val")
  if [ -n "$model_val" ]; then
    cmd+=("--model" "$model_val")
  elif [ -n "$effort_val" ]; then
    cmd+=("--effort" "$effort_val")
  fi
  cmd+=("-p" "$prompt_text")

  "${cmd[@]}" > "$stage_log" 2>&1
  return $?
}

log "======================================================================"
log "=== Hive Mind Antigravity Pipeline v4.0 (Plain-English 4-Part Cards) — $DATE ($EDITION) ==="
log "=== Stack: desks=${DESK_MODEL:-$DESK_EFFORT} | graph=${GRAPH_MODEL:-$GRAPH_EFFORT} | workflow=${WRITER_CLI_MODEL:-$WRITER_EFFORT}/$WRITER_WORKFLOW_MODEL ==="
log "======================================================================"

# ============================================================================
# Step 0: Deterministic Python Preflight (0 tokens)
# ============================================================================
if [ "$SKIP_PREFLIGHT" != "1" ]; then
  log "--- Step 0A: Lean graph backup ---"
  "$PYTHON" "$DIR/scripts/graph_ops.py" backup --as-of "$DATE" --tag "pre-$EDITION" >> "$LOG" 2>&1 || \
    log "WARN: graph backup failed (non-fatal)"

  log "--- Step 0B: Pre-sweep official RSS + FRED + Treasury par CSV ---"
  "$PYTHON" "$DIR/scripts/fetch-sources.py" --hours 36 --out "$STAGING/pre-sweep-feeds.md" >> "$LOG" 2>&1 || \
    log "WARN: fetch-sources.py failed (non-fatal; desks will use search_web)"

  log "--- Step 0C: Batched market data + explicit front contracts ---"
  "$PYTHON" "$DIR/scripts/market-data.py" --contracts --json > "$STAGING/market-data.json" 2>> "$LOG" || \
    log "WARN: market-data.py failed (non-fatal; MAC desk will pull directly)"

  log "--- Step 0D: Export open triggers & NSE/NYSE trading calendar ---"
  "$PYTHON" "$DIR/scripts/graph_ops.py" open-triggers --out "$RESEARCH_DIR/_open_triggers.md" >> "$LOG" 2>&1 || true
  {
    echo "=== NSE next 6 trading sessions from $DATE ==="
    "$PYTHON" "$DIR/scripts/market_calendar.py" sessions "$DATE" 6 --exchange NSE --include-start
    echo ""
    echo "=== NYSE next 6 trading sessions from $DATE ==="
    "$PYTHON" "$DIR/scripts/market_calendar.py" sessions "$DATE" 6 --exchange NYSE --include-start
  } > "$STAGING/calendar.txt" 2>> "$LOG"
fi

# ============================================================================
# Step 1: 6 Parallel Research Desks (Neon Medium, 4-of-6 tolerance)
# ============================================================================
if [ "$SKIP_INTEL" != "1" ]; then
  log "--- Step 1: Launching 6 parallel research desks (effort=$DESK_EFFORT) ---"

  COMMON_RULES="Read .claude/commands/gather-intel.md first. Start from $STAGING/pre-sweep-feeds.md, $STAGING/market-data.json, $RESEARCH_DIR/_open_triggers.md, $STAGING/calendar.txt, and the latest brief in briefs/. Enforce the Body-First / Open-Syndication rule (never promote bare headlines from 403/paywalled sites), stay within 1,500-2,200 words, run \`python3 scripts/graph_ops.py search <phrase>\` before calling anything 'first'/'new'/'missed', and do NOT edit graph/ or briefs/."

  declare -a DESK_NAMES=(
    "01-diplomacy"
    "02-kinetic-hormuz"
    "03-saudi-houthi-opec"
    "04-israel-lebanon-europe"
    "05-india"
    "06-macro-cascades"
  )
  declare -a DESK_SCOPES=(
    "Owner of Washington (Trump, White House, Congress, sanctions), Iran diplomacy (Araghchi, Pezeshkian, Mojtaba Khamenei, IRGC rhetoric), China/Russia, UN/IAEA. Write to $RESEARCH_DIR/01-diplomacy.md."
    "Owner of kinetic strikes on Iran (night-by-night clock & hold rule), Iranian fire at Gulf hosts (Bahrain, Kuwait, Qatar, UAE), CENTCOM statements, and Hormuz/ship war (JMIC/UKMTO/CMF, tanker hits, blacklist, AIS flows). Write to $RESEARCH_DIR/02-kinetic-hormuz.md."
    "Owner of Saudi Arabia, Yemen/Houthis (Riyadh, Hodeidah, Red Sea ports/Yanbu, Aden front), Gulf energy infrastructure, OPEC+, and Iraq/Oman/UAE energy. Write to $RESEARCH_DIR/03-saudi-houthi-opec.md."
    "Owner of Israel (cabinet, IDF, Home Front, leaks), Lebanon/Hezbollah, Europe (E3, EU sanctions, ECB), and European TTF gas fundamentals (Norway outages, weather, storage). Write to $RESEARCH_DIR/04-israel-lebanon-europe.md."
    "Owner of India (Nifty/Sensex/Bank Nifty closes, FII/DII provisional & NSDL, PTI USD/INR close, RBI FX reserves & 10Y G-Sec, OMCs, MEA/Indian seafarers, India-Iran/US). Write to $RESEARCH_DIR/05-india.md."
    "Owner of global markets & cross-asset attribution (US/Asia/Europe equities, Brent/WTI explicit contracts, gold/silver/metals, US Treasury par yields, FRED HY OAS, Fed odds, war vs non-war % split using 5m/1m bars). Write to $RESEARCH_DIR/06-macro-cascades.md AND write consolidated $STAGING/markets.md."
  )

  PIDS=()
  for i in "${!DESK_NAMES[@]}"; do
    dname="${DESK_NAMES[$i]}"
    dscope="${DESK_SCOPES[$i]}"
    dlog="$DIR/logs/agy-crisis-$DATE-$EDITION-desk-$dname.log"
    dprompt="You are Hive Mind research desk $dname for $DATE ($EDITION edition). $COMMON_RULES Scope: $dscope"
    run_agy_stage "$DESK_MODEL" "$DESK_EFFORT" "$DESK_TIMEOUT" "$dlog" "$dprompt" &
    PIDS+=($!)
  done

  FAILED_DESKS=0
  for i in "${!DESK_NAMES[@]}"; do
    dname="${DESK_NAMES[$i]}"
    wait "${PIDS[$i]}"
    rc=$?
    if [ "$rc" -ne 0 ] || [ ! -s "$RESEARCH_DIR/$dname.md" ]; then
      log "  WARN: Desk $dname failed (rc=$rc) or missing output"
      FAILED_DESKS=$((FAILED_DESKS + 1))
    else
      log "  ✓ Desk $dname done ($(wc -w < "$RESEARCH_DIR/$dname.md" | tr -d ' ') words)"
    fi
  done

  if [ "$FAILED_DESKS" -ge 3 ]; then
    log "FATAL: $FAILED_DESKS of 6 research desks failed — aborting."
    exit 1
  fi
fi

# ============================================================================
# Step 2: Knowledge Graph Update (single mutator via scripts/graph_ops.py)
# ============================================================================
if [ "$SKIP_GRAPH" != "1" ]; then
  log "--- Step 2: /update-graph (effort=$GRAPH_EFFORT, using scripts/graph_ops.py) ---"
  LOG_2="$DIR/logs/agy-crisis-$DATE-$EDITION-2-graph.log"
  PROMPT_2="Read .claude/commands/update-graph.md and execute it for $DATE ($EDITION edition) using $RESEARCH_DIR/0*.md, $STAGING/markets.md, $STAGING/market-data.json, and $STAGING/calendar.txt. Mutate the graph via \`scripts/graph_ops.py\` (\`GraphSession\`), verify every trading-day trigger date with \`scripts/market_calendar.py\`, run \`scripts/graph_ops.py search\` before any 'first' claim, and write $STAGING/graph-changelog.md. Do not write the brief or push."

  run_agy_stage "$GRAPH_MODEL" "$GRAPH_EFFORT" "$GRAPH_TIMEOUT" "$LOG_2" "$PROMPT_2" || {
    log "WARN: /update-graph exited $? — continuing to brief generation."
  }

  "$PYTHON" "$DIR/scripts/graph_ops.py" validate >> "$LOG" 2>&1 || log "WARN: graph_ops.py validate flagged issues"
  "$PYTHON" "$DIR/scripts/check_node_budgets.py" >> "$LOG" 2>&1 || log "WARN: check_node_budgets.py flagged warnings"
  "$PYTHON" "$DIR/scripts/rebuild-viewer.py" >> "$LOG" 2>&1 || log "WARN: rebuild-viewer.py failed (non-fatal)"
fi

# ============================================================================
# Steps 3-4: Story Selector + Plain-English 2-Part/Earned-Context Cards + Verifier (v4.1)
# ============================================================================
log "--- Steps 3-4: Plain-English Cards (v4.1) + Verifier Workflow (host=${WRITER_CLI_MODEL:-$WRITER_EFFORT}, tier=$WRITER_WORKFLOW_MODEL) ---"
LOG_3="$DIR/logs/agy-crisis-$DATE-$EDITION-3-brief-workflow.log"

PROMPT_3="Run the \`run_workflow\` tool with ScriptPath=\"$DIR/scripts/agy-crisis-brief-workflow.py\", Description=\"Hive Mind v4.1 Plain-English Brief + Verifier ($DATE $EDITION)\", and Args={\"date\": \"$DATE\", \"edition\": \"$EDITION\", \"mode\": \"production\", \"cos_model\": \"$WRITER_WORKFLOW_MODEL\", \"writer_model\": \"$WRITER_WORKFLOW_MODEL\", \"verifier_model\": \"$WRITER_WORKFLOW_MODEL\", \"max_rewrites\": $MAX_REWRITES}. Wait for the workflow to finish, then report final STATUS, word count, and file paths. Do not run shell commands or publish."

run_agy_stage "$WRITER_CLI_MODEL" "$WRITER_EFFORT" "$BRIEF_TIMEOUT" "$LOG_3" "$PROMPT_3"
EXIT_3=$?

BRIEF_FILE="$DIR/briefs/$DATE-$EDITION.md"
VERIFY_JSON="$DIR/briefs/verifications/$DATE-$EDITION.json"

if [ "$EXIT_3" -ne 0 ] || [ ! -s "$BRIEF_FILE" ] || [ ! -s "$VERIFY_JSON" ]; then
  log "FATAL: Brief workflow failed (exit=$EXIT_3) or outputs missing ($BRIEF_FILE, $VERIFY_JSON). See $LOG_3"
  exit 1
fi

if [ -f "$DIR/scripts/lint-brief.py" ]; then
  "$PYTHON" "$DIR/scripts/lint-brief.py" "$BRIEF_FILE" >> "$LOG" 2>&1 || \
    log "WARN: lint-brief.py reported findings on $BRIEF_FILE (see $LOG)"
fi

VERIFY_STATUS=$("$PYTHON" -c "import json,sys; print((json.load(open(sys.argv[1])).get('final_verify') or {}).get('status','UNKNOWN'))" "$VERIFY_JSON" 2>/dev/null || echo "UNKNOWN")
VERIFY_FAILS=$("$PYTHON" -c "import json,sys; print(len((json.load(open(sys.argv[1])).get('final_verify') or {}).get('fails') or []))" "$VERIFY_JSON" 2>/dev/null || echo "?")
BRIEF_WORDS=$(wc -w < "$BRIEF_FILE" | tr -d ' ')

log "✓ Brief ready: $BRIEF_FILE ($BRIEF_WORDS words) | Verifier: STATUS=$VERIFY_STATUS (fails=$VERIFY_FAILS)"

# ============================================================================
# Step 5: Verifier-Gated Publish & Delivery
# ============================================================================
if [ "$VERIFY_STATUS" = "FAIL" ] || [ "$VERIFY_STATUS" = "UNKNOWN" ]; then
  log "GATE BLOCKED: Verifier returned STATUS=$VERIFY_STATUS (fails=$VERIFY_FAILS). Skipping publish and delivery."
  exit 1
fi

if [ "$DO_PUBLISH" = "1" ]; then
  if [ "$VERIFY_STATUS" = "PASS" ] || { [ "$VERIFY_STATUS" = "FLAG" ] && [ "$ALLOW_FLAG_PUBLISH" = "1" ]; }; then
    log "--- Step 5A: Publish to GitHub ---"
    "$PYTHON" "$DIR/scripts/rebuild-viewer.py" >> "$LOG" 2>&1 || true
    git add graph/ briefs/ viewer.html README.md PLAN.md >> "$LOG" 2>&1
    git commit -m "Brief $DATE ($EDITION, AGY v4.1, $VERIFY_STATUS)" >> "$LOG" 2>&1 || log "  (nothing to commit)"
    git pull --rebase --autostash origin main >> "$LOG" 2>&1 || log "  WARN: git pull --rebase failed (continuing to push)"
    git push origin main >> "$LOG" 2>&1 && log "  ✓ pushed to origin/main" || {
      sleep 5
      git push origin main >> "$LOG" 2>&1 && log "  ✓ pushed to origin/main (retry)" || log "  WARN: git push failed (non-fatal)"
    }
  else
    log "GATE: Skipping publish (STATUS=$VERIFY_STATUS, ALLOW_FLAG_PUBLISH=$ALLOW_FLAG_PUBLISH)"
  fi
fi

if [ "$DO_NOTIFY" = "1" ]; then
  log "--- Step 5B: Deliver brief (Telegram + iMessage) ---"
  "$PYTHON" "$DIR/scripts/deliver-brief.py" --date "$DATE" --edition "$EDITION" >> "$LOG" 2>&1 \
    && log "  ✓ delivery completed" \
    || log "  WARN: deliver-brief.py failed (exit $?)"
fi

if [ "$DO_PODCAST" = "1" ] && [ -f "$DIR/scripts/generate-podcast-crisis.py" ]; then
  log "--- Step 5C: Generate V2 audio podcast (accent=$PODCAST_ACCENT, telegram=$DO_NOTIFY) ---"
  PODCAST_OUT="$DIR/briefs/audio/$DATE-$EDITION.mp3"
  PODCAST_LOG="$DIR/logs/agy-crisis-$DATE-$EDITION-5c-podcast.log"
  PODCAST_CMD=(
    "$PYTHON" "$DIR/scripts/generate-podcast-crisis.py"
    --date "$DATE"
    --edition "$EDITION"
    --accent "$PODCAST_ACCENT"
    --brief "$BRIEF_FILE"
    --output "$PODCAST_OUT"
    --acts-dir "$STAGING/podcast-acts"
  )
  if [ "$DO_NOTIFY" = "1" ]; then
    PODCAST_CMD+=(--send-telegram)
  fi
  "${PODCAST_CMD[@]}" > "$PODCAST_LOG" 2>&1 \
    && { cat "$PODCAST_LOG" >> "$LOG"; log "  ✓ podcast ready: $PODCAST_OUT"; } \
    || { cat "$PODCAST_LOG" >> "$LOG"; log "  WARN: generate-podcast-crisis.py failed (exit $?, non-fatal — see $PODCAST_LOG)"; }
fi

log "======================================================================"
log "=== Hive Mind AGY Pipeline COMPLETE ($DATE $EDITION) — $VERIFY_STATUS ==="
log "======================================================================"
exit 0
