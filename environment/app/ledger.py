# SPDX-License-Identifier: MIT
"""Double-entry ledger posting and trial-balance invariants."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.clock import parse_utc
from app.money import CURRENCIES, ZERO, ValidationError, to_minor_decimal, validate_currency

DEBIT_NORMAL_ACCOUNTS: frozenset[str] = frozenset(
    {
        "CLEARING_CASH",
        "BANK_SETTLEMENT_CASH",
        "CLAWBACK_RECEIVABLE",
    }
)

CREDIT_NORMAL_ACCOUNTS: frozenset[str] = frozenset(
    {
        "ESCROW_LIABILITY",
        "MERCHANT_PAYABLE",
        "PLATFORM_FEE_REVENUE",
        "CHARGEBACK_CLEARING",
        "PAYOUT_IN_TRANSIT",
    }
)

ALL_ACCOUNT_TYPES: frozenset[str] = DEBIT_NORMAL_ACCOUNTS | CREDIT_NORMAL_ACCOUNTS


@dataclass(frozen=True)
class LedgerLeg:
    account_type: str
    currency: str
    direction: str
    amount_minor: Decimal
    merchant_id: str | None = None

    @property
    def account_code(self) -> str:
        return make_account_code(self.account_type, self.currency, self.merchant_id)


def make_account_code(account_type: str, currency: str, merchant_id: str | None = None) -> str:
    if account_type not in ALL_ACCOUNT_TYPES:
        raise ValidationError(f"Unknown account_type: {account_type!r}")
    ccy = validate_currency(currency)
    if merchant_id:
        return f"{account_type}:{merchant_id}:{ccy}"
    return f"{account_type}:{ccy}"


def post_journal(
    session: Session,
    *,
    idempotency_key: str,
    event_type: str,
    currency: str,
    reference_id: str,
    posted_at: datetime | str,
    legs: Sequence[LedgerLeg],
) -> int:
    """Post an atomic, strictly balanced double-entry journal idempotently."""
    ccy = validate_currency(currency)
    ts = parse_utc(posted_at)
    if len(legs) < 2:
        raise ValidationError("A double-entry journal requires at least two legs")

    existing = session.execute(
        text("SELECT journal_id FROM ledger_journals WHERE idempotency_key = :key"),
        {"key": idempotency_key},
    ).scalar_one_or_none()
    if existing is not None:
        return int(existing)

    dr_total = ZERO
    cr_total = ZERO
    normalized_legs: list[tuple[LedgerLeg, Decimal]] = []

    for leg in legs:
        if leg.currency != ccy:
            raise ValidationError(f"Leg currency {leg.currency} does not match journal {ccy}")
        if leg.direction not in ("DR", "CR"):
            raise ValidationError(f"Invalid direction: {leg.direction!r}")
        amt = to_minor_decimal(leg.amount_minor)
        if leg.direction == "DR":
            dr_total += amt
        else:
            cr_total += amt
        normalized_legs.append((leg, amt))

    if dr_total != cr_total:
        raise ValidationError(
            f"Unbalanced journal {idempotency_key}: DR={dr_total} != CR={cr_total}"
        )

    journal_id = int(
        session.execute(
            text(
                """
                INSERT INTO ledger_journals (
                    idempotency_key, event_type, currency, reference_id, posted_at
                )
                VALUES (:key, :event_type, :currency, :reference_id, :posted_at)
                RETURNING journal_id
                """
            ),
            {
                "key": idempotency_key,
                "event_type": event_type,
                "currency": ccy,
                "reference_id": reference_id,
                "posted_at": ts,
            },
        ).scalar_one()
    )

    session.execute(
        text(
            """
            INSERT INTO ledger_entries (
                journal_id, account_code, account_type,
                merchant_id, currency, direction, amount_minor
            ) VALUES (
                :journal_id, :account_code, :account_type,
                :merchant_id, :currency, :direction, :amount_minor
            )
            """
        ),
        [
            {
                "journal_id": journal_id,
                "account_code": leg.account_code,
                "account_type": leg.account_type,
                "merchant_id": leg.merchant_id,
                "currency": ccy,
                "direction": leg.direction,
                "amount_minor": amt,
            }
            for leg, amt in normalized_legs
        ],
    )
    return journal_id


def get_account_balance(
    session: Session,
    account_type: str,
    currency: str,
    merchant_id: str | None = None,
) -> Decimal:
    """Return signed natural balance for an account in exact Decimal minor units."""
    code = make_account_code(account_type, currency, merchant_id)
    row = session.execute(
        text(
            """
            SELECT
                COALESCE(SUM(CASE WHEN direction = 'DR' THEN amount_minor ELSE 0 END), 0) AS dr_sum,
                COALESCE(SUM(CASE WHEN direction = 'CR' THEN amount_minor ELSE 0 END), 0) AS cr_sum
            FROM ledger_entries
            WHERE account_code = :code
            """
        ),
        {"code": code},
    ).mappings().one()
    dr_sum = Decimal(row["dr_sum"])
    cr_sum = Decimal(row["cr_sum"])
    if account_type in DEBIT_NORMAL_ACCOUNTS:
        return dr_sum - cr_sum
    return cr_sum - dr_sum


def compute_trial_balance(session: Session) -> dict[str, Decimal]:
    """Return DR - CR drift per currency; must be Decimal('0') for all currencies."""
    rows = session.execute(
        text(
            """
            SELECT
                currency,
                COALESCE(
                    SUM(CASE WHEN direction = 'DR' THEN amount_minor ELSE -amount_minor END),
                    0
                ) AS net_drift
            FROM ledger_entries
            GROUP BY currency
            """
        )
    ).mappings().all()
    result: dict[str, Decimal] = {ccy: ZERO for ccy in CURRENCIES}
    for row in rows:
        result[str(row["currency"]).strip()] = Decimal(row["net_drift"])
    return result


def get_all_account_balances(session: Session) -> dict[str, Decimal]:
    """Return natural balance snapshot for every active account_code."""
    rows = session.execute(
        text(
            """
            SELECT
                account_code,
                account_type,
                COALESCE(SUM(CASE WHEN direction = 'DR' THEN amount_minor ELSE 0 END), 0) AS dr_sum,
                COALESCE(SUM(CASE WHEN direction = 'CR' THEN amount_minor ELSE 0 END), 0) AS cr_sum
            FROM ledger_entries
            GROUP BY account_code, account_type
            ORDER BY account_code
            """
        )
    ).mappings().all()
    snapshot: dict[str, Decimal] = {}
    for row in rows:
        dr_sum = Decimal(row["dr_sum"])
        cr_sum = Decimal(row["cr_sum"])
        if row["account_type"] in DEBIT_NORMAL_ACCOUNTS:
            snapshot[row["account_code"]] = dr_sum - cr_sum
        else:
            snapshot[row["account_code"]] = cr_sum - dr_sum
    return snapshot
