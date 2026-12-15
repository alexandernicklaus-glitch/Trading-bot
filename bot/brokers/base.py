"""Common broker interface. Every broker adapter implements these methods."""
from __future__ import annotations

from abc import ABC, abstractmethod

import pandas as pd


class Broker(ABC):
    """The interface every broker adapter must provide."""

    @abstractmethod
    def equity(self) -> float:
        """Account value in the account's currency."""

    @abstractmethod
    def positions(self) -> dict[str, float]:
        """Symbol -> quantity (units, coins or shares). Negative = short."""

    @abstractmethod
    def daily_bars(self, symbol: str, days: int) -> pd.DataFrame:
        """DataFrame indexed by date with open, high, low, close, volume."""

    @abstractmethod
    def submit_order(self, symbol: str, qty: float, limit_price: float | None = None) -> str:
        """Positive qty = buy, negative = sell. Returns an order id."""

    def cancel_all(self) -> None:
        """Cancel all open orders (optional)."""
        pass
