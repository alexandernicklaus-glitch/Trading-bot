# Team Trading Bot: forex and crypto starter framework

A small, safety-first Python bot for a private team, where each member trades their **own** account.
It runs once a day, follows a published trend-following idea, sizes positions by volatility, and lets
a risk manager veto every order. It starts in **paper mode**: nothing real is traded until you change it.

> Educational starter code, not financial advice. It is not a proven money-maker; the strategy is a
> simple, well-known example to test and improve. Forex uses leverage and crypto is extremely volatile:
> use only money you can afford to lose.

## How it works

```
data -> strategy (trend + momentum) -> liquidity filter -> risk manager -> orders -> broker
                                                    ^ kill switch + loss limits can stop everything
```

| | Forex | Crypto |
| --- | --- | --- |
| Settings file | `config/settings.forex.example.yaml` | `config/settings.crypto.example.yaml` |
| Broker | `oanda` (OANDA Australia, v20 API) | `crypto` (CCXT, default Kraken) |
| Markets | 7 major pairs | BTC, ETH, SOL, XRP against AUD |
| Direction | Long **or short** | Long only (own coins or hold cash) |
| Leverage | Capped at **3:1** total (legal retail max is 30:1) | **None** |
| Trend look-back | 200-day average + 12-month return | 100-day average + 90-day return (test this) |
| Paper trading | OANDA practice account | Real prices, pretend account kept in `state/` |
| When to run | Mon–Fri after the New York close | Every day after 00:00 UTC |

| File | What it does |
| --- | --- |
| `bot/strategy.py` | Trend signal (long / short / flat) and volatility-based sizing |
| `bot/fx.py` | Converts every position to the account currency (AUD) using pairs like AUD_USD |
| `bot/liquidity.py` | Daily traded value, Amihud illiquidity, impact estimate (used for crypto) |
| `bot/risk.py` | Position and leverage caps, daily loss limit, drawdown stop, price sanity, kill switch |
| `bot/engine.py` | The shared cycle used by backtest and live runs |
| `bot/backtest.py` | Daily backtest: next-day fills, costs, swap/financing, profit converted to AUD |
| `bot/brokers/` | `sim`, `oanda`, `crypto` (CCXT), plus `ibkr` and `alpaca` |
| `tests/test_risk.py` | Safety tests: must pass before going live |

## The three-market bot: BTC, HYPE and gold

Two ready-made settings files trade **BTC, HYPE and gold** with everything in this project: trend + momentum
signals, volatility-based sizing, per-market settings (gold slower than crypto), the stormy-market filter,
liquidity checks, a combined cap on BTC + HYPE (they move together), a smaller cap on HYPE, event windows
for HYPE token unlocks, and all the account-level safety stops.

| | `config/three_spot.example.yaml` (default) | `config/three_perps.example.yaml` |
| --- | --- | --- |
| Venue | Kraken (AUSTRAC-registered) | Hyperliquid (on-chain, outside Australian regulation) |
| Markets | BTC/USD, HYPE/USD, **PAXG/USD** (gold token, 1 oz each) | BTC, HYPE perps, **xyz:GOLD** (XAU/USD perp) |
| Direction | Long or cash | Long or short |
| Leverage | None | Max 2:1 (ASIC retail cap for crypto derivatives) |
| Extra costs | Exchange fee ~0.4% | Funding (assumed 10%/yr) + liquidation risk |
| Protective stop | Not needed (no leverage) | Exchange-side stop at 4 x ATR |
| Use for | Paper, then real money | Research and paper; real money only with advice |

```bash
python scripts/download_three.py --check       # BTC (Coinbase), HYPE (Hyperliquid), gold (gold futures)
python run_research.py --config config/three_spot.example.yaml
python run_research.py --config config/three_perps.example.yaml
```

GitHub: **research-reports** has a `three-markets` option, and **paper-trading** runs both versions with
pretend money every day at 00:15 UTC. See **PLAYBOOK** in the docs for the reasoning behind every setting.

## No Python on your computer? Use GitHub

**Option 1 – one-click research reports (GitHub Actions).** Repo > **Actions** > **research-reports** >
**Run workflow** > choose `crypto`, `forex`, `quant-lab` or `all`. When the run finishes, download **reports**
at the bottom of the run page and open the `.html` files. Forex needs `OANDA_API_TOKEN` and `OANDA_ACCOUNT_ID`
under repo Settings > Secrets and variables > Actions.

**Option 2 – a full coding environment in your browser (GitHub Codespaces).** Repo > green **Code** button >
**Codespaces** > **Create codespace on main**. Python and everything else install themselves (`.devcontainer/`),
and the tests run automatically. Type the same commands as below into its terminal. Free personal accounts get a
monthly allowance (stop the codespace when you're done so it doesn't use it up).

**Option 3 – automatic paper trading (GitHub Actions, free).** `.github/workflows/paper-trading.yml` runs the
crypto bot with pretend money every day at 00:15 UTC (and forex on weekdays if OANDA practice secrets are set).
The pretend account is saved after each run on a branch called `paper-state`. See each day's result under
Actions > paper-trading (the run's summary shows the account). Check it any time in a codespace with
`python scripts/account.py --config config/crypto.yaml`. Pause: add a file `KILL` containing `pause` to main.
This workflow can only run in paper mode.

None of these options is for running the live bot with real money: use a small cloud server for that (see "The pipeline").

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt ccxt
cp .env.example .env
pytest                                                 # 35 tests

# Crypto: public data, no keys needed
python scripts/download_data.py --config config/settings.crypto.example.yaml
python run_backtest.py --config config/settings.crypto.example.yaml

# Forex: needs an OANDA practice token in .env
python scripts/download_data.py --config config/settings.forex.example.yaml
python run_backtest.py --config config/settings.forex.example.yaml
```

(No data yet? `python scripts/make_sample_data.py --config <file>` creates FAKE data to check the code runs.)

## Connect a broker (paper first)

**Forex – OANDA Australia:** open a free practice account, go to Manage API Access in the OANDA hub,
generate a token, put `OANDA_API_TOKEN` and `OANDA_ACCOUNT_ID` in `.env`. In your settings set
`broker: oanda`, `mode: paper`, then `python run_bot.py --config <file> --dry-run`.

**Crypto – Kraken (or another CCXT exchange):** paper mode needs no keys: set `broker: crypto`,
`mode: paper` and the bot trades a pretend AUD account at real prices. For live trading create API keys
with **trade permission only, never withdrawal**, and put them in `.env`.

## The pipeline: from a code change to the running server

```
laptop -> pull request -> GitHub checks (tests, hard limits, smoke backtests) -> 2nd person approves
       -> merge to main -> each server's daily update (18:00 Sydney): pull, re-test, or roll back
       -> scheduled runs: forex Tue-Sat 08:30 Sydney, crypto daily 00:15 UTC -> Telegram alerts
```

| Piece | File | What it does |
| --- | --- | --- |
| Checks on every change | `.github/workflows/ci.yml` | Runs the safety tests, the hard-limit check and fake-data smoke runs for forex and crypto |
| Hard ceilings | `config/hard_limits.yaml`, `scripts/check_limits.py` | No settings file may exceed them (e.g. crypto leverage 1.0, forex 5:1); also fails if `.env`, `state/` or `logs/` are tracked by git |
| Server setup | `deploy/setup_server.sh` | One command on a fresh Ubuntu server: Python, bot, personal settings, tests, timers |
| Schedules | `deploy/systemd/*.timer` | Forex Tue–Sat 08:30 Sydney; crypto daily 00:15 UTC; missed runs catch up after a reboot |
| Safe updates | `deploy/update.sh` | Daily at 18:00 Sydney: pulls `main`, re-runs tests and limit check, **rolls back** if anything fails; never during a run |
| Alerts | `bot/notify.py`, `scripts/alert.py` | Telegram message after every run, on errors, halts, failed updates |
| Health check | `deploy/status.sh` | Code version, kill switch, mode, next runs, last results, safety state |
| Live guard | `live_confirmed` setting | Scheduled live runs need `mode: live` **and** `live_confirmed: true` |

GitHub settings to switch on once (repo > Settings > Branches > protect `main`): require a pull request,
require 1 approval, require the `safety-checks` status to pass.

## Run it daily without the server scripts (cron examples, Sydney time)

```
# forex: Tue-Sat 8:30am Sydney (after the New York close)
30 8 * * 2-6  cd /path/to/trading-bot && .venv/bin/python run_bot.py --config config/fx.yaml
# crypto: every day 11:15am Sydney in summer (00:15 UTC)
15 11 * * *   cd /path/to/trading-bot && .venv/bin/python run_bot.py --config config/crypto.yaml
```

## Safety controls

| Control | How |
| --- | --- |
| Paper by default | `mode: paper`; live mode asks you to type YES before each run (unless `--yes`) |
| Kill switch | A file `KILL` containing `pause` (no new orders) or `flatten` (close everything) |
| Leverage cap | `max_gross_exposure`: 3.0 for forex, 1.0 (none) for crypto; shorts count too |
| Daily loss limit | Forex 2%, crypto 5%: no new orders for the rest of the day |
| Max drawdown stop | Forex 15%, crypto 25% below peak: closes everything and halts. Restart = review, then delete `state/<account>.json` |
| Liquidity | Crypto: skips coins below A$1m daily value; trims orders above 1% of it |
| Price sanity | Rejects orders priced far from the last close |
| Keys | Each member uses their own; crypto keys never have withdrawal rights; never commit `.env` |

## Forex and crypto specifics to respect

- **Weekend gaps:** forex closes Friday and can reopen far away on Monday; crypto trades through the weekend.
- **Swap / funding:** holding forex overnight costs (or pays) interest; the backtest charges 1% a year.
- **Exchange risk:** a crypto exchange can fail or freeze withdrawals. Keep only trading money there.
- **Flash crashes:** thin hours (holidays, early Asian session) can produce sudden spikes. Limit
  orders and the price-sanity check help; stop-loss orders can fill far away in a gap.

## Quant lab: MA crossover and Markowitz (research only)

```bash
pip install ccxt yfinance
python scripts/download_market_data.py            # BTC, ETH, SOL (Kraken) + gold, GLD, SPY, TLT (Yahoo)
python scripts/quant_lab.py --ma GC=F BTC-USD --markowitz GC=F BTC-USD ETH-USD SPY TLT \
    --options GC=F BTC-USD --montecarlo GC=F BTC-USD
# open reports/quant_lab.html
```

| Tool | File | What the report shows |
| --- | --- | --- |
| MA crossover | `bot/ma_crossover.py` | Tests 22 fast/slow SMA pairs; picks the best on the first 60% of history and shows how it did on the last 40%; growth chart vs buy and hold; win rate, expectancy, profit factor; in-sample vs out-of-sample heatmaps |
| Markowitz | `bot/portfolio.py` | Correlations, efficient frontier, min-variance and max-Sharpe weights (long only, max 60% per asset), and a walk-forward test re-estimated monthly from the past year only |

| Black-Scholes | `bot/options.py` | Call and put prices at 90/100/110% strikes for 30 and 90 days using the asset's own past-year volatility, with Greeks (delta, gamma, vega, theta); implied volatility solver |
| Monte Carlo pricing | `bot/options.py` | Same options priced by 200,000 simulated paths, with error bars; chart of Monte Carlo converging to Black-Scholes; fan of 5,000 possible one-year price paths |
| Monte Carlo of the strategy | `bot/options.py` | 5,000 possible one-year futures for the MA strategy and buy and hold, rebuilt from their own past returns: median, 5%/95% outcomes, chance of loss, typical and bad-year drawdowns. Use it to set the drawdown stop |

Options: `--cost-bps 20`, `--allow-short`, `--max-weight 0.4`, `--rate 0.04`. No orders are ever placed by the lab.

## Research report: is the strategy any good?

```bash
python scripts/download_data.py --config config/settings.crypto_usd.example.yaml --exchange coinbase
python run_research.py --config config/settings.crypto_usd.example.yaml          # add --quick for a faster run
# open reports/research_<account>.html
```

| Section | What it answers | Code |
| --- | --- | --- |
| 1. Baseline | Strategy vs equal-weight buy and hold; trades, win rate, expectancy, profit factor, losing streak, profit by market, yearly returns | `bot/metrics.py` |
| 2. Parameter sensitivity | Does it still work with nearby settings, in-sample and out-of-sample? | `research.parameter_grid` |
| 3. Is the Sharpe real? | Probabilistic and deflated Sharpe ratio (allows for how many settings you tried) | `metrics.deflated_sharpe` |
| 4. Walk-forward | Would re-tuning every 3 months on the past 2 years have helped? | `research.walk_forward_select` |
| 5. Cost stress | Still profitable at 2x and 3x costs? | `research.cost_stress` |
| 6. Regimes | Regime filter on vs off; results in calm vs stormy and rising vs falling markets | `strategy.stormy`, `research.regime_split` |
| 7. Monte Carlo | Range of next-year outcomes and a suggested drawdown stop | `research.monte_carlo` |
| 8. Trade management | Same entries with fixed targets, small targets, half at 1R + break-even, trailing stops | `bot/trade_mgmt.py` |

Every run is added to `research/trial_log.csv`, so the team can see how many ideas have been tested.
`run_backtest.py` now also prints trade statistics and the buy-and-hold comparison.

**Regime filter (optional):** `strategy.regime_filter: true` halves a market's size when its recent volatility is in the
top 20% of its past year. It is off by default; turn it on only if section 6 shows it helps.

**Crypto history:** Kraken only provides about 2 years of daily candles. For research, use the USD-pair settings with
`--exchange coinbase`, which has much longer history.

See **FUNCTIONS.md** for every function in the project (regenerate with `python scripts/list_functions.py`).

## Team rules

1. All changes go through a pull request reviewed by a second member.
2. `pytest` must pass before any change goes live.
3. Log every strategy variation you backtest (overfitting is the biggest trap).
4. Paper trade at least 1–3 months and compare to the backtest before real money.
5. Each member decides their own size and runs their own account and keys.
