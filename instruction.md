# Clearing & Escrow Netting Lab: Cross-Module Evolution Task

## Background

You are evolving a multi-currency marketplace clearing and settlement engine (`environment/app/` + `environment/db/schema.sql`) backed by Python 3.12 and PostgreSQL 16.

The repository starts at **Milestone M1 (Escrow Baseline)**:
- Orders across **45 merchants** and **3 currencies (`USD`, `EUR`, `GBP`)** are captured into double-entry clearing accounts (`DR CLEARING_CASH` / `CR ESCROW_LIABILITY`), with deterministic multi-tranche release schedules stored in `escrow_tranches`.
- Escrow release conservation (`sum(scheduled_minor) == gross_minor`) and order capture posting work in `app/escrow_book.py`.
- The remaining three coupled modules: progressive volume-tier commission netting (`app/commission_netter.py`), dispute chargeback clawbacks (`app/chargeback_engine.py`), and payout disbursement + idempotent bank settlement file reconciliation (`app/bank_recon.py`): are incomplete and must be evolved cleanly without breaking M1 invariants or introducing floating-point paths.

## Global Monetary & Accounting Invariants

1. **Exact `Decimal` Minor Units Only**:
   - Every monetary amount is stored in PostgreSQL as `NUMERIC(20, 0)` and processed in Python strictly as integral `Decimal` minor units (e.g., `Decimal("10050")` = 100.50 USD/EUR/GBP).
   - **Zero `float` paths**: Do not call `float(...)` or use floating-point arithmetic anywhere in `environment/app/`. Use `app.money.to_minor_decimal` and `Decimal.quantize(Decimal("1"), rounding=ROUND_HALF_EVEN)`.
2. **Double-Entry Zero Trial-Balance Drift**:
   - Every state transition that moves money posts a balanced `ledger_journals` + `ledger_entries` record via `app.ledger.post_journal`.
   - For every currency (`USD`, `EUR`, `GBP`), `SUM(DR) - SUM(CR) == Decimal("0")` must hold at every intermediate state and at the end of clearing.
3. **Deterministic Clock & Idempotency**:
   - Never rely on wall-clock `datetime.now()` or `time.time()` inside clearing business logic; always use the explicit timestamp argument (`as_of`, `released_at`, `opened_at`, `imported_at`) or `VirtualClock`.
   - Every external retry or replay (tranche release, dispute callback, payout batch, bank settlement file import) must be strictly idempotent.

## Chart of Accounts

Debit-normal accounts (`balance = SUM(DR) - SUM(CR)`):
- `CLEARING_CASH:{currency}`: gross captured order funds awaiting bank capture settlement
- `BANK_SETTLEMENT_CASH:{currency}`: settled cash confirmed at settlement bank
- `CLAWBACK_RECEIVABLE:{merchant_id}:{currency}`: unrecovered merchant chargeback deficit carried forward to future releases / payouts

Credit-normal accounts (`balance = SUM(CR) - SUM(DR)`):
- `ESCROW_LIABILITY:{merchant_id}:{currency}`: unreleased merchant escrow principal
- `MERCHANT_PAYABLE:{merchant_id}:{currency}`: net cleared funds payable to merchant
- `PLATFORM_FEE_REVENUE:{currency}`: progressive commission fees + dispute processing fees
- `CHARGEBACK_CLEARING:{currency}`: principal dispute refund payable to card network / buyer
- `PAYOUT_IN_TRANSIT:{currency}`: disbursed merchant payouts awaiting bank settlement confirmation

## Module Specifications (M1 -> M4)

### M1: Escrow Book (`environment/app/escrow_book.py`): Baseline + Cross-Module Coupling

- Release schedule plans (already working in baseline):
  - `STANDARD`: `[100%]` at `T+2` days
  - `MILESTONE_2`: `[60%, 40%]` at `T+2`, `T+7` days
  - `MILESTONE_3`: `[50%, 30%, 20%]` at `T+2`, `T+7`, `T+14` days
  - `HIGH_VALUE_HOLD`: `[75%, 25%]` at `T+3`, `T+21` days
- Final tranche absorbs exact remainder (`gross_minor - sum(previous_tranches)`), guaranteeing `sum(scheduled_minor) == gross_minor`.
- **Required evolution in `release_due_tranches(session, as_of, currency=None)`**:
  - Select due tranches where `status = 'HELD'`, `release_at <= as_of`, and `available_minor > 0`, ordered deterministically by `(release_at ASC, tranche_id ASC)`.
  - For each due tranche, delegate netting and release to `app.commission_netter.net_and_release_tranche(session, tranche_id, released_at=as_of)`.
  - Automatically sweep any open `CLAWBACK_RECEIVABLE` for that `(merchant_id, currency)` against newly credited `MERCHANT_PAYABLE` via `app.chargeback_engine.offset_clawback_receivable(session, merchant_id, currency, as_of, trigger_ref=f"TRANCHE:{tranche_id}")`.
  - Update parent `orders.status`: set `'RELEASED'` when all tranches for that order have `available_minor == 0` (and order is not `'DISPUTED'`), or `'PARTIALLY_RELEASED'` when some tranches remain `'HELD'`.

### M2: Progressive Volume-Tier Commission Netting (`environment/app/commission_netter.py`)

- Progressive marginal volume tiers per `(merchant_id, currency, YYYY-MM)` stored in `commission_tiers` (ordered by `min_volume_minor ASC`):
  - `TIER_1`: `[0, 1_000_000)` -> `300` bps (`3.00%`)
  - `TIER_2`: `[1_000_000, 5_000_000)` -> `225` bps (`2.25%`)
  - `TIER_3`: `[5_000_000, 20_000_000)` -> `150` bps (`1.50%`)
  - `TIER_4`: `[20_000_000, unbounded)` -> `100` bps (`1.00%`)
- **`compute_tiered_commission(mtd_volume_minor, release_minor, tiers)`**:
  - Splits `release_minor` progressively across the bracket(s) starting at `mtd_volume_minor`.
  - When a tranche straddles one or more bracket boundaries, each bracket slice `slice_minor` is taxed at its own `rate_bps`:
    `slice_fee_minor = (slice_minor * rate_bps / Decimal("10000")).quantize(Decimal("1"), rounding=ROUND_HALF_EVEN)`
  - Total fee: `fee_minor = sum(slice_fee_minor)` across slices.
  - Net merchant credit: `net_minor = release_minor - fee_minor`.
  - Guarantees: `sum(slice_minor) == release_minor` and `fee_minor + net_minor == release_minor`.
- **`net_and_release_tranche(session, tranche_id, released_at)`**:
  - Must be **idempotent**: if tranche is already `'RELEASED'`, return the existing recorded breakdown from `commission_allocations` without re-posting ledger entries or re-incrementing `merchant_volume_mtd`.
  - Lock the `escrow_tranches` row (`FOR UPDATE`). If `available_minor == 0` (e.g., fully clawed back in M3), mark status `'CLAWED_BACK'` if needed and return a zero-amount result without posting a journal.
  - Release amount is `tranche.available_minor` (NEVER `scheduled_minor`, so M3 escrow clawbacks are respected!).
  - Upsert and lock `merchant_volume_mtd` for `(merchant_id, currency, released_at.strftime("%Y-%m"))`.
  - Compute progressive commission slices, update `merchant_volume_mtd.released_volume_minor += release_minor`, update `escrow_tranches` (`released_minor = release_minor`, `available_minor = 0`, `status = 'RELEASED'`, `released_at = released_at`).
  - Post balanced `RELEASE_NETTING` journal (`idempotency_key = f"RELEASE:{tranche_id}"`):
    - `DR ESCROW_LIABILITY:{merchant_id}:{currency}` = `release_minor`
    - `CR PLATFORM_FEE_REVENUE:{currency}` = `fee_minor` (when `fee_minor > 0`)
    - `CR MERCHANT_PAYABLE:{merchant_id}:{currency}` = `net_minor` (when `net_minor > 0`)
  - Persist per-slice rows into `commission_allocations`.

### M3: Dispute Chargeback Clawbacks (`environment/app/chargeback_engine.py`)

- **`process_chargeback(session, dispute_id, order_id, principal_minor, dispute_fee_minor, reason_code, opened_at)`**:
  - Validates positive integral `Decimal` `principal_minor` and non-negative integral `Decimal` `dispute_fee_minor` (rejecting floats).
  - **Idempotency**:
    - If `dispute_id` already exists in `chargebacks`:
      - If `(order_id, principal_minor, dispute_fee_minor)` matches the stored row, return the existing `ChargebackResult` with `replayed=True` and **zero new ledger entries or tranche deductions**.
      - If any of those fields differ, raise `app.money.IdempotencyConflictError`.
  - Validates that `order_id` exists and `principal_minor <= order.gross_minor - sum(existing chargebacks.principal_minor for order_id)` (raises `app.money.ValidationError` otherwise).
  - Total recovery target: `total_obligation = principal_minor + dispute_fee_minor`.
  - **Deterministic 4-stage recovery waterfall**:
    - **Stage A (Order's own unreleased escrow)**: lock `HELD` tranches of `order_id` with `available_minor > 0` ordered by `(release_at DESC, tranche_id DESC)`. Deduct up to `remaining`, updating `available_minor -= take`, `clawed_back_minor += take`, setting `status = 'CLAWED_BACK'` if `available_minor == 0`, and recording rows in `chargeback_tranche_deductions`.
    - **Stage B (Merchant's other unreleased escrow in same currency)**: if `remaining > 0`, lock other `HELD` tranches for `(merchant_id, currency)` with `order_id != target_order_id` and `available_minor > 0`, ordered by `(release_at DESC, tranche_id DESC)`, deducting with the same rules.
    - **Stage C (Current `MERCHANT_PAYABLE`)**: if `remaining > 0`, query current `MERCHANT_PAYABLE:{merchant_id}:{currency}` balance; take `recovered_payable = min(remaining, max(Decimal("0"), payable_balance))`.
    - **Stage D (Carry-forward deficit)**: `deficit_minor = remaining - recovered_payable` -> debited to `CLAWBACK_RECEIVABLE:{merchant_id}:{currency}`.
  - Post balanced `CHARGEBACK_CLAWBACK` journal (`idempotency_key = f"CB:{dispute_id}"`):
    - `DR ESCROW_LIABILITY:{merchant_id}:{currency}` = `recovered_order_escrow + recovered_merchant_escrow` (if > 0)
    - `DR MERCHANT_PAYABLE:{merchant_id}:{currency}` = `recovered_payable` (if > 0)
    - `DR CLAWBACK_RECEIVABLE:{merchant_id}:{currency}` = `deficit_minor` (if > 0)
    - `CR CHARGEBACK_CLEARING:{currency}` = `principal_minor`
    - `CR PLATFORM_FEE_REVENUE:{currency}` = `dispute_fee_minor` (if > 0)
  - Persist the `chargebacks` record, persist `chargeback_tranche_deductions`, and mark `orders.status = 'DISPUTED'`.
- **`offset_clawback_receivable(session, merchant_id, currency, as_of, trigger_ref)`**:
  - Computes `receivable = get_account_balance(CLAWBACK_RECEIVABLE)` and `payable = get_account_balance(MERCHANT_PAYABLE)`.
  - Let `sweep = min(max(0, receivable), max(0, payable))`.
  - If `sweep > 0`, posts balanced `CLAWBACK_OFFSET` journal (`idempotency_key = f"OFFSET:{trigger_ref}:{merchant_id}:{currency}"`):
    - `DR MERCHANT_PAYABLE:{merchant_id}:{currency}` = `sweep`
    - `CR CLAWBACK_RECEIVABLE:{merchant_id}:{currency}` = `sweep`
  - Returns `sweep`.

### M4: Payout Batches & Idempotent Bank Reconciliation (`environment/app/payout_batch.py` + `environment/app/bank_recon.py`)

Note: Shared immutable dataclasses live in `environment/app/models.py`, escrow read/status helpers live in `environment/app/escrow_queries.py`, and `environment/app/bank_recon.py` re-exports `create_payout_batch` from `environment/app/payout_batch.py`.

- **`create_payout_batch(session, currency, batch_key, as_of)`**:
  - Idempotent per `(batch_key, currency)`: if payout instructions already exist for `(batch_key, currency)`, return them without re-disbursing.
  - Iterates over all merchants (ordered by `merchant_id ASC`):
    1. Calls `offset_clawback_receivable(session, merchant_id, currency, as_of, trigger_ref=f"BATCH:{batch_key}")`.
    2. Queries remaining `MERCHANT_PAYABLE:{merchant_id}:{currency}`.
    3. If `payable > 0`, inserts `payout_instructions` (`payout_ref = f"PO-{batch_key}-{merchant_id}-{currency}"`, `status = 'SENT_TO_BANK'`, `clawback_offset_minor = offset_amount`) and posts balanced `PAYOUT_DISBURSE` journal (`idempotency_key = f"PAYOUT:{payout_ref}"`):
       - `DR MERCHANT_PAYABLE:{merchant_id}:{currency}` = `payable`
       - `CR PAYOUT_IN_TRANSIT:{currency}` = `payable`
- **`reconcile_bank_file(session, file_id, lines, imported_at)`**:
  - Canonical SHA-256 fingerprint: sort lines by `(bank_line_id, entry_type, reference_id)` and hash UTF-8 lines formatted as `{bank_line_id}|{entry_type}|{reference_id}|{currency}|{amount_minor}|{value_date.isoformat()}` joined by `\n`.
  - **File-level idempotency**:
    - If `file_id` already exists in `bank_recon_files`:
      - Same `content_sha256` -> return stored summary with `replayed=True` and **zero ledger mutations**.
      - Different `content_sha256` -> raise `app.money.ReconConflictError`.
  - **Line-level 1-to-1 matching** (insert `bank_recon_files` first, then process each line in sorted `bank_line_id` order):
    - Rejects non-integral / float `amount_minor`.
    - Check if either `bank_line_id` OR `(entry_type, reference_id)` already has a `MATCHED` row in `bank_recon_items`:
      - If exact `(currency, amount_minor)` matches that prior `MATCHED` row -> insert item with `match_status = 'DUPLICATE_IGNORED'`, `ledger_journal_id = None` (zero ledger changes!).
      - Otherwise -> insert item with `match_status = 'CURRENCY_MISMATCH'` (if currency differs) or `'AMOUNT_MISMATCH'` (if amount differs), `ledger_journal_id = None`.
    - Otherwise look up target entity by `entry_type`:
      - `CAPTURE_SETTLED`: `orders.order_id == reference_id`; expected `(order.currency, order.gross_minor)`; journal `BANK_RECON_CAPTURE` (`idempotency_key = f"RECON:CAPTURE:{reference_id}"`, `DR BANK_SETTLEMENT_CASH` / `CR CLEARING_CASH`).
      - `PAYOUT_SETTLED`: `payout_instructions.payout_ref == reference_id`; expected `(payout.currency, payout.amount_minor)`; journal `BANK_RECON_PAYOUT` (`idempotency_key = f"RECON:PAYOUT:{reference_id}"`, `DR PAYOUT_IN_TRANSIT` / `CR BANK_SETTLEMENT_CASH`); updates `payout_instructions.status = 'SETTLED'`, `settled_at = imported_at`.
      - `CHARGEBACK_SETTLED`: `chargebacks.dispute_id == reference_id`; expected `(cb.currency, cb.principal_minor)`; journal `BANK_RECON_CHARGEBACK` (`idempotency_key = f"RECON:CHARGEBACK:{reference_id}"`, `DR CHARGEBACK_CLEARING` / `CR BANK_SETTLEMENT_CASH`).
    - If target not found -> `UNMATCHED_REFERENCE` (no ledger posting).
    - If currency differs -> `CURRENCY_MISMATCH` (no ledger posting).
    - If exact `Decimal` `amount_minor` differs -> `AMOUNT_MISMATCH` (no ledger posting).
    - On exact match -> post journal, insert `bank_recon_items` with `match_status = 'MATCHED'` and `ledger_journal_id = journal_id`.
  - Update `bank_recon_files` counts (`matched_count`, `duplicate_count`, `exception_count`) and return `ReconSummary`.

## API Endpoints (`environment/app/api.py`)

Ensure the FastAPI routes wire cleanly to the four modules:
- `GET /health`
- `GET /trial-balance`
- `POST /orders`, `GET /orders/{order_id}/escrow`
- `POST /clearing/release-due`
- `POST /chargebacks` (returns HTTP 409 on `IdempotencyConflictError`, HTTP 422 on `ValidationError`)
- `POST /payouts/batches`
- `POST /bank-recon/import` (returns HTTP 409 on `ReconConflictError`)
- `GET /merchants/{merchant_id}/summary`

## Hidden-Test Boundary & Constraints

- During evaluation, the grading harness runs offline against fresh PostgreSQL 16 databases containing BOTH the deterministic `seed=20265168` dataset (2,200 orders, 45 merchants, 3 currencies) AND unseen synthetic order/dispute/bank-file scenarios.
- Hidden evaluation tests are **not** mounted or accessible inside the solve workspace.
- Do not hardcode seeded IDs, totals, or shortcuts; do not modify `db/schema.sql` constraints to weaken conservation or uniqueness guarantees; do not introduce external network calls or floating-point arithmetic.
