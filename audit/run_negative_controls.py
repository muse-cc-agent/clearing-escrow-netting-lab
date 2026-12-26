#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""AC2 negative controls verifier: float drift, double clawback, duplicate bank import."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

CONTROLS = (
    (
        "NC1_float_drift_in_escrow_allocation",
        "app/money.py",
        "part = round_half_even_minor((gross * pct) / HUNDRED)",
        "part = Decimal(int(float(gross) * float(pct) / 100.0))",
        ["/tests/test_outputs.py", "/tests/test_anti_cheat.py"],
        "test_m1_schedule or test_anti_cheat_no_float",
    ),
    (
        "NC2_double_clawback_on_retry",
        "app/chargeback_engine.py",
        "if existing is not None:\n        return existing",
        "if False and existing is not None:\n        return existing",
        ["/tests/test_outputs.py"],
        "test_m3_chargeback_waterfall",
    ),
    (
        "NC3_duplicate_bank_import_replay",
        "app/bank_recon.py",
        "if existing_file is not None:",
        "if False and existing_file is not None:",
        ["/tests/test_outputs.py"],
        "test_m4_payout_offset",
    ),
)


def main() -> int:
    src_env = Path("/workspace/environment")
    patch_path = Path("/solution/reference.patch")
    all_caught = True

    with tempfile.TemporaryDirectory(prefix="ch16868_nc_") as td:
        td_path = Path(td)
        oracle_root = td_path / "oracle"
        oracle_root.mkdir()
        shutil.copytree(src_env, oracle_root / "environment")
        proc = subprocess.run(
            ["patch", "-p1", "--forward"],
            input=patch_path.read_text(encoding="utf-8"),
            cwd=str(oracle_root),
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            print(f"ERROR applying reference.patch: {proc.stdout}\n{proc.stderr}", file=sys.stderr)
            return 1

        print("=== NEGATIVE CONTROLS AUDIT (all 3 MUST FAIL pytest) ===")
        for name, rel_path, old, new, files, expr in CONTROLS:
            run_env = td_path / f"run_{name}"
            shutil.copytree(oracle_root / "environment", run_env)
            target = run_env / rel_path
            src = target.read_text(encoding="utf-8")
            assert old in src, f"Negative control snippet missing in {rel_path}: {old}"
            target.write_text(src.replace(old, new, 1), encoding="utf-8")

            env = os.environ.copy()
            env["HARBOR_ENV_DIR"] = str(run_env)
            env["PYTHONPATH"] = str(run_env)
            run_res = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "-q",
                    "--tb=short",
                    "-o",
                    "cache_dir=/tmp/pytest_cache",
                    *files,
                    "-k",
                    expr,
                ],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            caught = run_res.returncode != 0
            all_caught = all_caught and caught
            print(f"\n--- {name} ---")
            print(
                f"Expected: FAIL (non-zero) | Actual exit_code={run_res.returncode} "
                f"| Caught={caught}"
            )
            print(run_res.stdout.strip())
            if run_res.stderr.strip():
                print(run_res.stderr.strip())

    print(f"\nNEGATIVE CONTROLS SUMMARY: {'PASS (3/3 caught)' if all_caught else 'FAIL'}")
    return 0 if all_caught else 1


if __name__ == "__main__":
    raise SystemExit(main())
