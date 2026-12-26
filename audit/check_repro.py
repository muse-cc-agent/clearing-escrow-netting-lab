#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""AC1 reproducibility check: verifies deterministic seed=20265168 DB counts and SHA-256."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

_OVERRIDE_ENV = os.environ.get("HARBOR_ENV_DIR")
if _OVERRIDE_ENV:
    ENV_DIR = Path(_OVERRIDE_ENV)
elif Path("/workspace/environment").is_dir():
    ENV_DIR = Path("/workspace/environment")
else:
    ENV_DIR = Path(__file__).resolve().parent.parent / "environment"

if str(ENV_DIR) not in sys.path:
    sys.path.insert(0, str(ENV_DIR))

from fixtures.seed_escrow import MERCHANT_COUNT, ORDER_COUNT, SEED, reset_and_seed  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify deterministic seed=20265168 reproduction.")
    parser.add_argument(
        "--compare-hash",
        default=None,
        help="Optional expected SHA-256 fingerprint from a previous clean build.",
    )
    args = parser.parse_args()

    run1 = reset_and_seed(seed=SEED)
    run2 = reset_and_seed(seed=SEED)

    ok = (
        run1["fingerprint_sha256"] == run2["fingerprint_sha256"]
        and run1["merchants"] == MERCHANT_COUNT
        and run1["orders"] == ORDER_COUNT
        and run1["currencies"] == ["USD", "EUR", "GBP"]
    )
    if args.compare_hash and run1["fingerprint_sha256"] != args.compare_hash:
        ok = False

    payload = {
        "status": "PASS" if ok else "FAIL",
        "seed": SEED,
        "merchants": run1["merchants"],
        "orders": run1["orders"],
        "tranches": run1["tranches"],
        "currencies": run1["currencies"],
        "run1_sha256": run1["fingerprint_sha256"],
        "run2_sha256": run2["fingerprint_sha256"],
        "compare_hash": args.compare_hash,
    }
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
