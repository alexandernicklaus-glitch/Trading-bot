"""Quant lab: MA crossover, Markowitz, Black-Scholes and Monte Carlo -> one HTML report.

    python scripts/quant_lab.py --ma GC=F BTC-USD --markowitz GC=F BTC-USD ETH-USD SPY TLT \
        --options GC=F BTC-USD --montecarlo GC=F BTC-USD
    open reports/quant_lab.html

Uses CSV files in data/ (see scripts/download_market_data.py).
Everything is research only: no orders are placed.
"""
from __future__ import annotations

import argparse
import base64
import io
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from bot import ma_crossover as mc  # noqa: E402
from bot import options as op  # noqa: E402
from bot import portfolio as pf  # noqa: E402
from bot.data import DATA_DIR  # noqa: E402

FASTS = [5, 10, 20, 50, 100]
SLOWS = [50, 100, 150, 200, 300]
INK, ACCENT, GREY, RED = "#101418", "#1f6feb", "#9aa6b1", "#c2271b"


def load(name: str) -> pd.DataFrame:
    """Load one data file for the lab."""
    p = DATA_DIR / f"{name}.csv"
    df = pd.read_csv(p, parse_dates=["date"]).set_index("date").sort_index()
    return df[~df.index.duplicated()].astype(float)


def ppy_for(df: pd.DataFrame) -> int:
    """365 for markets that trade at weekends (crypto), else 252."""
    weekends = (df.index.dayofweek >= 5).mean()
    return 365 if weekends > 0.1 else 252


def fig_to_img(fig) -> str:
    """Turn a chart into an embedded image."""
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=130, bbox_inches="tight")
    plt.close(fig)
    return f'<img src="data:image/png;base64,{base64.b64encode(buf.getvalue()).decode()}">'


def table(d: pd.DataFrame | dict, fmt="{:,.2f}") -> str:
    """Turn a table into HTML."""
    df = pd.DataFrame(d)
    return df.to_html(float_format=lambda x: fmt.format(x), border=0, classes="t", na_rep="–")


# ---------------- MA crossover section ----------------
def ma_section(name: str, cost_bps: float, allow_short: bool) -> str:
    """Report section: MA crossover with in-sample/out-of-sample test."""
    df = load(name)
    ppy = ppy_for(df)
    g = mc.grid(df, FASTS, SLOWS, allow_short=allow_short, cost_bps=cost_bps, ppy=ppy)
    best = g.iloc[0]
    f, s = int(best.fast), int(best.slow)
    res = mc.run(df, f, s, allow_short, cost_bps)
    trades = mc.trade_list(res)
    cut = df.index[int(len(df) * 0.6)]

    strat = mc.stats(res["ret"], ppy, trades, (res["position"] != 0).mean())
    bh = mc.stats(res["bh"], ppy)
    oos = res.index >= cut
    strat_oos = mc.stats(res["ret"][oos], ppy, trades[trades["entry"] >= cut] if len(trades) else None)
    bh_oos = mc.stats(res["bh"][oos], ppy)

    fig, ax = plt.subplots(figsize=(9, 3.6))
    ax.plot((1 + res["bh"]).cumprod(), color=GREY, lw=1.2, label="Buy and hold")
    ax.plot((1 + res["ret"]).cumprod(), color=ACCENT, lw=1.6, label=f"SMA {f}/{s} crossover")
    ax.axvline(cut, color=INK, ls="--", lw=1)
    ax.text(cut, ax.get_ylim()[1], "  out-of-sample →", va="top", fontsize=9)
    ax.set_yscale("log"); ax.set_title(f"{name}: growth of $1 (log scale, after {cost_bps:g} bp costs)", loc="left")
    ax.legend(frameon=False); ax.grid(alpha=0.2)
    eq_img = fig_to_img(fig)

    pivot = lambda col: g.pivot(index="fast", columns="slow", values=col)
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.4))
    for ax, col, title in zip(axes, ["sharpe_in_sample", "sharpe_out_of_sample"], ["In-sample Sharpe (first 60%)", "Out-of-sample Sharpe (last 40%)"]):
        m = pivot(col)
        im = ax.imshow(m.values, cmap="RdBu", vmin=-1.5, vmax=1.5, aspect="auto")
        ax.set_xticks(range(len(m.columns)), m.columns); ax.set_yticks(range(len(m.index)), m.index)
        ax.set_xlabel("slow SMA"); ax.set_ylabel("fast SMA"); ax.set_title(title, loc="left", fontsize=10)
        for i in range(m.shape[0]):
            for j in range(m.shape[1]):
                v = m.values[i, j]
                if np.isfinite(v):
                    ax.text(j, i, f"{v:.2f}", ha="center", va="center", fontsize=8)
    heat_img = fig_to_img(fig)

    comp = pd.DataFrame({"Strategy (all)": strat, "Buy and hold (all)": bh,
                         "Strategy (out-of-sample)": strat_oos, "Buy and hold (out-of-sample)": bh_oos})
    return f"""
<h2>MA crossover on {name}</h2>
<p>Chosen on the first 60% of history only: <b>SMA {f}/{s}</b>, the best of {len(g)} combinations tried.
The last 40% is the honest test. {"Long or short." if allow_short else "Long or flat (no shorting)."} {ppy} trading days a year.</p>
{eq_img}
{table(comp)}
<p class="note">Win rate, expectancy and profit factor are per trade. A low win rate with a profit factor above 1 is normal for trend following:
many small losses, a few large wins.</p>
<h3>Every combination, in-sample vs out-of-sample</h3>
{heat_img}
<p class="note">If the best in-sample squares are not also good out-of-sample, the "best" settings were mostly luck (overfitting).
{len(g)} trials were run; count them in your trial log.</p>
"""


# ---------------- Markowitz section ----------------
def markowitz_section(names: list[str], max_weight: float, cost_bps: float) -> str:
    """Report section: Markowitz frontier, weights and walk-forward test."""
    closes = pd.concat({n: load(n)["close"] for n in names}, axis=1, sort=True).dropna()
    rets = closes.pct_change().dropna()
    ppy = 252 if any(ppy_for(load(n)) == 252 for n in names) else 365
    mu, cov = pf.estimates(rets, ppy)

    w_mv, w_ms = pf.min_variance(cov, max_weight), pf.max_sharpe(mu, cov, max_weight=max_weight)
    w_iv, w_eq = pf.inverse_vol(cov), pf.equal_weight(names)
    fr = pf.efficient_frontier(mu, cov, 30, max_weight)

    fig, ax = plt.subplots(figsize=(7.5, 4))
    ax.plot(100 * fr["vol"], 100 * fr["return"], color=ACCENT, lw=2, label="Efficient frontier")
    for n in names:
        ax.scatter(100 * np.sqrt(cov.loc[n, n]), 100 * mu[n], color=GREY)
        ax.annotate(n, (100 * np.sqrt(cov.loc[n, n]), 100 * mu[n]), fontsize=8, xytext=(4, 2), textcoords="offset points")
    for w, label, c in [(w_mv, "Min variance", INK), (w_ms, "Max Sharpe", RED)]:
        st = pf.portfolio_stats(w, mu, cov)
        ax.scatter(100 * st["vol"], 100 * st["return"], color=c, s=50, zorder=3)
        ax.annotate(label, (100 * st["vol"], 100 * st["return"]), fontsize=9, xytext=(6, -10), textcoords="offset points")
    ax.set_xlabel("Volatility, % a year"); ax.set_ylabel("Return, % a year")
    ax.set_title("Efficient frontier (in-sample: uses the whole history)", loc="left"); ax.grid(alpha=0.2)
    fr_img = fig_to_img(fig)

    weights = pd.DataFrame({"Equal": w_eq, "Inverse vol": w_iv, "Min variance": w_mv, "Max Sharpe": w_ms}) * 100
    lookback = ppy
    wf = {m: pf.walk_forward(rets, m, lookback=lookback, rebalance=21, periods_per_year=ppy,
                             max_weight=max_weight, cost_bps=cost_bps)
          for m in ["equal", "inverse_vol", "min_variance", "max_sharpe"]}
    fig, ax = plt.subplots(figsize=(9, 3.6))
    for (m, r), c in zip(wf.items(), [GREY, "#0f7a4a", INK, RED]):
        ax.plot((1 + r).cumprod(), lw=1.5, color=c, label=m.replace("_", " "))
    ax.set_yscale("log"); ax.legend(frameon=False); ax.grid(alpha=0.2)
    ax.set_title("Walk-forward (honest): re-estimated monthly from the past year only", loc="left")
    wf_img = fig_to_img(fig)
    wf_stats = pd.DataFrame({m.replace("_", " "): mc.stats(r, ppy) for m, r in wf.items()})

    corr = rets.corr()
    return f"""
<h2>Markowitz portfolio: {", ".join(names)}</h2>
<p>{len(rets)} common trading days from {rets.index[0].date()} to {rets.index[-1].date()}.
Long only, maximum {max_weight:.0%} per asset, correlations shrunk 20% toward zero for stability.</p>
<h3>How the assets move together (correlation)</h3>
{table(corr)}
{fr_img}
<h3>Weights, % (in-sample)</h3>
{table(weights, "{:.1f}")}
<h3>The honest test: walk-forward, after {cost_bps:g} bp rebalancing costs</h3>
{wf_img}
{table(wf_stats)}
<p class="note">Max Sharpe looks best on the frontier because it is fitted to the same history it is judged on.
Out of sample, its noisy return estimates often make it no better, or worse, than min variance or simple inverse-vol weights.</p>
"""


# ---------------- Black-Scholes + Monte Carlo pricing ----------------
def options_section(name: str, rate: float) -> str:
    """Report section: Black-Scholes, Greeks and Monte Carlo pricing."""
    df = load(name)
    ppy = ppy_for(df)
    S = float(df["close"].iloc[-1])
    sigma = float(df["close"].pct_change().iloc[-ppy:].std() * np.sqrt(ppy))
    rows = []
    for days in (30, 90):
        T = days / 365
        for kind in ("call", "put"):
            for m in (0.9, 1.0, 1.1):
                K = S * m
                bs = op.bs_price(S, K, T, rate, sigma, kind)
                mcp, se = op.mc_price(S, K, T, rate, sigma, kind, n=200_000, seed=days)
                g = op.greeks(S, K, T, rate, sigma, kind)
                rows.append({"days": days, "type": kind, "strike": K, "strike vs price": f"{m:.0%}",
                             "Black-Scholes": bs, "Monte Carlo": mcp, "MC ± 2 SE": 2 * se,
                             "delta": g["delta"], "gamma (per $100)": 100 * g["gamma"], "vega (per 1 vol pt)": g["vega"],
                             "theta (per day)": g["theta"]})
    tbl = pd.DataFrame(rows).set_index(["days", "type", "strike vs price"])

    # Convergence: Monte Carlo approaches Black-Scholes as paths increase
    T, K = 30 / 365, S
    bs = op.bs_price(S, K, T, rate, sigma)
    ns = np.unique(np.logspace(2.3, 5.7, 18).astype(int) // 2 * 2)
    est = [op.mc_price(S, K, T, rate, sigma, n=int(n), seed=7) for n in ns]
    fig, ax = plt.subplots(figsize=(9, 3.4))
    m_ = np.array([e[0] for e in est]); se_ = np.array([e[1] for e in est])
    ax.fill_between(ns, m_ - 2 * se_, m_ + 2 * se_, color=ACCENT, alpha=0.15, label="Monte Carlo ± 2 standard errors")
    ax.plot(ns, m_, color=ACCENT, marker="o", ms=3, label="Monte Carlo estimate")
    ax.axhline(bs, color=INK, ls="--", lw=1, label=f"Black-Scholes = {bs:,.2f}")
    ax.set_xscale("log"); ax.set_xlabel("number of simulated paths"); ax.legend(frameon=False); ax.grid(alpha=0.2)
    ax.set_title(f"30-day at-the-money call on {name}: Monte Carlo converges to Black-Scholes", loc="left")
    conv_img = fig_to_img(fig)

    # Fan of possible price paths for one year (real-world drift = 0 for neutrality)
    steps = ppy
    paths = op.gbm_paths(S, 1.0, 0.0, sigma, steps, 5000, seed=3)
    x = pd.date_range(df.index[-1], periods=steps + 1, freq="D" if ppy == 365 else "B")
    fig, ax = plt.subplots(figsize=(9, 3.4))
    for lo, hi, a in [(5, 95, 0.15), (25, 75, 0.3)]:
        ax.fill_between(x, np.percentile(paths, lo, axis=1), np.percentile(paths, hi, axis=1), color=ACCENT, alpha=a, lw=0)
    ax.plot(x, paths[:, :30], color=GREY, lw=0.4, alpha=0.6)
    ax.plot(x, np.median(paths, axis=1), color=INK, lw=1.4)
    ax.set_title(f"{name}: 5,000 simulated one-year paths at {sigma:.0%} volatility (bands: 50% and 90% ranges)", loc="left")
    ax.grid(alpha=0.2)
    fan_img = fig_to_img(fig)

    return f"""
<h2>Black-Scholes and Monte Carlo: options on {name}</h2>
<p>Last price {S:,.2f}. Volatility {sigma:.1%} a year, measured from the past {ppy} days.
Interest rate {rate:.1%}. Strikes at 90%, 100% and 110% of the price.</p>
{table(tbl)}
<p class="note">Delta: change in option price per $1 move. Gamma: change in delta per $100 move. Vega: change per 1 point of volatility.
Theta: value lost per day from time passing. Real option prices differ because volatility is not constant
(the "smile"), and crypto and gold prices jump.</p>
{conv_img}
<p class="note">Monte Carlo error shrinks with the square root of the number of paths: 4 times the paths halves the error.</p>
{fan_img}
"""


# ---------------- Monte Carlo of a strategy ----------------
def montecarlo_section(name: str, cost_bps: float, allow_short: bool) -> str:
    """Report section: Monte Carlo of strategy outcomes."""
    df = load(name)
    ppy = ppy_for(df)
    g = mc.grid(df, FASTS, SLOWS, allow_short=allow_short, cost_bps=cost_bps, ppy=ppy)
    f, s = int(g.iloc[0].fast), int(g.iloc[0].slow)
    res = mc.run(df, f, s, allow_short, cost_bps).iloc[s:]
    sims = {f"SMA {f}/{s} strategy": op.bootstrap_equity(res["ret"].values, ppy, 5000, seed=11),
            "Buy and hold": op.bootstrap_equity(res["bh"].values, ppy, 5000, seed=11)}
    summary = pd.DataFrame({k: op.risk_summary(v) for k, v in sims.items()})

    allf = np.concatenate([100 * (p[-1] - 1) for p in sims.values()])
    bins = np.linspace(np.percentile(allf, 0.5), np.percentile(allf, 99), 60)
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.4))
    for (label, paths), c in zip(sims.items(), [ACCENT, GREY]):
        axes[0].plot(np.median(paths, axis=1), color=c, lw=1.6, label=label)
        axes[0].fill_between(range(len(paths)), np.percentile(paths, 5, axis=1), np.percentile(paths, 95, axis=1), color=c, alpha=0.15)
        axes[1].hist(np.clip(100 * (paths[-1] - 1), bins[0], bins[-1]), bins=bins, color=c, alpha=0.55, label=label)
    axes[0].set_title("Equity over one year (median, 90% range)", loc="left", fontsize=10)
    axes[0].set_xlabel("days ahead"); axes[0].grid(alpha=0.2); axes[0].legend(frameon=False, fontsize=8)
    axes[1].axvline(0, color=INK, lw=1); axes[1].set_title("One-year return, % (5,000 futures; extremes clipped)", loc="left", fontsize=10)
    axes[1].grid(alpha=0.2)
    img = fig_to_img(fig)
    return f"""
<h2>Monte Carlo of the strategy: {name}</h2>
<p>5,000 possible one-year futures, rebuilt from the strategy's own past daily returns in 20-day blocks
(this keeps losing streaks and calm or wild periods together). Strategy: SMA {f}/{s}, chosen as in the MA section.</p>
{img}
{table(summary)}
<p class="note">Use this to set expectations and limits: the 95th-percentile worst drawdown is a realistic "bad year",
and the bot's drawdown stop should sit beyond it, or the stop will trigger on normal bad luck. These futures reuse the past,
so they understate truly new events.</p>
"""


def main():
    """Read options and write the quant lab report."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--ma", nargs="*", default=[], help="files in data/ for the MA crossover, e.g. GC=F BTC-USD")
    ap.add_argument("--markowitz", nargs="*", default=[], help="2+ files in data/ for the portfolio")
    ap.add_argument("--options", nargs="*", default=[], help="files in data/ to price options on")
    ap.add_argument("--montecarlo", nargs="*", default=[], help="files in data/ for strategy Monte Carlo")
    ap.add_argument("--rate", type=float, default=0.04, help="interest rate for option pricing")
    ap.add_argument("--cost-bps", type=float, default=10)
    ap.add_argument("--allow-short", action="store_true")
    ap.add_argument("--max-weight", type=float, default=0.6)
    ap.add_argument("--out", default=str(ROOT / "reports" / "quant_lab.html"))
    a = ap.parse_args()

    parts = [ma_section(n, a.cost_bps, a.allow_short) for n in a.ma]
    if len(a.markowitz) >= 2:
        parts.append(markowitz_section(a.markowitz, a.max_weight, a.cost_bps))
    parts += [options_section(n, a.rate) for n in a.options]
    parts += [montecarlo_section(n, a.cost_bps, a.allow_short) for n in a.montecarlo]
    html = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Quant lab report</title><style>
body{{font:16px/1.55 system-ui,sans-serif;color:{INK};max-width:980px;margin:0 auto;padding:24px}}
h1{{font-size:36px;margin:0 0 8px}}h2{{margin-top:40px;border-top:2px solid {INK};padding-top:16px}}
img{{max-width:100%}}table.t{{border-collapse:collapse;font-size:14px;margin:8px 0 16px;display:block;overflow-x:auto}}
.t td,.t th{{padding:4px 10px;border-bottom:1px solid #e3e6e9;text-align:right}}.note{{color:#5b6670;font-size:14px}}
</style></head><body><h1>Quant lab report</h1>
<p class="note">Research only, not financial advice. Past results do not predict future results.</p>
{''.join(parts) or '<p>Nothing to show: pass --ma, --markowitz, --options or --montecarlo.</p>'}</body></html>"""
    Path(a.out).parent.mkdir(exist_ok=True)
    Path(a.out).write_text(html)
    print("Report written to", a.out)


if __name__ == "__main__":
    main()
