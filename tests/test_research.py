"""Tests for metrics, trade management and research tools."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from bot import backtest, metrics, research  # noqa: E402
from bot import trade_mgmt as tm  # noqa: E402
from bot.config import load_settings  # noqa: E402


def fx_universe(n=700, seed=2):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2018-01-01", periods=n)
    out = {}
    for sym, start in {"EUR_USD": 1.1, "AUD_USD": 0.7}.items():
        c = start * np.exp(np.cumsum(rng.normal(0.0002, 0.006, n)))
        out[sym] = pd.DataFrame({"open": c, "high": c * 1.002, "low": c * 0.998, "close": c, "volume": 1e5}, index=idx)
    return out


@pytest.fixture
def fx():
    c = load_settings(str(ROOT / "config" / "settings.forex.example.yaml"))
    c["strategy"].update(trend_ma_days=50, momentum_days=60, vol_days=20)
    return c


def test_trade_profits_add_up_to_equity_change(fx):
    res = backtest.run(fx_universe(), research.with_overrides(fx, {}))
    t = metrics.trades_from_backtest(res["pnl"], res["positions"], res["equity"])
    assert abs(t["profit"].sum() - (res["equity"].iloc[-1] - res["equity"].iloc[0])) < 1e-6


def test_overrides_do_not_change_original(fx):
    c = research.with_overrides(fx, {"strategy.trend_ma_days": 99})
    assert c["strategy"]["trend_ma_days"] == 99 and fx["strategy"]["trend_ma_days"] == 50


def test_deflated_sharpe_is_stricter_than_probabilistic():
    r = pd.Series(np.random.default_rng(0).normal(0.0005, 0.01, 1500))
    trials = list(np.random.default_rng(1).normal(0, 0.02, 20))
    assert metrics.deflated_sharpe(r, trials) <= metrics.probabilistic_sharpe(r) + 1e-12


def test_walk_forward_uses_only_past():
    idx = pd.date_range("2020-01-01", periods=400)
    good_early = pd.Series(np.r_[np.full(200, 0.01), np.full(200, -0.01)], index=idx) + 1e-6 * np.arange(400)
    good_late = pd.Series(np.r_[np.full(200, -0.01), np.full(200, 0.01)], index=idx) + 1e-6 * np.arange(400)
    wf, picks = research.walk_forward_select({"early": good_early, "late": good_late}, train_days=100, test_days=100)
    assert picks[1]["chosen"] == "early"   # at day 200 only the past is known: 'early' looked best


def _bars(rows):
    """rows of (open, high, low, close)"""
    idx = pd.bdate_range("2021-01-01", periods=len(rows))
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx)


def _uptrend(n=12, start=100.0, step=0.25):
    return [(start + i * step, start + i * step + 0.3, start + i * step - 0.3, start + i * step) for i in range(n)]


PLAN = dict(fast=3, slow=10, atr_days=5, stop_atr=2.0, cost_bps=0)


def test_stop_loss_is_minus_one_r():
    rows = _uptrend() + [(103.0, 103.2, 95.0, 96.0)] + [(96, 96.3, 95.7, 96)] * 3   # sharp drop through the stop
    t = tm.run(_bars(rows), tm.Plan(**PLAN, tp1_r=None, tp2_r=None, move_to_be=False))
    assert t["exit"].iloc[0] == "stop" and abs(t["r"].iloc[0] + 1.0) < 1e-9


def test_partial_take_profit_then_breakeven_gives_half_r():
    rows = _uptrend()
    rows += [(103, 106, 102.9, 105.5)]                    # TP1 (1R) hit: half closed, stop moves to entry next bar
    rows += [(105.0, 105.2, 100.0, 100.5)]                # falls back through entry: rest closed at break-even
    rows += [(100.5, 100.8, 100.2, 100.5)] * 3
    t = tm.run(_bars(rows), tm.Plan(**PLAN, tp1_r=1.0, tp1_fraction=0.5, move_to_be=True, tp2_r=20.0))
    assert bool(t["tp1_hit"].iloc[0]) and t["exit"].iloc[0] == "break-even"
    assert abs(t["r"].iloc[0] - 0.5) < 1e-9


def test_small_target_raises_win_rate():
    rng = np.random.default_rng(5)
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, 3000)))
    df = pd.DataFrame({"open": c, "high": c * 1.005, "low": c * 0.995, "close": c}, index=pd.bdate_range("2010-01-01", periods=3000))
    small = tm.stats(tm.run(df, tm.Plan(tp1_r=0.5, tp1_fraction=1.0, move_to_be=False, tp2_r=None)))
    big = tm.stats(tm.run(df, tm.Plan(tp1_r=3.0, tp1_fraction=1.0, move_to_be=False, tp2_r=None)))
    assert small["win_rate_pct"] > big["win_rate_pct"]
