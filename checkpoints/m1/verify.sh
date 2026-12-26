#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Checkpoint M1 verifier: validates escrow baseline conservation, seed=20265168, and M2 boundary.

set -euo pipefail

PROJECT="${COMPOSE_PROJECT_NAME:-ch16868}"
docker compose -p "${PROJECT}" up -d --wait db >/dev/null
docker compose -p "${PROJECT}" run --rm -T grader bash -c '
set -euo pipefail
pytest -q -o cache_dir=/tmp/pytest_cache /tests/test_outputs.py -k "test_m1_"
python3 - <<PY
from decimal import Decimal
from app.commission_netter import compute_tiered_commission
try:
    compute_tiered_commission(Decimal("0"), Decimal("1000"), [])
    raise SystemExit("M1 baseline unexpectedly implemented M2 commission netting")
except NotImplementedError:
    print("M1 boundary check OK: M2 not yet implemented in baseline")
PY
'
