"""Daily backtest that reuses the exact same strategy, liquidity and risk code.

No look-ahead: decisions use data up to day t's close; orders fill at day t+1's open.
Accounting is mark-to-market in the ACCOUNT currency, so forex profit in USD or JPY is
converted to AUD each day (works the same for crypto and stocks).
Costs: `cost_bps` per trade (spread + fees + slippage) and `financing_pct_per_year`
on open positions (forex swap / CFD overnight interest).
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from . import fx
from .engine import plan_orders
from .risk import Order, RiskManager


def run(universe: dict[str, pd.DataFrame], cfg: dict, start: str | None = None) -> dict:
    """Backtest the strategy day by day; returns equity curve, stats, per-market profit and positions."""
    bt = cfg["backtest"]
    acct = cfg.get("account_currency")
    cost = bt["cost_bps"] / 10_000
    ppy = cfg["strategy"].get("periods_per_year", 252)
    fin_daily = bt.get("financing_pct_per_year", 0.0) / 100 / ppy
    equity = float(bt["start_cash"])
    pos: dict[str, float] = {}
    prev_close: dict[str, float] = {}
    pending: list[Order] = []
    risk = RiskManager(cfg, account="backtest", persist=False)

    dates = sorted(set().union(*[df.index for df in universe.values()]))
    warmup = max(cfg["strategy"]["trend_ma_days"], cfg["strategy"]["momentum_days"]) + 2
    first = warmup
    if start:
        first = max(warmup, next(i for i, d in enumerate(dates) if d >= pd.Timestamp(start)))

    curve, trades, costs_paid, fin_paid = [], 0, 0.0, 0.0
    closes: dict[str, float] = {}
    pnl_rows, pos_rows = [], []          # per-symbol daily profit and end-of-day positions
    for i in range(first, len(dates)):
        today = dates[i]
        bars = {s: df.loc[today] for s, df in universe.items() if today in df.index}
        closes.update({s: float(b["close"]) for s, b in bars.items()})

        def rate(sym):
            r = fx.quote_rate(sym, closes, acct)
            return r if math.isfinite(r) else 0.0

        day_pnl: dict[str, float] = {}

        # 1. Mark-to-market positions held overnight: prev close -> today's close.
        for s, q in pos.items():
            if s in bars and s in prev_close:
                x = q * (closes[s] - prev_close[s]) * rate(s)
                equity += x
                day_pnl[s] = day_pnl.get(s, 0.0) + x

        # 2. Fill yesterday's orders at today's open (cost included in the fill price).
        for o in pending:
            if o.symbol not in bars or o.qty == 0:
                continue
            open_px = float(bars[o.symbol]["open"])
            fill = open_px * (1 + cost if o.qty > 0 else 1 - cost)
            x = o.qty * (closes[o.symbol] - fill) * rate(o.symbol)
            equity += x
            day_pnl[o.symbol] = day_pnl.get(o.symbol, 0.0) + x
            costs_paid += abs(o.qty) * open_px * cost * rate(o.symbol)
            pos[o.symbol] = pos.get(o.symbol, 0.0) + o.qty
            trades += 1
        pending = []

        # 3. Financing on open positions.
        fee = 0.0
        for s, q in pos.items():
            if s in closes and q:
                uv = fx.unit_value(s, closes, acct)
                f = abs(q) * uv * fin_daily if math.isfinite(uv) else 0.0
                day_pnl[s] = day_pnl.get(s, 0.0) - f
                fee += f
        equity -= fee
        fin_paid += fee
        pnl_rows.append({"date": today, **day_pnl})
        pos_rows.append({"date": today, **pos})
        prev_close.update({s: closes[s] for s in bars})

        risk.update_equity(equity, today.date())
        curve.append((today, equity))
        if i == len(dates) - 1:
            break

        # 4. Decide tomorrow's orders using data up to today's close.
        if risk.state["halted"]:
            pending = [Order(s, -q, closes[s]) for s, q in pos.items() if q != 0]
            continue
        if not risk.can_trade(equity)[0]:
            continue
        hist = {s: df.loc[:today] for s, df in universe.items() if s in closes}
        hist = {s: h for s, h in hist.items() if len(h)}
        pending, _ = plan_orders(hist, pos, equity, cfg, risk)

    series = pd.Series(dict(curve)).astype(float)
    s = stats(series, trades, ppy)
    s["trading_costs_paid"] = round(costs_paid, 2)
    s["financing_paid"] = round(fin_paid, 2)
    pnl = pd.DataFrame(pnl_rows).set_index("date").fillna(0.0) if pnl_rows else pd.DataFrame()
    positions = pd.DataFrame(pos_rows).set_index("date").fillna(0.0) if pos_rows else pd.DataFrame()
    return {"equity": series, "trades": trades, "stats": s, "halted": risk.state["halted"],
            "pnl": pnl, "positions": positions}


def stats(curve: pd.Series, trades: int, ppy: int = 252) -> dict:
    """Summary of an equity curve: CAGR, volatility, Sharpe, max drawdown."""
    r = curve.pct_change().dropna()
    years = len(r) / ppy
    cagr = (curve.iloc[-1] / curve.iloc[0]) ** (1 / years) - 1 if years > 0 and curve.iloc[-1] > 0 else np.nan
    vol = r.std() * np.sqrt(ppy)
    sharpe = (r.mean() * ppy) / vol if vol > 0 else np.nan
    dd = (curve / curve.cummax() - 1).min()
    return {"start": str(curve.index[0].date()), "end": str(curve.index[-1].date()),
            "final_equity": round(float(curve.iloc[-1]), 2), "cagr_pct": round(100 * cagr, 2),
            "annual_vol_pct": round(100 * vol, 2), "sharpe": round(float(sharpe), 2),
            "max_drawdown_pct": round(100 * float(dd), 2), "orders_filled": trades}
