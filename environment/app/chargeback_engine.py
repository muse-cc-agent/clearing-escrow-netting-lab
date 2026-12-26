# SPDX-License-Identifier: MIT
"""M3: Dispute chargeback waterfall clawbacks and carry-forward offset (baseline skeleton)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from app.models import ChargebackResult

__all__ = [
    "ChargebackResult",
    "offset_clawback_receivable",
    "process_chargeback",
]


def process_chargeback(
    session: Session,
    *,
    dispute_id: str,
    order_id: str,
    principal_minor: Decimal | int | str,
    dispute_fee_minor: Decimal | int | str = Decimal("0"),
    reason_code: str = "FRAUD",
    opened_at: datetime | str,
) -> ChargebackResult:
    """Process a buyer dispute chargeback with deterministic waterfall recovery and idempotency."""
    raise NotImplementedError("M3 chargeback clawback engine is not implemented")


def offset_clawback_receivable(
    session: Session,
    *,
    merchant_id: str,
    currency: str,
    as_of: datetime | str,
    trigger_ref: str,
) -> Decimal:
    """Sweep open CLAWBACK_RECEIVABLE against positive MERCHANT_PAYABLE."""
    raise NotImplementedError("M3 clawback receivable carry-forward offset is not implemented")
