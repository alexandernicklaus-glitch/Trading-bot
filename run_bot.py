"""Run one trading cycle against the broker in a settings file.

Usage:
    python run_bot.py --config config/fx.yaml               # plan + place orders (asks YES in live mode)
    python run_bot.py --config config/fx.yaml --dry-run     # plan only, place nothing
    python run_bot.py --config config/fx.yaml --scheduled   # used by the server timers (no prompt)

Scheduled LIVE runs need BOTH `mode: live` AND `live_confirmed: true` in the settings file,
so real money can't start by changing one word by accident.

Kill switch: create a file named KILL in the project folder.
    KILL containing 'pause'   -> no new orders
    KILL containing 'flatten' -> close all positions, then stop
"""
from __future__ import annotations

import argparse
import sys
import traceback
from contextlib import contextmanager
from datetime import date

from bot.brokers import make_broker
from bot.config import ROOT, load_settings
from bot.data import check_quality, load_universe
from bot.engine import log_event, plan_orders
from bot.notify import alert
from bot.risk import RiskManager, kill_switch_status


@contextmanager
def single_run_lock(name: str):
    """Stop two copies of the bot running at once for the same account (Linux/Mac)."""
    try:
        import fcntl
    except ImportError:  # Windows: no lock
        yield
        return
    (ROOT / "state").mkdir(exist_ok=True)
    with open(ROOT / "state" / f"{name}.lock", "w") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit(f"Another run for {name} is in progress; exiting.")
        yield


def run(args) -> int:
    """Do one full trading cycle: data, safety checks, strategy, risk, orders, log and alert."""
    cfg = load_settings(args.config)
    acct, mode = cfg["account_name"], cfg["mode"]
    tag = f"[{acct} {mode.upper()}]"
    print(f"== {acct} | broker={cfg['broker']} | mode={mode.upper()} ==")

    if mode == "live" and args.scheduled and cfg.get("live_confirmed") is not True:
        alert(f"{tag} scheduled LIVE run refused: set live_confirmed: true in the settings to allow it")
        return 1

    days = max(cfg["strategy"]["trend_ma_days"], cfg["strategy"]["momentum_days"]) + 30
    if cfg["broker"] == "sim":
        universe = load_universe(cfg["symbols"])
        broker = make_broker(cfg, universe)
    else:
        broker = make_broker(cfg)
        universe = {s: broker.daily_bars(s, days) for s in cfg["symbols"]}

    warnings = [p for s, df in universe.items() for p in check_quality(df, s)]
    for w in warnings:
        print("[data warning]", w)
    if warnings:
        alert(f"{tag} data warnings: " + "; ".join(warnings[:5]))

    equity, positions = broker.equity(), broker.positions()
    risk = RiskManager(cfg, acct)
    risk.update_equity(equity, date.today())
    print(f"equity={equity:,.2f} positions={positions}")

    if kill_switch_status() == "flatten" or risk.state.get("halted"):
        why = "kill switch" if kill_switch_status() == "flatten" else "max drawdown stop"
        print(f"{why.upper()}: flattening all positions")
        if not args.dry_run:
            broker.cancel_all()
            for s, q in positions.items():
                if q != 0:
                    broker.submit_order(s, -q)
        log_event(acct, {"event": "flatten", "reason": why, "positions": positions})
        alert(f"{tag} {why}: closing all positions ({len(positions)}). Equity {equity:,.2f}")
        return 0

    ok, reason = risk.can_trade(equity)
    if not ok:
        print("NO TRADING:", reason)
        log_event(acct, {"event": "blocked", "reason": reason, "equity": equity})
        alert(f"{tag} no trading today: {reason}. Equity {equity:,.2f}")
        return 0

    orders, report = plan_orders(universe, positions, equity, cfg, risk)
    for r in report["rejected"]:
        print("[risk]", r)
    if not orders:
        print("No orders needed.")
        log_event(acct, {"event": "no_orders", "equity": equity, **report})
        alert(f"{tag} ran OK, no orders. Equity {equity:,.2f}")
        return 0

    lines = [f"{'BUY ' if o.qty > 0 else 'SELL'} {abs(o.qty):,.5g} {o.symbol} ~{o.ref_price:,.5g}" for o in orders]
    print("Planned orders:\n  " + "\n  ".join(lines))

    if args.dry_run:
        log_event(acct, {"event": "dry_run", "equity": equity, **report})
        return 0
    if mode == "live" and not (args.yes or args.scheduled):
        if input("LIVE MODE - place these REAL orders? type YES: ").strip() != "YES":
            print("Cancelled.")
            return 0

    ids = []
    for o in orders:
        # Limit price slightly through the last price so the order can fill,
        # but never at a silly price.
        limit = o.ref_price * (1.005 if o.qty > 0 else 0.995)
        ids.append(broker.submit_order(o.symbol, o.qty, limit_price=limit))
    log_event(acct, {"event": "orders_sent", "equity": equity, "order_ids": ids, **report})
    stop_atr = cfg["risk"].get("protective_stop_atr")
    if stop_atr and hasattr(broker, "protect"):
        from bot.trade_mgmt import atr
        for sym, qty in broker.positions().items():
            a = float(atr(universe[sym], 14).iloc[-1])
            last = float(universe[sym]["close"].iloc[-1])
            stop = last - stop_atr * a if qty > 0 else last + stop_atr * a
            try:
                print(f"  protective stop {sym}: {stop:,.6g} ({broker.protect(sym, qty, stop)})")
            except Exception as e:  # noqa: BLE001
                alert(f"{tag} could not place protective stop on {sym}: {e}")
    alert(f"{tag} sent {len(ids)} orders. Equity {equity:,.2f}\n" + "\n".join(lines))
    return 0


def main() -> int:
    """Read command-line options and run one cycle with an error alert if anything crashes."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=None)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--yes", action="store_true", help="live mode without the YES prompt")
    ap.add_argument("--scheduled", action="store_true", help="unattended run from a timer")
    args = ap.parse_args()
    name = (args.config or "default").replace("/", "_")
    with single_run_lock(name):
        try:
            return run(args)
        except SystemExit:
            raise
        except Exception as e:  # noqa: BLE001
            alert(f"BOT ERROR ({args.config}): {type(e).__name__}: {e}")
            traceback.print_exc()
            return 1


if __name__ == "__main__":
    sys.exit(main())
