"""Research tools for the main strategy: parameter sensitivity, walk-forward selection,
cost stress tests, regime analysis, Monte Carlo of outcomes, and a trial log.

All runs switch OFF the max-drawdown stop so you see the raw strategy; every other
risk limit stays on. Results here are research only.
"""
from __future__ import annotations

import copy
import csv
import itertools
from datetime import datetime

import numpy as np
import pandas as pd

from . import backtest, metrics
from . import options as op
from .config import ROOT

TRIAL_LOG = ROOT / "research" / "trial_log.csv"


def with_overrides(cfg: dict, overrides: dict) -> dict:
    """Copy of cfg with dotted keys changed, e.g. {"strategy.trend_ma_days": 150}."""
    c = copy.deepcopy(cfg)
    c["risk"]["max_drawdown_stop_pct"] = 1.0
    for key, val in overrides.items():
        node = c
        *path, last = key.split(".")
        for k in path:
            node = node[k]
        node[last] = val
    return c


def run_variant(universe, cfg, overrides: dict | None = None, start=None) -> dict:
    """Backtest with some settings changed (drawdown stop off)."""
    res = backtest.run(universe, with_overrides(cfg, overrides or {}), start=start)
    res["returns"] = res["equity"].pct_change().fillna(0.0)
    return res


# ---------------- parameter sensitivity ----------------
def parameter_grid(universe, cfg, grid: dict[str, list], split: float = 0.6) -> tuple[pd.DataFrame, dict]:
    """Backtest every combination. Reports Sharpe on the first `split` of history (in-sample)
    and the rest (out-of-sample). Returns (table, {combo: daily returns})."""
    keys = list(grid)
    rows, curves = [], {}
    for combo in itertools.product(*grid.values()):
        ov = dict(zip(keys, combo))
        r = run_variant(universe, cfg, ov)["returns"]
        cut = r.index[int(len(r) * split)]
        ppy = cfg["strategy"].get("periods_per_year", 252)
        sh = lambda x: float(x.mean() / x.std() * np.sqrt(ppy)) if x.std() > 0 else 0.0
        rows.append({**{k.split(".")[-1]: v for k, v in ov.items()},
                     "sharpe_in_sample": sh(r[r.index < cut]), "sharpe_out_of_sample": sh(r[r.index >= cut]),
                     "sharpe_all": sh(r)})
        curves[combo] = r
    return pd.DataFrame(rows), curves


# ---------------- walk-forward selection ----------------
def walk_forward_select(curves: dict, train_days: int, test_days: int) -> tuple[pd.Series, list]:
    """Every `test_days`, pick the combo with the best Sharpe over the previous `train_days`
    and use it for the next `test_days`. Only past data is used for each choice."""
    some = next(iter(curves.values()))
    idx = some.index
    out, picks = [], []
    for start in range(train_days, len(idx), test_days):
        train = slice(start - train_days, start)
        best = max(curves, key=lambda k: _sharpe(curves[k].iloc[train]))
        seg = curves[best].iloc[start:start + test_days]
        out.append(seg)
        picks.append({"from": idx[start].date(), "chosen": best})
    return (pd.concat(out) if out else pd.Series(dtype=float)), picks


def _sharpe(r: pd.Series) -> float:
    return float(r.mean() / r.std()) if r.std() > 0 else -np.inf


# ---------------- costs and regimes ----------------
def cost_stress(universe, cfg, multipliers=(1, 2, 3)) -> pd.DataFrame:
    """Same strategy with trading and financing costs multiplied (real costs are often higher)."""
    out = {}
    base_c, base_f = cfg["backtest"]["cost_bps"], cfg["backtest"].get("financing_pct_per_year", 0.0)
    for m in multipliers:
        r = run_variant(universe, cfg, {"backtest.cost_bps": base_c * m, "backtest.financing_pct_per_year": base_f * m})
        out[f"costs x{m}"] = r["stats"]
    return pd.DataFrame(out)


def regime_split(returns: pd.Series, universe: dict, ppy: int) -> pd.DataFrame:
    """How the strategy did in calm vs stormy markets, and in rising vs falling markets."""
    rets = pd.concat({s: df["close"].pct_change() for s, df in universe.items()}, axis=1, sort=True).reindex(returns.index)
    vol = rets.rolling(20).std().mean(axis=1)
    stormy = vol > vol.rolling(252, min_periods=60).quantile(0.8)
    idx = (1 + rets.mean(axis=1).fillna(0)).cumprod()
    rising = idx > idx.rolling(200, min_periods=100).mean()
    groups = {"calm markets": ~stormy, "stormy markets (top 20% volatility)": stormy,
              "markets above 200-day average": rising, "markets below 200-day average": ~rising}
    rows = {}
    for name, mask in groups.items():
        r = returns[mask.fillna(False)]
        rows[name] = {"share_of_days_pct": 100 * mask.mean(),
                      "annual_return_pct": 100 * r.mean() * ppy,
                      "annual_vol_pct": 100 * r.std() * np.sqrt(ppy),
                      "sharpe": float(r.mean() / r.std() * np.sqrt(ppy)) if r.std() > 0 else np.nan}
    return pd.DataFrame(rows)


# ---------------- Monte Carlo of outcomes ----------------
def monte_carlo(returns: pd.Series, ppy: int, n: int = 5000, ruin: float = 0.30) -> tuple[dict, np.ndarray]:
    """5,000 one-year futures from the strategy's own returns, with a risk summary."""
    paths = op.bootstrap_equity(returns.values, ppy, n, block=20, seed=1)
    return op.risk_summary(paths, ruin), paths


def suggest_drawdown_stop(paths: np.ndarray) -> float:
    """A stop just beyond the worst 5% of one-year drawdowns, so normal bad luck doesn't trigger it."""
    dd = (paths / np.maximum.accumulate(paths, axis=0) - 1).min(axis=0)
    return float(-np.percentile(dd, 5)) * 1.1


# ---------------- trial log ----------------
def log_trial(account: str, description: str, stats: dict) -> None:
    """Append one line per research run to research/trial_log.csv (count your trials!)."""
    TRIAL_LOG.parent.mkdir(exist_ok=True)
    new = not TRIAL_LOG.exists()
    with open(TRIAL_LOG, "a", newline="") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(["time", "account", "description", "sharpe", "cagr_pct", "max_drawdown_pct", "orders_filled"])
        w.writerow([datetime.now().isoformat(timespec="seconds"), account, description,
                    stats.get("sharpe"), stats.get("cagr_pct"), stats.get("max_drawdown_pct"), stats.get("orders_filled")])


def trial_count() -> int:
    """How many research runs are in the trial log."""
    if not TRIAL_LOG.exists():
        return 0
    with open(TRIAL_LOG) as fh:
        return max(0, sum(1 for _ in fh) - 1)
