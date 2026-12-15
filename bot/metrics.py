"""Performance metrics: trade statistics, benchmark, yearly returns, and Sharpe-ratio
significance tests (probabilistic and deflated Sharpe ratio, Bailey & Lopez de Prado).
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
from scipy.stats import kurtosis, norm, skew


# ---------------- trades from a backtest ----------------
def trades_from_backtest(pnl: pd.DataFrame, positions: pd.DataFrame, equity: pd.Series) -> pd.DataFrame:
    """One row per trade: a run of days where a market's position stays on the same side
    (long or short). Profit includes costs and financing. `return_pct` is profit as a % of equity at entry."""
    rows = []
    for sym in positions.columns:
        side = np.sign(positions[sym].values)
        p = pnl[sym].reindex(positions.index).fillna(0.0).values if sym in pnl else np.zeros(len(side))
        cur, start, acc = 0, None, 0.0
        for i, new in enumerate(side):
            if new == cur:
                if cur != 0:
                    acc += p[i]
                continue
            if cur != 0:                       # closing (or flipping): today's move belongs to the old trade
                acc += p[i]
                rows.append(_trade(sym, cur, positions.index[start], positions.index[i], acc, equity))
            if new != 0:                       # opening: an entry day's move belongs to the new trade
                start, acc = i, (p[i] if cur == 0 else 0.0)
            else:
                acc = 0.0
            cur = new
        if cur != 0:
            rows.append({**_trade(sym, cur, positions.index[start], positions.index[-1], acc, equity), "still_open": True})
    return pd.DataFrame(rows)


def _trade(sym, side, entry, exit_, profit, equity):
    eq = float(equity.asof(entry)) if len(equity) else np.nan
    return {"symbol": sym, "side": "long" if side > 0 else "short", "entry": entry, "exit": exit_,
            "days": (exit_ - entry).days, "profit": profit, "return_pct": 100 * profit / eq if eq else np.nan}


def trade_stats(trades: pd.DataFrame) -> dict:
    """Win rate, average win/loss, payoff, expectancy, profit factor, holding time, losing streak."""
    if trades.empty:
        return {"trades": 0}
    r = trades["profit"]
    wins, losses = r[r > 0], r[r <= 0]
    return {
        "trades": int(len(r)),
        "win_rate_pct": round(100 * len(wins) / len(r), 1),
        "avg_win": round(float(wins.mean()), 2) if len(wins) else 0.0,
        "avg_loss": round(float(losses.mean()), 2) if len(losses) else 0.0,
        "payoff_ratio": round(float(wins.mean() / -losses.mean()), 2) if len(wins) and losses.mean() < 0 else np.nan,
        "expectancy_per_trade": round(float(r.mean()), 2),
        "expectancy_pct_of_equity": round(float(trades["return_pct"].mean()), 3),
        "profit_factor": round(float(wins.sum() / -losses.sum()), 2) if losses.sum() < 0 else np.inf,
        "avg_days_held": round(float(trades["days"].mean()), 1),
        "longest_losing_streak": int(_longest_streak(r.values <= 0)),
    }


def _longest_streak(mask) -> int:
    best = cur = 0
    for m in mask:
        cur = cur + 1 if m else 0
        best = max(best, cur)
    return best


def exposure(positions: pd.DataFrame) -> float:
    """Share of days with at least one open position."""
    return float((positions.abs().sum(axis=1) > 0).mean()) if len(positions) else 0.0


# ---------------- comparisons ----------------
def buy_and_hold(universe: dict[str, pd.DataFrame], index: pd.DatetimeIndex) -> pd.Series:
    """Equal-weight, rebalanced daily, long-only benchmark of the same markets (starts at 1)."""
    rets = pd.concat({s: df["close"].pct_change() for s, df in universe.items()}, axis=1, sort=True)
    rets = rets.reindex(index).fillna(0.0)
    return (1 + rets.mean(axis=1)).cumprod()


def yearly_returns(curve: pd.Series) -> pd.Series:
    """Return for each calendar year, %."""
    y = curve.groupby(curve.index.year).last()
    first = curve.iloc[0]
    return (y / y.shift(1).fillna(first) - 1) * 100


# ---------------- is the Sharpe ratio real? ----------------
def probabilistic_sharpe(returns: pd.Series, benchmark_sr: float = 0.0) -> float:
    """Probability that the TRUE per-period Sharpe exceeds `benchmark_sr`, allowing for
    sample length, skew and fat tails (Bailey & Lopez de Prado, 2012)."""
    r = pd.Series(returns).dropna()
    n = len(r)
    if n < 30 or r.std() == 0:
        return float("nan")
    sr = r.mean() / r.std()
    g3, g4 = skew(r), kurtosis(r, fisher=False)
    denom = math.sqrt(max(1e-12, 1 - g3 * sr + (g4 - 1) / 4 * sr ** 2))
    return float(norm.cdf((sr - benchmark_sr) * math.sqrt(n - 1) / denom))


def expected_max_sharpe(trial_srs: list[float]) -> float:
    """Highest per-period Sharpe you'd expect from luck alone across N trials with zero true skill."""
    n = len(trial_srs)
    if n < 2:
        return 0.0
    gamma = 0.5772156649
    sd = float(np.std(trial_srs, ddof=1))
    return sd * ((1 - gamma) * norm.ppf(1 - 1 / n) + gamma * norm.ppf(1 - 1 / (n * math.e)))


def deflated_sharpe(returns: pd.Series, trial_srs: list[float]) -> float:
    """Probabilistic Sharpe against the best-of-N-by-luck benchmark. Above 0.95 = likely real skill."""
    return probabilistic_sharpe(returns, expected_max_sharpe(trial_srs))


def per_period_sharpe(returns: pd.Series) -> float:
    """Sharpe ratio per bar (not annualised), used by the significance tests."""
    r = pd.Series(returns).dropna()
    return float(r.mean() / r.std()) if r.std() > 0 else 0.0
