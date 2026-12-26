# SPDX-License-Identifier: MIT
"""M1: Multi-party escrow schedule construction, capture, and release orchestration."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.clock import parse_utc
from app.escrow_queries import (
    get_order_escrow_summary,
    list_due_tranches,
    verify_order_escrow_conservation,
)
from app.ledger import LedgerLeg, post_journal
from app.models import OrderCaptureResult, ScheduledTranche
from app.money import (
    ZERO,
    ValidationError,
    allocate_schedule_minor,
    to_minor_decimal,
    validate_currency,
)

__all__ = [
    "TRANCHE_PLANS",
    "OrderCaptureResult",
    "ScheduledTranche",
    "build_release_schedule",
    "capture_order",
    "get_order_escrow_summary",
    "list_due_tranches",
    "release_due_tranches",
    "verify_order_escrow_conservation",
]

# Exact Decimal release schedule plans: tuple of (offset_days, percentage_Decimal)
TRANCHE_PLANS: dict[str, tuple[tuple[int, Decimal], ...]] = {
    "STANDARD": ((2, Decimal("100")),),
    "MILESTONE_2": ((2, Decimal("60")), (7, Decimal("40"))),
    "MILESTONE_3": ((2, Decimal("50")), (7, Decimal("30")), (14, Decimal("20"))),
    "HIGH_VALUE_HOLD": ((3, Decimal("75")), (21, Decimal("25"))),
}


def build_release_schedule(
    gross_minor: Decimal | int | str,
    order_type: str,
    captured_at: datetime | str,
) -> list[ScheduledTranche]:
    """Build exact-conservation escrow release tranches in Decimal minor units."""
    if order_type not in TRANCHE_PLANS:
        raise ValidationError(f"Unsupported order_type: {order_type!r}")
    gross = to_minor_decimal(gross_minor)
    ts = parse_utc(captured_at)
    plan = TRANCHE_PLANS[order_type]
    allocations = allocate_schedule_minor(gross, [pct for _, pct in plan])
    if sum(allocations, ZERO) != gross:
        raise ValidationError("Escrow schedule conservation violation")
    return [
        ScheduledTranche(
            tranche_seq=idx + 1,
            release_at=ts + timedelta(days=offset_days),
            scheduled_minor=amount,
        )
        for idx, ((offset_days, _), amount) in enumerate(zip(plan, allocations, strict=True))
    ]


def capture_order(
    session: Session,
    *,
    order_id: str,
    merchant_id: str,
    currency: str,
    gross_minor: Decimal | int | str,
    order_type: str,
    captured_at: datetime | str,
) -> OrderCaptureResult:
    """Idempotently capture an order, persist its escrow schedule, and post double-entry journal."""
    ccy = validate_currency(currency)
    gross = to_minor_decimal(gross_minor)
    ts = parse_utc(captured_at)
    schedule = build_release_schedule(gross, order_type, ts)

    existing = session.execute(
        text(
            """
            SELECT order_id, merchant_id, currency, gross_minor, order_type
            FROM orders WHERE order_id = :order_id
            """
        ),
        {"order_id": order_id},
    ).mappings().one_or_none()

    if existing is not None:
        tranche_count = int(
            session.execute(
                text("SELECT COUNT(*) FROM escrow_tranches WHERE order_id = :order_id"),
                {"order_id": order_id},
            ).scalar_one()
        )
        journal_id = int(
            session.execute(
                text("SELECT journal_id FROM ledger_journals WHERE idempotency_key = :key"),
                {"key": f"CAPTURE:{order_id}"},
            ).scalar_one()
        )
        return OrderCaptureResult(
            order_id=order_id,
            merchant_id=str(existing["merchant_id"]),
            currency=str(existing["currency"]).strip(),
            gross_minor=Decimal(existing["gross_minor"]),
            order_type=str(existing["order_type"]),
            tranche_count=tranche_count,
            journal_id=journal_id,
            replayed=True,
        )

    session.execute(
        text(
            """
            INSERT INTO orders (
                order_id, merchant_id, currency, gross_minor, order_type, captured_at, status
            ) VALUES (
                :order_id, :merchant_id, :currency, :gross_minor, :order_type, :captured_at,
                'CAPTURED'
            )
            """
        ),
        {
            "order_id": order_id,
            "merchant_id": merchant_id,
            "currency": ccy,
            "gross_minor": gross,
            "order_type": order_type,
            "captured_at": ts,
        },
    )

    session.execute(
        text(
            """
            INSERT INTO escrow_tranches (
                tranche_id, order_id, merchant_id, currency, tranche_seq,
                release_at, scheduled_minor, released_minor, clawed_back_minor,
                available_minor, status
            ) VALUES (
                :tranche_id, :order_id, :merchant_id, :currency, :tranche_seq,
                :release_at, :scheduled_minor, 0, 0, :available_minor, 'HELD'
            )
            """
        ),
        [
            {
                "tranche_id": f"{order_id}-T{tr.tranche_seq}",
                "order_id": order_id,
                "merchant_id": merchant_id,
                "currency": ccy,
                "tranche_seq": tr.tranche_seq,
                "release_at": tr.release_at,
                "scheduled_minor": tr.scheduled_minor,
                "available_minor": tr.scheduled_minor,
            }
            for tr in schedule
        ],
    )

    journal_id = post_journal(
        session,
        idempotency_key=f"CAPTURE:{order_id}",
        event_type="CAPTURE",
        currency=ccy,
        reference_id=order_id,
        posted_at=ts,
        legs=(
            LedgerLeg("CLEARING_CASH", ccy, "DR", gross),
            LedgerLeg("ESCROW_LIABILITY", ccy, "CR", gross, merchant_id=merchant_id),
        ),
    )

    return OrderCaptureResult(
        order_id=order_id,
        merchant_id=merchant_id,
        currency=ccy,
        gross_minor=gross,
        order_type=order_type,
        tranche_count=len(schedule),
        journal_id=journal_id,
        replayed=False,
    )


def release_due_tranches(
    session: Session,
    as_of: datetime | str,
    currency: str | None = None,
) -> list[object]:
    """Release all due HELD tranches (M1 baseline: delegates to M2 commission_netter)."""
    from app.commission_netter import net_and_release_tranche

    cutoff = parse_utc(as_of)
    due = list_due_tranches(session, cutoff, currency=currency)
    return [
        net_and_release_tranche(session, str(row["tranche_id"]), released_at=cutoff)
        for row in due
    ]
