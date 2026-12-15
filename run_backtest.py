"""Backtest the strategy on CSV data in data/.

Usage:
    python run_backtest.py
    python run_backtest.py --config config/settings.crypto.example.yaml --start 2020-01-01
"""
from __future__ import annotations

import argparse
import json

from bot import backtest
from bot.config import load_settings
from bot.data import check_quality, load_universe


def main():
    """Backtest a settings file on data/ and print results, trade statistics and buy-and-hold comparison."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=None)
    ap.add_argument("--start", default=None)
    ap.add_argument("--cost-bps", type=float, default=None)
    args = ap.parse_args()

    cfg = load_settings(args.config)
    if args.cost_bps is not None:
        cfg["backtest"]["cost_bps"] = args.cost_bps

    universe = load_universe(cfg["symbols"])
    if not universe:
        raise SystemExit("No data. Run scripts/download_data.py --config <file> first (or scripts/make_sample_data.py to test).")
    for s, df in universe.items():
        for p in check_quality(df, s):
            print("[data warning]", p)

    res = backtest.run(universe, cfg, start=args.start)
    print(json.dumps(res["stats"], indent=2))
    from bot import metrics
    trades = metrics.trades_from_backtest(res["pnl"], res["positions"], res["equity"])
    print("Trade statistics:", json.dumps(metrics.trade_stats(trades), indent=2, default=float))
    ppy = cfg["strategy"].get("periods_per_year", 252)
    bh = metrics.buy_and_hold(universe, res["equity"].index)
    print(f"Equal-weight buy and hold of the same markets: {100 * (bh.iloc[-1] - 1):.1f}% total "
          f"vs strategy {100 * (res['equity'].iloc[-1] / res['equity'].iloc[0] - 1):.1f}%")
    print("For the full robustness report: python run_research.py --config <file>")
    if res["halted"]:
        print("NOTE: the max-drawdown stop was hit during the backtest; trading halted from that point.")
    res["equity"].to_csv("backtest_equity.csv", header=["equity"])
    print("Equity curve saved to backtest_equity.csv")
    print("Remember: log every variation you test. Many tries on the same data = overfitting.")


if __name__ == "__main__":
    main()
