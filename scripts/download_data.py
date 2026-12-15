"""Download daily history for the symbols in a settings file into data/.

Forex:  uses your OANDA practice token (OANDA_API_TOKEN in .env); up to 5000 days per pair.
Crypto: uses CCXT public data (no keys needed). pip install ccxt

Usage:
    python scripts/download_data.py --config config/settings.forex.example.yaml
    python scripts/download_data.py --config config/settings.crypto.example.yaml
    python scripts/download_data.py --config config/settings.crypto_usd.example.yaml --exchange coinbase
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bot.config import load_settings  # noqa: E402
from bot.data import DATA_DIR, csv_path  # noqa: E402


def main():
    """Download history for a settings file's markets into data/."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=None)
    ap.add_argument("--days", type=int, default=3000)
    ap.add_argument("--exchange", default=None, help="crypto data source, e.g. coinbase (long history) or kraken")
    args = ap.parse_args()
    if args.exchange:
        import os
        os.environ["CRYPTO_EXCHANGE"] = args.exchange
    cfg = load_settings(args.config)
    DATA_DIR.mkdir(exist_ok=True)

    if "/" in cfg["symbols"][0]:
        from bot.brokers.ccxt_broker import CCXTBroker
        src = CCXTBroker("paper", quote=cfg.get("quote_currency", "AUD"), account="download")
    else:
        from bot.brokers.oanda_broker import OandaBroker
        src = OandaBroker("paper")

    for sym in cfg["symbols"]:
        try:
            df = src.daily_bars(sym, args.days)
        except Exception as e:  # noqa: BLE001
            print(f"{sym}: failed ({e})")
            continue
        df.to_csv(csv_path(sym))
        print(f"{sym}: {len(df)} days, {df.index[0].date()} to {df.index[-1].date()}")
        if len(df) < 1000:
            print(f"  warning: only {len(df)} days. For research, try --exchange coinbase with USD pairs "
                  f"(config/settings.crypto_usd.example.yaml).")


if __name__ == "__main__":
    main()
