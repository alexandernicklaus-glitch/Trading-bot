"""Create FAKE random-walk data so you can test that the code runs.

Never judge a strategy on this data: it is random, so any profit or loss is luck.
Usage:  python scripts/make_sample_data.py --config config/settings.crypto.example.yaml
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bot.config import load_settings  # noqa: E402
from bot.data import DATA_DIR, csv_path  # noqa: E402


def main():
    """Write fake random-walk data for testing."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=None)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()
    cfg = load_settings(args.config)
    crypto = cfg["strategy"].get("periods_per_year", 252) == 365
    rng = np.random.default_rng(args.seed)
    dates = pd.date_range("2018-01-01", periods=2900) if crypto else pd.bdate_range("2015-01-01", periods=2600)
    n = len(dates)
    DATA_DIR.mkdir(exist_ok=True)
    for sym in cfg["symbols"]:
        vol = rng.uniform(0.03, 0.05) if crypto else rng.uniform(0.004, 0.007)
        start = {"USD_JPY": 140.0, "AUD_USD": 0.68, "NZD_USD": 0.62, "USD_CAD": 1.35, "USD_CHF": 0.9,
                 "GBP_USD": 1.27, "EUR_USD": 1.08}.get(sym, 100.0 if crypto else 1.0)
        close = start * np.exp(np.cumsum(rng.normal(0, vol, n)))
        open_ = close * (1 + rng.normal(0, vol / 4, n))
        high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, vol / 2, n)))
        low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, vol / 2, n)))
        volume = rng.uniform(1e5, 1e6, n) if crypto else rng.uniform(5e4, 2e5, n)
        pd.DataFrame({"date": dates, "open": open_, "high": high, "low": low, "close": close,
                      "volume": volume}).to_csv(csv_path(sym), index=False)
    print(f"Wrote FAKE sample data for {len(cfg['symbols'])} symbols to {DATA_DIR}")


if __name__ == "__main__":
    main()
