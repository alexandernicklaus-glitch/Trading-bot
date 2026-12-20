"""Perpetual-futures adapter via CCXT (default: Hyperliquid), including HIP-3 markets such as gold.

Requires: pip install ccxt

Symbols in settings use CCXT format ("BTC/USDC:USDC", "HYPE/USDC:USDC"). A HIP-3 builder market
can be written as "hip3:xyz:GOLD"; it is looked up on the exchange when the bot starts.

PAPER mode (default): real prices from the exchange, pretend account in state/paper_<account>.json.
Long and short positions are tracked; funding payments are NOT simulated in paper mode (the
backtest charges `financing_pct_per_year` instead).

LIVE mode: needs PERPS_WALLET_ADDRESS and PERPS_PRIVATE_KEY in .env. For Hyperliquid, use an
API wallet (agent wallet) created in the Hyperliquid app: it can trade but cannot withdraw.
Leverage is set per market from `risk.max_leverage_per_market`. Orders that shrink a position
are sent as reduce-only. NOTE: the live paths have not been tested against a real account;
test with a tiny amount first.

Australia: perpetual futures are derivatives. ASIC limits crypto derivative leverage for retail
clients to 2:1, and offshore or on-chain venues give no Australian consumer protection.
"""
from __future__ import annotations

import json
import math

import pandas as pd

from ..config import ROOT, env
from .base import Broker
from .ccxt_broker import DAY_MS


def resolve_symbol(markets: dict, wanted: str) -> str:
    """Turn a settings symbol into the exchange's CCXT symbol. "hip3:xyz:GOLD" finds the
    swap market named xyz:GOLD; anything else must already be a CCXT symbol."""
    if not wanted.startswith("hip3:"):
        if wanted not in markets:
            raise KeyError(f"{wanted} not found on the exchange")
        return wanted
    _, dex, name = wanted.split(":", 2)
    target = f"{dex}:{name}".lower()
    for sym, m in markets.items():
        info = m.get("info") or {}
        candidates = {str(m.get("id", "")).lower(), str(info.get("name", "")).lower(),
                      str(m.get("base", "")).lower(), str(m.get("baseName", "")).lower()}
        if m.get("swap") and (target in candidates or f"{dex}-{name}".lower() in candidates):
            return sym
    near = [s for s, m in markets.items() if name.lower() in s.lower()][:10]
    raise KeyError(f"HIP-3 market {dex}:{name} not found. Similar: {near}")


class PerpsBroker(Broker):
    def __init__(self, mode: str, symbols: list[str], account: str = "perps", start_cash: float = 10_000,
                 cost_bps: float = 5, settle: str = "USDC", max_leverage: float = 2.0):
        import ccxt

        name = env("PERPS_EXCHANGE", "hyperliquid")
        opts: dict = {"enableRateLimit": True}
        dexes = sorted({s.split(":")[1] for s in symbols if s.startswith("hip3:")})
        if name == "hyperliquid" and dexes:
            opts["options"] = {"fetchMarkets": {"hip3": {"dexes": dexes}}}
        self.live = mode == "live"
        if self.live:
            opts["walletAddress"] = env("PERPS_WALLET_ADDRESS")
            opts["privateKey"] = env("PERPS_PRIVATE_KEY")
            opts["apiKey"], opts["secret"] = env("PERPS_API_KEY"), env("PERPS_API_SECRET")
        self.ex = getattr(ccxt, name)(opts)
        self.ex.load_markets()
        self.map = {s: resolve_symbol(self.ex.markets, s) for s in symbols}
        self.settle, self.cost, self.max_leverage = settle, cost_bps / 10_000, max_leverage
        self.ledger_path = ROOT / "state" / f"paper_{account}.json"
        self._lev_set: set[str] = set()
        if not self.live:
            self.ledger = (json.loads(self.ledger_path.read_text()) if self.ledger_path.exists()
                           else {"cash": start_cash, "pos": {}})

    # ---------- prices ----------
    def _price(self, symbol: str) -> float:
        t = self.ex.fetch_ticker(self.map[symbol])
        return float(t.get("last") or t.get("close") or t["info"].get("markPx"))

    def daily_bars(self, symbol: str, days: int) -> pd.DataFrame:
        sym = self.map[symbol]
        now = self.ex.milliseconds()
        since, out = now - (days + 5) * DAY_MS, []
        while since < now - DAY_MS:
            rows = self.ex.fetch_ohlcv(sym, timeframe="1d", since=since, limit=500)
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
        return df.iloc[:-1].iloc[-days:]

    # ---------- account ----------
    def equity(self) -> float:
        if not self.live:
            led = self.ledger
            return led["cash"] + sum(q * self._price(s) for s, q in led["pos"].items() if q)
        bal = self.ex.fetch_balance()
        total = (bal.get("total") or {}).get(self.settle)
        return float(total if total is not None else bal["info"].get("marginSummary", {}).get("accountValue", 0))

    def positions(self) -> dict[str, float]:
        if not self.live:
            return {s: q for s, q in self.ledger["pos"].items() if q}
        back = {v: k for k, v in self.map.items()}
        out = {}
        for p in self.ex.fetch_positions(list(self.map.values())):
            qty = float(p.get("contracts") or 0) * float(p.get("contractSize") or 1)
            if qty and p["symbol"] in back:
                out[back[p["symbol"]]] = qty if p.get("side") == "long" else -qty
        return out

    # ---------- orders ----------
    def submit_order(self, symbol: str, qty: float, limit_price: float | None = None) -> str:
        sym = self.map[symbol]
        side = "buy" if qty > 0 else "sell"
        amount = float(self.ex.amount_to_precision(sym, abs(qty)))
        if not self.live:
            px = self._price(symbol) * (1 + self.cost if qty > 0 else 1 - self.cost)
            signed = amount if qty > 0 else -amount
            self.ledger["cash"] -= signed * px
            self.ledger["pos"][symbol] = round(self.ledger["pos"].get(symbol, 0.0) + signed, 12)
            self._save()
            return f"paper-{symbol}-{side}"
        if sym not in self._lev_set:
            try:
                self.ex.set_leverage(int(max(1, math.floor(self.max_leverage))), sym)
            except Exception as e:  # noqa: BLE001
                print(f"[perps] could not set leverage on {sym}: {e}")
            self._lev_set.add(sym)
        current = self.positions().get(symbol, 0.0)
        reduce_only = current != 0 and (current > 0) != (qty > 0) and abs(qty) <= abs(current) + 1e-12
        price = limit_price or self._price(symbol)
        params = {"reduceOnly": reduce_only}
        o = self.ex.create_order(sym, "limit", side, amount, float(self.ex.price_to_precision(sym, price)), params)
        return str(o["id"])

    def protect(self, symbol: str, qty: float, stop_price: float) -> str:
        """Exchange-side protective stop for an open position (reduce-only), so a crash between
        daily runs is limited. Replaces the previous stop for that market."""
        if not self.live or qty == 0:
            return f"paper-stop-{symbol}@{stop_price:.6g}"
        sym = self.map[symbol]
        for o in self.ex.fetch_open_orders(sym):
            if o.get("reduceOnly") or (o.get("info") or {}).get("reduceOnly"):
                self.ex.cancel_order(o["id"], sym)
        side = "sell" if qty > 0 else "buy"
        amount = float(self.ex.amount_to_precision(sym, abs(qty)))
        px = float(self.ex.price_to_precision(sym, stop_price))
        o = self.ex.create_order(sym, "market", side, amount, px,
                                 {"reduceOnly": True, "stopLossPrice": px})
        return str(o["id"])

    def cancel_all(self) -> None:
        if self.live:
            for sym in self.map.values():
                for o in self.ex.fetch_open_orders(sym):
                    self.ex.cancel_order(o["id"], sym)

    def _save(self):
        self.ledger_path.parent.mkdir(exist_ok=True)
        self.ledger_path.write_text(json.dumps(self.ledger, indent=2))
