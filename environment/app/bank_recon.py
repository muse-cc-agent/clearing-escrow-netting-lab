# SPDX-License-Identifier: MIT
"""M4: Idempotent 1-to-1 bank settlement reconciliation (baseline skeleton)."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy.orm import Session

from app.models import BankSettlementLine, PayoutInstructionResult, ReconSummary
from app.payout_batch import create_payout_batch

__all__ = [
    "PayoutInstructionResult",
    "ReconSummary",
    "compute_bank_file_sha256",
    "create_payout_batch",
    "reconcile_bank_file",
]


def compute_bank_file_sha256(lines: Sequence[BankSettlementLine]) -> str:
    """Compute canonical SHA-256 over normalized bank settlement lines."""
    ordered = sorted(lines, key=lambda ln: (ln.bank_line_id, ln.entry_type, ln.reference_id))
    canonical = "\n".join(
        f"{ln.bank_line_id}|{ln.entry_type}|{ln.reference_id}|{ln.currency}"
        f"|{ln.amount_minor}|{ln.value_date.isoformat()}"
        for ln in ordered
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def reconcile_bank_file(
    session: Session,
    *,
    file_id: str,
    lines: Sequence[BankSettlementLine],
    imported_at: datetime | str,
) -> ReconSummary:
    """Idempotently reconcile bank settlement lines 1-to-1 against clearing ledger rows."""
    raise NotImplementedError("M4 reconcile_bank_file is not implemented")
