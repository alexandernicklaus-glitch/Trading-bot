"""Full research report for one settings file: is the strategy any good, and how robust is it?

    python run_research.py --config config/settings.forex.example.yaml
    python run_research.py --config config/settings.crypto.example.yaml --quick

Sections: baseline vs buy-and-hold, trade statistics, yearly returns, Sharpe significance
(probabilistic and deflated Sharpe), parameter sensitivity, walk-forward selection,
cost stress, regime filter and regime split, Monte Carlo (with a suggested drawdown stop),
and trade-management comparison. Writes reports/research_<account>.html and logs the trial.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from bot import metrics, research
from bot import trade_mgmt as tm
from bot.config import ROOT, load_settings
from bot.data import load_universe
from bot.report import ACCENT, GREEN, GREY, INK, RED, fig_to_img, page, table


def main():
    """Build the 8-section research report for a settings file."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=None)
    ap.add_argument("--start", default=None)
    ap.add_argument("--quick", action="store_true", help="smaller parameter grid")
    ap.add_argument("--note", default="research report", help="description for the trial log")
    a = ap.parse_args()

    cfg = load_settings(a.config)
    universe = load_universe(cfg["symbols"])
    if not universe:
        raise SystemExit("No data in data/. Run scripts/download_data.py --config <file> first.")
    st = cfg["strategy"]
    ppy = st.get("periods_per_year", 252)
    acct = cfg["account_name"]
    parts = []

    # ---------- 1. Baseline ----------
    print("1/8 baseline")
    base = research.run_variant(universe, cfg, start=a.start)
    eq, rets = base["equity"], base["returns"]
    bh = metrics.buy_and_hold(universe, eq.index) * eq.iloc[0]
    trades = metrics.trades_from_backtest(base["pnl"], base["positions"], eq)
    from bot.backtest import stats as bstats
    nofills = lambda d: {k: v for k, v in d.items() if k != "orders_filled"}
    comp = pd.DataFrame({"Strategy": base["stats"], "Equal-weight buy and hold": nofills(bstats(bh, 0, ppy))})
    fig, ax = plt.subplots(figsize=(9, 3.6))
    ax.plot(bh, color=GREY, lw=1.2, label="Equal-weight buy and hold")
    ax.plot(eq, color=ACCENT, lw=1.6, label="Strategy")
    ax.set_yscale("log"); ax.legend(frameon=False); ax.grid(alpha=0.2)
    ax.set_title(f"Account value, {cfg.get('account_currency', '')} (log scale, after costs; drawdown stop off)", loc="left")
    eq_img = fig_to_img(fig)
    yr = pd.DataFrame({"Strategy %": metrics.yearly_returns(eq), "Buy and hold %": metrics.yearly_returns(bh)})
    fig, ax = plt.subplots(figsize=(9, 2.8))
    x = np.arange(len(yr))
    ax.bar(x - 0.2, yr["Strategy %"], 0.4, color=ACCENT, label="Strategy")
    ax.bar(x + 0.2, yr["Buy and hold %"], 0.4, color=GREY, label="Buy and hold")
    ax.set_xticks(x, yr.index); ax.axhline(0, color=INK, lw=0.8); ax.legend(frameon=False); ax.grid(alpha=0.2, axis="y")
    ax.set_title("Return by calendar year, %", loc="left")
    yr_img = fig_to_img(fig)
    tstats = metrics.trade_stats(trades)
    tstats["time_in_market_pct"] = round(100 * metrics.exposure(base["positions"]), 1)
    by_market = (trades.groupby("symbol")["profit"].agg(["count", "sum", "mean"])
                 .rename(columns={"count": "trades", "sum": "total profit", "mean": "avg per trade"})
                 if len(trades) else pd.DataFrame())
    parts.append(f"""<h2>1. Baseline: strategy vs simply holding the same markets</h2>
{eq_img}{table(comp)}
<h3>Trade statistics</h3>{table(pd.Series(tstats, name="value").to_frame())}
<p class="note">A trade = one run of being long (or short) a market; resizing along the way is part of the same trade.
Judge expectancy and profit factor, not win rate. Trend following usually wins less than half its trades.</p>
<h3>Profit by market</h3>{table(by_market)}
{yr_img}""")

    # ---------- 2. Parameter sensitivity ----------
    print("2/8 parameter grid (this takes a minute)")
    ma0, mom0 = st["trend_ma_days"], st["momentum_days"]
    mults_ma = [0.5, 1.0, 1.5] if a.quick else [0.5, 0.75, 1.0, 1.25, 1.5]
    mults_mom = [0.5, 1.0] if a.quick else [0.5, 1.0, 1.5]
    grid = {"strategy.trend_ma_days": sorted({max(10, int(ma0 * m)) for m in mults_ma}),
            "strategy.momentum_days": sorted({max(10, int(mom0 * m)) for m in mults_mom})}
    gtab, curves = research.parameter_grid(universe, cfg, grid)
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.2))
    for ax, col, title in zip(axes, ["sharpe_in_sample", "sharpe_out_of_sample"], ["In-sample Sharpe (first 60%)", "Out-of-sample Sharpe (last 40%)"]):
        m = gtab.pivot(index="trend_ma_days", columns="momentum_days", values=col)
        ax.imshow(m.values, cmap="RdBu", vmin=-1.5, vmax=1.5, aspect="auto")
        ax.set_xticks(range(len(m.columns)), m.columns); ax.set_yticks(range(len(m.index)), m.index)
        ax.set_xlabel("momentum days"); ax.set_ylabel("trend MA days"); ax.set_title(title, loc="left", fontsize=10)
        for i in range(m.shape[0]):
            for j in range(m.shape[1]):
                ax.text(j, i, f"{m.values[i, j]:.2f}", ha="center", va="center", fontsize=8)
    grid_img = fig_to_img(fig)
    spread = gtab["sharpe_all"].std()
    parts.append(f"""<h2>2. Parameter sensitivity: does it work with nearby settings too?</h2>
{grid_img}
<p class="note">Robust strategies show a broad area of similar colour. One bright square surrounded by
different colours is overfitting. Spread of Sharpe across {len(gtab)} settings: {spread:.2f}.</p>""")

    # ---------- 3. Is the Sharpe real? ----------
    print("3/8 Sharpe significance")
    trial_srs = [metrics.per_period_sharpe(c) for c in curves.values()]
    psr = metrics.probabilistic_sharpe(rets)
    dsr = metrics.deflated_sharpe(rets, trial_srs)
    logged = research.trial_count()
    verdict = ("Likely real skill (deflated Sharpe above 0.95)." if dsr > 0.95 else
               "Not proven: the result could easily be luck from trying several settings." if dsr == dsr else
               "Not enough data to judge.")
    parts.append(f"""<h2>3. Is the Sharpe ratio real, or luck?</h2>
<p>Probabilistic Sharpe (chance the true Sharpe is above zero): <b>{psr:.0%}</b>.<br>
Deflated Sharpe (same, after allowing for the {len(trial_srs)} settings tried in section 2): <b>{dsr:.0%}</b>.</p>
<p class="verdict">{verdict}</p>
<p class="note">{logged} earlier research runs are in research/trial_log.csv. The more you try, the higher the bar.</p>""")

    # ---------- 4. Walk-forward ----------
    print("4/8 walk-forward")
    wf, picks = research.walk_forward_select(curves, train_days=2 * ppy, test_days=ppy // 4)
    if len(wf):
        fixed = rets.loc[wf.index]
        fig, ax = plt.subplots(figsize=(9, 3.2))
        ax.plot((1 + fixed).cumprod(), color=GREY, lw=1.3, label="Fixed settings (from the settings file)")
        ax.plot((1 + wf).cumprod(), color=GREEN, lw=1.6, label="Walk-forward: re-chosen every 3 months from the past 2 years")
        ax.set_yscale("log"); ax.legend(frameon=False, fontsize=8); ax.grid(alpha=0.2)
        ax.set_title("Out-of-sample growth of 1", loc="left")
        wf_img = fig_to_img(fig)
        wft = pd.DataFrame({"Fixed": nofills(bstats((1 + fixed).cumprod(), 0, ppy)),
                            "Walk-forward": nofills(bstats((1 + wf).cumprod(), 0, ppy))})
        chosen = pd.Series([str(p["chosen"]) for p in picks]).value_counts().head(5)
        parts.append(f"""<h2>4. Walk-forward: what if we kept re-tuning?</h2>{wf_img}{table(wft)}
<p class="note">Most often chosen (trend MA, momentum): {", ".join(f"{k} x{v}" for k, v in chosen.items())}.
If walk-forward is no better than fixed settings, re-tuning adds nothing but overfitting risk.</p>""")

    # ---------- 5. Costs ----------
    print("5/8 cost stress")
    parts.append(f"""<h2>5. Cost stress test</h2>{table(research.cost_stress(universe, cfg))}
<p class="note">Real spreads, slippage and swaps are often worse than assumed. A strategy that only works at x1 costs is fragile.</p>""")

    # ---------- 6. Regimes ----------
    print("6/8 regimes")
    filt = research.run_variant(universe, cfg, {"strategy.regime_filter": True})
    rt = pd.DataFrame({"Filter off": base["stats"], "Filter on (half size when stormy)": filt["stats"]})
    parts.append(f"""<h2>6. Market regimes</h2>
<h3>Regime filter on vs off</h3>{table(rt)}
<h3>How the strategy did in different conditions</h3>{table(research.regime_split(rets, universe, ppy))}
<p class="note">Turn regime_filter on in the settings only if it improves risk-adjusted results here AND out of sample.</p>""")

    # ---------- 7. Monte Carlo ----------
    print("7/8 Monte Carlo")
    summary, paths = research.monte_carlo(rets, ppy)
    stop_now = cfg["risk"]["max_drawdown_stop_pct"]
    suggest = research.suggest_drawdown_stop(paths)
    fig, ax = plt.subplots(figsize=(9, 3.2))
    for lo, hi, al in [(5, 95, 0.15), (25, 75, 0.3)]:
        ax.fill_between(range(len(paths)), np.percentile(paths, lo, axis=1), np.percentile(paths, hi, axis=1), color=ACCENT, alpha=al, lw=0)
    ax.plot(np.median(paths, axis=1), color=INK, lw=1.4)
    ax.axhline(1, color=GREY, lw=0.8); ax.grid(alpha=0.2)
    ax.set_title("5,000 possible next years (bands: 50% and 90% ranges)", loc="left")
    mc_img = fig_to_img(fig)
    warn = (f"Your current stop ({stop_now:.0%}) is tighter than a normal bad year; it may switch the bot off on ordinary bad luck."
            if stop_now < suggest else f"Your current stop ({stop_now:.0%}) sits beyond a normal bad year.")
    parts.append(f"""<h2>7. Monte Carlo: range of outcomes over the next year</h2>{mc_img}
{table(pd.Series(summary, name="value").to_frame())}
<p class="verdict">Suggested drawdown stop: about {suggest:.0%}. {warn}</p>""")

    # ---------- 8. Trade management ----------
    print("8/8 trade management")
    sym = next(iter(universe))
    tmc = tm.compare(universe[sym], fast=max(5, ma0 // 10), slow=ma0, allow_short=st.get("allow_short", False),
                     cost_bps=cfg["backtest"]["cost_bps"])
    parts.append(f"""<h2>8. Trade management on {sym}: same entries, different exits</h2>{table(tmc.T)}
<p class="note">Entries: SMA {max(5, ma0 // 10)}/{ma0} crossover. Results in R (multiples of the amount risked).
Small targets raise the win rate; only expectancy and profit factor show whether it pays.</p>""")

    research.log_trial(acct, a.note, base["stats"])
    out = ROOT / "reports" / f"research_{acct}.html"
    out.parent.mkdir(exist_ok=True)
    out.write_text(page(f"Research report: {acct}", "".join(parts)))
    print("Report written to", out)


if __name__ == "__main__":
    main()
