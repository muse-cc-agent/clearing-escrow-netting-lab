# SPDX-License-Identifier: MIT
"""PostgreSQL 16 connection management and schema lifecycle utilities."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

DEFAULT_DATABASE_URL = "postgresql+psycopg://clearing:clearing_offline_dev@db:5432/clearing_lab"
SCHEMA_PATH = Path(__file__).resolve().parent.parent / "db" / "schema.sql"

_ENGINE_CACHE: dict[str, Engine] = {}


def get_database_url(database_url: str | None = None) -> str:
    return database_url or os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)


def get_engine(database_url: str | None = None) -> Engine:
    url = get_database_url(database_url)
    engine = _ENGINE_CACHE.get(url)
    if engine is None:
        engine = create_engine(url, pool_pre_ping=True, future=True)
        _ENGINE_CACHE[url] = engine
    return engine


def dispose_engines() -> None:
    for engine in _ENGINE_CACHE.values():
        engine.dispose()
    _ENGINE_CACHE.clear()


def make_session_factory(database_url: str | None = None) -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(database_url), expire_on_commit=False, future=True)


@contextmanager
def session_scope(database_url: str | None = None) -> Iterator[Session]:
    factory = make_session_factory(database_url)
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def init_schema(database_url: str | None = None) -> None:
    """Apply environment/db/schema.sql idempotently."""
    sql = SCHEMA_PATH.read_text(encoding="utf-8")
    engine = get_engine(database_url)
    with engine.begin() as conn:
        raw_conn = conn.connection
        with raw_conn.cursor() as cur:
            cur.execute(sql)


def truncate_all_tables(database_url: str | None = None) -> None:
    """Truncate all clearing tables in dependency order for deterministic resets."""
    engine = get_engine(database_url)
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                TRUNCATE TABLE
                    bank_recon_items,
                    bank_recon_files,
                    payout_instructions,
                    chargeback_tranche_deductions,
                    chargebacks,
                    commission_allocations,
                    merchant_volume_mtd,
                    ledger_entries,
                    ledger_journals,
                    escrow_tranches,
                    orders,
                    commission_tiers,
                    merchants
                RESTART IDENTITY CASCADE
                """
            )
        )
