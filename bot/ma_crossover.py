"""Moving-average crossover backtest (vectorised, no look-ahead).

Rule: fast SMA above slow SMA -> long; below -> flat (or short if allow_short).
Timing: the signal is computed at day t's close and the trade fills at day t+1's OPEN.
Costs: `cost_bps` charged on every change of position (spread + fees + slippage).
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def positions(close: pd.Series, fast: int, slow: int, allow_short: bool = False) -> pd.Series:
    """+1 / 0 / -1 position from a fast vs slow SMA comparison."""
    f, s = close.rolling(fast).mean(), close.rolling(slow).mean()
    pos = pd.Series(np.where(f > s, 1.0, -1.0 if allow_short else 0.0), index=close.index)
    pos[s.isna()] = 0.0
    return pos


def run(df: pd.DataFrame, fast: int, slow: int, allow_short: bool = False, cost_bps: float = 10) -> pd.DataFrame:
    """Daily strategy returns. p = position decided at the close; it is held from the next open."""
    o, c = df["open"], df["close"]
    p = positions(c, fast, slow, allow_short)
    held_overnight = p.shift(2).fillna(0)      # position held from yesterday's close to today's open
    held_today = p.shift(1).fillna(0)          # position entered at today's open
    overnight = o / c.shift(1) - 1
    intraday = c / o - 1
    gross = held_overnight * overnight.fillna(0) + held_today * intraday
    trades = (held_today - held_overnight).abs()
    cost = trades * cost_bps / 10_000
    net = gross - cost
    return pd.DataFrame({"position": held_today, "prev_position": held_overnight, "ret": net,
                         "on": (held_overnight * overnight.fillna(0)), "intra": held_today * intraday,
                         "cost": cost, "turnover": trades, "bh": c.pct_change().fillna(0)})


def trade_list(res: pd.DataFrame) -> pd.DataFrame:
    """One row per trade: entry date, exit date, direction, return (sum of daily returns, after costs)."""
    rows, cur, start, acc = [], 0.0, None, 0.0
    for d, r in res.iterrows():
        new = r["position"]
        acc += r["on"]                                  # overnight move belongs to the trade already open
        if new != cur:
            exit_cost = r["cost"] if new == 0 else (r["cost"] / 2 if cur != 0 else 0.0)
            if cur != 0:
                rows.append({"entry": start, "exit": d, "side": "long" if cur > 0 else "short",
                             "return": acc - exit_cost})
            cur, start, acc = new, d, (-(r["cost"] - exit_cost) if new != 0 else 0.0)
        if cur != 0:
            acc += r["intra"]
    if cur != 0:
        rows.append({"entry": start, "exit": res.index[-1], "side": "long" if cur > 0 else "short",
                     "return": acc, "still_open": True})
    return pd.DataFrame(rows)


def stats(ret: pd.Series, ppy: int, trades: pd.DataFrame | None = None, exposure: float | None = None) -> dict:
    """Return, volatility, Sharpe, drawdown and per-trade statistics."""
    eq = (1 + ret).cumprod()
    years = len(ret) / ppy
    cagr = eq.iloc[-1] ** (1 / years) - 1 if years > 0 and eq.iloc[-1] > 0 else np.nan
    vol = ret.std() * np.sqrt(ppy)
    out = {"cagr_pct": 100 * cagr, "vol_pct": 100 * vol,
           "sharpe": (ret.mean() * ppy) / vol if vol > 0 else np.nan,
           "max_dd_pct": 100 * (eq / eq.cummax() - 1).min(), "final_multiple": eq.iloc[-1]}
    if exposure is not None:
        out["time_in_market_pct"] = 100 * exposure
    if trades is not None and len(trades):
        r = trades["return"]
        wins, losses = r[r > 0], r[r <= 0]
        out.update({
            "trades": len(r),
            "win_rate_pct": 100 * len(wins) / len(r),
            "avg_win_pct": 100 * wins.mean() if len(wins) else 0.0,
            "avg_loss_pct": 100 * losses.mean() if len(losses) else 0.0,
            "expectancy_pct_per_trade": 100 * r.mean(),
            "profit_factor": wins.sum() / -losses.sum() if losses.sum() < 0 else np.inf,
        })
    return {k: (round(float(v), 3) if isinstance(v, (float, np.floating)) else v) for k, v in out.items()}


def grid(df: pd.DataFrame, fasts, slows, split: float = 0.6, allow_short: bool = False,
         cost_bps: float = 10, ppy: int = 365) -> pd.DataFrame:
    """Every (fast, slow) pair: Sharpe in the first `split` of history (in-sample, IS)
    and in the rest (out-of-sample, OOS). Pick on IS only; OOS shows what really happens."""
    cut = df.index[int(len(df) * split)]
    rows = []
    for f in fasts:
        for s in slows:
            if f >= s:
                continue
            r = run(df, f, s, allow_short, cost_bps)["ret"]
            ins, oos = r[r.index < cut], r[r.index >= cut]
            rows.append({"fast": f, "slow": s,
                         "sharpe_in_sample": stats(ins, ppy)["sharpe"],
                         "sharpe_out_of_sample": stats(oos, ppy)["sharpe"]})
    return pd.DataFrame(rows).sort_values("sharpe_in_sample", ascending=False).reset_index(drop=True)
