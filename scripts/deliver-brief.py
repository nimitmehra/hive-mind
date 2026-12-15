#!/usr/bin/env python3
"""
deliver-brief.py — Deliver hive-mind morning/evening brief via Telegram and iMessage.

Reads briefs/{date}-{edition}.md, composes a phone-readable summary, posts to
Telegram (text + .md attachment) and/or iMessage (via launchd relay or osascript).

Usage:
    python3 scripts/deliver-brief.py --date 2026-11-20 --edition evening
    python3 scripts/deliver-brief.py --date 2026-11-20 --edition evening --dry-run
    python3 scripts/deliver-brief.py --date 2026-11-20 --edition evening --document-only
    python3 scripts/deliver-brief.py --date 2026-11-20 --edition evening --channel telegram --text-only

Credentials read from project root (all gitignored):
    telegram_bot_token.txt   — Telegram bot API token
    telegram_chat_id.txt     — Recipient chat_id (numeric)
    imessage_recipient.txt   — Phone number or Apple ID

Exit codes:
    0 = sent (or dry-run)
    1 = brief missing or all attempted sends failed
    2 = credentials missing
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

REPO = Path(__file__).resolve().parent.parent
TELEGRAM_TOKEN_FILE = REPO / "telegram_bot_token.txt"
TELEGRAM_CHAT_ID_FILE = REPO / "telegram_chat_id.txt"
IMESSAGE_RECIPIENT_FILE = REPO / "imessage_recipient.txt"
# Mac-level iMessage helper (launchd relay) — sends even from SSH/background runs.
IMESSAGE_HELPER = Path.home() / ".claude" / "brief-delivery" / "imessage.py"

GITHUB_BRIEF_URL_TEMPLATE = (
    "https://github.com/nimitmehra/hive-mind/blob/main/briefs/{date}-{edition}.md"
)
GITHUB_VIEWER_URL = "https://nimitmehra.github.io/hive-mind/viewer.html"

TELEGRAM_API_BASE = "https://api.telegram.org/bot"
SUMMARY_MAX_LEN = 3500


def read_credential(path: Path) -> str | None:
    if not path.exists():
        return None
    val = path.read_text(encoding="utf-8").strip()
    return val if val else None


def parse_brief(text: str) -> dict[str, Any]:
    """Extract header/clock note, lead headline + summary, sections, and verification footer.

    Supports both modern (Day 200+ Clock/Markets/Verified) and legacy (Editor's note / Graph updated)
    brief formats cleanly.
    """
    out: dict[str, Any] = {
        "title": "",
        "editors_note": "",
        "lead_headline": "",
        "lead_paragraph": "",
        "deployment_line": "",
        "section_list": [],
        "graph_footer": "",
    }

    m = re.search(r"^# (.+)$", text, re.MULTILINE)
    if m:
        out["title"] = m.group(1).strip()

    # 1. Today's Takeaways (v4.0) OR Bottom Line (v2/v3) OR legacy **Editor's note.** OR - **Clock:** / - **Markets:**
    m_tk = re.search(r"## Today's Takeaways\s*\n+([\s\S]+?)(?=\n---|\n##)", text)
    if m_tk:
        tk_lines = [ln.strip() for ln in m_tk.group(1).strip().splitlines() if ln.strip()]
        out["editors_note"] = "\n".join(tk_lines)
    else:
        m_bl = re.search(r"\*\*Bottom Line:\*\*\s*\n([\s\S]+?)(?=\n---|\n##)", text)
        if m_bl:
            bl_lines = [ln.strip() for ln in m_bl.group(1).strip().splitlines() if ln.strip()]
            out["editors_note"] = "\n".join(bl_lines)
        else:
            m = re.search(r"\*\*Editor's note\.\*\*\s+([\s\S]+?)(?=\n\n---|\n##)", text)
            if m:
                out["editors_note"] = re.sub(r"\s+", " ", m.group(1)).strip()
            else:
                clock_m = re.search(r"^- \*\*Clock:\*\*\s*(.+)$", text, re.MULTILINE)
                mkt_m = re.search(r"^- \*\*Markets:\*\*\s*(.+)$", text, re.MULTILINE)
                parts = []
                if clock_m:
                    parts.append(f"Clock: {clock_m.group(1).strip()}")
                if mkt_m:
                    parts.append(f"Markets: {mkt_m.group(1).strip()}")
                if parts:
                    out["editors_note"] = " ".join(parts)

    # 2. Lead from Section I — supports v4.0 (#### card), v3 (### headline), and legacy (**Headline.** Body...)
    m_card = re.search(
        r"## I\.[^\n]*\n+(?:### [^\n]+\n+)?#### (.+?)\n+([\s\S]+?)(?=\n####|\n###|\n---|\n##|\Z)",
        text,
    )
    if m_card:
        out["lead_headline"] = m_card.group(1).strip()
        card_body = m_card.group(2)
        wh = re.search(r"^- \*\*What happened(?:\s+today)?:\*\*\s*(.+)$", card_body, re.MULTILINE)
        wm = re.search(r"^- \*\*Why it matters:\*\*\s*(.+)$", card_body, re.MULTILINE)
        lead_parts = [p.group(1).strip() for p in (wh, wm) if p]
        out["lead_paragraph"] = " ".join(lead_parts) if lead_parts else re.sub(r"\s+", " ", card_body).strip()
    else:
        m = re.search(
            r"## I\.[^\n]*\n+### (.+?)\n+([\s\S]+?)(?=\n###|\n##|\Z)",
            text,
        )
        if m:
            out["lead_headline"] = re.sub(r"\s*\[(NEW|UPDATED).*?\]\s*", "", m.group(1)).strip()
            para = re.sub(r"\s+", " ", m.group(2)).strip()
            out["lead_paragraph"] = para
        else:
            m2 = re.search(
                r"## I\.[^\n]*\n+\*\*(.+?)\*\*\s+([\s\S]+?)(?=\n\n|\n##|\Z)",
                text,
            )
            if m2:
                out["lead_headline"] = m2.group(1).strip()
                out["lead_paragraph"] = re.sub(r"\s+", " ", m2.group(2)).strip()

    # 3. Deployment callout (supports v4.0 India Cash-Deployment Check, v3 Deployment Checklist, and legacy)
    m_v4_stance = re.search(r"^### India Cash-Deployment Check\s*—\s*(.+)$", text, re.MULTILINE)
    m_v4_bl = re.search(r"^\*Bottom line for cash:\*\s*(.+)$", text, re.MULTILINE)
    if m_v4_stance or m_v4_bl:
        stance = m_v4_stance.group(1).strip() if m_v4_stance else ""
        bl_txt = m_v4_bl.group(1).strip() if m_v4_bl else ""
        out["deployment_line"] = f"{stance} — {bl_txt}" if (stance and bl_txt) else (stance or bl_txt)
    else:
        m = re.search(r"^\*\*Deployment[^:]*:\*\*\s*(.+)$", text, re.MULTILINE)
        if not m:
            m = re.search(r"^(?:\*\*|###\s+)Deployment Checklist[^\n]*—\s*(.+?)\*{0,2}$", text, re.MULTILINE)
        if not m:
            m = re.search(r"^- \*\*Portfolio stance:\*\*\s*(.+)$", text, re.MULTILINE)
        if m:
            out["deployment_line"] = m.group(1).strip()

    out["section_list"] = re.findall(r"^## (.+)$", text, re.MULTILINE)

    # 4. Graph / verification footer (v4.0 *Verified (PASS): ...*, modern *Verified:...*, or legacy *Graph updated:...*)
    m_ver = re.search(r"^\*Verified(?:\s*\([^)]+\))?:\s*([^\*\n]+)\*", text, re.MULTILINE)
    m_gen = re.search(r"^\*Generated\s+([^\*\n]+)\*", text, re.MULTILINE)
    m_old = re.search(r"\*Graph updated:\s*([^\*]+)\*", text)
    footer_parts = []
    if m_gen:
        footer_parts.append(re.sub(r"\s+", " ", m_gen.group(1)).strip())
    if m_ver:
        footer_parts.append("Verified: " + re.sub(r"\s+", " ", m_ver.group(1)).strip())
    elif m_old:
        footer_parts.append("Graph updated: " + re.sub(r"\s+", " ", m_old.group(1)).strip())
    out["graph_footer"] = " | ".join(footer_parts)

    return out


def compose_telegram_summary(parsed: dict, date: str, edition: str) -> str:
    lines = []
    edition_label = edition.capitalize()

    lines.append(f"*Hive-Mind Crisis Brief — {date} ({edition_label})*")
    lines.append("")

    if parsed["lead_headline"]:
        lines.append(f"*Lead:* {parsed['lead_headline']}")
        para = parsed["lead_paragraph"]
        if len(para) > 650:
            para = para[:650].rsplit(" ", 1)[0] + "…"
        lines.append(para)
        lines.append("")

    if parsed.get("deployment_line"):
        lines.append(f"*Deployment:* {parsed['deployment_line']}")
        lines.append("")

    if parsed["editors_note"]:
        note = re.sub(r"\*\*([^*]+)\*\*", r"*\1*", parsed["editors_note"])
        if len(note) > 1250:
            note = note[:1250].rsplit(" ", 1)[0] + "…"
        lbl = "*Takeaways:*" if note.lstrip().startswith("1.") else "*Clock & Markets:*"
        lines.append(f"{lbl}\n{note}" if "\n" in note else f"{lbl} {note}")
        lines.append("")

    if parsed["section_list"]:
        sections_shown = parsed["section_list"][:6]
        lines.append(f"*Sections:* {' · '.join(sections_shown)}")
        lines.append("")

    github_url = GITHUB_BRIEF_URL_TEMPLATE.format(date=date, edition=edition)
    lines.append(f"📄 Full brief: {github_url}")
    lines.append(f"🕸 Graph viewer: {GITHUB_VIEWER_URL}")

    if parsed["graph_footer"]:
        lines.append("")
        footer = parsed["graph_footer"]
        if len(footer) > 320:
            footer = footer[:320].rsplit(" ", 1)[0] + "…"
        lines.append(f"_{footer}_")

    out = "\n".join(lines)
    if len(out) > SUMMARY_MAX_LEN:
        out = (
            out[:SUMMARY_MAX_LEN].rsplit(" ", 1)[0]
            + "…\n\n_(summary truncated; full brief on GitHub)_"
        )
    return out


def send_telegram_message(token: str, chat_id: str, text: str, dry_run: bool) -> dict:
    """POST to Telegram. Try Markdown first, fall back to plain on parser error."""
    if dry_run:
        return {
            "channel": "telegram",
            "status": "dry_run",
            "would_send_chars": len(text),
            "preview": text,
        }

    url = f"{TELEGRAM_API_BASE}{token}/sendMessage"

    def post(payload: dict) -> tuple[int, dict]:
        data = urlencode(payload).encode()
        try:
            req = Request(url, data=data, method="POST")
            with urlopen(req, timeout=30) as resp:
                return resp.status, json.loads(resp.read().decode())
        except HTTPError as e:
            try:
                err = json.loads(e.read().decode())
            except Exception:
                err = {"description": str(e)}
            return e.code, err
        except Exception as e:
            return 0, {"description": f"network error: {e}"}

    status, body = post({"chat_id": chat_id, "text": text, "parse_mode": "Markdown"})
    if status == 200 and body.get("ok"):
        return {
            "channel": "telegram",
            "status": "sent",
            "message_id": body["result"]["message_id"],
            "sent_at": datetime.now(timezone.utc).isoformat(),
            "parse_mode": "Markdown",
        }

    plain = strip_markdown(text)
    status2, body2 = post({"chat_id": chat_id, "text": plain})
    if status2 == 200 and body2.get("ok"):
        return {
            "channel": "telegram",
            "status": "sent_plain",
            "message_id": body2["result"]["message_id"],
            "sent_at": datetime.now(timezone.utc).isoformat(),
            "markdown_error": body.get("description"),
        }

    return {
        "channel": "telegram",
        "status": "failed",
        "error": f"markdown={body.get('description')} | plain={body2.get('description')}",
    }


def send_telegram_document(
    token: str,
    chat_id: str,
    file_path: Path,
    caption: str,
    dry_run: bool,
    retries: int = 2,
) -> dict:
    """Send the full brief as a markdown document via Telegram (with retry on timeout)."""
    if dry_run:
        return {
            "channel": "telegram_document",
            "status": "dry_run",
            "would_send": str(file_path),
        }
    if not file_path.exists():
        return {
            "channel": "telegram_document",
            "status": "failed",
            "error": f"file missing: {file_path}",
        }

    url = f"{TELEGRAM_API_BASE}{token}/sendDocument"
    cmd = [
        "curl", "-s", "--max-time", "55", "-X", "POST", url,
        "-F", f"chat_id={chat_id}",
        "-F", f"document=@{file_path}",
        "-F", f"caption={caption[:1024]}",
    ]
    last_err = "unknown"
    for attempt in range(1, retries + 1):
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=65)
            body = json.loads(result.stdout) if result.stdout else {}
            if body.get("ok"):
                return {
                    "channel": "telegram_document",
                    "status": "sent",
                    "attempt": attempt,
                    "message_id": body["result"]["message_id"],
                    "sent_at": datetime.now(timezone.utc).isoformat(),
                }
            last_err = body.get("description", result.stderr[:200] or "no body")
        except subprocess.TimeoutExpired:
            last_err = "timeout"
        except Exception as e:
            last_err = f"unexpected: {e}"
        if attempt < retries:
            time.sleep(5)

    return {
        "channel": "telegram_document",
        "status": "failed",
        "attempts": retries,
        "error": last_err,
    }


def strip_markdown(text: str) -> str:
    """Remove Telegram/Markdown markers so the text reads cleanly in plain text / Messages."""
    text = text.replace("`", "")
    text = text.replace("*", "")
    text = re.sub(r"_([^_]*\s[^_]*)_", r"\1", text)
    return text


def compose_imessage_summary(parsed: dict, date: str, edition: str) -> str:
    """Plain-text summary for iMessage (no Markdown; links render tappable)."""
    full = compose_telegram_summary(parsed, date, edition)
    return strip_markdown(full)


def send_imessage(recipient: str, text: str, dry_run: bool) -> dict:
    """Send via macOS Messages.app over iMessage using relay helper or osascript."""
    if dry_run:
        return {
            "channel": "imessage",
            "status": "dry_run",
            "recipient": recipient,
            "would_send_chars": len(text),
            "preview": text,
        }

    # A run over SSH or in a background session cannot drive Messages.app; the Mac's
    # iMessage helper (launchd relay) can, even with the screen locked.
    if IMESSAGE_HELPER.exists():
        try:
            r = subprocess.run(
                [sys.executable, str(IMESSAGE_HELPER), "send", "--to", recipient, "--text", text, "--tag", "hive-mind"],
                capture_output=True, text=True, timeout=150,
            )
            res = json.loads(r.stdout.strip().splitlines()[-1])
        except Exception as e:
            return {"channel": "imessage", "status": "failed", "recipient": recipient, "error": f"helper: {e}"}
        res.update({"channel": "imessage", "recipient": recipient})
        return res

    script = (
        'on run {targetHandle, msgText}\n'
        '    tell application "Messages"\n'
        '        set targetService to 1st account whose service type = iMessage\n'
        '        set targetBuddy to participant targetHandle of targetService\n'
        '        send msgText to targetBuddy\n'
        '    end tell\n'
        'end run'
    )
    try:
        result = subprocess.run(
            ["osascript", "-", recipient, text],
            input=script,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode == 0:
            return {
                "channel": "imessage",
                "status": "sent",
                "recipient": recipient,
                "sent_at": datetime.now(timezone.utc).isoformat(),
            }
        return {
            "channel": "imessage",
            "status": "failed",
            "recipient": recipient,
            "error": (result.stderr or "osascript nonzero exit").strip()[:300],
        }
    except subprocess.TimeoutExpired:
        return {"channel": "imessage", "status": "failed", "error": "timeout"}
    except FileNotFoundError:
        return {"channel": "imessage", "status": "failed", "error": "osascript not found (not macOS?)"}
    except Exception as e:
        return {"channel": "imessage", "status": "failed", "error": f"unexpected: {e}"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True, help="YYYY-MM-DD")
    ap.add_argument("--edition", choices=["morning", "evening"], default="morning")
    ap.add_argument(
        "--channel",
        choices=["telegram", "imessage", "both"],
        default="both",
        help="Delivery channel(s). Each is skipped gracefully if credentials are missing.",
    )
    ap.add_argument("--document-only", action="store_true", help="Send only the Telegram .md attachment (safe retry after timeout)")
    ap.add_argument("--text-only", action="store_true", help="Skip the Telegram .md attachment")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    brief_path = REPO / f"briefs/{args.date}-{args.edition}.md"
    if not brief_path.exists():
        print(f"ERROR: brief not found at {brief_path}", file=sys.stderr)
        return 1

    text = brief_path.read_text(encoding="utf-8")
    parsed = parse_brief(text)

    want_tg = args.document_only or args.channel in ("telegram", "both")
    want_im = (not args.document_only) and args.channel in ("imessage", "both")
    results = []

    # --- Telegram channel ---
    if want_tg:
        token = read_credential(TELEGRAM_TOKEN_FILE)
        chat_id = read_credential(TELEGRAM_CHAT_ID_FILE)
        if not token or not chat_id:
            print(
                f"WARN: skipping Telegram — missing telegram_bot_token.txt or telegram_chat_id.txt at {REPO}",
                file=sys.stderr,
            )
        else:
            if not args.document_only:
                summary = compose_telegram_summary(parsed, args.date, args.edition)
                msg_result = send_telegram_message(token, chat_id, summary, args.dry_run)
                print(json.dumps(msg_result, indent=2))
                results.append(msg_result)
            if not args.text_only:
                doc_caption = f"Hive-Mind Crisis Brief — {args.date} ({args.edition.capitalize()})"
                doc_result = send_telegram_document(
                    token, chat_id, brief_path, doc_caption, args.dry_run
                )
                print(json.dumps(doc_result, indent=2))
                results.append(doc_result)

    # --- iMessage channel ---
    if want_im:
        recipient = read_credential(IMESSAGE_RECIPIENT_FILE)
        if not recipient:
            print(
                f"WARN: skipping iMessage — missing imessage_recipient.txt at {REPO}",
                file=sys.stderr,
            )
        else:
            im_summary = compose_imessage_summary(parsed, args.date, args.edition)
            im_result = send_imessage(recipient, im_summary, args.dry_run)
            print(json.dumps(im_result, indent=2))
            results.append(im_result)

    # Write delivery receipt
    log_dir = REPO / f"staging/{args.date}-{args.edition}"
    log_dir.mkdir(parents=True, exist_ok=True)
    receipt = {
        "date": args.date,
        "edition": args.edition,
        "channel": "telegram_document" if args.document_only else args.channel,
        "results": results,
    }
    (log_dir / "delivery-log.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")

    if not results:
        print("ERROR: no channels attempted (all credentials missing)", file=sys.stderr)
        return 2

    success_states = ("sent", "sent_plain", "dry_run")
    if any(r.get("status") in success_states for r in results):
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
