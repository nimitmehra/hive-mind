#!/usr/bin/env python3
"""
market_calendar.py — Deterministic exchange holiday & trading-day calculator.

Prevents calendar arithmetic errors (e.g., Flag H1 on 2026-11-20 where Tue 24 Nov
Guru Nanak Jayanti NSE holiday was missed in trigger "earliest fire" dates).

Usage:
    python3 scripts/market_calendar.py add 2026-11-20 2 --exchange NSE
    python3 scripts/market_calendar.py add 2026-11-20 3 --exchange NYSE
    python3 scripts/market_calendar.py check 2026-11-24 --exchange NSE
    python3 scripts/market_calendar.py sessions 2026-11-20 5 --exchange NSE
"""
from __future__ import annotations

import argparse
from datetime import date, timedelta
import sys

# Official market holidays (YYYY-MM-DD: Name)
# Source: NSE circular + NYSE calendar (extend annually)
HOLIDAYS: dict[str, dict[str, str]] = {
    "NSE": {
        # 2026 NSE Equity & Currency Derivatives holidays
        "2026-01-26": "Republic Day",
        "2026-03-03": "Holi",
        "2026-03-26": "Shri Ram Navami",
        "2026-03-31": "Shri Mahavir Jayanti",
        "2026-04-03": "Good Friday",
        "2026-04-14": "Dr. Baba Saheb Ambedkar Jayanti",
        "2026-05-01": "Maharashtra Day",
        "2026-05-28": "Bakri Id",
        "2026-06-26": "Muharram",
        "2026-09-14": "Ganesh Chaturthi",
        "2026-10-02": "Mahatma Gandhi Jayanti",
        "2026-10-20": "Dussehra",
        "2026-11-10": "Diwali-Balipratipada",
        "2026-11-24": "Prakash Gurpurb Sri Guru Nanak Dev (Guru Nanak Jayanti)",
        "2026-12-25": "Christmas",
        # 2027 NSE major fixed/lunar holidays (verify against NSE circular in Dec 2026)
        "2027-01-26": "Republic Day",
        "2027-03-26": "Good Friday",
        "2027-04-14": "Dr. Baba Saheb Ambedkar Jayanti",
        "2027-08-15": "Independence Day",
        "2027-10-02": "Mahatma Gandhi Jayanti",
        "2027-12-25": "Christmas",
    },
    "NYSE": {
        # 2026 NYSE holidays
        "2026-01-01": "New Year's Day",
        "2026-01-19": "Martin Luther King Jr. Day",
        "2026-02-16": "Presidents' Day",
        "2026-04-03": "Good Friday",
        "2026-05-25": "Memorial Day",
        "2026-06-19": "Juneteenth",
        "2026-07-03": "Independence Day (Observed)",
        "2026-09-07": "Labor Day",
        "2026-11-26": "Thanksgiving Day",
        "2026-12-25": "Christmas Day",
        # 2027 NYSE holidays
        "2027-01-01": "New Year's Day",
        "2027-01-18": "Martin Luther King Jr. Day",
        "2027-02-15": "Presidents' Day",
        "2027-03-26": "Good Friday",
        "2027-05-31": "Memorial Day",
        "2027-06-18": "Juneteenth (Observed)",
        "2027-07-05": "Independence Day (Observed)",
        "2027-09-06": "Labor Day",
        "2027-11-25": "Thanksgiving Day",
        "2027-12-24": "Christmas Day (Observed)",
    },
}


def parse_date(val: str | date) -> date:
    if isinstance(val, date):
        return val
    return date.fromisoformat(val)


def holiday_name(d: str | date, exchange: str = "NSE") -> str | None:
    dt = parse_date(d)
    ex = exchange.upper()
    return HOLIDAYS.get(ex, {}).get(dt.isoformat())


def is_trading_day(d: str | date, exchange: str = "NSE") -> bool:
    dt = parse_date(d)
    if dt.weekday() >= 5:  # Sat=5, Sun=6
        return False
    return holiday_name(dt, exchange) is None


def next_trading_sessions(
    start: str | date,
    count: int,
    exchange: str = "NSE",
    include_start: bool = False,
) -> list[date]:
    """Return the next `count` trading sessions from `start`."""
    dt = parse_date(start)
    sessions: list[date] = []
    if include_start and is_trading_day(dt, exchange):
        sessions.append(dt)
    cur = dt
    while len(sessions) < count:
        cur += timedelta(days=1)
        if is_trading_day(cur, exchange):
            sessions.append(cur)
    return sessions


def add_trading_days(start: str | date, n: int, exchange: str = "NSE") -> date:
    """Add `n` trading sessions after `start` (n=0 returns start if trading day else next)."""
    dt = parse_date(start)
    if n == 0:
        while not is_trading_day(dt, exchange):
            dt += timedelta(days=1)
        return dt
    step = 1 if n > 0 else -1
    remaining = abs(n)
    cur = dt
    while remaining > 0:
        cur += timedelta(days=step)
        if is_trading_day(cur, exchange):
            remaining -= 1
    return cur


def skipped_holidays_between(start: str | date, end: str | date, exchange: str = "NSE") -> list[tuple[date, str]]:
    """List weekday exchange holidays strictly between start and end (inclusive of end)."""
    d1, d2 = parse_date(start), parse_date(end)
    if d1 > d2:
        d1, d2 = d2, d1
    hits: list[tuple[date, str]] = []
    cur = d1 + timedelta(days=1)
    while cur <= d2:
        name = holiday_name(cur, exchange)
        if name and cur.weekday() < 5:
            hits.append((cur, name))
        cur += timedelta(days=1)
    return hits


def main() -> int:
    ap = argparse.ArgumentParser(description="Deterministic NSE/NYSE market calendar helper")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_add = sub.add_parser("add", help="Add N trading sessions to a date")
    p_add.add_argument("start", help="YYYY-MM-DD")
    p_add.add_argument("n", type=int, help="Number of trading sessions to add")
    p_add.add_argument("--exchange", "-e", choices=["NSE", "NYSE"], default="NSE")

    p_chk = sub.add_parser("check", help="Check if a date is a trading day")
    p_chk.add_argument("date", help="YYYY-MM-DD")
    p_chk.add_argument("--exchange", "-e", choices=["NSE", "NYSE"], default="NSE")

    p_ses = sub.add_parser("sessions", help="List next N trading sessions")
    p_ses.add_argument("start", help="YYYY-MM-DD")
    p_ses.add_argument("count", type=int, help="Number of sessions to list")
    p_ses.add_argument("--exchange", "-e", choices=["NSE", "NYSE"], default="NSE")
    p_ses.add_argument("--include-start", action="store_true")

    args = ap.parse_args()

    if args.cmd == "add":
        res = add_trading_days(args.start, args.n, args.exchange)
        skipped = skipped_holidays_between(args.start, res, args.exchange)
        print(f"{res.strftime('%a %Y-%m-%d')} ({args.exchange}, +{args.n} sessions from {args.start})")
        for hdate, hname in skipped:
            print(f"  skipped holiday: {hdate.strftime('%a %Y-%m-%d')} — {hname}")
    elif args.cmd == "check":
        dt = parse_date(args.date)
        ok = is_trading_day(dt, args.exchange)
        h = holiday_name(dt, args.exchange)
        reason = "trading day" if ok else (f"HOLIDAY: {h}" if h else "weekend")
        print(f"{dt.strftime('%a %Y-%m-%d')} ({args.exchange}): {reason}")
        return 0 if ok else 1
    elif args.cmd == "sessions":
        ses = next_trading_sessions(args.start, args.count, args.exchange, args.include_start)
        for i, d in enumerate(ses, 1):
            print(f"  {i}. {d.strftime('%a %Y-%m-%d')}")
        if ses:
            skipped = skipped_holidays_between(args.start, ses[-1], args.exchange)
            for hdate, hname in skipped:
                print(f"  [holiday skipped: {hdate.strftime('%a %Y-%m-%d')} — {hname}]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
