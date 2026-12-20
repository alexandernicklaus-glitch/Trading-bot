# What's in this project

Everything built so far, in one place. Each version below is included in full.

| Version | Added |
| --- | --- |
| 1. Starter framework | Settings, strategy, liquidity filter, risk manager, kill switch, backtest, sim/Alpaca/IBKR brokers, safety tests |
| 2. Forex and crypto | OANDA (forex) and Kraken via CCXT (crypto) brokers, long/short forex, AUD currency conversion, swap costs, separate forex and crypto settings |
| 3. Pipeline | GitHub checks, hard limits, one-command server setup, scheduled runs, safe updates with rollback, Telegram alerts, status script, live-mode second switch |
| 4. Quant lab | MA crossover backtest with in-sample vs out-of-sample test, Markowitz portfolio optimiser with walk-forward test, HTML report |
| 5. Options and Monte Carlo | Black-Scholes prices and Greeks, implied volatility, Monte Carlo option pricing, Monte Carlo of strategy outcomes and drawdowns |

| 6. Research toolkit | Full research report (8 sections), trade statistics, deflated Sharpe, walk-forward, cost stress, regime filter, trade management (partial take-profit, break-even, trailing), trial log, FUNCTIONS.md |
| 9. Three-market bot | BTC, HYPE and gold: spot (Kraken, PAXG) and perps (Hyperliquid, xyz:GOLD) settings, per-market settings, BTC+HYPE group cap, event windows, perps broker with protective stops, research data download, daily paper trading of both |
| 8. Automatic paper trading | Free daily paper trading in GitHub Actions, saved account between runs, account summary command |
| 7. GitHub | One-click research reports in GitHub Actions, browser coding environment (Codespaces), longer crypto history |

Start with README.md. Run `pytest` to check everything works (35 tests).
