"""Download research history for the three-market bot (BTC, HYPE, gold) into data/.

    pip install ccxt yfinance
    python scripts/download_three.py

Sources (all public, no keys):
  BTC   Coinbase BTC/USD daily, from 2015 (long history)
  HYPE  Hyperliquid HYPE perp daily, from its launch in late November 2024 (the longest history there is)
  Gold  Yahoo Finance GC=F (COMEX gold futures), from 2005, as the long-history stand-in for PAXG
        and XAUUSDT (PAXG and gold perps track the same gold price; check the gap with --check)

The same data is saved under both the spot names (BTC/USD, HYPE/USD, PAXG/USD) and the
perps names (BTC/USDC:USDC, HYPE/USDC:USDC, hip3:xyz:GOLD), so both settings files can backtest.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bot.data import DATA_DIR, csv_path  # noqa: E402

DAY_MS = 86_400_000
NAMES = {"BTC": ["BTC/USD", "BTC/USDC:USDC"], "HYPE": ["HYPE/USD", "HYPE/USDC:USDC"],
         "GOLD": ["PAXG/USD", "hip3:xyz:GOLD"]}


def ccxt_daily(exchange: str, symbol: str, start: str) -> pd.DataFrame:
    """Daily candles from a CCXT exchange, paging from `start` to today."""
    import ccxt
    ex = getattr(ccxt, exchange)({"enableRateLimit": True})
    ex.load_markets()
    since, now, rows = ex.parse8601(f"{start}T00:00:00Z"), ex.milliseconds(), []
    while since < now - DAY_MS:
        batch = ex.fetch_ohlcv(symbol, "1d", since=since, limit=300)
        if not batch:
            break
        rows += batch
        nxt = batch[-1][0] + DAY_MS
        if nxt <= since:
            break
        since = nxt
    df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"]).drop_duplicates("ts")
    df["date"] = pd.to_datetime(df["ts"], unit="ms").dt.normalize()
    return df.set_index("date").drop(columns="ts").astype(float).sort_index().iloc[:-1]


def yahoo_daily(ticker: str, start: str) -> pd.DataFrame:
    """Daily bars from Yahoo Finance."""
    import yfinance as yf
    df = yf.download(ticker, start=start, auto_adjust=True, progress=False)
    if hasattr(df.columns, "levels"):
        df.columns = df.columns.get_level_values(0)
    df = df.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].dropna()
    df.index = pd.to_datetime(df.index).normalize()
    df.index.name = "date"
    # Futures volume is in contracts of 100 oz: convert to ounces so traded value = price x volume
    df["volume"] = df["volume"] * 100
    return df


def to_calendar_days(df: pd.DataFrame) -> pd.DataFrame:
    """Gold futures trade 5 days a week, but PAXG and gold perps trade 7. Fill weekends and
    holidays with the last price (no move, no volume) so volatility is measured on the same
    365-day year as the live markets."""
    full = pd.date_range(df.index[0], df.index[-1], freq="D")
    out = df.reindex(full)
    close = out["close"].ffill()
    for col in ("open", "high", "low"):
        out[col] = out[col].fillna(close)
    out["close"], out["volume"] = close, out["volume"].fillna(0.0)
    out.index.name = "date"
    return out


def save(key: str, df: pd.DataFrame):
    for name in NAMES[key]:
        df.to_csv(csv_path(name))
    print(f"{key:5} {len(df):5} days  {df.index[0].date()} to {df.index[-1].date()}  -> {', '.join(NAMES[key])}")


def main():
    """Download BTC, HYPE and gold history and save it under spot and perps names."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2015-01-01")
    ap.add_argument("--check", action="store_true", help="compare Kraken PAXG with gold futures over the last ~2 years")
    a = ap.parse_args()
    DATA_DIR.mkdir(exist_ok=True)
    save("BTC", ccxt_daily("coinbase", "BTC/USD", a.start))
    save("HYPE", ccxt_daily("hyperliquid", "HYPE/USDC:USDC", "2024-11-01"))
    gold = yahoo_daily("GC=F", "2005-01-01")
    save("GOLD", to_calendar_days(gold))
    if a.check:
        paxg = ccxt_daily("kraken", "PAXG/USD", "2024-01-01")["close"]
        both = pd.concat({"paxg": paxg, "gold_futures": gold["close"]}, axis=1).dropna()
        gap = (both["paxg"] / both["gold_futures"] - 1) * 100
        print(f"PAXG vs gold futures over {len(both)} days: average gap {gap.mean():+.2f}%, "
              f"largest {gap.abs().max():.2f}%, daily-return correlation "
              f"{both.pct_change().corr().iloc[0, 1]:.3f}")
    print("Note: HYPE has only about two years of history. Treat HYPE backtest results with extra caution.")


if __name__ == "__main__":
    main()
