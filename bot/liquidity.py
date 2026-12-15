"""Liquidity checks: is this market liquid enough, and how big may an order be?"""
from __future__ import annotations

import numpy as np
import pandas as pd


def avg_daily_value(df: pd.DataFrame, days: int) -> float:
    """Average traded value per day (price x volume) over `days`."""
    return float((df["close"] * df["volume"]).iloc[-days:].mean())


def amihud(df: pd.DataFrame, days: int) -> float:
    """Average |daily return| per dollar traded (higher = less liquid)."""
    r = df["close"].pct_change().abs()
    dv = df["close"] * df["volume"]
    x = (r / dv.replace(0, np.nan)).iloc[-days:]
    return float(x.mean())


def impact_estimate(order_value: float, df: pd.DataFrame, days: int) -> float:
    """Square-root law: impact ~ daily_vol * sqrt(order / daily_value)."""
    adv = avg_daily_value(df, days)
    daily_vol = float(df["close"].pct_change().iloc[-days:].std())
    if adv <= 0 or not np.isfinite(daily_vol):
        return float("inf")
    return daily_vol * np.sqrt(abs(order_value) / adv)


def is_tradeable(df: pd.DataFrame, p: dict) -> bool:
    """True if the market trades at least `min_avg_daily_value` per day."""
    return avg_daily_value(df, p["liquidity_days"]) >= p["min_avg_daily_value"]


def max_order_value(df: pd.DataFrame, p: dict) -> float:
    """Largest order allowed: a share of average daily traded value."""
    return avg_daily_value(df, p["liquidity_days"]) * p["max_pct_of_daily_value"]
