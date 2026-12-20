"""Tests for the three-market bot: per-market settings, group caps, event windows, perps."""
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from bot import fx, strategy  # noqa: E402
from bot import risk as risk_mod  # noqa: E402
from bot.brokers.perps_broker import PerpsBroker, resolve_symbol  # noqa: E402
from bot.config import load_settings  # noqa: E402
from bot.engine import plan_orders  # noqa: E402
from bot.risk import RiskManager  # noqa: E402
import check_limits  # noqa: E402


@pytest.fixture
def spot():
    return load_settings(str(ROOT / "config" / "three_spot.example.yaml"))


@pytest.fixture
def perps():
    return load_settings(str(ROOT / "config" / "three_perps.example.yaml"))


@pytest.fixture(autouse=True)
def no_kill_file(tmp_path, monkeypatch):
    monkeypatch.setattr(risk_mod, "KILL_FILE", tmp_path / "KILL")


def up(n=400, drift=0.002, price=100.0, volume=1e6, seed=0):
    rng = np.random.default_rng(seed)
    c = price * np.exp(np.cumsum(drift + rng.normal(0, 0.01, n)))
    return pd.DataFrame({"open": c, "high": c * 1.01, "low": c * 0.99, "close": c, "volume": volume},
                        index=pd.date_range("2025-01-01", periods=n))


def test_per_symbol_settings_override_defaults(spot):
    p = strategy.params_for(spot["strategy"], "PAXG/USD")
    assert p["trend_ma_days"] == 200 and p["momentum_days"] == 252
    assert strategy.params_for(spot["strategy"], "BTC/USD")["trend_ma_days"] == 100


def test_crypto_group_and_hype_caps(spot):
    rm = RiskManager(spot, "t", persist=False)
    w = rm.limit_weights({"BTC/USD": 0.45, "HYPE/USD": 0.45, "PAXG/USD": 0.3})
    assert w["HYPE/USD"] <= 0.25 + 1e-9
    assert w["BTC/USD"] + w["HYPE/USD"] <= 0.60 + 1e-9
    assert sum(w.values()) <= 1.0 + 1e-9


def test_perps_leverage_capped_at_two(perps):
    rm = RiskManager(perps, "t", persist=False)
    w = rm.limit_weights({"BTC/USDC:USDC": 3.0, "HYPE/USDC:USDC": -3.0, "hip3:xyz:GOLD": 3.0})
    assert sum(abs(x) for x in w.values()) <= 2.0 + 1e-9


def test_event_window_blocks_new_positions_but_allows_exits(spot):
    rm = RiskManager(spot, "t", persist=False)
    df = up(volume=1e5)                               # ~US$10m+ a day: liquid enough
    today = str(df.index[-1].date())
    spot["events"] = {"HYPE/USD": [today]}
    orders, rep = plan_orders({"HYPE/USD": df}, {}, 10_000, spot, rm)
    assert orders == [] and any("event window" in r for r in rep["rejected"])
    down = up(drift=-0.003, volume=1e5)               # downtrend while holding: the exit must go through
    orders, _ = plan_orders({"HYPE/USD": down}, {"HYPE/USD": 5.0}, 10_000, spot, rm)
    assert len(orders) == 1 and orders[0].qty == -5.0


def test_perps_symbols_convert_to_account_currency():
    assert fx.split("BTC/USDC:USDC") == ("BTC", "USDC")
    assert fx.unit_value("BTC/USDC:USDC", {"BTC/USDC:USDC": 90_000.0}, "USDC") == 90_000.0


def test_resolve_hip3_gold():
    markets = {"BTC/USDC:USDC": {"id": "BTC", "swap": True, "base": "BTC", "info": {"name": "BTC"}},
               "XYZ-GOLD/USDC:USDC": {"id": "xyz:GOLD", "swap": True, "base": "XYZ-GOLD", "info": {"name": "xyz:GOLD"}}}
    assert resolve_symbol(markets, "hip3:xyz:GOLD") == "XYZ-GOLD/USDC:USDC"
    assert resolve_symbol(markets, "BTC/USDC:USDC") == "BTC/USDC:USDC"
    with pytest.raises(KeyError):
        resolve_symbol(markets, "hip3:xyz:SILVER")


def test_hard_limits_for_three_market_settings(spot, perps, tmp_path):
    ceilings = yaml.safe_load((ROOT / "config" / "hard_limits.yaml").read_text())
    for name in ("three_spot.example.yaml", "three_perps.example.yaml"):
        assert check_limits.check_file(ROOT / "config" / name, ceilings) == []
    perps["risk"]["max_gross_exposure"] = 3.0
    bad = tmp_path / "bad.yaml"
    bad.write_text(yaml.safe_dump(perps))
    assert any("max_gross_exposure" in p for p in check_limits.check_file(bad, ceilings))


class FakeEx:
    def __init__(self, px):
        self.px = px

    def fetch_ticker(self, sym):
        return {"last": self.px[sym]}

    def amount_to_precision(self, sym, a):
        return f"{a:.6f}"


def test_perps_paper_ledger_long_and_short(tmp_path):
    b = object.__new__(PerpsBroker)
    b.live, b.cost, b.map = False, 0.0, {"BTC/USDC:USDC": "BTC/USDC:USDC", "hip3:xyz:GOLD": "XYZ-GOLD/USDC:USDC"}
    b.ex = FakeEx({"BTC/USDC:USDC": 100_000.0, "XYZ-GOLD/USDC:USDC": 4_000.0})
    b.ledger_path, b.ledger = tmp_path / "p.json", {"cash": 10_000.0, "pos": {}}
    b.submit_order("BTC/USDC:USDC", 0.05)              # long 0.05 BTC
    b.submit_order("hip3:xyz:GOLD", -1.0)              # short 1 oz gold
    assert b.positions() == {"BTC/USDC:USDC": 0.05, "hip3:xyz:GOLD": -1.0}
    assert abs(b.equity() - 10_000.0) < 1e-6           # no price change yet
    b.ex.px["XYZ-GOLD/USDC:USDC"] = 3_900.0            # gold falls 100: the short gains 100
    assert abs(b.equity() - 10_100.0) < 1e-6
