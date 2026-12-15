"""Tests for the research tools: Markowitz optimiser and MA crossover backtest."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bot import ma_crossover as mc  # noqa: E402
from bot import portfolio as pf  # noqa: E402


def fake_returns(n=800, seed=0):
    rng = np.random.default_rng(seed)
    return pd.DataFrame({"low": rng.normal(0.0002, 0.005, n), "mid": rng.normal(0.0004, 0.01, n),
                         "high": rng.normal(0.001, 0.03, n)}, index=pd.date_range("2020-01-01", periods=n))


def test_weights_valid_and_capped():
    mu, cov = pf.estimates(fake_returns())
    for w in (pf.min_variance(cov, 0.6), pf.max_sharpe(mu, cov, max_weight=0.6)):
        assert abs(w.sum() - 1) < 1e-6 and (w >= -1e-9).all() and (w <= 0.6 + 1e-6).all()


def test_min_variance_has_lowest_risk():
    mu, cov = pf.estimates(fake_returns())
    v = lambda w: float(w @ cov @ w)
    wmv = pf.min_variance(cov)
    assert v(wmv) <= min(v(pf.equal_weight(cov.index)), v(pf.max_sharpe(mu, cov)), v(pf.inverse_vol(cov))) + 1e-12


def test_frontier_risk_rises_with_return():
    mu, cov = pf.estimates(fake_returns())
    fr = pf.efficient_frontier(mu, cov, 10)
    assert (fr["vol"].diff().dropna() > -1e-6).all()


def prices(n=600, seed=1):
    rng = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, n)))
    return pd.DataFrame({"open": c * (1 + rng.normal(0, 0.003, n)), "close": c},
                        index=pd.date_range("2020-01-01", periods=n))


def test_no_look_ahead():
    """Changing future prices must not change past strategy returns."""
    df = prices()
    a = mc.run(df, 10, 50)["ret"]
    df2 = df.copy()
    df2.iloc[400:] *= 3.0
    b = mc.run(df2, 10, 50)["ret"]
    assert np.allclose(a.iloc[:400], b.iloc[:400])


def test_trade_returns_add_up():
    res = mc.run(prices(), 10, 50, cost_bps=10)
    assert abs(res["ret"].sum() - mc.trade_list(res)["return"].sum()) < 1e-9


def test_costs_reduce_returns():
    df = prices()
    assert mc.run(df, 5, 20, cost_bps=50)["ret"].sum() < mc.run(df, 5, 20, cost_bps=0)["ret"].sum()
