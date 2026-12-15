"""Black-Scholes option pricing, Greeks, implied volatility, and Monte Carlo.

Black-Scholes (1973) assumes the price follows geometric Brownian motion (GBM):
    dS = (r - q) S dt + sigma S dW
with constant volatility sigma, interest rate r and dividend/carry yield q.
For gold and crypto, q can stand in for storage cost or funding (often 0).

Monte Carlo prices the same option by simulating many random price paths and
averaging the discounted payoff. It must agree with Black-Scholes for plain
European options, which makes it a check, and it can price things Black-Scholes
cannot (path-dependent payoffs, fat tails, strategy outcomes).

Real markets break the assumptions: volatility changes, prices jump (crypto
especially), and the "volatility smile" means one sigma doesn't fit all strikes.
"""
from __future__ import annotations

import math

import numpy as np
from scipy.optimize import brentq
from scipy.stats import norm


# ---------------- Black-Scholes ----------------
def _d1_d2(S, K, T, r, sigma, q=0.0):
    d1 = (math.log(S / K) + (r - q + 0.5 * sigma ** 2) * T) / (sigma * math.sqrt(T))
    return d1, d1 - sigma * math.sqrt(T)


def bs_price(S, K, T, r, sigma, kind="call", q=0.0) -> float:
    """European option price. T in years, r/q/sigma as decimals per year."""
    if T <= 0 or sigma <= 0:
        intrinsic = max(S - K, 0.0) if kind == "call" else max(K - S, 0.0)
        return intrinsic
    d1, d2 = _d1_d2(S, K, T, r, sigma, q)
    if kind == "call":
        return S * math.exp(-q * T) * norm.cdf(d1) - K * math.exp(-r * T) * norm.cdf(d2)
    return K * math.exp(-r * T) * norm.cdf(-d2) - S * math.exp(-q * T) * norm.cdf(-d1)


def greeks(S, K, T, r, sigma, kind="call", q=0.0) -> dict:
    """Sensitivities: delta (per $1 move), gamma, vega (per 1 vol point),
    theta (per calendar day), rho (per 1% rate move)."""
    d1, d2 = _d1_d2(S, K, T, r, sigma, q)
    pdf, sq = norm.pdf(d1), math.sqrt(T)
    disc_q, disc_r = math.exp(-q * T), math.exp(-r * T)
    gamma = disc_q * pdf / (S * sigma * sq)
    vega = S * disc_q * pdf * sq / 100
    if kind == "call":
        delta = disc_q * norm.cdf(d1)
        theta = (-S * disc_q * pdf * sigma / (2 * sq) - r * K * disc_r * norm.cdf(d2) + q * S * disc_q * norm.cdf(d1)) / 365
        rho = K * T * disc_r * norm.cdf(d2) / 100
    else:
        delta = -disc_q * norm.cdf(-d1)
        theta = (-S * disc_q * pdf * sigma / (2 * sq) + r * K * disc_r * norm.cdf(-d2) - q * S * disc_q * norm.cdf(-d1)) / 365
        rho = -K * T * disc_r * norm.cdf(-d2) / 100
    return {"delta": delta, "gamma": gamma, "vega": vega, "theta": theta, "rho": rho}


def implied_vol(price, S, K, T, r, kind="call", q=0.0) -> float:
    """The sigma that makes Black-Scholes match a market price (NaN if impossible)."""
    f = lambda s: bs_price(S, K, T, r, s, kind, q) - price
    try:
        return brentq(f, 1e-4, 10.0, xtol=1e-10)
    except ValueError:
        return float("nan")


# ---------------- Monte Carlo ----------------
def gbm_terminal(S, T, r, sigma, n, q=0.0, seed=None, antithetic=True) -> np.ndarray:
    """Simulated prices at time T under risk-neutral GBM."""
    rng = np.random.default_rng(seed)
    z = rng.standard_normal(n // 2 if antithetic else n)
    if antithetic:                      # pair each draw with its mirror image: same accuracy, half the noise
        z = np.concatenate([z, -z])
    return S * np.exp((r - q - 0.5 * sigma ** 2) * T + sigma * math.sqrt(T) * z)


def mc_price(S, K, T, r, sigma, kind="call", n=200_000, q=0.0, seed=None) -> tuple[float, float]:
    """Monte Carlo price and its standard error (the price is within ~2 SE about 95% of the time)."""
    ST = gbm_terminal(S, T, r, sigma, n, q, seed)
    payoff = np.maximum(ST - K, 0) if kind == "call" else np.maximum(K - ST, 0)
    disc = math.exp(-r * T) * payoff
    if len(disc) % 2 == 0:              # antithetic pairs are dependent: average them before the error estimate
        half = len(disc) // 2
        pairs = 0.5 * (disc[:half] + disc[half:])
        return float(pairs.mean()), float(pairs.std(ddof=1) / math.sqrt(half))
    return float(disc.mean()), float(disc.std(ddof=1) / math.sqrt(len(disc)))


def gbm_paths(S, T, mu, sigma, steps, n, seed=None) -> np.ndarray:
    """Real-world price paths (drift mu), shape (steps + 1, n). For pictures and risk, not pricing."""
    rng = np.random.default_rng(seed)
    dt = T / steps
    inc = (mu - 0.5 * sigma ** 2) * dt + sigma * math.sqrt(dt) * rng.standard_normal((steps, n))
    return S * np.exp(np.vstack([np.zeros(n), np.cumsum(inc, axis=0)]))


def bootstrap_equity(daily_returns: np.ndarray, horizon: int, n: int = 5000, block: int = 20,
                     seed=None) -> np.ndarray:
    """Monte Carlo of a STRATEGY: rebuild many possible futures from its own past daily returns,
    in blocks (keeps streaks and volatility clusters). Returns equity paths, shape (horizon + 1, n)."""
    rng = np.random.default_rng(seed)
    r = np.asarray(daily_returns, dtype=float)
    r = r[np.isfinite(r)]
    out = np.empty((horizon, n))
    for j in range(n):
        picks = []
        while len(picks) < horizon:
            start = rng.integers(0, len(r) - block)
            picks.extend(r[start:start + block])
        out[:, j] = picks[:horizon]
    return np.vstack([np.ones(n), np.cumprod(1 + out, axis=0)])


def risk_summary(paths: np.ndarray, ruin_drawdown: float = 0.30) -> dict:
    """Distribution of outcomes from simulated equity paths (start = 1.0)."""
    final = paths[-1]
    dd = (paths / np.maximum.accumulate(paths, axis=0) - 1).min(axis=0)
    return {
        "median_return_pct": 100 * (np.median(final) - 1),
        "p5_return_pct": 100 * (np.percentile(final, 5) - 1),
        "p95_return_pct": 100 * (np.percentile(final, 95) - 1),
        "chance_of_loss_pct": 100 * (final < 1).mean(),
        "median_max_dd_pct": 100 * np.median(dd),
        "p95_worst_dd_pct": 100 * np.percentile(dd, 5),
        f"chance_dd_beyond_{int(ruin_drawdown * 100)}pct": 100 * (dd <= -ruin_drawdown).mean(),
    }
