"""Daily price data: from CSV files (backtests) or from the broker (live runs).

CSV format (one file per symbol, data/<SYMBOL>.csv, with / replaced by -):
    date,open,high,low,close,volume
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from .config import ROOT

DATA_DIR = ROOT / "data"


def csv_path(symbol: str, data_dir: Path = DATA_DIR) -> Path:
    """BTC/AUD -> data/BTC-AUD.csv, EUR_USD -> data/EUR_USD.csv"""
    return data_dir / f"{symbol.replace('/', '-').replace(':', '-')}.csv"


def load_csv(symbol: str, data_dir: Path = DATA_DIR) -> pd.DataFrame:
    """Load one market's daily bars from data/."""
    df = pd.read_csv(csv_path(symbol, data_dir), parse_dates=["date"])
    df = df.sort_values("date").set_index("date")
    return df[["open", "high", "low", "close", "volume"]].astype(float)


def load_universe(symbols: list[str], data_dir: Path = DATA_DIR) -> dict[str, pd.DataFrame]:
    """Load every market in the list that has a data file."""
    out = {}
    for s in symbols:
        path = csv_path(s, data_dir)
        if path.exists():
            out[s] = load_csv(s, data_dir)
        else:
            print(f"[data] missing {path.name}, skipping {s}")
    return out


def check_quality(df: pd.DataFrame, symbol: str) -> list[str]:
    """Basic data-quality checks. Returns a list of problems (empty = OK)."""
    problems = []
    if df.isna().any().any():
        problems.append(f"{symbol}: missing values")
    if (df["close"] <= 0).any():
        problems.append(f"{symbol}: non-positive prices")
    if not df.index.is_monotonic_increasing:
        problems.append(f"{symbol}: dates out of order")
    gaps = df.index.to_series().diff().dt.days
    if (gaps > 5).any():
        problems.append(f"{symbol}: gap of more than 5 days in data")
    jumps = df["close"].pct_change().abs()
    if (jumps > 0.4).any():
        problems.append(f"{symbol}: daily move > 40% (check for bad data)")
    return problems
