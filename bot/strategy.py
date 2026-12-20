"""Strategy: trend following with volatility-based sizing (forex and crypto).

Rules (daily bars):
  Uptrend   = close > N-day moving average AND ~12-month return > 0  -> long
  Downtrend = close < N-day moving average AND ~12-month return < 0  -> short
              (only if `allow_short` is true: forex yes, spot crypto no)
  Otherwise -> flat (no position).

Size: each position targets roughly `target_vol_per_position` annual volatility,
so calm markets (EUR/USD) get bigger positions than wild ones (Bitcoin).

Optional regime filter ("market mood", price-based): if a market's recent volatility is
in the top part of its own past year (`regime_quantile`), its size is multiplied by
`regime_cut` (e.g. 0.5 = half size in stormy conditions).

Per-market settings: `per_symbol: {PAXG/USD: {trend_ma_days: 200}}` overrides the defaults
for one market (gold trends more slowly than crypto, for example).

The strategy ONLY outputs target weights (fraction of equity, negative = short).
It never sends orders; the risk manager and execution layer decide what trades.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def direction(df: pd.DataFrame, p: dict) -> int:
    """+1 uptrend, -1 downtrend (if shorts allowed), 0 no trend."""
    close = df["close"]
    need = max(p["trend_ma_days"], p["momentum_days"]) + 1
    if len(close) < need:
        return 0
    ma = close.iloc[-p["trend_ma_days"]:].mean()
    mom = close.iloc[-1] / close.iloc[-p["momentum_days"] - 1] - 1
    last = close.iloc[-1]
    if last > ma and mom > 0:
        return 1
    if p.get("allow_short", False) and last < ma and mom < 0:
        return -1
    return 0


def annual_vol(df: pd.DataFrame, days: int, periods_per_year: int) -> float:
    """Annualised volatility of daily returns over the last `days` bars."""
    r = df["close"].pct_change().iloc[-days:]
    v = float(r.std() * np.sqrt(periods_per_year))
    return v if np.isfinite(v) and v > 0 else np.nan


def stormy(df: pd.DataFrame, p: dict) -> bool:
    """True if recent volatility is unusually high versus this market's own past year."""
    r = df["close"].pct_change()
    short = p.get("regime_vol_days", 20)
    look = p.get("regime_lookback", 252)
    rolling = r.rolling(short).std().iloc[-look:].dropna()
    if len(rolling) < look // 2:
        return False
    return bool(rolling.iloc[-1] > rolling.quantile(p.get("regime_quantile", 0.8)))


def params_for(p: dict, sym: str) -> dict:
    """Strategy settings for one market: the defaults, overridden by `per_symbol[sym]`."""
    return {**p, **(p.get("per_symbol") or {}).get(sym, {})}


def target_weights(universe: dict[str, pd.DataFrame], p0: dict) -> dict[str, float]:
    """Raw target weight per symbol (before risk limits). Negative = short."""
    weights = {}
    for sym, df in universe.items():
        p = params_for(p0, sym)
        ppy = p.get("periods_per_year", 252)
        d = direction(df, p)
        if d == 0:
            weights[sym] = 0.0
            continue
        vol = annual_vol(df, p["vol_days"], ppy)
        w = 0.0 if np.isnan(vol) else d * p["target_vol_per_position"] / vol
        if p.get("regime_filter") and stormy(df, p):
            w *= p.get("regime_cut", 0.5)
        weights[sym] = w
    return weights
