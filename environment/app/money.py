# SPDX-License-Identifier: MIT
"""Exact Decimal minor-unit arithmetic and domain exceptions (zero float paths)."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation

ZERO = Decimal("0")
ONE = Decimal("1")
HUNDRED = Decimal("100")
BPS_DENOMINATOR = Decimal("10000")
CURRENCIES: tuple[str, ...] = ("USD", "EUR", "GBP")


class ClearingError(Exception):
    """Base error for clearing engine domain failures."""


class ValidationError(ClearingError):
    """Raised when input monetary values, currencies, or state transitions are invalid."""


class IdempotencyConflictError(ClearingError):
    """Raised when an idempotency key is reused with conflicting payload parameters."""


class ReconConflictError(ClearingError):
    """Raised when a bank reconciliation file_id is replayed with altered content."""


def validate_currency(currency: str) -> str:
    code = currency.strip().upper()
    if code not in CURRENCIES:
        raise ValidationError(f"Unsupported currency: {currency!r}")
    return code


def to_minor_decimal(value: Decimal | int | str, *, allow_zero: bool = False) -> Decimal:
    """Convert value to an integral Decimal minor-unit amount, rejecting floats and bools."""
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError(f"Float/bool values are prohibited in monetary math: {value!r}")
    if isinstance(value, Decimal):
        dec = value
    elif isinstance(value, int):
        dec = Decimal(value)
    elif isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            raise ValidationError("Empty monetary amount string")
        try:
            dec = Decimal(stripped)
        except InvalidOperation as exc:
            raise ValidationError(f"Invalid Decimal monetary value: {value!r}") from exc
    else:
        raise TypeError(f"Unsupported monetary type: {type(value).__name__}")

    if not dec.is_finite():
        raise ValidationError(f"Non-finite monetary value: {dec!r}")
    if dec != dec.to_integral_value():
        raise ValidationError(f"Minor-unit amount must be integral: {dec}")
    integral = dec.quantize(ONE)
    if allow_zero:
        if integral < ZERO:
            raise ValidationError(f"Amount must be non-negative: {integral}")
    elif integral <= ZERO:
        raise ValidationError(f"Amount must be strictly positive: {integral}")
    return integral


def round_half_even_minor(value: Decimal) -> Decimal:
    """Round an exact Decimal to integer minor units using banker's rounding."""
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError("Float values are prohibited in round_half_even_minor")
    return value.quantize(ONE, rounding=ROUND_HALF_EVEN)


def allocate_schedule_minor(
    gross_minor: Decimal,
    percentages: Sequence[Decimal],
) -> list[Decimal]:
    """Allocate gross minor units across percentage tranches with exact remainder conservation."""
    gross = to_minor_decimal(gross_minor)
    if not percentages:
        raise ValidationError("At least one tranche percentage is required")
    if sum(percentages, ZERO) != HUNDRED:
        raise ValidationError(f"Tranche percentages must sum to 100, got {sum(percentages, ZERO)}")

    allocated: list[Decimal] = []
    running = ZERO
    for pct in percentages[:-1]:
        if isinstance(pct, float):
            raise TypeError("Float percentage is prohibited")
        part = round_half_even_minor((gross * pct) / HUNDRED)
        allocated.append(part)
        running += part

    remainder = gross - running
    if remainder <= ZERO:
        raise ValidationError(f"Remainder tranche must be positive, got {remainder}")
    allocated.append(remainder)
    return allocated
