"""Show an account: cash, holdings, value and profit since the start.

    python scripts/account.py --config config/crypto.yaml
    python scripts/account.py --config config/crypto.yaml --markdown    (for GitHub summaries)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bot.brokers import make_broker  # noqa: E402
from bot.config import ROOT, load_settings  # noqa: E402


def main():
    """Print the account summary for one settings file."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--markdown", action="store_true")
    a = ap.parse_args()
    cfg = load_settings(a.config)
    acct, ccy = cfg["account_name"], cfg.get("account_currency", "")
    start = float(cfg["backtest"]["start_cash"])
    rows, cash = [], None

    ledger = ROOT / "state" / f"paper_{acct}.json"
    if cfg["broker"] in ("crypto", "perps") and cfg["mode"] == "paper":
        if ledger.exists():
            led = json.loads(ledger.read_text())
            b = make_broker(cfg)
            cash = led["cash"]
            for sym, qty in led["pos"].items():
                if qty:
                    px = b._price(sym)
                    rows.append((sym, qty, px, qty * px))   # negative quantity = short (perps)
        else:
            cash = start
        total = cash + sum(r[3] for r in rows)
    else:
        b = make_broker(cfg)
        total = b.equity()
        for sym, qty in b.positions().items():
            rows.append((sym, qty, None, None))

    pct = 100 * (total / start - 1)
    title = f"{acct} ({cfg['mode'].upper()}, {cfg['broker']})"
    if a.markdown:
        print(f"### {title}\n")
        print(f"**Account value: {ccy} {total:,.2f}** ({pct:+.2f}% since the start)\n")
        if cash is not None:
            print(f"Cash: {ccy} {cash:,.2f}\n")
        if rows:
            print("| Market | Quantity | Price | Value |\n| --- | --- | --- | --- |")
            for sym, qty, px, val in rows:
                print(f"| {sym} | {qty:,.6g} | {'' if px is None else f'{px:,.2f}'} | {'' if val is None else f'{val:,.2f}'} |")
        else:
            print("No open positions (all cash).")
    else:
        print(title)
        if cash is not None:
            print(f"  Cash:    {ccy} {cash:,.2f}")
        for sym, qty, px, val in rows:
            extra = "" if px is None else f" x {px:,.2f} = {ccy} {val:,.2f}"
            print(f"  {sym:9} {qty:,.6g}{extra}")
        print(f"  Total:   {ccy} {total:,.2f}   ({pct:+.2f}% since the start of {ccy} {start:,.0f})")


if __name__ == "__main__":
    main()
