from __future__ import annotations

from .base import Broker


def make_broker(cfg: dict, universe=None) -> Broker:
    name = cfg["broker"]
    if name == "sim":
        from .sim import SimBroker
        return SimBroker(universe or {}, cash=cfg["backtest"]["start_cash"], cost_bps=cfg["backtest"]["cost_bps"])
    if name == "oanda":
        from .oanda_broker import OandaBroker
        return OandaBroker(cfg["mode"])
    if name == "crypto":
        from .ccxt_broker import CCXTBroker
        return CCXTBroker(cfg["mode"], quote=cfg.get("quote_currency", "AUD"), account=cfg["account_name"],
                          start_cash=cfg["backtest"]["start_cash"], cost_bps=cfg["backtest"]["cost_bps"])
    if name == "perps":
        from .perps_broker import PerpsBroker
        return PerpsBroker(cfg["mode"], cfg["symbols"], account=cfg["account_name"],
                           start_cash=cfg["backtest"]["start_cash"], cost_bps=cfg["backtest"]["cost_bps"],
                           settle=cfg.get("account_currency", "USDC"),
                           max_leverage=cfg["risk"].get("max_leverage_per_market", 2.0))
    if name == "ibkr":
        from .ibkr_broker import IBKRBroker
        return IBKRBroker(cfg["mode"])
    if name == "alpaca":
        from .alpaca_broker import AlpacaBroker
        return AlpacaBroker(cfg["mode"])
    raise ValueError(f"unknown broker: {name}")
