# SPDX-License-Identifier: MIT
"""Reusable clearing scenario builders for test_outputs.py."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import text

from app.api import app as fastapi_app
from app.bank_recon import create_payout_batch, reconcile_bank_file
from app.chargeback_engine import process_chargeback
from app.escrow_book import capture_order, release_due_tranches
from app.ledger import get_account_balance, get_all_account_balances
from app.mock_bank_feed import BankSettlementLine, MockBankFeed, parse_bank_csv, serialize_bank_csv
from app.money import ZERO, IdempotencyConflictError, ReconConflictError
from conftest import asgi_call, assert_zero_trial_balance


def run_m3_waterfall_scenario(clean_db: Any) -> None:
    """Exercise Stage A/B/C/D chargeback waterfall, retry idempotency, conflict, and offset."""
    t0 = datetime(2026, 2, 1, 0, 0, 0, tzinfo=UTC)
    with clean_db() as session:
        capture_order(
            session, order_id="ORD-CB-1", merchant_id="MCH-TEST-A", currency="USD",
            gross_minor=Decimal("100000"), order_type="MILESTONE_2", captured_at=t0,
        )
        capture_order(
            session, order_id="ORD-CB-2", merchant_id="MCH-TEST-A", currency="USD",
            gross_minor=Decimal("20000"), order_type="STANDARD",
            captured_at=t0 + timedelta(days=8),
        )
        release_due_tranches(session, t0 + timedelta(days=3), currency="USD")

    cb_time = t0 + timedelta(days=4)
    with clean_db() as session:
        res = process_chargeback(
            session, dispute_id="DSP-001", order_id="ORD-CB-1",
            principal_minor=Decimal("100000"), dispute_fee_minor=Decimal("25000"),
            reason_code="FRAUD", opened_at=cb_time,
        )
        assert (
            res.replayed,
            res.recovered_order_escrow_minor,
            res.recovered_merchant_escrow_minor,
            res.recovered_payable_minor,
            res.deficit_minor,
        ) == (False, Decimal("40000"), Decimal("20000"), Decimal("58200"), Decimal("6800"))
        assert_zero_trial_balance(session)

        snap = get_all_account_balances(session)
        retry = process_chargeback(
            session, dispute_id="DSP-001", order_id="ORD-CB-1",
            principal_minor=Decimal("100000"), dispute_fee_minor=Decimal("25000"),
            reason_code="FRAUD", opened_at=cb_time,
        )
        assert retry.replayed is True and get_all_account_balances(session) == snap

        with pytest.raises(IdempotencyConflictError):
            process_chargeback(
                session, dispute_id="DSP-001", order_id="ORD-CB-1",
                principal_minor=Decimal("50000"), dispute_fee_minor=ZERO, opened_at=cb_time,
            )

        assert release_due_tranches(session, t0 + timedelta(days=15), currency="USD") == []
        capture_order(
            session, order_id="ORD-CB-3", merchant_id="MCH-TEST-A", currency="USD",
            gross_minor=Decimal("20000"), order_type="STANDARD",
            captured_at=t0 + timedelta(days=15),
        )
        release_due_tranches(session, t0 + timedelta(days=18), currency="USD")
        assert get_account_balance(session, "CLAWBACK_RECEIVABLE", "USD", "MCH-TEST-A") == ZERO
        assert get_account_balance(session, "MERCHANT_PAYABLE", "USD", "MCH-TEST-A") == Decimal(
            "12600"
        )
        assert_zero_trial_balance(session)


def run_m4_recon_scenario(clean_db: Any) -> None:
    """Exercise payout batches, bank CSV import, exact/tampered replay, and cross-file overlap."""
    t0 = datetime(2026, 2, 1, 0, 0, 0, tzinfo=UTC)
    with clean_db() as session:
        capture_order(
            session, order_id="ORD-BK-1", merchant_id="MCH-TEST-A", currency="USD",
            gross_minor=Decimal("100000"), order_type="STANDARD", captured_at=t0,
        )
        release_due_tranches(session, t0 + timedelta(days=3), currency="USD")
        batch1 = create_payout_batch(
            session, currency="USD", batch_key="20260204", as_of=t0 + timedelta(days=3)
        )
        assert len(batch1) == 1 and batch1[0].amount_minor == Decimal("97000")
        assert batch1[0].status == "SENT_TO_BANK"

        batch1_retry = create_payout_batch(
            session, currency="USD", batch_key="20260204", as_of=t0 + timedelta(days=3)
        )
        assert len(batch1_retry) == 1 and batch1_retry[0].payout_ref == batch1[0].payout_ref

        process_chargeback(
            session, dispute_id="DSP-BK-1", order_id="ORD-BK-1",
            principal_minor=Decimal("15000"), dispute_fee_minor=Decimal("1500"),
            opened_at=t0 + timedelta(days=4),
        )
        assert get_account_balance(session, "CLAWBACK_RECEIVABLE", "USD", "MCH-TEST-A") == Decimal(
            "16500"
        )

        capture_order(
            session, order_id="ORD-BK-2", merchant_id="MCH-TEST-A", currency="USD",
            gross_minor=Decimal("50000"), order_type="STANDARD",
            captured_at=t0 + timedelta(days=5),
        )
        release_due_tranches(session, t0 + timedelta(days=8), currency="USD")
        batch2 = create_payout_batch(
            session, currency="USD", batch_key="20260209", as_of=t0 + timedelta(days=8)
        )
        assert len(batch2) == 1 and batch2[0].amount_minor == Decimal("32000")

        lines = MockBankFeed.build_settlement_lines(session, value_date=date(2026, 2, 10))
        parsed = parse_bank_csv(serialize_bank_csv(lines))
        assert len(parsed) == 5

        summary = reconcile_bank_file(
            session, file_id="BANK-20260210-01", lines=parsed, imported_at=t0 + timedelta(days=9)
        )
        assert (summary.replayed, summary.matched_count, summary.duplicate_count) == (False, 5, 0)
        assert summary.exception_count == 0
        assert get_account_balance(session, "CLEARING_CASH", "USD") == ZERO
        assert get_account_balance(session, "PAYOUT_IN_TRANSIT", "USD") == ZERO
        assert get_account_balance(session, "CHARGEBACK_CLEARING", "USD") == ZERO
        assert get_account_balance(session, "BANK_SETTLEMENT_CASH", "USD") == Decimal("6000")
        assert get_account_balance(session, "PLATFORM_FEE_REVENUE", "USD") == Decimal("6000")
        assert session.execute(
            text("SELECT COUNT(*) FROM payout_instructions WHERE status = 'SETTLED'")
        ).scalar_one() == 2
        assert_zero_trial_balance(session)

        snap = get_all_account_balances(session)
        j_count = int(session.execute(text("SELECT COUNT(*) FROM ledger_journals")).scalar_one())
        replay = reconcile_bank_file(
            session, file_id="BANK-20260210-01", lines=parsed, imported_at=t0 + timedelta(days=10)
        )
        assert replay.replayed is True and get_all_account_balances(session) == snap
        assert int(session.execute(text("SELECT COUNT(*) FROM ledger_journals")).scalar_one()) == (
            j_count
        )

        tampered = list(parsed)
        tampered[0] = BankSettlementLine(
            tampered[0].bank_line_id, tampered[0].entry_type, tampered[0].reference_id,
            tampered[0].currency, tampered[0].amount_minor + Decimal("1"), tampered[0].value_date,
        )
        with pytest.raises(ReconConflictError):
            reconcile_bank_file(
                session, file_id="BANK-20260210-01", lines=tampered,
                imported_at=t0 + timedelta(days=10),
            )

        overlap = [
            BankSettlementLine(
                "BNK-OVERLAP-01", "CAPTURE_SETTLED", "ORD-BK-1", "USD", Decimal("100000"),
                date(2026, 2, 11),
            ),
            BankSettlementLine(
                "BNK-MISMATCH-01", "CAPTURE_SETTLED", "ORD-BK-2", "USD", Decimal("50001"),
                date(2026, 2, 11),
            ),
            BankSettlementLine(
                "BNK-UNKNOWN-01", "PAYOUT_SETTLED", "PO-NONEXISTENT", "USD", Decimal("1000"),
                date(2026, 2, 11),
            ),
        ]
        s2 = reconcile_bank_file(
            session, file_id="BANK-20260211-02", lines=overlap, imported_at=t0 + timedelta(days=11)
        )
        assert (s2.replayed, s2.matched_count, s2.duplicate_count, s2.exception_count) == (
            False, 0, 1, 2
        )
        assert get_all_account_balances(session) == snap
        assert_zero_trial_balance(session)


def run_api_lifecycle_scenario() -> None:
    """Exercise HTTP endpoints end-to-end including 409 conflict handling."""
    status, body = asgi_call(fastapi_app, "GET", "/health")
    assert status == 200 and body["status"] == "ok"

    status, body = asgi_call(
        fastapi_app, "POST", "/orders",
        payload={
            "order_id": "ORD-API-001", "merchant_id": "MCH-TEST-A", "currency": "USD",
            "gross_minor": "50000", "order_type": "MILESTONE_2",
            "captured_at": "2026-02-01T00:00:00+00:00",
        },
    )
    assert status == 200 and body["tranche_count"] == 2
    status, escrow = asgi_call(fastapi_app, "GET", "/orders/ORD-API-001/escrow")
    assert status == 200 and len(escrow["tranches"]) == 2
    status, rel = asgi_call(
        fastapi_app, "POST", "/clearing/release-due",
        payload={"as_of": "2026-02-04T00:00:00+00:00", "currency": "USD"},
    )
    assert status == 200 and rel["released_count"] == 1
    status, cb = asgi_call(
        fastapi_app, "POST", "/chargebacks",
        payload={
            "dispute_id": "DSP-API-001", "order_id": "ORD-API-001",
            "principal_minor": "25000", "dispute_fee_minor": "1000",
            "opened_at": "2026-02-05T00:00:00+00:00",
        },
    )
    assert status == 200 and cb["recovered_order_escrow_minor"] == "20000"
    status, _ = asgi_call(
        fastapi_app, "POST", "/chargebacks",
        payload={
            "dispute_id": "DSP-API-001", "order_id": "ORD-API-001",
            "principal_minor": "10000", "dispute_fee_minor": "0",
            "opened_at": "2026-02-05T00:00:00+00:00",
        },
    )
    assert status == 409
    status, payout = asgi_call(
        fastapi_app, "POST", "/payouts/batches",
        payload={
            "currency": "USD", "batch_key": "API-20260206",
            "as_of": "2026-02-06T00:00:00+00:00",
        },
    )
    assert status == 200 and payout["payout_count"] == 1
    status, tb = asgi_call(fastapi_app, "GET", "/trial-balance")
    assert status == 200 and tb == {"USD": "0", "EUR": "0", "GBP": "0"}
