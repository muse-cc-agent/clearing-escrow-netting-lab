-- Marketplace Clearing & Escrow Netting Lab Schema (PostgreSQL 16)
-- All monetary quantities use NUMERIC(20, 0) integer minor units (exact Decimal, zero float).

CREATE TABLE IF NOT EXISTS merchants (
    merchant_id TEXT PRIMARY KEY,
    legal_name TEXT NOT NULL,
    home_currency CHAR(3) NOT NULL CHECK (home_currency IN ('USD', 'EUR', 'GBP')),
    risk_tier TEXT NOT NULL CHECK (risk_tier IN ('LOW', 'STANDARD', 'ELEVATED')),
    created_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS commission_tiers (
    tier_id SERIAL PRIMARY KEY,
    currency CHAR(3) NOT NULL CHECK (currency IN ('USD', 'EUR', 'GBP')),
    tier_code TEXT NOT NULL,
    min_volume_minor NUMERIC(20, 0) NOT NULL CHECK (min_volume_minor >= 0),
    max_volume_minor NUMERIC(20, 0) CHECK (max_volume_minor IS NULL OR max_volume_minor > min_volume_minor),
    rate_bps NUMERIC(10, 4) NOT NULL CHECK (rate_bps >= 0 AND rate_bps <= 10000),
    UNIQUE (currency, tier_code),
    UNIQUE (currency, min_volume_minor)
);

CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    merchant_id TEXT NOT NULL REFERENCES merchants(merchant_id),
    currency CHAR(3) NOT NULL CHECK (currency IN ('USD', 'EUR', 'GBP')),
    gross_minor NUMERIC(20, 0) NOT NULL CHECK (gross_minor > 0),
    order_type TEXT NOT NULL CHECK (order_type IN ('STANDARD', 'MILESTONE_2', 'MILESTONE_3', 'HIGH_VALUE_HOLD')),
    captured_at TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('CAPTURED', 'PARTIALLY_RELEASED', 'RELEASED', 'DISPUTED'))
);

CREATE INDEX IF NOT EXISTS idx_orders_merchant_currency ON orders (merchant_id, currency);

CREATE TABLE IF NOT EXISTS escrow_tranches (
    tranche_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL REFERENCES orders(order_id),
    merchant_id TEXT NOT NULL REFERENCES merchants(merchant_id),
    currency CHAR(3) NOT NULL CHECK (currency IN ('USD', 'EUR', 'GBP')),
    tranche_seq INT NOT NULL CHECK (tranche_seq >= 1),
    release_at TIMESTAMPTZ NOT NULL,
    scheduled_minor NUMERIC(20, 0) NOT NULL CHECK (scheduled_minor > 0),
    released_minor NUMERIC(20, 0) NOT NULL DEFAULT 0 CHECK (released_minor >= 0),
    clawed_back_minor NUMERIC(20, 0) NOT NULL DEFAULT 0 CHECK (clawed_back_minor >= 0),
    available_minor NUMERIC(20, 0) NOT NULL CHECK (available_minor >= 0),
    status TEXT NOT NULL CHECK (status IN ('HELD', 'RELEASED', 'CLAWED_BACK')),
    released_at TIMESTAMPTZ,
    CHECK (released_minor + clawed_back_minor + available_minor = scheduled_minor),
    UNIQUE (order_id, tranche_seq)
);

CREATE INDEX IF NOT EXISTS idx_tranches_due ON escrow_tranches (status, release_at, tranche_id);
CREATE INDEX IF NOT EXISTS idx_tranches_merchant_held ON escrow_tranches (merchant_id, currency, status, release_at DESC, tranche_id DESC);

CREATE TABLE IF NOT EXISTS ledger_journals (
    journal_id BIGSERIAL PRIMARY KEY,
    idempotency_key TEXT NOT NULL UNIQUE,
    event_type TEXT NOT NULL CHECK (
        event_type IN (
            'CAPTURE',
            'RELEASE_NETTING',
            'CHARGEBACK_CLAWBACK',
            'CLAWBACK_OFFSET',
            'PAYOUT_DISBURSE',
            'BANK_RECON_CAPTURE',
            'BANK_RECON_PAYOUT',
            'BANK_RECON_CHARGEBACK'
        )
    ),
    currency CHAR(3) NOT NULL CHECK (currency IN ('USD', 'EUR', 'GBP')),
    reference_id TEXT NOT NULL,
    posted_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS ledger_entries (
    entry_id BIGSERIAL PRIMARY KEY,
    journal_id BIGINT NOT NULL REFERENCES ledger_journals(journal_id),
    account_code TEXT NOT NULL,
    account_type TEXT NOT NULL CHECK (
        account_type IN (
            'CLEARING_CASH',
            'BANK_SETTLEMENT_CASH',
            'ESCROW_LIABILITY',
            'MERCHANT_PAYABLE',
            'PLATFORM_FEE_REVENUE',
            'CLAWBACK_RECEIVABLE',
            'CHARGEBACK_CLEARING',
            'PAYOUT_IN_TRANSIT'
        )
    ),
    merchant_id TEXT REFERENCES merchants(merchant_id),
    currency CHAR(3) NOT NULL CHECK (currency IN ('USD', 'EUR', 'GBP')),
    direction TEXT NOT NULL CHECK (direction IN ('DR', 'CR')),
    amount_minor NUMERIC(20, 0) NOT NULL CHECK (amount_minor > 0)
);

CREATE INDEX IF NOT EXISTS idx_ledger_entries_account ON ledger_entries (account_code);
CREATE INDEX IF NOT EXISTS idx_ledger_entries_journal ON ledger_entries (journal_id);
CREATE INDEX IF NOT EXISTS idx_ledger_entries_currency ON ledger_entries (currency, direction);

CREATE TABLE IF NOT EXISTS merchant_volume_mtd (
    merchant_id TEXT NOT NULL REFERENCES merchants(merchant_id),
    currency CHAR(3) NOT NULL CHECK (currency IN ('USD', 'EUR', 'GBP')),
    month_key CHAR(7) NOT NULL,
    released_volume_minor NUMERIC(20, 0) NOT NULL DEFAULT 0 CHECK (released_volume_minor >= 0),
    PRIMARY KEY (merchant_id, currency, month_key)
);

CREATE TABLE IF NOT EXISTS commission_allocations (
    allocation_id BIGSERIAL PRIMARY KEY,
    tranche_id TEXT NOT NULL REFERENCES escrow_tranches(tranche_id),
    merchant_id TEXT NOT NULL REFERENCES merchants(merchant_id),
    currency CHAR(3) NOT NULL CHECK (currency IN ('USD', 'EUR', 'GBP')),
    month_key CHAR(7) NOT NULL,
    tier_code TEXT NOT NULL,
    slice_minor NUMERIC(20, 0) NOT NULL CHECK (slice_minor > 0),
    rate_bps NUMERIC(10, 4) NOT NULL CHECK (rate_bps >= 0 AND rate_bps <= 10000),
    fee_minor NUMERIC(20, 0) NOT NULL CHECK (fee_minor >= 0),
    journal_id BIGINT NOT NULL REFERENCES ledger_journals(journal_id),
    UNIQUE (tranche_id, tier_code)
);

CREATE TABLE IF NOT EXISTS chargebacks (
    dispute_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL REFERENCES orders(order_id),
    merchant_id TEXT NOT NULL REFERENCES merchants(merchant_id),
    currency CHAR(3) NOT NULL CHECK (currency IN ('USD', 'EUR', 'GBP')),
    principal_minor NUMERIC(20, 0) NOT NULL CHECK (principal_minor > 0),
    dispute_fee_minor NUMERIC(20, 0) NOT NULL DEFAULT 0 CHECK (dispute_fee_minor >= 0),
    reason_code TEXT NOT NULL,
    opened_at TIMESTAMPTZ NOT NULL,
    recovered_order_escrow_minor NUMERIC(20, 0) NOT NULL DEFAULT 0 CHECK (recovered_order_escrow_minor >= 0),
    recovered_merchant_escrow_minor NUMERIC(20, 0) NOT NULL DEFAULT 0 CHECK (recovered_merchant_escrow_minor >= 0),
    recovered_payable_minor NUMERIC(20, 0) NOT NULL DEFAULT 0 CHECK (recovered_payable_minor >= 0),
    deficit_minor NUMERIC(20, 0) NOT NULL DEFAULT 0 CHECK (deficit_minor >= 0),
    journal_id BIGINT NOT NULL REFERENCES ledger_journals(journal_id),
    CHECK (
        recovered_order_escrow_minor
        + recovered_merchant_escrow_minor
        + recovered_payable_minor
        + deficit_minor
        = principal_minor + dispute_fee_minor
    )
);

CREATE TABLE IF NOT EXISTS chargeback_tranche_deductions (
    deduction_id BIGSERIAL PRIMARY KEY,
    dispute_id TEXT NOT NULL REFERENCES chargebacks(dispute_id),
    tranche_id TEXT NOT NULL REFERENCES escrow_tranches(tranche_id),
    deducted_minor NUMERIC(20, 0) NOT NULL CHECK (deducted_minor > 0),
    UNIQUE (dispute_id, tranche_id)
);

CREATE TABLE IF NOT EXISTS payout_instructions (
    payout_ref TEXT PRIMARY KEY,
    batch_key TEXT NOT NULL,
    merchant_id TEXT NOT NULL REFERENCES merchants(merchant_id),
    currency CHAR(3) NOT NULL CHECK (currency IN ('USD', 'EUR', 'GBP')),
    amount_minor NUMERIC(20, 0) NOT NULL CHECK (amount_minor > 0),
    clawback_offset_minor NUMERIC(20, 0) NOT NULL DEFAULT 0 CHECK (clawback_offset_minor >= 0),
    status TEXT NOT NULL CHECK (status IN ('SENT_TO_BANK', 'SETTLED')),
    created_at TIMESTAMPTZ NOT NULL,
    settled_at TIMESTAMPTZ,
    disburse_journal_id BIGINT NOT NULL REFERENCES ledger_journals(journal_id),
    UNIQUE (batch_key, merchant_id, currency)
);

CREATE TABLE IF NOT EXISTS bank_recon_files (
    file_id TEXT PRIMARY KEY,
    content_sha256 CHAR(64) NOT NULL,
    line_count INT NOT NULL CHECK (line_count >= 0),
    matched_count INT NOT NULL DEFAULT 0 CHECK (matched_count >= 0),
    duplicate_count INT NOT NULL DEFAULT 0 CHECK (duplicate_count >= 0),
    exception_count INT NOT NULL DEFAULT 0 CHECK (exception_count >= 0),
    imported_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS bank_recon_items (
    item_id BIGSERIAL PRIMARY KEY,
    file_id TEXT NOT NULL REFERENCES bank_recon_files(file_id),
    bank_line_id TEXT NOT NULL,
    entry_type TEXT NOT NULL CHECK (entry_type IN ('CAPTURE_SETTLED', 'PAYOUT_SETTLED', 'CHARGEBACK_SETTLED')),
    reference_id TEXT NOT NULL,
    currency CHAR(3) NOT NULL CHECK (currency IN ('USD', 'EUR', 'GBP')),
    amount_minor NUMERIC(20, 0) NOT NULL CHECK (amount_minor > 0),
    value_date DATE NOT NULL,
    match_status TEXT NOT NULL CHECK (
        match_status IN (
            'MATCHED',
            'DUPLICATE_IGNORED',
            'UNMATCHED_REFERENCE',
            'AMOUNT_MISMATCH',
            'CURRENCY_MISMATCH'
        )
    ),
    ledger_journal_id BIGINT REFERENCES ledger_journals(journal_id),
    UNIQUE (file_id, bank_line_id)
);

-- Strict 1-to-1 bank reconciliation enforcement at the database level
CREATE UNIQUE INDEX IF NOT EXISTS uq_bank_recon_matched_ref
    ON bank_recon_items (entry_type, reference_id)
    WHERE match_status = 'MATCHED';

CREATE UNIQUE INDEX IF NOT EXISTS uq_bank_recon_matched_line
    ON bank_recon_items (bank_line_id)
    WHERE match_status = 'MATCHED';
