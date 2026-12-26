"""Exact fixed-precision Decimal helpers for monetary amounts (never floats)."""

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Annotated, Any

from pydantic import BeforeValidator

from stayeasy.core.exceptions import BadRequestError

TWO_PLACES = Decimal("0.01")
ZERO_MONEY = Decimal("0.00")
MAX_STORED_MONEY = Decimal("9999999999.99")


def _quantize_input(value: Decimal) -> Decimal:
    try:
        rounded = quantize_money(value)
    except InvalidOperation as exc:
        raise ValueError("Monetary amount exceeds supported precision.") from exc
    if rounded.copy_abs() > MAX_STORED_MONEY:
        raise ValueError("Monetary amount exceeds supported precision.")
    return rounded


def to_money(value: Any) -> Decimal:
    """Convert int/str/Decimal into quantized 2-decimal Decimal; reject floats."""
    if isinstance(value, bool):
        raise ValueError("Boolean is not a valid monetary amount.")
    if isinstance(value, float):
        raise ValueError("Floating-point values are not permitted for money; pass a string.")
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("Invalid monetary amount.") from exc
    if not dec.is_finite():
        raise ValueError("Monetary amount must be finite.")
    return _quantize_input(dec)


def to_exact_money(value: Any) -> Decimal:
    """Parse int/str/Decimal into 2-decimal Decimal rejecting floats and >2 decimal places."""
    if isinstance(value, bool):
        raise ValueError("Boolean is not a valid monetary amount.")
    if isinstance(value, float):
        raise ValueError("Floating-point values are not permitted for money; pass a string.")
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("Invalid monetary amount.") from exc
    if not dec.is_finite():
        raise ValueError("Monetary amount must be finite.")
    exp = dec.as_tuple().exponent
    if isinstance(exp, int) and exp < -2:
        raise ValueError("Monetary amount must have at most 2 decimal places.")
    return _quantize_input(dec)


def quantize_money(value: Decimal) -> Decimal:
    """Quantize an existing Decimal to two decimal places using ROUND_HALF_UP."""
    return value.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def stored_money(value: Decimal) -> Decimal:
    """Quantize a computed amount before assignment to a NUMERIC(12, 2) column."""
    try:
        return _quantize_input(value)
    except ValueError as exc:
        raise BadRequestError(str(exc), code="money_out_of_range") from exc


MoneyDecimal = Annotated[Decimal, BeforeValidator(to_money)]
ExactMoneyDecimal = Annotated[Decimal, BeforeValidator(to_exact_money)]
