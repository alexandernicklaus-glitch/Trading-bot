"""Built-in simulated broker: no account needed. Used for dry runs and tests."""
from __future__ import annotations

import pandas as pd

from .base import Broker


class SimBroker(Broker):
    """Built-in simulated broker using local data; no account needed."""
    def __init__(self, universe: dict[str, pd.DataFrame], cash: float = 100_000, cost_bps: float = 5):
        self.universe = universe
        self.cash = cash
        self.pos: dict[str, float] = {}
        self.cost = cost_bps / 10_000
        self.log: list[dict] = []

    def _last(self, symbol: str) -> float:
        return float(self.universe[symbol]["close"].iloc[-1])

    def equity(self) -> float:
        return self.cash + sum(q * self._last(s) for s, q in self.pos.items())

    def positions(self) -> dict[str, float]:
        return {s: q for s, q in self.pos.items() if q != 0}

    def daily_bars(self, symbol: str, days: int) -> pd.DataFrame:
        return self.universe[symbol].iloc[-days:]

    def submit_order(self, symbol: str, qty: float, limit_price: float | None = None) -> str:
        px = self._last(symbol)
        fill = px * (1 + self.cost) if qty > 0 else px * (1 - self.cost)
        self.cash -= qty * fill
        self.pos[symbol] = self.pos.get(symbol, 0) + qty
        self.log.append({"symbol": symbol, "qty": qty, "price": fill})
        return f"sim-{len(self.log)}"
