# SPDX-License-Identifier: MIT
"""M2: Progressive volume-tier commission netting engine (baseline skeleton)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import CommissionTier, ReleaseNettingResult, TierSlice
from app.money import validate_currency

__all__ = [
    "CommissionTier",
    "ReleaseNettingResult",
    "TierSlice",
    "compute_tiered_commission",
    "load_tiers",
    "net_and_release_tranche",
]


def load_tiers(session: Session, currency: str) -> list[CommissionTier]:
    """Load progressive volume tiers for currency ordered by min_volume_minor ASC."""
    ccy = validate_currency(currency)
    rows = session.execute(
        text(
            """
            SELECT tier_code, min_volume_minor, max_volume_minor, rate_bps
            FROM commission_tiers
            WHERE currency = :ccy
            ORDER BY min_volume_minor ASC
            """
        ),
        {"ccy": ccy},
    ).mappings().all()
    return [
        CommissionTier(
            tier_code=str(r["tier_code"]),
            min_volume_minor=Decimal(r["min_volume_minor"]),
            max_volume_minor=(
                Decimal(r["max_volume_minor"]) if r["max_volume_minor"] is not None else None
            ),
            rate_bps=Decimal(r["rate_bps"]),
        )
        for r in rows
    ]


def compute_tiered_commission(
    mtd_volume_minor: Decimal,
    release_minor: Decimal,
    tiers: Sequence[CommissionTier],
) -> tuple[Decimal, Decimal, list[TierSlice]]:
    """Compute progressive marginal commission across tiers in exact Decimal."""
    raise NotImplementedError("M2 progressive volume-tier commission netting is not implemented")


def net_and_release_tranche(
    session: Session,
    tranche_id: str,
    *,
    released_at: datetime | str,
    tiers: Sequence[CommissionTier] | None = None,
) -> ReleaseNettingResult:
    """Atomically release a due escrow tranche with progressive commission netting."""
    raise NotImplementedError("M2 net_and_release_tranche is not implemented")
