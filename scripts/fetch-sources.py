#!/usr/bin/env python3
"""
fetch-sources.py — Pre-sweep official RSS & structured public data collector for Hive Mind.

Runs BEFORE the 6 research desks launch (~10-20s) to pull:
  1. Official structured macro CSVs (US Treasury Par Yields + FRED HY OAS, breakevens,
     real yields, EIA Brent spot) — zero 403s, exact dates.
  2. Official government, maritime, military, and open-press RSS/Atom feeds grouped
     by research desk, filtered to the requested lookback window, with exact UTC + IST
     timestamps and cleaned summary/body excerpts (never bare headlines alone).

Usage:
    python3 scripts/fetch-sources.py --hours 36 --out staging/2026-11-23-morning/pre-sweep-feeds.md
    python3 scripts/fetch-sources.py --hours 24 --json
    python3 scripts/fetch-sources.py --list-feeds
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import html
import io
import json
from pathlib import Path
import re
import sys
from typing import Any
from urllib.parse import quote_plus
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

IST = timezone(timedelta(hours=5, minutes=30))
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) HiveMindFeedReader/2.0"

# Official & open-syndication RSS/Atom feeds grouped by Hive Mind desk
FEEDS: dict[str, list[dict[str, str]]] = {
    "01-diplomacy": [
        {"name": "US DoD News", "url": "https://www.defense.gov/DesktopModules/ArticleCS/RSS.ashx?ContentType=1&Site=945&max=20"},
        {"name": "IAEA News", "url": "https://www.iaea.org/feeds/topnews"},
        {"name": "UN News Middle East", "url": "https://news.un.org/feed/subscribe/en/news/region/middle-east/feed/rss.xml"},
        {"name": "Al Jazeera All", "url": "https://www.aljazeera.com/xml/rss/all.xml"},
        {"name": "Google News: US-Iran Diplomacy", "url": "https://news.google.com/rss/search?q=Iran+US+Trump+talks+OR+strike+when:2d&hl=en-US&gl=US&ceid=US:en"},
    ],
    "02-kinetic-hormuz": [
        {"name": "Combined Maritime Forces (CMF/JMIC)", "url": "https://combinedmaritimeforces.com/feed/"},
        {"name": "Maritime Executive", "url": "https://maritime-executive.com/rss"},
        {"name": "gCaptain Maritime", "url": "https://gcaptain.com/feed/"},
        {"name": "Tasnim News (English)", "url": "https://www.tasnimnews.com/en/rss/feed/0/0/8/1/TopStories"},
        {"name": "Google News: Hormuz/Tankers/UKMTO", "url": "https://news.google.com/rss/search?q=Strait+of+Hormuz+OR+UKMTO+OR+JMIC+OR+tanker+when:2d&hl=en-US&gl=US&ceid=US:en"},
    ],
    "03-saudi-houthi-opec": [
        {"name": "Arab News Middle East", "url": "https://www.arabnews.com/cat/2/rss.xml"},
        {"name": "Google News: Saudi/Houthi/Yemen/OPEC", "url": "https://news.google.com/rss/search?q=Houthi+OR+Yemen+OR+Saudi+OR+OPEC+oil+when:2d&hl=en-US&gl=US&ceid=US:en"},
    ],
    "04-israel-lebanon-europe": [
        {"name": "Times of Israel", "url": "https://www.timesofisrael.com/feed/"},
        {"name": "Jerusalem Post", "url": "https://www.jpost.com/rss/rssfeedsfrontpage.aspx"},
        {"name": "France 24 Middle East", "url": "https://www.france24.com/en/middle-east/rss"},
        {"name": "DW World", "url": "https://rss.dw.com/rdf/rss-en-world"},
    ],
    "05-india": [
        {"name": "RBI Press Releases", "url": "https://www.rbi.org.in/pressreleases_rss.xml"},
        {"name": "PIB India (English)", "url": "https://pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=3"},
        {"name": "Google News: India Markets/FII/Rupee/RBI", "url": "https://news.google.com/rss/search?q=Nifty+OR+FII+OR+rupee+OR+RBI+forex+reserves+when:2d&hl=en-IN&gl=IN&ceid=IN:en"},
    ],
    "06-macro-cascades": [
        {"name": "CNBC Top News", "url": "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100003114"},
        {"name": "CNBC Energy", "url": "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=19836768"},
        {"name": "OilPrice.com", "url": "https://oilprice.com/rss/main"},
        {"name": "Google News: Brent/TTF/Gold/Chips", "url": "https://news.google.com/rss/search?q=Brent+crude+OR+TTF+gas+OR+semiconductor+stocks+when:2d&hl=en-US&gl=US&ceid=US:en"},
    ],
}

FRED_SERIES = [
    ("BAMLH0A0HYM2", "US High-Yield OAS (%)"),
    ("DGS10", "US 10Y Constant Maturity (%)"),
    ("DGS2", "US 2Y Constant Maturity (%)"),
    ("T10YIE", "US 10Y Breakeven Inflation (%)"),
    ("DFII10", "US 10Y Real Yield (%)"),
    ("DCOILBRENTEU", "EIA Brent Spot ($/bbl)"),
]


def strip_html(raw: str) -> str:
    if not raw:
        return ""
    text = html.unescape(raw)
    text = re.sub(r"<script[\s\S]*?</script>", " ", text, flags=re.I)
    text = re.sub(r"<style[\s\S]*?</style>", " ", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def parse_timestamp(raw: str | None) -> datetime | None:
    if not raw:
        return None
    s = raw.strip()
    # Try RFC 2822 (RSS pubDate)
    try:
        dt = parsedate_to_datetime(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        pass
    # Try ISO 8601 (Atom / RDF dc:date)
    try:
        iso = s.replace("Z", "+00:00")
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def parse_feed_xml(xml_bytes: bytes, source_name: str, cutoff_utc: datetime | None = None) -> list[dict[str, Any]]:
    """Parse RSS 2.0, Atom 1.0, or RDF 1.0 XML into normalized items."""
    root = ET.fromstring(xml_bytes)
    items: list[dict[str, Any]] = []

    def local(tag: str) -> str:
        return tag.split("}", 1)[-1].lower()

    # Collect <item> (RSS/RDF) or <entry> (Atom)
    nodes = [el for el in root.iter() if local(el.tag) in ("item", "entry")]
    for el in nodes:
        title = ""
        link = ""
        summary = ""
        content = ""
        pub_raw = ""

        for child in el:
            lt = local(child.tag)
            txt = (child.text or "").strip()
            if lt == "title" and not title:
                title = strip_html(txt)
            elif lt == "link":
                if child.attrib.get("href"):
                    if not link or child.attrib.get("rel", "alternate") == "alternate":
                        link = child.attrib["href"].strip()
                elif txt and not link:
                    link = txt
            elif lt in ("description", "summary") and not summary:
                summary = strip_html(txt)
            elif lt in ("encoded", "content") and not content:
                content = strip_html(txt)
            elif lt in ("pubdate", "published", "updated", "date") and not pub_raw:
                pub_raw = txt

        if not title:
            continue

        dt_utc = parse_timestamp(pub_raw)
        if cutoff_utc and dt_utc and dt_utc < cutoff_utc:
            continue

        excerpt = content if len(content) > len(summary) else summary
        if len(excerpt) > 450:
            excerpt = excerpt[:447].rsplit(" ", 1)[0] + "..."

        items.append(
            {
                "source": source_name,
                "title": title,
                "link": link,
                "published_utc": dt_utc.strftime("%Y-%m-%d %H:%M UTC") if dt_utc else "unknown",
                "published_ist": dt_utc.astimezone(IST).strftime("%Y-%m-%d %H:%M IST") if dt_utc else "unknown",
                "sort_ts": dt_utc.timestamp() if dt_utc else 0.0,
                "excerpt": excerpt,
            }
        )
    return items


def fetch_single_feed(desk: str, feed: dict[str, str], cutoff_utc: datetime) -> dict[str, Any]:
    try:
        req = Request(feed["url"], headers={"User-Agent": USER_AGENT, "Accept": "application/rss+xml, application/xml, text/xml, */*"})
        with urlopen(req, timeout=15) as resp:
            raw = resp.read()
        items = parse_feed_xml(raw, feed["name"], cutoff_utc=cutoff_utc)
        return {"desk": desk, "name": feed["name"], "ok": True, "items": items}
    except Exception as e:
        return {"desk": desk, "name": feed["name"], "ok": False, "error": str(e), "items": []}


def fetch_macro_csvs() -> dict[str, Any]:
    out: dict[str, Any] = {"treasury_par": [], "fred": {}, "errors": []}
    yr = datetime.now(timezone.utc).year
    t_url = (
        f"https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
        f"daily-treasury-rates.csv/{yr}/all?type=daily_treasury_yield_curve"
        f"&field_tdr_date_value={yr}&page&_format=csv"
    )
    try:
        req = Request(t_url, headers={"User-Agent": USER_AGENT})
        with urlopen(req, timeout=15) as resp:
            text = resp.read().decode("utf-8", errors="replace")
        for r in list(csv.DictReader(io.StringIO(text)))[:4]:
            out["treasury_par"].append(
                {"date": r.get("Date", ""), "2Y": r.get("2 Yr", ""), "10Y": r.get("10 Yr", ""), "30Y": r.get("30 Yr", "")}
            )
    except Exception as e:
        out["errors"].append(f"Treasury Par: {e}")

    for sid, label in FRED_SERIES:
        try:
            url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}"
            req = Request(url, headers={"User-Agent": USER_AGENT})
            with urlopen(req, timeout=15) as resp:
                text = resp.read().decode("utf-8", errors="replace")
            rows = [r for r in csv.DictReader(io.StringIO(text)) if r.get(sid) not in (None, "", ".")]
            latest = rows[-3:]
            out["fred"][sid] = {
                "label": label,
                "latest": [{"date": r.get("observation_date", r.get("DATE", "")), "value": r[sid]} for r in latest],
            }
        except Exception as e:
            out["errors"].append(f"FRED {sid}: {e}")

    return out


def render_markdown(macro: dict[str, Any], desk_results: dict[str, list[dict[str, Any]]], feed_status: list[dict[str, Any]], hours: int, max_per_desk: int) -> str:
    now_ist = datetime.now(IST)
    ok_cnt = sum(1 for s in feed_status if s["ok"])
    lines = [
        f"# Pre-Sweep Official Feeds & Structured Macro — {now_ist.strftime('%Y-%m-%d %H:%M IST')}",
        f"*Lookback: last {hours}h | Feeds healthy: {ok_cnt}/{len(feed_status)} | Generated by `scripts/fetch-sources.py`*",
        "",
        "## Official Macro Data (Treasury Par + FRED)",
    ]
    if macro.get("treasury_par"):
        lines.append("| Date | US 2Y Par | US 10Y Par | US 30Y Par |")
        lines.append("|---|---|---|---|")
        for r in macro["treasury_par"]:
            lines.append(f"| {r['date']} | {r['2Y']}% | {r['10Y']}% | {r['30Y']}% |")
        lines.append("")
    if macro.get("fred"):
        lines.append("| Series | Latest Prints |")
        lines.append("|---|---|")
        for sid, info in macro["fred"].items():
            prints = " · ".join(f"{x['date']}: **{x['value']}**" for x in info["latest"])
            lines.append(f"| {info['label']} (`{sid}`) | {prints} |")
        lines.append("")
    if macro.get("errors"):
        lines.append("*Macro fetch errors:* " + "; ".join(macro["errors"]))
        lines.append("")

    for desk in sorted(desk_results.keys()):
        items = desk_results[desk][:max_per_desk]
        lines.append(f"## Desk `{desk}` ({len(items)} items)")
        if not items:
            lines.append("- *(no feed items in window)*")
        for it in items:
            lines.append(f"- **[{it['published_ist']} | {it['source']}]** {it['title']}")
            if it["excerpt"] and it["excerpt"].lower() != it["title"].lower():
                lines.append(f"  - {it['excerpt']}")
            if it["link"]:
                lines.append(f"  - Link: {it['link']}")
        lines.append("")

    failed = [s for s in feed_status if not s["ok"]]
    if failed:
        lines.append("## Feed Fetch Warnings")
        for s in failed:
            lines.append(f"- `{s['desk']}` / {s['name']}: {s.get('error')}")
        lines.append("")

    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Pre-sweep official RSS + structured macro fetcher")
    ap.add_argument("--hours", type=int, default=36, help="Lookback window in hours (default: 36)")
    ap.add_argument("--max-per-desk", type=int, default=20, help="Max items per desk in markdown output")
    ap.add_argument("--out", default=None, help="Output path for markdown pack")
    ap.add_argument("--json", action="store_true", help="Print JSON output to stdout")
    ap.add_argument("--skip-macro", action="store_true", help="Skip FRED/Treasury CSV fetches")
    ap.add_argument("--list-feeds", action="store_true", help="List configured feeds and exit")
    args = ap.parse_args()

    if args.list_feeds:
        for desk, flist in sorted(FEEDS.items()):
            print(f"{desk}:")
            for f in flist:
                print(f"  - {f['name']}: {f['url']}")
        return 0

    cutoff_utc = datetime.now(timezone.utc) - timedelta(hours=args.hours)
    tasks = [(desk, f) for desk, flist in FEEDS.items() for f in flist]

    desk_items: dict[str, list[dict[str, Any]]] = {d: [] for d in FEEDS}
    feed_status: list[dict[str, Any]] = []

    with ThreadPoolExecutor(max_workers=10) as ex:
        fut_macro = None if args.skip_macro else ex.submit(fetch_macro_csvs)
        futs = [ex.submit(fetch_single_feed, desk, f, cutoff_utc) for desk, f in tasks]
        for fut in as_completed(futs):
            res = fut.result()
            feed_status.append({"desk": res["desk"], "name": res["name"], "ok": res["ok"], "count": len(res["items"]), "error": res.get("error")})
            desk_items[res["desk"]].extend(res["items"])
        macro = fut_macro.result() if fut_macro else {}

    # Deduplicate and sort newest-first per desk
    for desk in desk_items:
        seen: set[str] = set()
        deduped = []
        for it in sorted(desk_items[desk], key=lambda x: x["sort_ts"], reverse=True):
            key = re.sub(r"\W+", "", it["title"].lower())[:60]
            if key not in seen:
                seen.add(key)
                deduped.append(it)
        desk_items[desk] = deduped

    if args.json:
        print(json.dumps({"macro": macro, "desks": desk_items, "feed_status": feed_status}, indent=2))
        return 0

    md = render_markdown(macro, desk_items, feed_status, args.hours, args.max_per_desk)
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(md, encoding="utf-8")
        ok_cnt = sum(1 for s in feed_status if s["ok"])
        total_items = sum(len(v) for v in desk_items.values())
        print(f"Wrote {out_p} ({total_items} items across {len(desk_items)} desks; {ok_cnt}/{len(feed_status)} feeds healthy)")
    else:
        print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
