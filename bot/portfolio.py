"""Markowitz mean-variance portfolio optimisation (long-only, with weight caps).

Idea (Markowitz, 1952): choose weights w to get the best trade-off between
expected return  mu.w  and risk (variance)  w' Sigma w.

  min-variance     : lowest risk, ignores expected returns (most robust)
  max-Sharpe       : best return per unit of risk (the "tangency" portfolio)
  efficient frontier: lowest risk for each target return

Warning: expected returns estimated from history are very noisy, so max-Sharpe
weights jump around and often disappoint out of sample. That is why this module
also shrinks the covariance matrix and includes a walk-forward test.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.optimize import minimize


# ---------------- estimates ----------------
def returns_from_prices(prices: pd.DataFrame) -> pd.DataFrame:
    """Daily percentage returns from a table of prices."""
    return prices.sort_index().pct_change().dropna(how="all").dropna()


def estimates(rets: pd.DataFrame, periods_per_year: int = 365, shrink: float = 0.2) -> tuple[pd.Series, pd.DataFrame]:
    """Annualised mean returns and covariance. `shrink` pulls correlations toward zero
    (a simple Ledoit-Wolf-style fix that makes weights more stable)."""
    mu = rets.mean() * periods_per_year
    cov = rets.cov() * periods_per_year
    diag = pd.DataFrame(np.diag(np.diag(cov)), index=cov.index, columns=cov.columns)
    return mu, (1 - shrink) * cov + shrink * diag


# ---------------- optimisers ----------------
def _solve(objective, n: int, max_weight: float, extra=()) -> np.ndarray:
    cons = [{"type": "eq", "fun": lambda w: w.sum() - 1.0}, *extra]
    bounds = [(0.0, max_weight)] * n
    w0 = np.full(n, 1.0 / n)
    res = minimize(objective, w0, method="SLSQP", bounds=bounds, constraints=cons,
                   options={"maxiter": 500, "ftol": 1e-12})
    w = np.clip(res.x, 0, None)
    return w / w.sum()


def min_variance(cov: pd.DataFrame, max_weight: float = 1.0) -> pd.Series:
    """Long-only weights with the lowest possible volatility."""
    S = cov.values
    w = _solve(lambda w: w @ S @ w, len(cov), max_weight)
    return pd.Series(w, index=cov.index)


def max_sharpe(mu: pd.Series, cov: pd.DataFrame, risk_free: float = 0.0, max_weight: float = 1.0) -> pd.Series:
    """Long-only weights with the best return per unit of risk (tangency portfolio)."""
    S, m = cov.values, mu.values
    def neg_sharpe(w):
        vol = np.sqrt(w @ S @ w)
        return -(w @ m - risk_free) / vol if vol > 0 else 0.0
    w = _solve(neg_sharpe, len(cov), max_weight)
    return pd.Series(w, index=cov.index)


def target_return(mu: pd.Series, cov: pd.DataFrame, target: float, max_weight: float = 1.0) -> pd.Series:
    """Lowest-risk weights that reach a given expected return."""
    S, m = cov.values, mu.values
    extra = ({"type": "eq", "fun": lambda w: w @ m - target},)
    w = _solve(lambda w: w @ S @ w, len(cov), max_weight, extra)
    return pd.Series(w, index=cov.index)


def inverse_vol(cov: pd.DataFrame) -> pd.Series:
    """Weights proportional to 1 / volatility (a simple, robust alternative)."""
    iv = 1 / np.sqrt(np.diag(cov.values))
    return pd.Series(iv / iv.sum(), index=cov.index)


def equal_weight(cols) -> pd.Series:
    """The same weight in every asset."""
    return pd.Series(1.0 / len(cols), index=list(cols))


def portfolio_stats(w: pd.Series, mu: pd.Series, cov: pd.DataFrame, risk_free: float = 0.0) -> dict:
    """Expected return, volatility and Sharpe of a set of weights."""
    ret = float(w @ mu)
    vol = float(np.sqrt(w @ cov @ w))
    return {"return": ret, "vol": vol, "sharpe": (ret - risk_free) / vol if vol else np.nan}


def max_return(mu: pd.Series, max_weight: float = 1.0) -> float:
    """Highest return reachable with long-only weights capped at max_weight."""
    left, total = 1.0, 0.0
    for m in sorted(mu.values, reverse=True):
        take = min(max_weight, left)
        total += take * m
        left -= take
        if left <= 1e-12:
            break
    return total * 0.999


def efficient_frontier(mu: pd.Series, cov: pd.DataFrame, points: int = 25, max_weight: float = 1.0) -> pd.DataFrame:
    """Lowest-risk portfolio for a range of target returns."""
    lo = float(min_variance(cov, max_weight) @ mu)
    hi = max_return(mu, max_weight)
    rows = []
    for t in np.linspace(lo, hi, points):
        w = target_return(mu, cov, t, max_weight)
        s = portfolio_stats(w, mu, cov)
        rows.append({"target": t, **s, **{f"w_{k}": v for k, v in w.items()}})
    return pd.DataFrame(rows)


# ---------------- honest test: walk-forward ----------------
def walk_forward(rets: pd.DataFrame, method: str, lookback: int = 365, rebalance: int = 30,
                 periods_per_year: int = 365, max_weight: float = 1.0, cost_bps: float = 10) -> pd.Series:
    """Re-estimate and rebalance every `rebalance` days using only the past `lookback` days.
    Returns the out-of-sample daily return series (after rebalancing costs).
    Simplification: weights are held constant between rebalances (as if rebalanced daily)."""
    out, w_prev = [], None
    idx = rets.index
    for start in range(lookback, len(idx), rebalance):
        hist = rets.iloc[start - lookback:start]
        mu, cov = estimates(hist, periods_per_year)
        if method == "min_variance":
            w = min_variance(cov, max_weight)
        elif method == "max_sharpe":
            w = max_sharpe(mu, cov, max_weight=max_weight)
        elif method == "inverse_vol":
            w = inverse_vol(cov)
        else:
            w = equal_weight(rets.columns)
        turnover = w.abs().sum() if w_prev is None else (w - w_prev).abs().sum()
        block = rets.iloc[start:start + rebalance] @ w
        if len(block):
            block.iloc[0] -= turnover * cost_bps / 10_000
        out.append(block)
        w_prev = w
    return pd.concat(out) if out else pd.Series(dtype=float)
