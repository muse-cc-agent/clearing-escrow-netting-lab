# SPDX-License-Identifier: MIT
"""Shared PostgreSQL 16 and ASGI test fixtures for clearing_escrow_netting_lab."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text

WORKSPACE_ENV = Path("/workspace/environment")
LOCAL_ENV = Path(__file__).resolve().parent.parent / "environment"
_OVERRIDE_ENV = os.environ.get("HARBOR_ENV_DIR")
if _OVERRIDE_ENV:
    ENV_DIR = Path(_OVERRIDE_ENV)
else:
    ENV_DIR = WORKSPACE_ENV if WORKSPACE_ENV.is_dir() else LOCAL_ENV
if str(ENV_DIR) not in sys.path:
    sys.path.insert(0, str(ENV_DIR))

from app.db import init_schema, session_scope, truncate_all_tables  # noqa: E402
from fixtures.seed_escrow import TIER_SCHEDULE, seed_database  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def ensure_schema() -> None:
    init_schema()


@pytest.fixture()
def clean_db():
    """Fresh schema with commission tiers and three test merchants (fast ~15ms reset)."""
    truncate_all_tables()
    with session_scope() as session:
        base_ts = datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC)
        for mid, ccy in (("MCH-TEST-A", "USD"), ("MCH-TEST-B", "EUR"), ("MCH-TEST-C", "GBP")):
            session.execute(
                text(
                    "INSERT INTO merchants (merchant_id, legal_name, home_currency, "
                    "risk_tier, created_at) VALUES (:mid, :name, :ccy, 'STANDARD', :ts)"
                ),
                {"mid": mid, "name": f"Test Merchant {mid}", "ccy": ccy, "ts": base_ts},
            )
        for ccy in ("USD", "EUR", "GBP"):
            for tier_code, min_v, max_v, rate_bps in TIER_SCHEDULE:
                session.execute(
                    text(
                        "INSERT INTO commission_tiers (currency, tier_code, min_volume_minor, "
                        "max_volume_minor, rate_bps) VALUES (:ccy, :code, :min_v, :max_v, :bps)"
                    ),
                    {
                        "ccy": ccy,
                        "code": tier_code,
                        "min_v": min_v,
                        "max_v": max_v,
                        "bps": rate_bps,
                    },
                )
    return session_scope


@pytest.fixture()
def seeded_db():
    """Full deterministic seed=20265168 dataset (2,200 orders, 45 merchants, 3 currencies)."""
    truncate_all_tables()
    with session_scope() as session:
        return seed_database(session)


def asgi_call(
    asgi_app: Any,
    method: str,
    path: str,
    *,
    payload: dict[str, Any] | None = None,
    query_string: str = "",
) -> tuple[int, dict[str, Any]]:
    """Invoke a FastAPI ASGI app in-process with zero external HTTP client dependencies."""
    body_bytes = json.dumps(payload).encode("utf-8") if payload is not None else b""
    headers = [(b"host", b"testserver")]
    if payload is not None:
        headers.append((b"content-type", b"application/json"))
        headers.append((b"content-length", str(len(body_bytes)).encode("ascii")))

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method.upper(),
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": query_string.encode("ascii"),
        "headers": headers,
        "client": ("127.0.0.1", 0),
        "server": ("testserver", 80),
    }

    sent_body = False
    status_code = 500
    response_chunks: list[bytes] = []

    async def receive() -> dict[str, Any]:
        nonlocal sent_body
        if not sent_body:
            sent_body = True
            return {"type": "http.request", "body": body_bytes, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        nonlocal status_code
        if message["type"] == "http.response.start":
            status_code = int(message["status"])
        elif message["type"] == "http.response.body":
            response_chunks.append(message.get("body", b""))

    asyncio.run(asgi_app(scope, receive, send))
    raw_resp = b"".join(response_chunks).decode("utf-8")
    return status_code, json.loads(raw_resp) if raw_resp else {}


def assert_zero_trial_balance(session: Any) -> None:
    from app.ledger import compute_trial_balance

    tb = compute_trial_balance(session)
    assert tb == {"USD": Decimal("0"), "EUR": Decimal("0"), "GBP": Decimal("0")}, (
        f"Non-zero trial balance drift: {tb}"
    )
