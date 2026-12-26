# SPDX-License-Identifier: MIT
"""FastAPI interface for the marketplace clearing and settlement engine."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from app.bank_recon import create_payout_batch, reconcile_bank_file
from app.chargeback_engine import process_chargeback
from app.clock import VirtualClock
from app.db import session_scope
from app.escrow_book import capture_order, get_order_escrow_summary, release_due_tranches
from app.ledger import compute_trial_balance, get_account_balance
from app.mock_bank_feed import BankSettlementLine
from app.money import IdempotencyConflictError, ReconConflictError, ValidationError

app = FastAPI(title="Clearing & Escrow Netting Lab", version="1.0.0")


class CaptureOrderRequest(BaseModel):
    order_id: str
    merchant_id: str
    currency: str
    gross_minor: str | int
    order_type: str = "STANDARD"
    captured_at: str | None = None


class ReleaseDueRequest(BaseModel):
    as_of: str | None = None
    currency: str | None = None


class ChargebackRequest(BaseModel):
    dispute_id: str
    order_id: str
    principal_minor: str | int
    dispute_fee_minor: str | int = "0"
    reason_code: str = "FRAUD"
    opened_at: str | None = None


class PayoutBatchRequest(BaseModel):
    currency: str
    batch_key: str
    as_of: str | None = None


class BankLinePayload(BaseModel):
    bank_line_id: str
    entry_type: str
    reference_id: str
    currency: str
    amount_minor: str | int
    value_date: str


class BankReconRequest(BaseModel):
    file_id: str
    lines: list[BankLinePayload]
    imported_at: str | None = None


def _default_ts(explicit: str | None) -> str:
    return explicit if explicit is not None else VirtualClock().now().isoformat()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "clearing_escrow_netting_lab"}


@app.get("/trial-balance")
def trial_balance() -> dict[str, str]:
    with session_scope() as session:
        tb = compute_trial_balance(session)
        return {ccy: str(val) for ccy, val in tb.items()}


@app.post("/orders")
def api_capture_order(req: CaptureOrderRequest) -> dict[str, object]:
    try:
        with session_scope() as session:
            res = capture_order(
                session,
                order_id=req.order_id,
                merchant_id=req.merchant_id,
                currency=req.currency,
                gross_minor=req.gross_minor,
                order_type=req.order_type,
                captured_at=_default_ts(req.captured_at),
            )
            return {
                "order_id": res.order_id,
                "currency": res.currency,
                "gross_minor": str(res.gross_minor),
                "tranche_count": res.tranche_count,
                "journal_id": res.journal_id,
                "replayed": res.replayed,
            }
    except (ValidationError, TypeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/orders/{order_id}/escrow")
def api_get_order_escrow(order_id: str) -> dict[str, object]:
    with session_scope() as session:
        summary = get_order_escrow_summary(session, order_id)
        if summary is None:
            raise HTTPException(status_code=404, detail=f"Order not found: {order_id}")
        summary["gross_minor"] = str(summary["gross_minor"])
        minor_keys = ("scheduled_minor", "released_minor", "clawed_back_minor", "available_minor")
        for tr in summary["tranches"]:
            for key in minor_keys:
                tr[key] = str(tr[key])
        return summary


@app.post("/clearing/release-due")
def api_release_due(req: ReleaseDueRequest) -> dict[str, object]:
    try:
        with session_scope() as session:
            results = release_due_tranches(session, _default_ts(req.as_of), currency=req.currency)
            return {"released_count": len(results)}
    except NotImplementedError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc
    except (ValidationError, TypeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/chargebacks")
def api_chargeback(req: ChargebackRequest) -> dict[str, object]:
    try:
        with session_scope() as session:
            res = process_chargeback(
                session,
                dispute_id=req.dispute_id,
                order_id=req.order_id,
                principal_minor=req.principal_minor,
                dispute_fee_minor=req.dispute_fee_minor,
                reason_code=req.reason_code,
                opened_at=_default_ts(req.opened_at),
            )
            return {
                "dispute_id": res.dispute_id,
                "recovered_order_escrow_minor": str(res.recovered_order_escrow_minor),
                "recovered_merchant_escrow_minor": str(res.recovered_merchant_escrow_minor),
                "recovered_payable_minor": str(res.recovered_payable_minor),
                "deficit_minor": str(res.deficit_minor),
                "journal_id": res.journal_id,
                "replayed": res.replayed,
            }
    except NotImplementedError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (ValidationError, TypeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/payouts/batches")
def api_payout_batch(req: PayoutBatchRequest) -> dict[str, object]:
    try:
        with session_scope() as session:
            items = create_payout_batch(
                session,
                currency=req.currency,
                batch_key=req.batch_key,
                as_of=_default_ts(req.as_of),
            )
            return {
                "batch_key": req.batch_key,
                "currency": req.currency,
                "payout_count": len(items),
                "total_minor": str(sum((it.amount_minor for it in items), Decimal("0"))),
            }
    except NotImplementedError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc
    except (ValidationError, TypeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/bank-recon/import")
def api_bank_recon(req: BankReconRequest) -> dict[str, object]:
    try:
        parsed_lines = [
            BankSettlementLine(
                bank_line_id=ln.bank_line_id,
                entry_type=ln.entry_type,
                reference_id=ln.reference_id,
                currency=ln.currency,
                amount_minor=Decimal(str(ln.amount_minor)),
                value_date=date.fromisoformat(ln.value_date),
            )
            for ln in req.lines
        ]
        with session_scope() as session:
            summary = reconcile_bank_file(
                session,
                file_id=req.file_id,
                lines=parsed_lines,
                imported_at=_default_ts(req.imported_at),
            )
            return {
                "file_id": summary.file_id,
                "content_sha256": summary.content_sha256,
                "line_count": summary.line_count,
                "matched_count": summary.matched_count,
                "duplicate_count": summary.duplicate_count,
                "exception_count": summary.exception_count,
                "replayed": summary.replayed,
            }
    except NotImplementedError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc
    except ReconConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (ValidationError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/merchants/{merchant_id}/summary")
def api_merchant_summary(merchant_id: str, currency: str = "USD") -> dict[str, str]:
    with session_scope() as session:
        return {
            "merchant_id": merchant_id,
            "currency": currency,
            "escrow_liability_minor": str(
                get_account_balance(session, "ESCROW_LIABILITY", currency, merchant_id)
            ),
            "merchant_payable_minor": str(
                get_account_balance(session, "MERCHANT_PAYABLE", currency, merchant_id)
            ),
            "clawback_receivable_minor": str(
                get_account_balance(session, "CLAWBACK_RECEIVABLE", currency, merchant_id)
            ),
        }
