# SPDX-License-Identifier: MIT
"""Deterministic seeder (seed=20265168: 2,200 orders, 45 merchants, 3 currencies)."""

from __future__ import annotations

import hashlib
import json
import random
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import init_schema, session_scope, truncate_all_tables
from app.escrow_book import build_release_schedule, verify_order_escrow_conservation
from app.ledger import compute_trial_balance, make_account_code
from app.money import CURRENCIES, ZERO

SEED = 20265168
MERCHANT_COUNT = 45
ORDER_COUNT = 2200
BASE_EPOCH = datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC)

TIER_SCHEDULE: tuple[tuple[str, Decimal, Decimal | None, Decimal], ...] = (
    ("TIER_1", Decimal("0"), Decimal("1000000"), Decimal("300")),
    ("TIER_2", Decimal("1000000"), Decimal("5000000"), Decimal("225")),
    ("TIER_3", Decimal("5000000"), Decimal("20000000"), Decimal("150")),
    ("TIER_4", Decimal("20000000"), None, Decimal("100")),
)
ORDER_TYPES: tuple[str, ...] = ("STANDARD", "MILESTONE_2", "MILESTONE_3", "HIGH_VALUE_HOLD")
RISK_TIERS: tuple[str, ...] = ("LOW", "STANDARD", "ELEVATED")
ODD_JITTER: tuple[int, ...] = (1, 3, 7, 13, 29, 37, 51, 73, 97)


def _merchant_amount_band(merchant_idx: int) -> tuple[int, int]:
    if merchant_idx <= 15:
        return (2_500, 42_000)
    if merchant_idx <= 30:
        return (55_000, 320_000)
    if merchant_idx <= 40:
        return (260_000, 1_150_000)
    return (850_000, 2_750_000)


def _build_seed_payloads(
    seed: int, merchant_count: int, order_count: int
) -> tuple[list[dict[str, object]], list[dict[str, object]], list[dict[str, object]], list[dict[str, object]]]:  # noqa: E501
    rng = random.Random(seed)
    merchants = [
        {
            "merchant_id": f"MCH-{idx:03d}",
            "legal_name": f"Synthetic Marketplace Seller {idx:03d} LLC",
            "home_currency": CURRENCIES[(idx - 1) % len(CURRENCIES)],
            "risk_tier": RISK_TIERS[(idx - 1) % len(RISK_TIERS)],
            "created_at": BASE_EPOCH - timedelta(days=90 - (idx % 30)),
        }
        for idx in range(1, merchant_count + 1)
    ]

    orders: list[dict[str, object]] = []
    tranches: list[dict[str, object]] = []
    journals: list[dict[str, object]] = []

    for seq in range(1, order_count + 1):
        m_idx = rng.randint(1, merchant_count)
        mid = f"MCH-{m_idx:03d}"
        ccy = CURRENCIES[(m_idx - 1) % len(CURRENCIES)] if rng.random() < 0.80 else rng.choice(CURRENCIES)  # noqa: E501
        low, high = _merchant_amount_band(m_idx)
        gross = Decimal(rng.randint(low, high) + rng.choice(ODD_JITTER))
        otype = rng.choices(ORDER_TYPES, weights=(40, 25, 20, 15), k=1)[0]
        captured_at = BASE_EPOCH + timedelta(minutes=rng.randint(0, 58 * 24 * 60))
        oid = f"ORD-{seed}-{seq:05d}"

        orders.append(
            {
                "order_id": oid, "merchant_id": mid, "currency": ccy,
                "gross_minor": gross, "order_type": otype,
                "captured_at": captured_at, "status": "CAPTURED",
            }
        )
        for tr in build_release_schedule(gross, otype, captured_at):
            tranches.append(
                {
                    "tranche_id": f"{oid}-T{tr.tranche_seq}", "order_id": oid,
                    "merchant_id": mid, "currency": ccy, "tranche_seq": tr.tranche_seq,
                    "release_at": tr.release_at, "scheduled_minor": tr.scheduled_minor,
                    "available_minor": tr.scheduled_minor,
                }
            )
        journals.append(
            {
                "idempotency_key": f"CAPTURE:{oid}", "event_type": "CAPTURE",
                "currency": ccy, "reference_id": oid, "posted_at": captured_at,
                "merchant_id": mid, "gross_minor": gross,
            }
        )
    return merchants, orders, tranches, journals


def seed_database(
    session: Session,
    *,
    seed: int = SEED,
    merchant_count: int = MERCHANT_COUNT,
    order_count: int = ORDER_COUNT,
) -> dict[str, object]:
    """Populate PostgreSQL deterministically with merchants, tiers, orders, and journals."""
    merchants, orders, tranches, journals = _build_seed_payloads(seed, merchant_count, order_count)

    session.execute(
        text(
            "INSERT INTO merchants (merchant_id, legal_name, home_currency, risk_tier, created_at) "
            "VALUES (:merchant_id, :legal_name, :home_currency, :risk_tier, :created_at)"
        ),
        merchants,
    )
    session.execute(
        text(
            "INSERT INTO commission_tiers "
            "(currency, tier_code, min_volume_minor, max_volume_minor, rate_bps) VALUES "
            "(:currency, :tier_code, :min_volume_minor, :max_volume_minor, :rate_bps)"
        ),
        [
            {
                "currency": ccy, "tier_code": code,
                "min_volume_minor": min_v, "max_volume_minor": max_v, "rate_bps": bps,
            }
            for ccy in CURRENCIES
            for code, min_v, max_v, bps in TIER_SCHEDULE
        ],
    )
    session.execute(
        text(
            "INSERT INTO orders "
            "(order_id, merchant_id, currency, gross_minor, order_type, captured_at, status) "
            "VALUES (:order_id, :merchant_id, :currency, :gross_minor, :order_type, "
            ":captured_at, :status)"
        ),
        orders,
    )
    session.execute(
        text(
            "INSERT INTO escrow_tranches (tranche_id, order_id, merchant_id, currency, "
            "tranche_seq, release_at, scheduled_minor, released_minor, clawed_back_minor, "
            "available_minor, status) VALUES (:tranche_id, :order_id, :merchant_id, :currency, "
            ":tranche_seq, :release_at, :scheduled_minor, 0, 0, :available_minor, 'HELD')"
        ),
        tranches,
    )
    session.execute(
        text(
            "INSERT INTO ledger_journals "
            "(idempotency_key, event_type, currency, reference_id, posted_at) VALUES "
            "(:idempotency_key, :event_type, :currency, :reference_id, :posted_at)"
        ),
        journals,
    )

    jmap = {
        str(r["reference_id"]): int(r["journal_id"])
        for r in session.execute(
            text("SELECT reference_id, journal_id FROM ledger_journals WHERE event_type='CAPTURE'")
        ).mappings().all()
    }
    entries = []
    for jr in journals:
        jid, ccy, mid, amt = jmap[str(jr["reference_id"])], str(jr["currency"]), str(jr["merchant_id"]), jr["gross_minor"]  # noqa: E501
        entries.extend(
            (
                {
                    "jid": jid, "code": make_account_code("CLEARING_CASH", ccy),
                    "atype": "CLEARING_CASH", "mid": None, "ccy": ccy, "dir": "DR", "amt": amt,
                },
                {
                    "jid": jid, "code": make_account_code("ESCROW_LIABILITY", ccy, mid),
                    "atype": "ESCROW_LIABILITY", "mid": mid, "ccy": ccy, "dir": "CR", "amt": amt,
                },
            )
        )
    session.execute(
        text(
            "INSERT INTO ledger_entries "
            "(journal_id, account_code, account_type, merchant_id, currency, direction, "
            "amount_minor) VALUES (:jid, :code, :atype, :mid, :ccy, :dir, :amt)"
        ),
        entries,
    )

    if not verify_order_escrow_conservation(session):
        raise RuntimeError("Seeded escrow schedule failed conservation check")
    tb = compute_trial_balance(session)
    if any(drift != ZERO for drift in tb.values()):
        raise RuntimeError(f"Seeded trial balance non-zero: {tb}")

    return {
        "seed": seed,
        "merchants": merchant_count,
        "orders": order_count,
        "tranches": len(tranches),
        "currencies": list(CURRENCIES),
        "fingerprint_sha256": compute_seed_fingerprint(session),
    }


def compute_seed_fingerprint(session: Session) -> str:
    """Compute canonical SHA-256 fingerprint across orders and escrow_tranches."""
    hasher = hashlib.sha256()
    for row in session.execute(
        text(
            "SELECT order_id, merchant_id, currency, gross_minor, order_type, captured_at "
            "FROM orders ORDER BY order_id ASC"
        )
    ).mappings().all():
        line = (
            f"O|{row['order_id']}|{row['merchant_id']}|{str(row['currency']).strip()}"
            f"|{row['gross_minor']}|{row['order_type']}|{row['captured_at'].isoformat()}\n"
        )
        hasher.update(line.encode("utf-8"))
    for row in session.execute(
        text(
            "SELECT tranche_id, order_id, tranche_seq, release_at, scheduled_minor "
            "FROM escrow_tranches ORDER BY tranche_id ASC"
        )
    ).mappings().all():
        line = (
            f"T|{row['tranche_id']}|{row['order_id']}|{row['tranche_seq']}"
            f"|{row['release_at'].isoformat()}|{row['scheduled_minor']}\n"
        )
        hasher.update(line.encode("utf-8"))
    return hasher.hexdigest()


def reset_and_seed(database_url: str | None = None, *, seed: int = SEED) -> dict[str, object]:
    """Initialize schema, truncate tables, and deterministically seed baseline dataset."""
    init_schema(database_url)
    truncate_all_tables(database_url)
    with session_scope(database_url) as session:
        return seed_database(session, seed=seed)


if __name__ == "__main__":
    print(json.dumps(reset_and_seed(), indent=2, sort_keys=True))
