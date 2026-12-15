#!/usr/bin/env python3
"""
Hive Mind — Comprehensive Market Data Pull (v2)

Upgrades over v1:
  - Batched yf.download(..., threads=True) for 5-10x faster pulls
  - Fixed mislabeled tickers (^IRX is US 3M T-Bill, NOT US 2Y; ZL=F is Soybean Oil proxy)
  - Official US Treasury par yields (2Y / 10Y / 30Y) via home.treasury.gov CSV
  - Official FRED High-Yield OAS (BAMLH0A0HYM2) via fred.stlouisfed.org CSV
  - Explicit front-month & next-month contract support + roll-jump detection
  - Intraday bar pull mode (--bars) with explicit UTC & IST timestamps and staleness flagging
    (prevents Flag H5 stale-quote errors like lagged ^VIX / European quotes)

Usage:
  python3 scripts/market-data.py                          # Full report + macro + alerts
  python3 scripts/market-data.py --json                   # Structured JSON (for graph updates)
  python3 scripts/market-data.py --alerts                 # Significant moves only (>2% 1D or >10% 1M)
  python3 scripts/market-data.py --macro                  # US Treasury par yields + FRED HY OAS only
  python3 scripts/market-data.py --bars 5m --period 5d BZ=F GC=F ^GSPC ^VIX
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timedelta, timezone
import io
import json
import sys
from typing import Any
from urllib.request import Request, urlopen
import warnings

warnings.filterwarnings("ignore")

IST = timezone(timedelta(hours=5, minutes=30))

# ============================================================
# FULL ASSET UNIVERSE — grouped by category
# ============================================================
ASSETS: dict[str, dict[str, str]] = {
    # --- ENERGY (direct crisis exposure) ---
    "Brent Crude (cont.)": {"ticker": "BZ=F", "category": "energy", "unit": "$/bbl"},
    "WTI Crude (cont.)": {"ticker": "CL=F", "category": "energy", "unit": "$/bbl"},
    "European TTF Gas": {"ticker": "TTF=F", "category": "energy", "unit": "€/MWh"},
    "Natural Gas (Henry Hub)": {"ticker": "NG=F", "category": "energy", "unit": "$/MMBtu"},
    "Heating Oil": {"ticker": "HO=F", "category": "energy", "unit": "$/gal"},
    "RBOB Gasoline": {"ticker": "RB=F", "category": "energy", "unit": "$/gal"},

    # --- METALS (safe haven + industrial) ---
    "Gold": {"ticker": "GC=F", "category": "metals", "unit": "$/oz"},
    "Silver": {"ticker": "SI=F", "category": "metals", "unit": "$/oz"},
    "Copper": {"ticker": "HG=F", "category": "metals", "unit": "$/lb"},
    "Platinum": {"ticker": "PL=F", "category": "metals", "unit": "$/oz"},
    "Palladium": {"ticker": "PA=F", "category": "metals", "unit": "$/oz"},
    "Aluminum (LME)": {"ticker": "ALI=F", "category": "metals", "unit": "$/mt"},

    # --- AGRICULTURE / FOOD (food security, fertilizer downstream) ---
    "Wheat": {"ticker": "ZW=F", "category": "agriculture", "unit": "¢/bu"},
    "Corn": {"ticker": "ZC=F", "category": "agriculture", "unit": "¢/bu"},
    "Soybeans": {"ticker": "ZS=F", "category": "agriculture", "unit": "¢/bu"},
    "Rough Rice": {"ticker": "ZR=F", "category": "agriculture", "unit": "¢/cwt"},
    "Soybean Oil (Palm Proxy)": {"ticker": "ZL=F", "category": "agriculture", "unit": "¢/lb"},
    "Sugar": {"ticker": "SB=F", "category": "agriculture", "unit": "¢/lb"},

    # --- EQUITY INDICES (global coverage) ---
    "S&P 500": {"ticker": "^GSPC", "category": "equity_index", "unit": ""},
    "NASDAQ Composite": {"ticker": "^IXIC", "category": "equity_index", "unit": ""},
    "Dow Jones": {"ticker": "^DJI", "category": "equity_index", "unit": ""},
    "PHLX Semiconductor (SOX)": {"ticker": "^SOX", "category": "equity_index", "unit": ""},
    "Nifty 50": {"ticker": "^NSEI", "category": "equity_index", "unit": ""},
    "Sensex": {"ticker": "^BSESN", "category": "equity_index", "unit": ""},
    "Bank Nifty": {"ticker": "^NSEBANK", "category": "equity_index", "unit": ""},
    "Nifty IT": {"ticker": "^CNXIT", "category": "equity_index", "unit": ""},
    "India VIX": {"ticker": "^INDIAVIX", "category": "bond", "unit": ""},
    "Saudi Tadawul (TASI)": {"ticker": "^TASI.SR", "category": "equity_index", "unit": ""},
    "FTSE 100": {"ticker": "^FTSE", "category": "equity_index", "unit": ""},
    "DAX": {"ticker": "^GDAXI", "category": "equity_index", "unit": ""},
    "CAC 40 (France)": {"ticker": "^FCHI", "category": "equity_index", "unit": ""},
    "STOXX 600 (Europe)": {"ticker": "^STOXX", "category": "equity_index", "unit": ""},
    "Nikkei 225": {"ticker": "^N225", "category": "equity_index", "unit": ""},
    "Shanghai Composite": {"ticker": "000001.SS", "category": "equity_index", "unit": ""},
    "Hang Seng (HK)": {"ticker": "^HSI", "category": "equity_index", "unit": ""},
    "KOSPI (S. Korea)": {"ticker": "^KS11", "category": "equity_index", "unit": ""},
    "Taiwan TAIEX": {"ticker": "^TWII", "category": "equity_index", "unit": ""},
    "ASX 200 (Australia)": {"ticker": "^AXJO", "category": "equity_index", "unit": ""},
    "Bovespa (Brazil)": {"ticker": "^BVSP", "category": "equity_index", "unit": ""},
    "MSCI EM ETF (EEM)": {"ticker": "EEM", "category": "equity_index", "unit": "$"},

    # --- SECTOR ETFs ---
    "Energy Sector (XLE)": {"ticker": "XLE", "category": "sector_etf", "unit": "$"},
    "Defense & Aero (ITA)": {"ticker": "ITA", "category": "sector_etf", "unit": "$"},
    "Semiconductors (SMH)": {"ticker": "SMH", "category": "sector_etf", "unit": "$"},
    "Shipping (BOAT)": {"ticker": "BOAT", "category": "sector_etf", "unit": "$"},
    "Uranium (URA)": {"ticker": "URA", "category": "sector_etf", "unit": "$"},
    "High-Yield Credit (HYG)": {"ticker": "HYG", "category": "bond", "unit": "$"},

    # --- KEY SINGLE STOCKS (crisis bellwethers) ---
    "Exxon Mobil": {"ticker": "XOM", "category": "stock", "unit": "$"},
    "Lockheed Martin": {"ticker": "LMT", "category": "stock", "unit": "$"},
    "Cheniere Energy (LNG)": {"ticker": "LNG", "category": "stock", "unit": "$"},
    "Frontline (Tankers)": {"ticker": "FRO", "category": "stock", "unit": "$"},
    "CF Industries": {"ticker": "CF", "category": "stock", "unit": "$"},
    "Nutrien": {"ticker": "NTR", "category": "stock", "unit": "$"},
    "Linde": {"ticker": "LIN", "category": "stock", "unit": "$"},
    "BASF": {"ticker": "BAS.DE", "category": "stock", "unit": "€"},
    "TSMC (2330.TW)": {"ticker": "2330.TW", "category": "stock", "unit": "NT$"},
    "Samsung (005930.KS)": {"ticker": "005930.KS", "category": "stock", "unit": "₩"},
    "SK hynix (000660.KS)": {"ticker": "000660.KS", "category": "stock", "unit": "₩"},

    # --- BONDS & YIELDS (yfinance intraday proxies; official par yields pulled from Treasury.gov) ---
    "US 10Y Yield (CBOE ^TNX)": {"ticker": "^TNX", "category": "bond", "unit": "%"},
    "US 3M T-Bill Yield (^IRX)": {"ticker": "^IRX", "category": "bond", "unit": "%"},
    "VIX (Fear Index)": {"ticker": "^VIX", "category": "bond", "unit": ""},

    # --- CURRENCIES ---
    "USD/INR": {"ticker": "INR=X", "category": "currency", "unit": "₹"},
    "DXY (Dollar Index)": {"ticker": "DX-Y.NYB", "category": "currency", "unit": ""},
    "EUR/USD": {"ticker": "EURUSD=X", "category": "currency", "unit": ""},
    "USD/CNY": {"ticker": "CNY=X", "category": "currency", "unit": ""},
    "GBP/USD": {"ticker": "GBPUSD=X", "category": "currency", "unit": ""},
    "USD/JPY": {"ticker": "JPY=X", "category": "currency", "unit": "¥"},
    "AUD/USD": {"ticker": "AUDUSD=X", "category": "currency", "unit": ""},
    "USD/BRL": {"ticker": "BRL=X", "category": "currency", "unit": "R$"},
    "USD/TRY": {"ticker": "TRY=X", "category": "currency", "unit": "₺"},
    "USD/KRW": {"ticker": "KRW=X", "category": "currency", "unit": "₩"},
}

ALERT_THRESHOLD_1D = 2.0
ALERT_THRESHOLD_1M = 10.0

FUTURES_MONTH_CODES = {
    1: "F", 2: "G", 3: "H", 4: "J", 5: "K", 6: "M",
    7: "N", 8: "Q", 9: "U", 10: "V", 11: "X", 12: "Z",
}


def explicit_front_contracts(ref_date: datetime | None = None) -> dict[str, dict[str, str]]:
    """Build explicit non-rolling front + next month NYMEX/COMEX contract tickers."""
    now = ref_date or datetime.now(IST)
    y, m = now.year, now.month

    def ym_code(offset: int) -> tuple[str, str]:
        mm = ((m - 1 + offset) % 12) + 1
        yy = y + ((m - 1 + offset) // 12)
        return f"{FUTURES_MONTH_CODES[mm]}{yy % 100:02d}", f"{yy}-{mm:02d}"

    # Brent front month is typically m+2 (expires end of m for m+2); include m+1, m+2, m+3
    out: dict[str, dict[str, str]] = {}
    for off in (1, 2, 3):
        code, label = ym_code(off)
        out[f"Brent {label} (BZ{code}.NYM)"] = {"ticker": f"BZ{code}.NYM", "category": "energy_contract", "unit": "$/bbl"}
    for off in (1, 2):
        code, label = ym_code(off)
        out[f"WTI {label} (CL{code}.NYM)"] = {"ticker": f"CL{code}.NYM", "category": "energy_contract", "unit": "$/bbl"}
    return out


def fetch_treasury_par_yields(year: int | None = None) -> list[dict[str, Any]]:
    """Fetch latest 5 rows of official US Treasury Daily Par Yield Curve (2Y, 10Y, 30Y)."""
    yr = year or datetime.now(timezone.utc).year
    url = (
        f"https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
        f"daily-treasury-rates.csv/{yr}/all?type=daily_treasury_yield_curve"
        f"&field_tdr_date_value={yr}&page&_format=csv"
    )
    req = Request(url, headers={"User-Agent": "hive-mind/2.0"})
    with urlopen(req, timeout=20) as resp:
        text = resp.read().decode("utf-8", errors="replace")
    rows = list(csv.DictReader(io.StringIO(text)))
    out = []
    for r in rows[:5]:
        out.append(
            {
                "date": r.get("Date", ""),
                "us_2y": r.get("2 Yr", ""),
                "us_10y": r.get("10 Yr", ""),
                "us_30y": r.get("30 Yr", ""),
            }
        )
    return out


def fetch_fred_series(series_id: str, limit: int = 5) -> list[dict[str, str]]:
    """Fetch latest observations of a public FRED CSV series (no API key needed)."""
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
    req = Request(url, headers={"User-Agent": "hive-mind/2.0"})
    with urlopen(req, timeout=20) as resp:
        text = resp.read().decode("utf-8", errors="replace")
    rows = [r for r in csv.DictReader(io.StringIO(text)) if r.get(series_id) not in (None, "", ".")]
    return [{"date": r.get("observation_date", r.get("DATE", "")), "value": r[series_id]} for r in rows[-limit:]]


def fetch_macro_official() -> dict[str, Any]:
    """Pull official US Treasury par yields and FRED HY OAS (deployment condition 2)."""
    macro: dict[str, Any] = {"pulled_ist": datetime.now(IST).strftime("%Y-%m-%d %H:%M IST")}
    try:
        macro["treasury_par_yields"] = fetch_treasury_par_yields()
    except Exception as e:
        macro["treasury_par_error"] = str(e)
    try:
        macro["fred_hy_oas_pct"] = fetch_fred_series("BAMLH0A0HYM2", limit=5)
    except Exception as e:
        macro["fred_hy_oas_error"] = str(e)
    return macro


def fetch_batched_yfinance(universe: dict[str, dict[str, str]]) -> tuple[list[dict[str, Any]], list[str]]:
    """Fetch 3-month daily bars for all tickers in one threaded batch call."""
    import yfinance as yf

    tickers = [info["ticker"] for info in universe.values()]
    ticker_to_names: dict[str, list[str]] = {}
    for name, info in universe.items():
        ticker_to_names.setdefault(info["ticker"], []).append(name)

    df = yf.download(
        tickers=tickers,
        period="3mo",
        interval="1d",
        group_by="ticker",
        auto_adjust=False,
        threads=True,
        progress=False,
    )

    results: list[dict[str, Any]] = []
    errors: list[str] = []

    single_ticker = len(tickers) == 1
    for name, info in universe.items():
        tk = info["ticker"]
        try:
            sub = df if single_ticker else df[tk]
            closes = sub["Close"].dropna()
            if len(closes) < 2:
                errors.append(f"{name} ({tk}): <2 bars")
                continue

            current = float(closes.iloc[-1])
            prev = float(closes.iloc[-2])
            d1 = (current - prev) / prev * 100.0

            idx_1m = max(0, len(closes) - 22)
            m1_price = float(closes.iloc[idx_1m])
            d1m = (current - m1_price) / m1_price * 100.0

            m3_price = float(closes.iloc[0])
            d3m = (current - m3_price) / m3_price * 100.0

            is_alert = abs(d1) >= ALERT_THRESHOLD_1D or abs(d1m) >= ALERT_THRESHOLD_1M
            # Flag potential continuous-futures roll jump (>4% 1D on =F ticker)
            roll_warning = tk.endswith("=F") and abs(d1) >= 4.0

            results.append(
                {
                    "name": name,
                    "ticker": tk,
                    "category": info["category"],
                    "unit": info["unit"],
                    "price": current,
                    "prev_close": prev,
                    "delta_1d": d1,
                    "delta_1m": d1m,
                    "delta_3m": d3m,
                    "date": closes.index[-1].strftime("%Y-%m-%d"),
                    "alert": is_alert,
                    "roll_warning": roll_warning,
                }
            )
        except Exception as e:
            errors.append(f"{name} ({tk}): {e}")

    return results, errors


def run_bars_mode(interval: str, period: str, tickers: list[str], tail: int = 12) -> int:
    """Pull intraday bars with explicit IST + UTC timestamps and quote staleness check."""
    import yfinance as yf

    now_ist = datetime.now(IST)
    print(f"=== INTRADAY BARS ({interval}, period={period}) — pulled {now_ist.strftime('%Y-%m-%d %H:%M:%S IST')} ===")
    for tk in tickers:
        try:
            h = yf.Ticker(tk).history(period=period, interval=interval, auto_adjust=False)
            if h.empty:
                print(f"\n{tk}: NO DATA")
                continue
            last_ts = h.index[-1].to_pydatetime()
            if last_ts.tzinfo is None:
                last_ts = last_ts.replace(tzinfo=timezone.utc)
            last_ist = last_ts.astimezone(IST)
            lag_min = (now_ist - last_ist).total_seconds() / 60.0
            stale_flag = f"  [STALE: {lag_min:.0f}m lag]" if lag_min > 10 else ""
            print(f"\n{tk} — last bar {last_ist.strftime('%Y-%m-%d %H:%M IST')} ({last_ts.astimezone(timezone.utc).strftime('%H:%M UTC')}){stale_flag}")
            for ts, row in h.tail(tail).iterrows():
                dt = ts.to_pydatetime()
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                dt_ist = dt.astimezone(IST)
                print(
                    f"  {dt_ist.strftime('%m-%d %H:%M IST')} | "
                    f"O={row['Open']:.3f} H={row['High']:.3f} L={row['Low']:.3f} C={row['Close']:.3f}"
                )
        except Exception as e:
            print(f"\n{tk}: ERROR {e}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Hive Mind Market Data Pull (v2)")
    ap.add_argument("--json", action="store_true", help="Output structured JSON")
    ap.add_argument("--alerts", action="store_true", help="Show significant moves only")
    ap.add_argument("--macro", action="store_true", help="Pull official US Treasury par + FRED HY OAS only")
    ap.add_argument("--contracts", action="store_true", help="Include explicit front/next Brent & WTI contracts")
    ap.add_argument("--no-macro", action="store_true", help="Skip Treasury/FRED network calls")
    ap.add_argument("--bars", metavar="INTERVAL", help="Pull intraday bars (e.g. 1m, 5m, 15m, 60m) for trailing tickers")
    ap.add_argument("--period", default="5d", help="Period for --bars mode (default: 5d)")
    ap.add_argument("--tail", type=int, default=12, help="Rows per ticker in --bars mode")
    ap.add_argument("tickers", nargs="*", help="Tickers for --bars mode")
    args = ap.parse_args()

    if args.bars:
        tks = args.tickers or ["BZ=F", "GC=F", "^GSPC", "^VIX", "^TNX", "DX-Y.NYB"]
        return run_bars_mode(args.bars, args.period, tks, tail=args.tail)

    if args.macro:
        macro = fetch_macro_official()
        print(json.dumps(macro, indent=2))
        return 0

    universe = dict(ASSETS)
    if args.contracts:
        universe.update(explicit_front_contracts())

    print(f"Fetching {len(universe)} assets (batched)...", file=sys.stderr)
    results, errors = fetch_batched_yfinance(universe)
    macro = {} if args.no_macro else fetch_macro_official()

    if args.json:
        print(
            json.dumps(
                {
                    "pulled_ist": datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S IST"),
                    "assets": results,
                    "macro": macro,
                    "errors": errors,
                },
                indent=2,
            )
        )
        return 0

    categories: dict[str, list[dict[str, Any]]] = {}
    for r in results:
        categories.setdefault(r["category"], []).append(r)

    cat_labels = {
        "energy": "ENERGY",
        "energy_contract": "EXPLICIT ENERGY CONTRACTS (NON-ROLLING)",
        "metals": "METALS",
        "agriculture": "AGRICULTURE / FOOD",
        "equity_index": "EQUITY INDICES",
        "sector_etf": "SECTOR ETFs",
        "stock": "BELLWETHER STOCKS",
        "bond": "BONDS, CREDIT & VOLATILITY",
        "currency": "CURRENCIES",
    }

    now = datetime.now(IST).strftime("%Y-%m-%d %H:%M IST")
    print(f"\n{'='*86}")
    print(f"  HIVE MIND MARKET DATA — {now}")
    print(f"  {len(results)} assets fetched | Alerts: >{ALERT_THRESHOLD_1D}% 1D or >{ALERT_THRESHOLD_1M}% 1M")
    print(f"{'='*86}\n")

    if macro:
        print("  OFFICIAL MACRO PRINTS (US Treasury Par Yields + FRED HY OAS)")
        print(f"  {'─'*82}")
        for row in macro.get("treasury_par_yields", [])[:3]:
            print(f"  Treasury Par {row['date']}: 2Y={row['us_2y']}% | 10Y={row['us_10y']}% | 30Y={row['us_30y']}%")
        if macro.get("treasury_par_error"):
            print(f"  Treasury Par ERROR: {macro['treasury_par_error']}")
        for row in macro.get("fred_hy_oas_pct", [])[-3:]:
            print(f"  FRED HY OAS  {row['date']}: {row['value']}%")
        if macro.get("fred_hy_oas_error"):
            print(f"  FRED HY OAS ERROR: {macro['fred_hy_oas_error']}")
        print()

    alerts = [r for r in results if r.get("alert")]
    if alerts:
        print(f"  *** {len(alerts)} SIGNIFICANT MOVES ***")
        for r in sorted(alerts, key=lambda x: abs(x["delta_1d"]), reverse=True):
            flag = "▲" if r["delta_1d"] > 0 else "▼"
            roll = " [CHECK ROLL]" if r.get("roll_warning") else ""
            print(
                f"  {flag} {r['name']:30s} {r['unit']}{r['price']:>10.2f}  "
                f"1D: {r['delta_1d']:>+6.1f}%  1M: {r['delta_1m']:>+6.1f}% ({r['date']}){roll}"
            )
        print()

    if args.alerts:
        if not alerts:
            print("  No significant moves today.")
        return 0

    for cat_key in [
        "energy", "energy_contract", "metals", "agriculture",
        "equity_index", "sector_etf", "stock", "bond", "currency",
    ]:
        if cat_key not in categories:
            continue
        print(f"  {cat_labels.get(cat_key, cat_key)}")
        print(f"  {'─'*82}")
        for r in categories[cat_key]:
            flag = " *** " if r.get("alert") else "     "
            roll = " [ROLL?]" if r.get("roll_warning") else ""
            print(
                f"{flag}{r['name']:30s} {r['unit']}{r['price']:>10.2f}  │ "
                f"1D: {r['delta_1d']:>+6.1f}% │ 1M: {r['delta_1m']:>+6.1f}% │ "
                f"3M: {r['delta_3m']:>+6.1f}% │ {r['date']}{roll}"
            )
        print()

    if errors:
        print(f"  FAILED ({len(errors)}): {'; '.join(errors)}")

    print("\n  NOTE: Assets still requiring web search (not on yfinance/FRED):")
    print("  • VLCC TD3C / TD22 tanker day rates (Baltic Exchange / Clarksons)")
    print("  • Urea / DAP fertilizer prices (Argus / CRU)")
    print("  • Helium spot prices & fab inventory notices")
    print("  • Container freight (Drewry WCI / Freightos FBX)")
    print("  • Marine war-risk insurance premiums & Hormuz AIS transits (JMIC / Kpler / Windward)")
    print("  • India 10Y G-Sec yield & RBI weekly forex reserves")
    return 0


if __name__ == "__main__":
    sys.exit(main())
