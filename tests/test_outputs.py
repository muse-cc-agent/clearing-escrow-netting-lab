# SPDX-License-Identifier: MIT
"""Primary Harbor grading suite verifying M1-M4 coupled clearing invariants."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import text

from app.bank_recon import create_payout_batch, reconcile_bank_file
from app.chargeback_engine import process_chargeback
from app.commission_netter import CommissionTier, compute_tiered_commission, net_and_release_tranche
from app.db import session_scope
from app.escrow_book import (
    build_release_schedule,
    capture_order,
    release_due_tranches,
    verify_order_escrow_conservation,
)
from app.ledger import get_account_balance, get_all_account_balances
from app.mock_bank_feed import BankSettlementLine
from app.money import ZERO
from conftest import assert_zero_trial_balance
from helpers import run_api_lifecycle_scenario, run_m3_waterfall_scenario, run_m4_recon_scenario


def test_m1_schedule_exact_decimal_conservation_and_no_floats() -> None:
    captured = datetime(2026, 2, 1, 12, 0, 0, tzinfo=UTC)
    for gross in (Decimal("10001"), Decimal("33333"), Decimal("999997"), Decimal("103")):
        for order_type, expected_days in (
            ("STANDARD", (2,)),
            ("MILESTONE_2", (2, 7)),
            ("MILESTONE_3", (2, 7, 14)),
            ("HIGH_VALUE_HOLD", (3, 21)),
        ):
            tranches = build_release_schedule(gross, order_type, captured)
            assert len(tranches) == len(expected_days)
            assert sum((t.scheduled_minor for t in tranches), ZERO) == gross
            for tr, days in zip(tranches, expected_days, strict=True):
                assert isinstance(tr.scheduled_minor, Decimal)
                assert tr.scheduled_minor == tr.scheduled_minor.to_integral_value()
                assert tr.release_at == captured + timedelta(days=days)

    hv = build_release_schedule(Decimal("10000"), "HIGH_VALUE_HOLD", captured)
    assert [t.scheduled_minor for t in hv] == [Decimal("7500"), Decimal("2500")]
    with pytest.raises(TypeError):
        build_release_schedule(10000.0, "STANDARD", captured)  # type: ignore[arg-type]


def test_m1_seeded_dataset_counts_and_conservation(seeded_db: dict[str, object]) -> None:
    assert seeded_db["seed"] == 20265168
    assert seeded_db["merchants"] == 45
    assert seeded_db["orders"] == 2200
    assert seeded_db["currencies"] == ["USD", "EUR", "GBP"]
    with session_scope() as session:
        assert verify_order_escrow_conservation(session)
        assert_zero_trial_balance(session)
        ccy_counts = session.execute(
            text("SELECT currency, COUNT(*) AS cnt FROM orders GROUP BY currency")
        ).mappings().all()
        assert {str(r["currency"]).strip() for r in ccy_counts} == {"USD", "EUR", "GBP"}
        assert sum(int(r["cnt"]) for r in ccy_counts) == 2200


def test_m2_progressive_tiers_straddle_and_bankers_rounding() -> None:
    tiers = [
        CommissionTier("TIER_1", Decimal("0"), Decimal("1000000"), Decimal("300")),
        CommissionTier("TIER_2", Decimal("1000000"), Decimal("5000000"), Decimal("225")),
        CommissionTier("TIER_3", Decimal("5000000"), Decimal("20000000"), Decimal("150")),
        CommissionTier("TIER_4", Decimal("20000000"), None, Decimal("100")),
    ]
    fee, net, slices = compute_tiered_commission(Decimal("950000"), Decimal("200000"), tiers)
    assert [(s.tier_code, s.slice_minor, s.fee_minor) for s in slices] == [
        ("TIER_1", Decimal("50000"), Decimal("1500")),
        ("TIER_2", Decimal("150000"), Decimal("3375")),
    ]
    assert (fee, net) == (Decimal("4875"), Decimal("195125"))

    fee_all, net_all, slices_all = compute_tiered_commission(
        Decimal("500000"), Decimal("25000000"), tiers
    )
    assert [s.tier_code for s in slices_all] == ["TIER_1", "TIER_2", "TIER_3", "TIER_4"]
    assert fee_all == Decimal("385000") and fee_all + net_all == Decimal("25000000")

    f1, _, _ = compute_tiered_commission(ZERO, Decimal("50"), tiers)
    f2, _, _ = compute_tiered_commission(ZERO, Decimal("150"), tiers)
    f3, _, _ = compute_tiered_commission(ZERO, Decimal("250"), tiers)
    assert (f1, f2, f3) == (Decimal("2"), Decimal("4"), Decimal("8"))
    with pytest.raises(TypeError):
        compute_tiered_commission(0.0, Decimal("1000"), tiers)  # type: ignore[arg-type]


def test_m2_tranche_release_idempotency_and_mtd_progression(clean_db: Any) -> None:
    t0 = datetime(2026, 2, 1, 8, 0, 0, tzinfo=UTC)
    with clean_db() as session:
        capture_order(
            session, order_id="ORD-M2-001", merchant_id="MCH-TEST-A", currency="USD",
            gross_minor=Decimal("900000"), order_type="STANDARD", captured_at=t0,
        )
        capture_order(
            session, order_id="ORD-M2-002", merchant_id="MCH-TEST-A", currency="USD",
            gross_minor=Decimal("300000"), order_type="STANDARD",
            captured_at=t0 + timedelta(hours=1),
        )
    t_rel = t0 + timedelta(days=3)
    with clean_db() as session:
        res = release_due_tranches(session, t_rel, currency="USD")
        assert len(res) == 2 and res[0].fee_minor == Decimal("27000")
        assert res[1].fee_minor == Decimal("7500")
        assert [s.tier_code for s in res[1].slices] == ["TIER_1", "TIER_2"]

        snap = get_all_account_balances(session)
        replayed = net_and_release_tranche(session, "ORD-M2-002-T1", released_at=t_rel)
        assert replayed.replayed is True and get_all_account_balances(session) == snap
        mtd = Decimal(
            session.execute(
                text(
                    "SELECT released_volume_minor FROM merchant_volume_mtd "
                    "WHERE merchant_id = 'MCH-TEST-A' AND currency = 'USD' "
                    "AND month_key = '2026-02'"
                )
            ).scalar_one()
        )
        assert mtd == Decimal("1200000")
        assert get_account_balance(session, "PLATFORM_FEE_REVENUE", "USD") == Decimal("34500")
        assert get_account_balance(session, "MERCHANT_PAYABLE", "USD", "MCH-TEST-A") == Decimal(
            "1165500"
        )
        assert_zero_trial_balance(session)


def test_m2_full_seeded_2200_orders_release_hits_all_tiers_zero_drift(
    seeded_db: dict[str, object],
) -> None:
    with session_scope() as session:
        released = release_due_tranches(session, "2026-03-31T23:59:59+00:00")
        assert len(released) == seeded_db["tranches"]
        assert_zero_trial_balance(session)
        tiers_hit = set(
            session.execute(text("SELECT DISTINCT tier_code FROM commission_allocations"))
            .scalars()
            .all()
        )
        assert tiers_hit == {"TIER_1", "TIER_2", "TIER_3", "TIER_4"}
        assert session.execute(
            text("SELECT COUNT(*) FROM escrow_tranches WHERE status = 'HELD'")
        ).scalar_one() == 0
        assert session.execute(
            text("SELECT COUNT(*) FROM orders WHERE status = 'RELEASED'")
        ).scalar_one() == 2200


def test_m3_chargeback_waterfall_escrow_payable_deficit_and_retry(clean_db: Any) -> None:
    run_m3_waterfall_scenario(clean_db)


def test_m3_stage_a_takes_latest_release_tranche_first_and_partial_release(clean_db: Any) -> None:
    t0 = datetime(2026, 2, 1, 0, 0, 0, tzinfo=UTC)
    with clean_db() as session:
        capture_order(
            session, order_id="ORD-HV-1", merchant_id="MCH-TEST-A", currency="USD",
            gross_minor=Decimal("100000"), order_type="HIGH_VALUE_HOLD", captured_at=t0,
        )
        res = process_chargeback(
            session, dispute_id="DSP-HV-1", order_id="ORD-HV-1",
            principal_minor=Decimal("30000"), dispute_fee_minor=ZERO,
            opened_at=t0 + timedelta(days=1),
        )
        assert res.recovered_order_escrow_minor == Decimal("30000")
        rows = session.execute(
            text(
                "SELECT available_minor, clawed_back_minor, status FROM escrow_tranches "
                "WHERE order_id = 'ORD-HV-1' ORDER BY tranche_seq ASC"
            )
        ).mappings().all()
        assert (Decimal(rows[0]["available_minor"]), rows[0]["status"]) == (
            Decimal("70000"),
            "HELD",
        )
        assert (Decimal(rows[1]["available_minor"]), rows[1]["status"]) == (ZERO, "CLAWED_BACK")

        released = release_due_tranches(session, t0 + timedelta(days=4), currency="USD")
        assert len(released) == 1 and released[0].released_minor == Decimal("70000")
        assert (released[0].fee_minor, released[0].net_minor) == (Decimal("2100"), Decimal("67900"))
        assert verify_order_escrow_conservation(session, "ORD-HV-1")
        assert_zero_trial_balance(session)


def test_m4_payout_offset_and_idempotent_bank_reconciliation(clean_db: Any) -> None:
    run_m4_recon_scenario(clean_db)


def test_m4_payout_batch_sweeps_direct_clawback_receivable(clean_db: Any) -> None:
    t0 = datetime(2026, 2, 1, 0, 0, 0, tzinfo=UTC)
    with clean_db() as session:
        capture_order(
            session, order_id="ORD-OFF-1", merchant_id="MCH-TEST-B", currency="EUR",
            gross_minor=Decimal("100000"), order_type="STANDARD", captured_at=t0,
        )
        release_due_tranches(session, t0 + timedelta(days=3), currency="EUR")
        create_payout_batch(
            session, currency="EUR", batch_key="EUR-B1", as_of=t0 + timedelta(days=3)
        )
        process_chargeback(
            session, dispute_id="DSP-OFF-1", order_id="ORD-OFF-1",
            principal_minor=Decimal("20000"), dispute_fee_minor=ZERO,
            opened_at=t0 + timedelta(days=4),
        )
        capture_order(
            session, order_id="ORD-OFF-2", merchant_id="MCH-TEST-B", currency="EUR",
            gross_minor=Decimal("50000"), order_type="STANDARD",
            captured_at=t0 + timedelta(days=5),
        )
        net_and_release_tranche(session, "ORD-OFF-2-T1", released_at=t0 + timedelta(days=8))
        batch2 = create_payout_batch(
            session, currency="EUR", batch_key="EUR-B2", as_of=t0 + timedelta(days=8)
        )
        assert len(batch2) == 1 and batch2[0].clawback_offset_minor == Decimal("20000")
        assert batch2[0].amount_minor == Decimal("28500")
        assert get_account_balance(session, "CLAWBACK_RECEIVABLE", "EUR", "MCH-TEST-B") == ZERO
        assert_zero_trial_balance(session)


def test_m4_unmatched_and_amount_mismatch_strict_zero_tolerance(clean_db: Any) -> None:
    t0 = datetime(2026, 2, 1, 0, 0, 0, tzinfo=UTC)
    with clean_db() as session:
        capture_order(
            session, order_id="ORD-TOL-1", merchant_id="MCH-TEST-C", currency="GBP",
            gross_minor=Decimal("10000"), order_type="STANDARD", captured_at=t0,
        )
        summary = reconcile_bank_file(
            session,
            file_id="BANK-TOL-1",
            lines=[
                BankSettlementLine(
                    "BNK-TOL-1", "CAPTURE_SETTLED", "ORD-TOL-1", "GBP",
                    Decimal("10001"), date(2026, 2, 2),
                )
            ],
            imported_at=t0 + timedelta(days=1),
        )
        assert (summary.matched_count, summary.exception_count) == (0, 1)
        assert get_account_balance(session, "BANK_SETTLEMENT_CASH", "GBP") == ZERO
        assert_zero_trial_balance(session)


def test_api_end_to_end_clearing_lifecycle(clean_db: Any) -> None:
    run_api_lifecycle_scenario()
