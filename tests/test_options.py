"""Tests for Black-Scholes and Monte Carlo."""
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bot import options as op  # noqa: E402

S, K, T, r, sig = 100.0, 105.0, 0.5, 0.04, 0.25


def test_textbook_value():
    # Hull's classic example: S=42, K=40, T=0.5, r=10%, sigma=20% -> call 4.76, put 0.81
    assert abs(op.bs_price(42, 40, 0.5, 0.10, 0.20, "call") - 4.76) < 0.01
    assert abs(op.bs_price(42, 40, 0.5, 0.10, 0.20, "put") - 0.81) < 0.01


def test_put_call_parity():
    c, p = op.bs_price(S, K, T, r, sig, "call"), op.bs_price(S, K, T, r, sig, "put")
    assert abs((c - p) - (S - K * math.exp(-r * T))) < 1e-9


def test_monte_carlo_matches_black_scholes():
    for kind in ("call", "put"):
        bs = op.bs_price(S, K, T, r, sig, kind)
        mc, se = op.mc_price(S, K, T, r, sig, kind, n=400_000, seed=1)
        assert abs(mc - bs) < 4 * se


def test_implied_vol_round_trip():
    price = op.bs_price(S, K, T, r, 0.37, "call")
    assert abs(op.implied_vol(price, S, K, T, r, "call") - 0.37) < 1e-6


def test_delta_matches_finite_difference():
    h = 0.01
    fd = (op.bs_price(S + h, K, T, r, sig) - op.bs_price(S - h, K, T, r, sig)) / (2 * h)
    assert abs(op.greeks(S, K, T, r, sig)["delta"] - fd) < 1e-5


def test_bootstrap_paths_shape_and_start():
    rets = np.random.default_rng(0).normal(0.0005, 0.01, 1000)
    paths = op.bootstrap_equity(rets, horizon=252, n=200, seed=0)
    assert paths.shape == (253, 200) and np.allclose(paths[0], 1.0)
    s = op.risk_summary(paths)
    assert s["p5_return_pct"] <= s["median_return_pct"] <= s["p95_return_pct"]
