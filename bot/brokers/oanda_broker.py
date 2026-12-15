"""OANDA v20 REST adapter (forex). Uses plain `requests`, no extra SDK.

Practice (demo) account by default; live only when settings mode is 'live'.
Symbols use OANDA format: EUR_USD, AUD_USD, USD_JPY ...
Quantities are in units of the base currency (1 unit steps); negative = short.

NOTE on currency: for simplicity, sizing assumes each pair's price is in the
account currency. With an AUD account and pairs quoted in USD/JPY this is an
approximation; size conservatively, or convert using the quote currency rate.
"""
from __future__ import annotations

import pandas as pd
import requests

from ..config import env
from .base import Broker

HOSTS = {"paper": "https://api-fxpractice.oanda.com", "live": "https://api-fxtrade.oanda.com"}


class OandaBroker(Broker):
    """OANDA v20 forex adapter (practice or live)."""
    def __init__(self, mode: str):
        token, self.account = env("OANDA_API_TOKEN"), env("OANDA_ACCOUNT_ID")
        if not token or not self.account:
            raise RuntimeError("Set OANDA_API_TOKEN and OANDA_ACCOUNT_ID in .env")
        self.base = HOSTS["live" if mode == "live" else "paper"]
        self.s = requests.Session()
        self.s.headers.update({"Authorization": f"Bearer {token}", "Content-Type": "application/json"})

    def _get(self, path: str, **params):
        r = self.s.get(self.base + path, params=params, timeout=30)
        r.raise_for_status()
        return r.json()

    def equity(self) -> float:
        return float(self._get(f"/v3/accounts/{self.account}/summary")["account"]["NAV"])

    def positions(self) -> dict[str, float]:
        out = {}
        for p in self._get(f"/v3/accounts/{self.account}/openPositions")["positions"]:
            units = float(p["long"]["units"]) + float(p["short"]["units"])
            if units:
                out[p["instrument"]] = units
        return out

    def daily_bars(self, symbol: str, days: int) -> pd.DataFrame:
        data = self._get(f"/v3/instruments/{symbol}/candles", granularity="D",
                         count=min(days, 5000), price="M")
        rows = [{"date": c["time"][:10], "open": float(c["mid"]["o"]), "high": float(c["mid"]["h"]),
                 "low": float(c["mid"]["l"]), "close": float(c["mid"]["c"]), "volume": float(c["volume"])}
                for c in data["candles"] if c["complete"]]
        df = pd.DataFrame(rows)
        df["date"] = pd.to_datetime(df["date"])
        return df.set_index("date")

    def submit_order(self, symbol: str, qty: float, limit_price: float | None = None) -> str:
        order = {"instrument": symbol, "units": str(int(qty)), "positionFill": "DEFAULT"}
        if limit_price:
            dp = 3 if "JPY" in symbol else 5
            order.update(type="LIMIT", price=f"{limit_price:.{dp}f}", timeInForce="GTD")
            order["gtdTime"] = (pd.Timestamp.utcnow() + pd.Timedelta(hours=12)).strftime("%Y-%m-%dT%H:%M:%SZ")
        else:
            order.update(type="MARKET", timeInForce="FOK")
        r = self.s.post(f"{self.base}/v3/accounts/{self.account}/orders", json={"order": order}, timeout=30)
        r.raise_for_status()
        tx = r.json()
        return str((tx.get("orderCreateTransaction") or {}).get("id", ""))

    def cancel_all(self) -> None:
        for o in self._get(f"/v3/accounts/{self.account}/pendingOrders")["orders"]:
            self.s.put(f"{self.base}/v3/accounts/{self.account}/orders/{o['id']}/cancel", timeout=30)
