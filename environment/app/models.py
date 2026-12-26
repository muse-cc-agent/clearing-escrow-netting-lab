# SPDX-License-Identifier: MIT
"""Shared immutable domain data models for the clearing engine."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal


@dataclass(frozen=True)
class ScheduledTranche:
    tranche_seq: int
    release_at: datetime
    scheduled_minor: Decimal


@dataclass(frozen=True)
class OrderCaptureResult:
    order_id: str
    merchant_id: str
    currency: str
    gross_minor: Decimal
    order_type: str
    tranche_count: int
    journal_id: int
    replayed: bool


@dataclass(frozen=True)
class CommissionTier:
    tier_code: str
    min_volume_minor: Decimal
    max_volume_minor: Decimal | None
    rate_bps: Decimal


@dataclass(frozen=True)
class TierSlice:
    tier_code: str
    slice_minor: Decimal
    rate_bps: Decimal
    fee_minor: Decimal


@dataclass(frozen=True)
class ReleaseNettingResult:
    tranche_id: str
    order_id: str
    merchant_id: str
    currency: str
    month_key: str
    released_minor: Decimal
    fee_minor: Decimal
    net_minor: Decimal
    slices: tuple[TierSlice, ...]
    journal_id: int | None
    replayed: bool


@dataclass(frozen=True)
class ChargebackResult:
    dispute_id: str
    order_id: str
    merchant_id: str
    currency: str
    principal_minor: Decimal
    dispute_fee_minor: Decimal
    recovered_order_escrow_minor: Decimal
    recovered_merchant_escrow_minor: Decimal
    recovered_payable_minor: Decimal
    deficit_minor: Decimal
    journal_id: int
    replayed: bool


@dataclass(frozen=True)
class PayoutInstructionResult:
    payout_ref: str
    batch_key: str
    merchant_id: str
    currency: str
    amount_minor: Decimal
    clawback_offset_minor: Decimal
    status: str
    disburse_journal_id: int


@dataclass(frozen=True)
class BankSettlementLine:
    bank_line_id: str
    entry_type: str
    reference_id: str
    currency: str
    amount_minor: Decimal
    value_date: date


@dataclass(frozen=True)
class ReconSummary:
    file_id: str
    content_sha256: str
    line_count: int
    matched_count: int
    duplicate_count: int
    exception_count: int
    replayed: bool
