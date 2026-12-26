# SPDX-License-Identifier: MIT
"""M4: Clawback-offsetting payout batch disbursement (baseline skeleton)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from app.models import PayoutInstructionResult

__all__ = ["PayoutInstructionResult", "create_payout_batch"]


def create_payout_batch(
    session: Session,
    *,
    currency: str,
    batch_key: str,
    as_of: datetime | str,
) -> list[PayoutInstructionResult]:
    """Offset clawbacks and disburse positive MERCHANT_PAYABLE balances into payout instructions."""
    raise NotImplementedError("M4 create_payout_batch is not implemented")
