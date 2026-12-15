"""Alpaca adapter (US stocks and ETFs). Requires: pip install alpaca-py

Uses PAPER trading unless settings mode is 'live'.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd

from ..config import env
from .base import Broker


class AlpacaBroker(Broker):
    """Alpaca adapter for US stocks and ETFs."""
    def __init__(self, mode: str):
        from alpaca.data.historical import StockHistoricalDataClient
        from alpaca.trading.client import TradingClient

        key, secret = env("ALPACA_API_KEY"), env("ALPACA_SECRET_KEY")
        if not key or not secret:
            raise RuntimeError("Set ALPACA_API_KEY and ALPACA_SECRET_KEY in .env")
        self.trading = TradingClient(key, secret, paper=(mode != "live"))
        self.data = StockHistoricalDataClient(key, secret)

    def equity(self) -> float:
        return float(self.trading.get_account().equity)

    def positions(self) -> dict[str, int]:
        return {p.symbol: int(float(p.qty)) for p in self.trading.get_all_positions()}

    def daily_bars(self, symbol: str, days: int) -> pd.DataFrame:
        from alpaca.data.requests import StockBarsRequest
        from alpaca.data.timeframe import TimeFrame

        start = datetime.now(timezone.utc) - timedelta(days=int(days * 1.6) + 10)
        req = StockBarsRequest(symbol_or_symbols=symbol, timeframe=TimeFrame.Day, start=start)
        df = self.data.get_stock_bars(req).df
        if isinstance(df.index, pd.MultiIndex):
            df = df.xs(symbol, level="symbol")
        df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
        df.index.name = "date"
        return df[["open", "high", "low", "close", "volume"]].astype(float).iloc[-days:]

    def submit_order(self, symbol: str, qty: int, limit_price: float | None = None) -> str:
        from alpaca.trading.enums import OrderSide, TimeInForce
        from alpaca.trading.requests import LimitOrderRequest, MarketOrderRequest

        side = OrderSide.BUY if qty > 0 else OrderSide.SELL
        if limit_price:
            req = LimitOrderRequest(symbol=symbol, qty=abs(qty), side=side,
                                    time_in_force=TimeInForce.DAY, limit_price=round(limit_price, 2))
        else:
            req = MarketOrderRequest(symbol=symbol, qty=abs(qty), side=side, time_in_force=TimeInForce.DAY)
        return str(self.trading.submit_order(req).id)

    def cancel_all(self) -> None:
        self.trading.cancel_orders()
