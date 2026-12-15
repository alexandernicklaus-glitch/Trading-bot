"""Interactive Brokers adapter (ASX, US and global markets).

Requires: pip install ib_async
TWS or IB Gateway must be running and logged in (use your PAPER login first),
with API connections enabled (Settings > API > Enable ActiveX and Socket Clients).

Symbols: plain 'SPY' = US stock/ETF in USD. For ASX use 'ASX:VAS' (AUD).
"""
from __future__ import annotations

import pandas as pd

from ..config import env
from .base import Broker


class IBKRBroker(Broker):
    """Interactive Brokers adapter (needs TWS or IB Gateway running)."""
    def __init__(self, mode: str):
        from ib_async import IB

        self.ib = IB()
        port = int(env("IBKR_PORT", "7497"))
        if mode == "paper" and port in (7496, 4001):
            raise RuntimeError("mode is paper but IBKR_PORT points to a LIVE port")
        self.ib.connect(env("IBKR_HOST", "127.0.0.1"), port, clientId=int(env("IBKR_CLIENT_ID", "1")))

    def _contract(self, symbol: str):
        from ib_async import Stock

        if symbol.startswith("ASX:"):
            c = Stock(symbol[4:], "ASX", "AUD")
        else:
            c = Stock(symbol, "SMART", "USD")
        self.ib.qualifyContracts(c)
        return c

    def equity(self) -> float:
        for v in self.ib.accountSummary():
            if v.tag == "NetLiquidation":
                return float(v.value)
        raise RuntimeError("NetLiquidation not found")

    def positions(self) -> dict[str, int]:
        out = {}
        for p in self.ib.positions():
            sym = p.contract.symbol
            if p.contract.exchange == "ASX" or p.contract.primaryExchange == "ASX":
                sym = f"ASX:{sym}"
            out[sym] = int(p.position)
        return out

    def daily_bars(self, symbol: str, days: int) -> pd.DataFrame:
        years = max(1, int(days / 250) + 1)
        bars = self.ib.reqHistoricalData(
            self._contract(symbol), endDateTime="", durationStr=f"{years} Y",
            barSizeSetting="1 day", whatToShow="TRADES", useRTH=True)
        df = pd.DataFrame([{"date": b.date, "open": b.open, "high": b.high, "low": b.low,
                            "close": b.close, "volume": b.volume} for b in bars])
        df["date"] = pd.to_datetime(df["date"])
        return df.set_index("date").astype(float).iloc[-days:]

    def submit_order(self, symbol: str, qty: int, limit_price: float | None = None) -> str:
        from ib_async import LimitOrder, MarketOrder

        action = "BUY" if qty > 0 else "SELL"
        order = LimitOrder(action, abs(qty), round(limit_price, 2)) if limit_price else MarketOrder(action, abs(qty))
        trade = self.ib.placeOrder(self._contract(symbol), order)
        return str(trade.order.orderId)

    def cancel_all(self) -> None:
        self.ib.reqGlobalCancel()
