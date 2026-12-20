"""Risk manager: has veto power over every order.

Checks, in order:
  1. Kill switch file  -> no new orders (or flatten everything).
  2. Max drawdown stop -> close everything; bot halts until a human resets it.
  3. Daily loss limit  -> no new orders for the rest of the day.
  4. Position limits   -> cap each position and total (gross) exposure = leverage cap.
  5. Order checks      -> price sanity, liquidity cap, max orders per run.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .config import ROOT

KILL_FILE = ROOT / "KILL"
STATE_DIR = ROOT / "state"


@dataclass
class Order:
    """One order: market, signed quantity and the reference price used for checks."""
    symbol: str
    qty: float        # positive = buy, negative = sell (units, coins or shares)
    ref_price: float  # last price, used for sanity checks

    @property
    def value(self) -> float:
        """Order size in the quote currency (quantity x price)."""
        return self.qty * self.ref_price


def round_qty(qty: float, step: float) -> float:
    """Round toward zero to the broker's minimum step (1 unit of FX, 0.0001 BTC...)."""
    n = math.floor(abs(qty) / step + 1e-9) * step
    return round(math.copysign(n, qty), 10) if n else 0.0


def kill_switch_status() -> str:
    """'' = off, 'pause' = no new orders, 'flatten' = close all positions."""
    if not KILL_FILE.exists():
        return ""
    text = KILL_FILE.read_text().strip().lower()
    return "flatten" if "flatten" in text else "pause"


class RiskManager:
    """Holds the limits and the safety record (peak equity, today's start) for one account."""
    def __init__(self, cfg: dict, account: str, persist: bool = True):
        self.p = cfg["risk"]
        self.step = cfg.get("qty_step", 1)
        self.account = account
        self.persist = persist
        self.state_path = STATE_DIR / f"{account}.json"
        self.state = self._load()

    # ---------- state (peak equity, start-of-day equity) ----------
    def _load(self) -> dict:
        if self.persist and self.state_path.exists():
            return json.loads(self.state_path.read_text())
        return {"peak_equity": None, "day": None, "day_start_equity": None, "halted": False}

    def _save(self):
        if self.persist:
            STATE_DIR.mkdir(exist_ok=True)
            self.state_path.write_text(json.dumps(self.state, indent=2))

    def update_equity(self, equity: float, today: date):
        """Record today's equity; sets the halt flag if the drawdown stop is reached."""
        s = self.state
        if s["peak_equity"] is None or equity > s["peak_equity"]:
            s["peak_equity"] = equity
        if s["day"] != str(today):
            s["day"] = str(today)
            s["day_start_equity"] = equity
        if 1 - equity / s["peak_equity"] >= self.p["max_drawdown_stop_pct"]:
            s["halted"] = True
        self._save()

    # ---------- account-level gates ----------
    def can_trade(self, equity: float) -> tuple[bool, str]:
        """Account-level gate: kill switch, drawdown halt, daily loss limit."""
        ks = kill_switch_status()
        if ks:
            return False, f"kill switch: {ks}"
        if self.state.get("halted"):
            return False, "max drawdown stop hit: human review required (reset state file)"
        start = self.state.get("day_start_equity")
        if start and (1 - equity / start) >= self.p["daily_loss_limit_pct"]:
            return False, "daily loss limit hit"
        return True, "ok"

    # ---------- weight limits ----------
    def limit_weights(self, raw: dict[str, float]) -> dict[str, float]:
        """Cap each position, each group of related markets, and total exposure (leverage)."""
        caps = self.p.get("position_caps") or {}
        w = {}
        for s, x in raw.items():
            cap = caps.get(s, self.p["max_position_pct"])
            w[s] = max(-cap, min(x, cap))
        # Groups of markets that move together (e.g. BTC and HYPE) share one cap.
        for name, g in (self.p.get("groups") or {}).items():
            members = [s for s in g["symbols"] if s in w]
            g_gross = sum(abs(w[s]) for s in members)
            if g_gross > g["max_gross"] > 0:
                for s in members:
                    w[s] *= g["max_gross"] / g_gross
        gross = sum(abs(x) for x in w.values())
        max_gross = self.p["max_gross_exposure"]   # 1.0 = no leverage, 2.0 = 2:1
        if gross > max_gross:
            w = {s: x * max_gross / gross for s, x in w.items()}
        return w

    # ---------- order checks ----------
    def check_orders(self, orders: list[Order], last_prices: dict[str, float],
                     max_values: dict[str, float]) -> tuple[list[Order], list[str]]:
        """Order-level checks: valid price, price sanity, liquidity cap, max orders."""
        ok, rejected = [], []
        for o in orders:
            last = last_prices.get(o.symbol)
            if last is None or last <= 0:
                rejected.append(f"{o.symbol}: no valid last price")
                continue
            if abs(o.ref_price / last - 1) > self.p["price_sanity_pct"]:
                rejected.append(f"{o.symbol}: price far from last close")
                continue
            cap = max_values.get(o.symbol, 0)
            if cap > 0 and abs(o.value) > cap:
                qty = round_qty(math.copysign(cap / o.ref_price, o.qty), self.step)
                rejected.append(f"{o.symbol}: trimmed to liquidity cap ({o.qty} -> {qty})")
                o = Order(o.symbol, qty, o.ref_price)
            if o.qty != 0:
                ok.append(o)
        if len(ok) > self.p["max_orders_per_run"]:
            rejected.append(f"too many orders ({len(ok)}); keeping first {self.p['max_orders_per_run']}")
            ok = ok[: self.p["max_orders_per_run"]]
        return ok, rejected
