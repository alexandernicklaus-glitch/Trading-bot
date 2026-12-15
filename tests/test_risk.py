"""Safety tests: run with `pytest`. These must always pass before going live."""
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bot import risk as risk_mod  # noqa: E402
from bot.config import load_settings  # noqa: E402
from bot.engine import plan_orders  # noqa: E402
from bot.risk import Order, RiskManager, round_qty  # noqa: E402


@pytest.fixture
def fx():
    return load_settings(str(ROOT / "config" / "settings.forex.example.yaml"))


@pytest.fixture
def crypto():
    return load_settings(str(ROOT / "config" / "settings.crypto.example.yaml"))


@pytest.fixture(autouse=True)
def no_kill_file(tmp_path, monkeypatch):
    monkeypatch.setattr(risk_mod, "KILL_FILE", tmp_path / "KILL")
    return tmp_path / "KILL"


def series(n=400, drift=0.001, price=100.0, volume=1_000_000, daily=True):
    rng = np.random.default_rng(0)
    close = price * np.exp(np.cumsum(drift + rng.normal(0, 0.005, n)))
    idx = pd.date_range("2020-01-01", periods=n) if daily else pd.bdate_range("2020-01-01", periods=n)
    return pd.DataFrame({"open": close, "high": close, "low": close, "close": close, "volume": volume}, index=idx)


# ---------- account-level safety ----------
def test_leverage_cap_forex(fx):
    rm = RiskManager(fx, "t", persist=False)
    w = rm.limit_weights({s: 5.0 for s in "ABCDEFG"})
    assert max(abs(x) for x in w.values()) <= fx["risk"]["max_position_pct"] + 1e-9
    assert sum(abs(x) for x in w.values()) <= fx["risk"]["max_gross_exposure"] + 1e-9


def test_shorts_count_toward_leverage(fx):
    rm = RiskManager(fx, "t", persist=False)
    w = rm.limit_weights({"A": 1.0, "B": -1.0, "C": -1.0, "D": 1.0})
    assert sum(abs(x) for x in w.values()) <= fx["risk"]["max_gross_exposure"] + 1e-9


def test_crypto_never_leveraged(crypto):
    rm = RiskManager(crypto, "t", persist=False)
    w = rm.limit_weights({"BTC/AUD": 0.9, "ETH/AUD": 0.9, "SOL/AUD": 0.9, "XRP/AUD": 0.9, "X": 0.9})
    assert sum(w.values()) <= 1.0 + 1e-9


def test_kill_switch_blocks_trading(fx, no_kill_file):
    no_kill_file.write_text("pause")
    ok, reason = RiskManager(fx, "t", persist=False).can_trade(10_000)
    assert not ok and "kill" in reason


def test_daily_loss_limit(fx):
    rm = RiskManager(fx, "t", persist=False)
    rm.update_equity(10_000, date(2026, 1, 5))
    assert not rm.can_trade(9_700)[0]  # -3% today


def test_drawdown_halts(fx):
    rm = RiskManager(fx, "t", persist=False)
    rm.update_equity(10_000, date(2026, 1, 5))
    rm.update_equity(8_000, date(2026, 1, 6))
    ok, reason = rm.can_trade(8_000)
    assert not ok and "drawdown" in reason


# ---------- order-level safety ----------
def test_price_sanity_rejects_bad_price(fx):
    ok, rejected = RiskManager(fx, "t", persist=False).check_orders(
        [Order("EUR_USD", 1000, 1.30)], {"EUR_USD": 1.10}, {})
    assert ok == [] and rejected


def test_crypto_liquidity_cap_trims_order(crypto):
    ok, _ = RiskManager(crypto, "t", persist=False).check_orders(
        [Order("BTC/AUD", 1.0, 100_000.0)], {"BTC/AUD": 100_000.0}, {"BTC/AUD": 10_000})
    assert abs(ok[0].qty - 0.1) < 1e-9


def test_round_qty():
    assert round_qty(1234.9, 1) == 1234
    assert round_qty(-1234.9, 1) == -1234
    assert abs(round_qty(0.123456789, 0.00001) - 0.12345) < 1e-12


# ---------- strategy + engine ----------
def test_forex_downtrend_goes_short(fx):
    rm = RiskManager(fx, "t", persist=False)
    universe = {"EUR_USD": series(drift=-0.001, price=1.2, daily=False),
                "AUD_USD": series(drift=0.0, price=0.65, daily=False)}   # needed to convert USD -> AUD
    orders, _ = plan_orders(universe, {}, 10_000, fx, rm)
    eur = [o for o in orders if o.symbol == "EUR_USD"]
    assert len(eur) == 1 and eur[0].qty < 0


def test_fx_sizing_in_account_currency():
    from bot.fx import unit_value
    closes = {"USD_JPY": 150.0, "AUD_USD": 0.65, "EUR_USD": 1.10}
    # 1 USD of USD_JPY is worth 1/0.65 AUD, not 150
    assert abs(unit_value("USD_JPY", closes, "AUD") - 1 / 0.65) < 1e-9
    assert abs(unit_value("EUR_USD", closes, "AUD") - 1.10 / 0.65) < 1e-9
    assert abs(unit_value("AUD_USD", closes, "AUD") - 1.0) < 1e-9


def test_crypto_downtrend_stays_in_cash(crypto):
    rm = RiskManager(crypto, "t", persist=False)
    universe = {"BTC/AUD": series(drift=-0.002, volume=1_000)}
    orders, _ = plan_orders(universe, {}, 10_000, crypto, rm)
    assert orders == []


def test_illiquid_coin_gets_no_orders(crypto):
    rm = RiskManager(crypto, "t", persist=False)
    universe = {"TINY/AUD": series(volume=10)}  # ~A$1,000 a day
    orders, _ = plan_orders(universe, {}, 10_000, crypto, rm)
    assert orders == []


def test_crypto_uptrend_buys_fraction_and_respects_cap(crypto):
    rm = RiskManager(crypto, "t", persist=False)
    universe = {"BTC/AUD": series(volume=1_000_000)}
    orders, _ = plan_orders(universe, {}, 10_000, crypto, rm)
    assert len(orders) == 1 and orders[0].qty > 0
    assert orders[0].value <= crypto["risk"]["max_position_pct"] * 10_000 + 1


# ---------- pipeline guards ----------
def test_hard_limit_check_catches_loosened_settings(tmp_path):
    import yaml
    sys.path.insert(0, str(ROOT / "scripts"))
    import check_limits
    ceilings = yaml.safe_load((ROOT / "config" / "hard_limits.yaml").read_text())
    cfg = yaml.safe_load((ROOT / "config" / "settings.crypto.example.yaml").read_text())
    ok_file = tmp_path / "ok.yaml"
    ok_file.write_text(yaml.safe_dump(cfg))
    assert check_limits.check_file(ok_file, ceilings) == []
    cfg["risk"]["max_gross_exposure"] = 2.0       # someone tries leverage on crypto
    bad_file = tmp_path / "bad.yaml"
    bad_file.write_text(yaml.safe_dump(cfg))
    assert check_limits.check_file(bad_file, ceilings)


def test_example_settings_within_hard_limits():
    sys.path.insert(0, str(ROOT / "scripts"))
    import check_limits
    assert check_limits.main([]) == 0
