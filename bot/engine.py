"""The trading cycle shared by backtests and live runs:

    data -> strategy weights -> liquidity filter -> risk limits -> orders -> risk checks
"""
from __future__ import annotations

import json
from datetime import datetime

import pandas as pd

import math

from . import fx, liquidity, strategy
from .config import ROOT
from .risk import Order, RiskManager, round_qty

LOG_DIR = ROOT / "logs"


def plan_orders(universe: dict[str, pd.DataFrame], positions: dict[str, float], equity: float,
                cfg: dict, risk: RiskManager) -> tuple[list[Order], dict]:
    """Return risk-checked orders plus a report of every decision."""
    lp = cfg["liquidity"]
    step = cfg.get("qty_step", 1)
    raw = strategy.target_weights(universe, cfg["strategy"])

    # Liquidity filter (crypto: real traded value; forex: disabled, use a list of majors instead).
    if lp.get("enabled", True):
        for sym, df in universe.items():
            if not liquidity.is_tradeable(df, lp):
                raw[sym] = 0.0
        max_vals = {s: liquidity.max_order_value(df, lp) for s, df in universe.items()}
    else:
        max_vals = {}

    weights = risk.limit_weights(raw)
    last = {s: float(df["close"].iloc[-1]) for s, df in universe.items()}
    acct = cfg.get("account_currency")
    uv = {s: fx.unit_value(s, last, acct) for s in last}   # value of 1 unit in account currency

    orders, report_skip = [], []
    blackout = event_blackout(cfg, universe)
    threshold = cfg["risk"]["rebalance_threshold"] * equity
    for sym in set(universe) | set(positions):
        if sym not in last:
            continue
        if not math.isfinite(uv[sym]) or uv[sym] <= 0:
            report_skip.append(f"{sym}: no conversion rate to {acct}; add a pair like {acct}_USD")
            continue
        target_qty = round_qty(weights.get(sym, 0.0) * equity / uv[sym], step)
        delta = round_qty(target_qty - positions.get(sym, 0.0), step)
        if delta == 0:
            continue
        cur = positions.get(sym, 0.0)
        if sym in blackout and abs(target_qty) > abs(cur):
            target_qty = cur if target_qty * cur >= 0 else 0.0      # only reductions during an event window
            delta = round_qty(target_qty - cur, step)
            report_skip.append(f"{sym}: event window ({blackout[sym]}), no new or bigger position")
            if delta == 0:
                continue
        closing_or_flipping = target_qty == 0 or (target_qty * cur < 0)
        if not closing_or_flipping and abs(delta * uv[sym]) < threshold:
            continue
        orders.append(Order(sym, delta, last[sym]))

    checked, rejected = risk.check_orders(orders, last, max_vals)
    report = {"raw_weights": raw, "weights": weights, "rejected": report_skip + rejected,
              "orders": [o.__dict__ for o in checked]}
    return checked, report


def event_blackout(cfg: dict, universe: dict) -> dict:
    """Markets inside an event window today, e.g. a HYPE token unlock: {symbol: event date}.
    Settings: events: {HYPE/USD: ["2027-01-06"]}, event_window_days: 1."""
    events = cfg.get("events") or {}
    if not events:
        return {}
    window = pd.Timedelta(days=cfg.get("event_window_days", 1))
    out = {}
    for sym, dates in events.items():
        if sym in universe and len(universe[sym]):
            today = universe[sym].index[-1]
            for d in dates:
                if abs(pd.Timestamp(d) - today) <= window:
                    out[sym] = str(d)
    return out


def log_event(account: str, event: dict) -> None:
    """Append one decision record to logs/<account>.jsonl."""
    LOG_DIR.mkdir(exist_ok=True)
    event = {"time": datetime.now().isoformat(timespec="seconds"), **event}
    with open(LOG_DIR / f"{account}.jsonl", "a") as f:
        f.write(json.dumps(event, default=str) + "\n")
