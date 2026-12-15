"""Download daily history for research (run on YOUR computer; needs internet).

    pip install ccxt yfinance
    python scripts/download_market_data.py

Crypto (Coinbase via CCXT for long history, Kraken as backup, USD pairs): BTC/USD, ETH/USD, SOL/USD
Gold and other assets (Yahoo Finance): GC=F (gold futures), GLD (gold ETF), SPY (US stocks), TLT (US bonds)
Files are written to data/ (e.g. data/BTC-USD.csv, data/GC=F.csv).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bot.data import DATA_DIR, csv_path  # noqa: E402

CRYPTO = ["BTC/USD", "ETH/USD", "SOL/USD"]
YAHOO = ["GC=F", "GLD", "SPY", "TLT"]


def crypto(symbols, start: str):
    """Download daily crypto history from Kraken."""
    import ccxt
    ex = ccxt.kraken({"enableRateLimit": True})
    for sym in symbols:
        since, rows = ex.parse8601(f"{start}T00:00:00Z"), []
        while True:
            batch = ex.fetch_ohlcv(sym, "1d", since=since, limit=720)
            if not batch:
                break
            rows += batch
            since = batch[-1][0] + 86_400_000
            if len(batch) < 720:
                break
        df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"]).drop_duplicates("ts")
        df["date"] = pd.to_datetime(df["ts"], unit="ms").dt.normalize()
        df = df.set_index("date").drop(columns="ts").iloc[:-1]   # drop today's unfinished candle
        df.to_csv(csv_path(sym))
        print(f"{sym}: {len(df)} days from {df.index[0].date()}")


def yahoo(symbols, start: str):
    """Download daily history for gold and ETFs from Yahoo Finance."""
    import yfinance as yf
    for sym in symbols:
        df = yf.download(sym, start=start, auto_adjust=True, progress=False)
        if hasattr(df.columns, "levels"):
            df.columns = df.columns.get_level_values(0)
        df = df.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].dropna()
        df.index.name = "date"
        df.to_csv(csv_path(sym))
        print(f"{sym}: {len(df)} days from {df.index[0].date()}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2015-01-01")
    ap.add_argument("--exchange", default="coinbase", help="crypto source: coinbase (long history) or kraken (~2 years)")
    a = ap.parse_args()
    DATA_DIR.mkdir(exist_ok=True)
    crypto(CRYPTO, a.start, a.exchange)
    yahoo(YAHOO, a.start)
