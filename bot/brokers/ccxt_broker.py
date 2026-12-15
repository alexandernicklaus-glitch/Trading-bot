"""Crypto exchange adapter via the CCXT library (spot only, long only).

Requires: pip install ccxt
Default exchange: Kraken (AUSTRAC-registered in Australia). Others: set CRYPTO_EXCHANGE.
Symbols use CCXT format: BTC/AUD, ETH/AUD ...

Most exchanges have no demo account, so in PAPER mode this adapter reads real prices
from the exchange but keeps a pretend account in state/paper_<account>.json
(no API keys needed). Real orders are only sent in mode: live.
Use API keys WITHOUT withdrawal permission.
"""
from __future__ import annotations

import json

import pandas as pd

from ..config import ROOT, env
from .base import Broker

DAY_MS = 86_400_000


class CCXTBroker(Broker):
    """Crypto exchange adapter (Kraken by default) with a pretend paper account."""
    def __init__(self, mode: str, quote: str = "AUD", account: str = "crypto", start_cash: float = 10_000,
                 cost_bps: float = 30):
        import ccxt

        name = env("CRYPTO_EXCHANGE", "kraken")
        keys = {"apiKey": env("CRYPTO_API_KEY"), "secret": env("CRYPTO_API_SECRET")} if mode == "live" else {}
        self.ex = getattr(ccxt, name)({**keys, "enableRateLimit": True})
        self.ex.load_markets()
        self.live = mode == "live"
        self.quote = quote
        self.cost = cost_bps / 10_000
        self.ledger_path = ROOT / "state" / f"paper_{account}.json"
        if not self.live:
            self.ledger = (json.loads(self.ledger_path.read_text()) if self.ledger_path.exists()
                           else {"cash": start_cash, "pos": {}})

    # ---------- helpers ----------
    def _price(self, symbol: str) -> float:
        return float(self.ex.fetch_ticker(symbol)["last"])

    def _save_ledger(self):
        self.ledger_path.parent.mkdir(exist_ok=True)
        self.ledger_path.write_text(json.dumps(self.ledger, indent=2))

    # ---------- interface ----------
    def equity(self) -> float:
        if not self.live:
            return self.ledger["cash"] + sum(q * self._price(s) for s, q in self.ledger["pos"].items())
        bal = self.ex.fetch_balance()["total"]
        total = float(bal.get(self.quote, 0) or 0)
        for coin, amt in bal.items():
            if coin != self.quote and amt and f"{coin}/{self.quote}" in self.ex.markets:
                total += float(amt) * self._price(f"{coin}/{self.quote}")
        return total

    def positions(self) -> dict[str, float]:
        if not self.live:
            return {s: q for s, q in self.ledger["pos"].items() if q}
        bal = self.ex.fetch_balance()["total"]
        return {f"{c}/{self.quote}": float(a) for c, a in bal.items()
                if c != self.quote and a and f"{c}/{self.quote}" in self.ex.markets}

    def daily_bars(self, symbol: str, days: int) -> pd.DataFrame:
        """Daily candles, paging through the exchange's history. Note: Kraken only serves its
        most recent ~720 daily candles; use another exchange (e.g. coinbase) for longer research history."""
        now = self.ex.milliseconds()
        since, out = now - (days + 5) * DAY_MS, []
        while since < now - DAY_MS:
            rows = self.ex.fetch_ohlcv(symbol, timeframe="1d", since=since, limit=300)
            if not rows:
                break
            out += rows
            nxt = rows[-1][0] + DAY_MS
            if nxt <= since:
                break
            since = nxt
        df = pd.DataFrame(out, columns=["ts", "open", "high", "low", "close", "volume"]).drop_duplicates("ts")
        df["date"] = pd.to_datetime(df["ts"], unit="ms").dt.normalize()
        df = df.set_index("date").drop(columns="ts").astype(float).sort_index()
        return df.iloc[:-1].iloc[-days:]  # drop today's unfinished candle

    def submit_order(self, symbol: str, qty: float, limit_price: float | None = None) -> str:
        side = "buy" if qty > 0 else "sell"
        amount = float(self.ex.amount_to_precision(symbol, abs(qty)))
        if not self.live:
            px = self._price(symbol) * (1 + self.cost if qty > 0 else 1 - self.cost)
            signed = amount if qty > 0 else -amount
            self.ledger["cash"] -= signed * px
            self.ledger["pos"][symbol] = self.ledger["pos"].get(symbol, 0) + signed
            self._save_ledger()
            return f"paper-{symbol}-{side}"
        if limit_price:
            o = self.ex.create_order(symbol, "limit", side, amount, float(self.ex.price_to_precision(symbol, limit_price)))
        else:
            o = self.ex.create_order(symbol, "market", side, amount)
        return str(o["id"])

    def cancel_all(self) -> None:
        if self.live:
            for o in self.ex.fetch_open_orders():
                self.ex.cancel_order(o["id"], o["symbol"])
