# SPDX-License-Identifier: MIT
"""Declarative catalog of 24 domain mutants spanning M1-M4 clearing modules."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MutantSpec:
    mutant_id: str
    module: str
    rel_path: str
    description: str
    old_snippet: str
    new_snippet: str
    pytest_expr: str


MUTANTS: tuple[MutantSpec, ...] = (
    # --- M1: Escrow book & Decimal money conservation (6 mutants) ---
    MutantSpec(
        mutant_id="M1_01_float_schedule_alloc",
        module="M1_escrow",
        rel_path="app/money.py",
        description="Replace exact Decimal tranche split with float multiplication",
        old_snippet="part = round_half_even_minor((gross * pct) / HUNDRED)",
        new_snippet="part = Decimal(int(float(gross) * float(pct) / 100.0))",
        pytest_expr="test_m1_schedule or test_anti_cheat_no_float",
    ),
    MutantSpec(
        mutant_id="M1_02_drop_remainder_sweep",
        module="M1_escrow",
        rel_path="app/money.py",
        description="Drop remainder sweep in final tranche (breaks exact gross conservation)",
        old_snippet="remainder = gross - running",
        new_snippet="remainder = round_half_even_minor((gross * percentages[-1]) / HUNDRED) - ONE",
        pytest_expr="test_m1_schedule",
    ),
    MutantSpec(
        mutant_id="M1_03_wrong_standard_release_days",
        module="M1_escrow",
        rel_path="app/escrow_book.py",
        description="Shift STANDARD release offset from T+2 to T+1 days",
        old_snippet='"STANDARD": ((2, Decimal("100")),),',
        new_snippet='"STANDARD": ((1, Decimal("100")),),',
        pytest_expr="test_m1_schedule",
    ),
    MutantSpec(
        mutant_id="M1_04_wrong_high_value_split",
        module="M1_escrow",
        rel_path="app/escrow_book.py",
        description="Alter HIGH_VALUE_HOLD reserve split from 75/25 to 80/20",
        old_snippet='"HIGH_VALUE_HOLD": ((3, Decimal("75")), (21, Decimal("25"))),',
        new_snippet='"HIGH_VALUE_HOLD": ((3, Decimal("80")), (21, Decimal("20"))),',
        pytest_expr="test_m1_schedule",
    ),
    MutantSpec(
        mutant_id="M1_05_allow_float_in_to_minor",
        module="M1_escrow",
        rel_path="app/money.py",
        description="Accept float inputs silently in to_minor_decimal",
        old_snippet=(
            "if isinstance(value, bool) or isinstance(value, float):\n"
            '        raise TypeError(f"Float/bool values are prohibited in monetary math: '
            '{value!r}")'
        ),
        new_snippet=(
            "if isinstance(value, float):\n"
            "        return Decimal(int(value))\n"
            "    if isinstance(value, bool):\n"
            "        raise TypeError('bool prohibited')"
        ),
        pytest_expr="test_m1_schedule",
    ),
    MutantSpec(
        mutant_id="M1_06_unbalanced_capture_leg",
        module="M1_escrow",
        rel_path="app/escrow_book.py",
        description="Under-credit ESCROW_LIABILITY by 1 minor unit on order capture",
        old_snippet='LedgerLeg("ESCROW_LIABILITY", ccy, "CR", gross, merchant_id=merchant_id),',
        new_snippet=(
            'LedgerLeg("ESCROW_LIABILITY", ccy, "CR", gross - Decimal("1"), '
            "merchant_id=merchant_id),"
        ),
        pytest_expr="test_m2_tranche_release",
    ),
    # --- M2: Progressive volume-tier commission netting (6 mutants) ---
    MutantSpec(
        mutant_id="M2_01_flat_single_tier_rate",
        module="M2_commission",
        rel_path="app/commission_netter.py",
        description="Apply first tier rate to entire release instead of progressive brackets",
        old_snippet=(
            "capacity = tier.max_volume_minor - bracket_start\n"
            "            take = min(remaining, capacity)"
        ),
        new_snippet="take = remaining",
        pytest_expr="test_m2_progressive",
    ),
    MutantSpec(
        mutant_id="M2_02_wrong_rounding_floor",
        module="M2_commission",
        rel_path="app/commission_netter.py",
        description="Truncate fractional fee instead of ROUND_HALF_EVEN banker rounding",
        old_snippet="slice_fee = round_half_even_minor((take * tier.rate_bps) / BPS_DENOMINATOR)",
        new_snippet="slice_fee = (take * tier.rate_bps) // BPS_DENOMINATOR",
        pytest_expr="test_m2_progressive",
    ),
    MutantSpec(
        mutant_id="M2_03_skip_mtd_volume_increment",
        module="M2_commission",
        rel_path="app/commission_netter.py",
        description="Omit incrementing merchant_volume_mtd.released_volume_minor",
        old_snippet="SET released_volume_minor = released_volume_minor + :delta",
        new_snippet="SET released_volume_minor = released_volume_minor + 0 * :delta",
        pytest_expr="test_m2_tranche_release",
    ),
    MutantSpec(
        mutant_id="M2_04_skip_tranche_idempotency",
        module="M2_commission",
        rel_path="app/commission_netter.py",
        description="Remove already-RELEASED idempotency guard in net_and_release_tranche",
        old_snippet=(
            'if tranche["status"] == "RELEASED":\n'
            "        return _load_existing_release(session, dict(tranche))"
        ),
        new_snippet=(
            'if False and tranche["status"] == "RELEASED":\n'
            "        return _load_existing_release(session, dict(tranche))"
        ),
        pytest_expr="test_m2_tranche_release",
    ),
    MutantSpec(
        mutant_id="M2_05_release_scheduled_not_available",
        module="M2_commission",
        rel_path="app/commission_netter.py",
        description="Release scheduled_minor instead of available_minor (ignores M3 clawbacks)",
        old_snippet='available_minor = Decimal(tranche["available_minor"])',
        new_snippet='available_minor = Decimal(tranche["scheduled_minor"])',
        pytest_expr="test_m3_stage_a",
    ),
    MutantSpec(
        mutant_id="M2_06_net_equals_gross_overcredit",
        module="M2_commission",
        rel_path="app/commission_netter.py",
        description="Credit full release_minor to MERCHANT_PAYABLE instead of net_minor",
        old_snippet="net_minor = release_minor - fee_minor",
        new_snippet="net_minor = release_minor",
        pytest_expr="test_m2_progressive",
    ),
    # --- M3: Chargeback waterfall clawbacks & carry-forward offset (6 mutants) ---
    MutantSpec(
        mutant_id="M3_01_skip_dispute_idempotency",
        module="M3_chargeback",
        rel_path="app/chargeback_engine.py",
        description="Disable dispute_id idempotency guard (causes duplicate debit/error on retry)",
        old_snippet="if existing is not None:\n        return existing",
        new_snippet="if False and existing is not None:\n        return existing",
        pytest_expr="test_m3_chargeback_waterfall",
    ),
    MutantSpec(
        mutant_id="M3_02_ignore_conflict_payload_mismatch",
        module="M3_chargeback",
        rel_path="app/chargeback_engine.py",
        description="Silently accept conflicting amount on duplicate dispute_id instead of 409",
        old_snippet="raise IdempotencyConflictError(",
        new_snippet="pass; _ignored = (",
        pytest_expr="test_m3_chargeback_waterfall",
    ),
    MutantSpec(
        mutant_id="M3_03_asc_tranche_waterfall",
        module="M3_chargeback",
        rel_path="app/chargeback_engine.py",
        description="Claw back earliest-releasing tranche first instead of latest reserve tranche",
        old_snippet="ORDER BY release_at DESC, tranche_id DESC",
        new_snippet="ORDER BY release_at ASC, tranche_id ASC",
        pytest_expr="test_m3_stage_a",
    ),
    MutantSpec(
        mutant_id="M3_04_skip_stage_b_merchant_escrow",
        module="M3_chargeback",
        rel_path="app/chargeback_engine.py",
        description="Skip Stage B recovery from merchant other unreleased escrow tranches",
        old_snippet="if remaining > ZERO:\n        other_tranches = session.execute(",
        new_snippet="if False and remaining > ZERO:\n        other_tranches = session.execute(",
        pytest_expr="test_m3_chargeback_waterfall",
    ),
    MutantSpec(
        mutant_id="M3_05_drop_dispute_fee_from_obligation",
        module="M3_chargeback",
        rel_path="app/chargeback_engine.py",
        description="Omit dispute_fee_minor from merchant clawback recovery obligation",
        old_snippet="remaining = principal + dispute_fee",
        new_snippet="remaining = principal",
        pytest_expr="test_m3_chargeback_waterfall",
    ),
    MutantSpec(
        mutant_id="M3_06_skip_carryforward_offset",
        module="M3_chargeback",
        rel_path="app/chargeback_engine.py",
        description="Return ZERO in offset_clawback_receivable so deficit never clears on release",
        old_snippet="sweep = min(receivable, payable)",
        new_snippet="return ZERO\n    sweep = min(receivable, payable)",
        pytest_expr="test_m3_chargeback_waterfall",
    ),
    # --- M4: Payout batches & idempotent 1-to-1 bank reconciliation (6 mutants) ---
    MutantSpec(
        mutant_id="M4_01_skip_file_replay_guard",
        module="M4_bank_recon",
        rel_path="app/bank_recon.py",
        description="Remove file_id idempotency guard on bank settlement replay",
        old_snippet="if existing_file is not None:",
        new_snippet="if False and existing_file is not None:",
        pytest_expr="test_m4_payout_offset",
    ),
    MutantSpec(
        mutant_id="M4_02_allow_tampered_file_replay",
        module="M4_bank_recon",
        rel_path="app/bank_recon.py",
        description="Ignore altered content_sha256 on same file_id instead of ReconConflictError",
        old_snippet=(
            'if str(existing_file["content_sha256"]) != content_sha256:\n'
            '            raise ReconConflictError('
            'f"Conflicting bank file replay for file_id={file_id}")'
        ),
        new_snippet=(
            'if False and str(existing_file["content_sha256"]) != content_sha256:\n'
            '            raise ReconConflictError('
            'f"Conflicting bank file replay for file_id={file_id}")'
        ),
        pytest_expr="test_m4_payout_offset",
    ),
    MutantSpec(
        mutant_id="M4_03_skip_cross_file_dup_guard",
        module="M4_bank_recon",
        rel_path="app/bank_recon.py",
        description="Remove cross-file already-MATCHED duplicate reference check",
        old_snippet="if prior is not None:",
        new_snippet="if False and prior is not None:",
        pytest_expr="test_m4_payout_offset",
    ),
    MutantSpec(
        mutant_id="M4_04_tolerate_1_cent_amount_drift",
        module="M4_bank_recon",
        rel_path="app/bank_recon.py",
        description="Allow 1 minor-unit amount tolerance instead of strict exact Decimal match",
        old_snippet="elif target[1] != line.amount_minor:",
        new_snippet="elif abs(target[1] - line.amount_minor) > Decimal('1'):",
        pytest_expr="test_m4_unmatched_and_amount_mismatch",
    ),
    MutantSpec(
        mutant_id="M4_05_skip_payout_offset_sweep",
        module="M4_bank_recon",
        rel_path="app/payout_batch.py",
        description="Disburse payout batch without offsetting open CLAWBACK_RECEIVABLE first",
        old_snippet="offset_minor = offset_clawback_receivable(",
        new_snippet="offset_minor = ZERO; _skip = (offset_clawback_receivable,",
        pytest_expr="test_m4_payout_batch_sweeps",
    ),
    MutantSpec(
        mutant_id="M4_06_skip_payout_settled_status",
        module="M4_bank_recon",
        rel_path="app/bank_recon.py",
        description="Leave payout_instructions status as SENT_TO_BANK after PAYOUT_SETTLED match",
        old_snippet="SET status = 'SETTLED', settled_at = :settled_at",
        new_snippet="SET status = 'SENT_TO_BANK', settled_at = :settled_at",
        pytest_expr="test_m4_payout_offset",
    ),
)
