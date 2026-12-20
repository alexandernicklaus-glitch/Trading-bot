"""Currency conversion so positions are sized in the ACCOUNT currency (e.g. AUD).

Symbols: forex 'EUR_USD' (base EUR, quote USD), crypto 'BTC/AUD' (base BTC, quote AUD).
The value of one unit of a symbol in account currency = price x (quote -> account rate).
Rates come from the other pairs in the universe (e.g. AUD_USD), via USD if needed.
If `account_currency` is not set in settings, prices are assumed to be in account currency.
"""
from __future__ import annotations

import math


def split(symbol: str) -> tuple[str, str]:
    """Split a symbol into base and quote currency (EUR_USD -> EUR, USD)."""
    for sep in ("/", "_"):
        if sep in symbol:
            base, quote = symbol.split(sep, 1)
            return base, quote.split(":")[0]      # perps: "BTC/USDC:USDC" -> quote USDC
    return symbol, ""


def ccy_to_account(ccy: str, closes: dict[str, float], acct: str | None) -> float:
    """How many account-currency units one unit of `ccy` is worth. NaN if unknown."""
    if not acct or not ccy or ccy == acct:
        return 1.0
    for sep in ("_", "/"):
        if f"{ccy}{sep}{acct}" in closes:
            return closes[f"{ccy}{sep}{acct}"]
        if f"{acct}{sep}{ccy}" in closes:
            return 1.0 / closes[f"{acct}{sep}{ccy}"]
    if "USD" not in (ccy, acct):
        to_usd = ccy_to_account(ccy, closes, "USD")
        usd_to_acct = ccy_to_account("USD", closes, acct)
        return to_usd * usd_to_acct
    return math.nan


def quote_rate(symbol: str, closes: dict[str, float], acct: str | None) -> float:
    """Value of one unit of the symbol's quote currency in the account currency."""
    return ccy_to_account(split(symbol)[1], closes, acct)


def unit_value(symbol: str, closes: dict[str, float], acct: str | None) -> float:
    """Account-currency value of 1 unit (1 EUR of EUR_USD, 1 BTC of BTC/AUD)."""
    return closes[symbol] * quote_rate(symbol, closes, acct)
