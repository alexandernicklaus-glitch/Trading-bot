"""Backtest of trade management: stop-loss, partial take-profit, break-even, second target, trailing stop.

One market, one trade at a time, daily OHLC bars. Entries come from a moving-average crossover
(fast crosses above slow = long; below = short if allowed), filled at the next bar's open.

Each trade:
  stop   = entry -/+ stop_atr x ATR               (1R = this distance)
  TP1    = entry +/- tp1_r x R  -> close tp1_fraction of the position
  then   stop moves to entry (break-even) from the NEXT bar, if move_to_be
  TP2    = entry +/- tp2_r x R  -> close the rest   (None = no fixed TP2)
  trail  = optional trailing stop trail_atr x ATR behind the best price
  exit also on an opposite crossover (at the next open)

Conservative daily-bar rules: if a bar touches both the stop and a target, the STOP is assumed first;
a gap through the stop fills at the open (losses can exceed 1R). Costs are charged on every fill.
Results are in R (multiples of the initial risk), so they don't depend on position size.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass
class Plan:
    """Trade-management settings: entries, stop, targets, break-even, trailing, costs."""
    fast: int = 20
    slow: int = 100
    atr_days: int = 14
    stop_atr: float = 2.0
    tp1_r: float | None = 1.0
    tp1_fraction: float = 0.5
    move_to_be: bool = True
    tp2_r: float | None = 3.0
    trail_atr: float | None = None
    allow_short: bool = False
    cost_bps: float = 10.0


def atr(df: pd.DataFrame, days: int) -> pd.Series:
    """Average true range: typical daily price range, used for stops."""
    prev = df["close"].shift(1)
    tr = pd.concat([df["high"] - df["low"], (df["high"] - prev).abs(), (df["low"] - prev).abs()], axis=1).max(axis=1)
    return tr.rolling(days).mean()


def run(df: pd.DataFrame, plan: Plan) -> pd.DataFrame:
    """Returns one row per trade with its result in R."""
    o, h, l, c = (df[k].values for k in ("open", "high", "low", "close"))
    a = atr(df, plan.atr_days).values
    f = df["close"].rolling(plan.fast).mean().values
    s = df["close"].rolling(plan.slow).mean().values
    cost = plan.cost_bps / 10_000
    trades, t = [], None

    def close_part(price, frac, i, why):
        nonlocal t
        d = t["dir"]
        fill = price * (1 - cost * d)
        t["r"] += frac * d * (fill - t["entry"]) / t["risk"]
        t["left"] -= frac
        if t["left"] <= 1e-9:
            trades.append({"entry_date": df.index[t["i0"]], "exit_date": df.index[i], "side": "long" if d > 0 else "short",
                           "r": t["r"], "exit": why, "tp1_hit": t["tp1_done"], "bars": i - t["i0"]})
            t = None

    for i in range(1, len(df)):
        sig_prev = 0 if np.isnan(s[i - 1]) else (1 if f[i - 1] > s[i - 1] else -1)
        sig_prev2 = 0 if i < 2 or np.isnan(s[i - 2]) else (1 if f[i - 2] > s[i - 2] else -1)
        crossed = sig_prev != 0 and sig_prev != sig_prev2

        # Opposite crossover yesterday -> exit at today's open.
        if t is not None and crossed and sig_prev != t["dir"]:
            close_part(o[i], t["left"], i, "signal")
        # New crossover yesterday -> enter at today's open.
        if t is None and crossed and (sig_prev > 0 or plan.allow_short) and not np.isnan(a[i - 1]) and a[i - 1] > 0:
            d = sig_prev
            entry = o[i] * (1 + cost * d)
            risk = plan.stop_atr * a[i - 1]
            t = {"dir": d, "entry": entry, "risk": risk, "stop": entry - d * risk, "best": entry,
                 "tp1": entry + d * plan.tp1_r * risk if plan.tp1_r else None,
                 "tp2": entry + d * plan.tp2_r * risk if plan.tp2_r else None,
                 "left": 1.0, "r": 0.0, "tp1_done": False, "be_next": False, "i0": i}
        if t is None:
            continue

        d = t["dir"]
        if t["be_next"]:                                  # break-even applies from the bar after TP1
            t["stop"] = max(t["stop"], t["entry"]) if d > 0 else min(t["stop"], t["entry"])
            t["be_next"] = False
        if plan.trail_atr and not np.isnan(a[i - 1]):
            trail = t["best"] - d * plan.trail_atr * a[i - 1]
            t["stop"] = max(t["stop"], trail) if d > 0 else min(t["stop"], trail)

        lo, hi = (l[i], h[i]) if d > 0 else (-h[i], -l[i])   # mirror shorts so the logic is one-sided
        stop_m, op_m = d * t["stop"], d * o[i]
        if op_m <= stop_m:                                   # gap through the stop
            close_part(o[i], t["left"], i, "stop (gap)")
            continue
        if lo <= stop_m:                                     # stop assumed hit first
            close_part(t["stop"], t["left"], i, "break-even" if t["tp1_done"] and t["stop"] == t["entry"] else "stop")
            continue
        if t["tp1"] is not None and not t["tp1_done"] and hi >= d * t["tp1"]:
            frac = plan.tp1_fraction if t["tp2"] is not None or plan.trail_atr else 1.0
            t["tp1_done"] = True
            close_part(t["tp1"], min(frac, t["left"]), i, "tp1")
            if t is None:
                continue
            t["be_next"] = plan.move_to_be
        if t["tp2"] is not None and hi >= d * t["tp2"]:
            close_part(t["tp2"], t["left"], i, "tp2")
            continue
        t["best"] = max(t["best"], h[i]) if d > 0 else min(t["best"], l[i])

    if t is not None:
        close_part(c[-1], t["left"], len(df) - 1, "end of data")
    return pd.DataFrame(trades)


def stats(trades: pd.DataFrame, risk_per_trade: float = 0.01) -> dict:
    """Win rate two ways, expectancy in R, profit factor, and equity if each trade risked 1%."""
    if trades.empty:
        return {"trades": 0}
    r = trades["r"]
    win, be, loss = r > 0.05, r.abs() <= 0.05, r < -0.05
    eq = np.cumprod(1 + risk_per_trade * r.values)
    dd = (eq / np.maximum.accumulate(np.concatenate([[1.0], eq]))[1:] - 1).min()
    return {
        "trades": int(len(r)),
        "win_rate_pct": round(100 * win.mean(), 1),
        "win_rate_if_breakeven_counted_as_win_pct": round(100 * (win | be).mean(), 1),
        "avg_win_r": round(float(r[win].mean()), 2) if win.any() else 0.0,
        "avg_loss_r": round(float(r[loss].mean()), 2) if loss.any() else 0.0,
        "expectancy_r": round(float(r.mean()), 3),
        "profit_factor": round(float(r[r > 0].sum() / -r[r < 0].sum()), 2) if (r < 0).any() else np.inf,
        "worst_trade_r": round(float(r.min()), 2),
        "total_r": round(float(r.sum()), 1),
        f"growth_risking_{risk_per_trade:.0%}_pct": round(100 * (eq[-1] - 1), 1),
        "max_drawdown_pct": round(100 * float(dd), 1),
    }


VARIANTS = {
    "Fixed: stop 2 ATR, target 2R": dict(tp1_r=2.0, tp1_fraction=1.0, move_to_be=False, tp2_r=None),
    "Small target: 0.5R": dict(tp1_r=0.5, tp1_fraction=1.0, move_to_be=False, tp2_r=None),
    "Half at 1R, stop to entry, rest at 3R": dict(tp1_r=1.0, tp1_fraction=0.5, move_to_be=True, tp2_r=3.0),
    "Trailing stop 3 ATR, no target": dict(tp1_r=None, move_to_be=False, tp2_r=None, trail_atr=3.0),
    "Signal exit only (stop 2 ATR)": dict(tp1_r=None, move_to_be=False, tp2_r=None),
}


def compare(df: pd.DataFrame, fast: int = 20, slow: int = 100, allow_short: bool = False,
            cost_bps: float = 10.0) -> pd.DataFrame:
    """Same entries, different trade management. Shows how win rate and profit can move apart."""
    out = {}
    for name, kw in VARIANTS.items():
        plan = Plan(fast=fast, slow=slow, allow_short=allow_short, cost_bps=cost_bps, **kw)
        out[name] = stats(run(df, plan))
    return pd.DataFrame(out)
