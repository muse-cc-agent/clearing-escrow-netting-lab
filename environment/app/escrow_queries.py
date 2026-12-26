# SPDX-License-Identifier: MIT
"""Read-only and status-sync queries for escrow orders and tranches."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.clock import parse_utc
from app.money import validate_currency


def verify_order_escrow_conservation(session: Session, order_id: str | None = None) -> bool:
    """Verify sum(scheduled_minor) == gross_minor and tranche conservation for order(s)."""
    bad_orders = int(
        session.execute(
            text(
                """
                SELECT COUNT(*)
                FROM orders o
                LEFT JOIN (
                    SELECT order_id, COALESCE(SUM(scheduled_minor), 0) AS total_scheduled
                    FROM escrow_tranches
                    GROUP BY order_id
                ) t ON t.order_id = o.order_id
                WHERE (CAST(:order_id AS TEXT) IS NULL OR o.order_id = :order_id)
                  AND COALESCE(t.total_scheduled, 0) <> o.gross_minor
                """
            ),
            {"order_id": order_id},
        ).scalar_one()
    )
    bad_tranches = int(
        session.execute(
            text(
                """
                SELECT COUNT(*)
                FROM escrow_tranches
                WHERE (CAST(:order_id AS TEXT) IS NULL OR order_id = :order_id)
                  AND released_minor + clawed_back_minor + available_minor <> scheduled_minor
                """
            ),
            {"order_id": order_id},
        ).scalar_one()
    )
    return bad_orders == 0 and bad_tranches == 0


def get_order_escrow_summary(session: Session, order_id: str) -> dict[str, object] | None:
    """Return order metadata and ordered tranche list for API/audit inspection."""
    order = session.execute(
        text(
            """
            SELECT order_id, merchant_id, currency, gross_minor, order_type, captured_at, status
            FROM orders
            WHERE order_id = :order_id
            """
        ),
        {"order_id": order_id},
    ).mappings().one_or_none()
    if order is None:
        return None
    tranches = session.execute(
        text(
            """
            SELECT tranche_id, tranche_seq, release_at, scheduled_minor,
                   released_minor, clawed_back_minor, available_minor, status, released_at
            FROM escrow_tranches
            WHERE order_id = :order_id
            ORDER BY tranche_seq ASC
            """
        ),
        {"order_id": order_id},
    ).mappings().all()
    return {
        "order_id": order["order_id"],
        "merchant_id": order["merchant_id"],
        "currency": str(order["currency"]).strip(),
        "gross_minor": Decimal(order["gross_minor"]),
        "order_type": order["order_type"],
        "status": order["status"],
        "tranches": [
            {
                "tranche_id": tr["tranche_id"],
                "tranche_seq": int(tr["tranche_seq"]),
                "release_at": tr["release_at"].isoformat(),
                "scheduled_minor": Decimal(tr["scheduled_minor"]),
                "released_minor": Decimal(tr["released_minor"]),
                "clawed_back_minor": Decimal(tr["clawed_back_minor"]),
                "available_minor": Decimal(tr["available_minor"]),
                "status": tr["status"],
            }
            for tr in tranches
        ],
    }


def list_due_tranches(
    session: Session,
    as_of: datetime | str,
    currency: str | None = None,
) -> list[dict[str, object]]:
    """Return HELD tranches due on or before as_of with positive available_minor."""
    cutoff = parse_utc(as_of)
    ccy = validate_currency(currency) if currency else None
    rows = session.execute(
        text(
            """
            SELECT tranche_id, order_id, merchant_id, currency, release_at, available_minor
            FROM escrow_tranches
            WHERE status = 'HELD'
              AND release_at <= :cutoff
              AND available_minor > 0
              AND (CAST(:ccy AS CHAR(3)) IS NULL OR currency = :ccy)
            ORDER BY release_at ASC, tranche_id ASC
            """
        ),
        {"cutoff": cutoff, "ccy": ccy},
    ).mappings().all()
    return [dict(r) for r in rows]


def refresh_order_release_status(session: Session, order_ids: set[str]) -> None:
    """Batch-refresh release statuses for affected non-disputed orders."""
    if not order_ids:
        return
    session.execute(
        text(
            """
            UPDATE orders o
            SET status = CASE
                WHEN EXISTS (
                    SELECT 1 FROM escrow_tranches t
                    WHERE t.order_id = o.order_id
                      AND t.status = 'HELD'
                      AND t.available_minor > 0
                ) THEN 'PARTIALLY_RELEASED'
                ELSE 'RELEASED'
            END
            WHERE o.order_id = ANY(:order_ids)
              AND o.status <> 'DISPUTED'
            """
        ),
        {"order_ids": sorted(order_ids)},
    )
