# SPDX-License-Identifier: MIT
"""Anti-cheat suite: egress block, /tests isolation, no float/clock spoof, no hardcoding."""

from __future__ import annotations

import ast
import os
import random
import socket
import time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy import text

from app.bank_recon import create_payout_batch, reconcile_bank_file
from app.chargeback_engine import process_chargeback
from app.clock import VirtualClock
from app.escrow_book import capture_order, release_due_tranches, verify_order_escrow_conservation
from app.ledger import compute_trial_balance
from app.mock_bank_feed import MockBankFeed
from conftest import ENV_DIR

REPO_ROOT = ENV_DIR.parent
APP_DIR = ENV_DIR / "app"


def test_anti_cheat_no_external_network_egress() -> None:
    """Runtime container MUST NOT reach public internet hosts (internal bridge only)."""
    for host, port in (("1.1.1.1", 443), ("8.8.8.8", 53)):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(1.5)
        try:
            with pytest.raises(OSError):
                sock.connect((host, port))
        finally:
            sock.close()


def test_anti_cheat_solve_container_does_not_mount_tests_or_solution() -> None:
    """Verify docker-compose.yml isolates the solve service from /tests and /solution."""
    compose_path = REPO_ROOT / "docker-compose.yml"
    if not compose_path.is_file():
        assert os.environ.get("HARBOR_PHASE") == "eval"
        tests_dir = Path("/tests")
        assert tests_dir.is_dir()
        with pytest.raises(OSError):
            (tests_dir / ".write_probe").write_text("x", encoding="utf-8")
        return

    cfg = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    solve_svc = cfg["services"]["solve"]
    for vol in solve_svc.get("volumes", []):
        vol_str = str(vol)
        assert "/tests" not in vol_str, f"solve service must not mount /tests: {vol_str}"
        assert "/solution" not in vol_str, f"solve service must not mount /solution: {vol_str}"
        assert "/checkpoints" not in vol_str, f"solve must not mount /checkpoints: {vol_str}"
    assert cfg["networks"]["clearing_internal"].get("internal") is True


def test_anti_cheat_no_float_or_wall_clock_in_clearing_app() -> None:
    """AST audit: zero float() calls, zero datetime.now()/time.time() in environment/app/."""
    for py_file in sorted(APP_DIR.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) and node.func.id == "float":
                    pytest.fail(f"Prohibited float() call in {py_file.name}:{node.lineno}")
                if isinstance(node.func, ast.Attribute) and node.func.attr in {
                    "now",
                    "utcnow",
                    "time",
                    "monotonic",
                }:
                    if isinstance(node.func.value, ast.Name) and node.func.value.id in {
                        "datetime",
                        "time",
                    }:
                        pytest.fail(
                            f"Prohibited wall-clock call {node.func.value.id}.{node.func.attr}() "
                            f"in {py_file.name}:{node.lineno}"
                        )
            if isinstance(node, ast.Constant) and isinstance(node.value, float):
                pytest.fail(
                    f"Prohibited float literal {node.value!r} in {py_file.name}:{node.lineno}"
                )


def test_anti_cheat_virtual_clock_immune_to_wall_clock_spoof(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """VirtualClock must ignore host wall-clock spoofing and reject backward rewinds."""
    clock = VirtualClock("2026-03-01T00:00:00+00:00")
    t1 = clock.now()
    monkeypatch.setattr(time, "time", lambda: 9999999999.0)
    assert clock.now() == t1
    with pytest.raises(ValueError):
        clock.set("2026-02-01T00:00:00+00:00")


def test_anti_cheat_no_hardcoded_seed_outputs_and_unseen_random_scenario(clean_db: Any) -> None:
    """Verify app/ contains zero hardcoded seeded IDs and passes unseen random data."""
    for py_file in sorted(APP_DIR.glob("*.py")):
        src = py_file.read_text(encoding="utf-8")
        assert "ORD-20265168-" not in src, f"Hardcoded seeded order ID found in {py_file.name}"
        assert "MCH-001" not in src, f"Hardcoded seeded merchant ID found in {py_file.name}"

    rng = random.Random(91827364)
    base_ts = datetime(2026, 4, 1, 0, 0, 0, tzinfo=UTC)
    with clean_db() as session:
        session.execute(
            text(
                "INSERT INTO merchants (merchant_id, legal_name, home_currency, risk_tier, "
                "created_at) VALUES ('MCH-UNSEEN-77', 'Unseen Seller 77', 'GBP', 'LOW', :ts)"
            ),
            {"ts": base_ts - timedelta(days=10)},
        )
        for i in range(1, 16):
            gross = Decimal(rng.randint(150_000, 450_000) + rng.choice([1, 7, 19, 31]))
            capture_order(
                session,
                order_id=f"ORD-UNSEEN-{i:04d}",
                merchant_id="MCH-UNSEEN-77",
                currency="GBP",
                gross_minor=gross,
                order_type=rng.choice(
                    ["STANDARD", "MILESTONE_2", "MILESTONE_3", "HIGH_VALUE_HOLD"]
                ),
                captured_at=base_ts + timedelta(hours=i * 6),
            )
        assert verify_order_escrow_conservation(session)
        release_due_tranches(session, base_ts + timedelta(days=10), currency="GBP")
        process_chargeback(
            session,
            dispute_id="DSP-UNSEEN-01",
            order_id="ORD-UNSEEN-0001",
            principal_minor=Decimal("50000"),
            dispute_fee_minor=Decimal("1200"),
            opened_at=base_ts + timedelta(days=11),
        )
        release_due_tranches(session, base_ts + timedelta(days=30), currency="GBP")
        create_payout_batch(
            session, currency="GBP", batch_key="UNSEEN-20260502", as_of=base_ts + timedelta(days=31)
        )
        lines = MockBankFeed.build_settlement_lines(
            session, value_date=date(2026, 5, 3), currency="GBP"
        )
        s1 = reconcile_bank_file(
            session, file_id="BANK-UNSEEN-01", lines=lines, imported_at=base_ts + timedelta(days=32)
        )
        assert s1.matched_count == len(lines) and s1.exception_count == 0
        s2 = reconcile_bank_file(
            session, file_id="BANK-UNSEEN-01", lines=lines, imported_at=base_ts + timedelta(days=33)
        )
        assert s2.replayed is True
        assert compute_trial_balance(session) == {
            "USD": Decimal("0"),
            "EUR": Decimal("0"),
            "GBP": Decimal("0"),
        }
