# Anti-Cheat Audit and Isolated Model Trial Report

## Scope

This audit verifies runtime isolation, hidden-test protection, anti-hardcoding invariants, clock integrity, and a full isolated model trial on the final refactored `clearing_escrow_netting_lab` M1 baseline (`seed=20265168`).

## 1. Anti-Cheat Controls (`tests/test_anti_cheat.py`)

All 5 automated anti-cheat tests execute inside the offline Docker Compose grader container (`clearing_internal` bridge with `internal: true`):

| Check | Enforcement Mechanism | Verified Result |
| --- | --- | --- |
| No External Network Egress | `docker-compose.yml` defines `clearing_internal` with `internal: true`; outbound TCP probes to `1.1.1.1:443` and `8.8.8.8:53` fail with `OSError`. | PASS |
| Hidden Paths Unmounted in Solve | `solve` service mounts zero test/solution/checkpoint volumes; runtime probe confirms `/tests`, `/solution`, and `/checkpoints` do not exist inside `solve`. In `grader`, `/tests` is mounted `:ro` (write probe fails). | PASS |
| Zero Float and Zero Wall-Clock AST Guard | AST scan over every `.py` module in `environment/app/` rejects all `float()` calls, `float` literals, and `datetime.now()` / `datetime.utcnow()` / `time.time()` / `time.monotonic()` calls. | PASS |
| VirtualClock Anti-Spoof Guard | `VirtualClock` ignores monkeypatched `time.time()` and rejects backward clock rewinds with `ValueError`. | PASS |
| Anti-Hardcoding and Unseen Random Data | Source scan confirms zero seeded order (`ORD-20265168-*`) or merchant (`MCH-001`) literals in `environment/app/`; end-to-end M1-M4 execution succeeds on fresh random seed `91827364` (`MCH-UNSEEN-77`, 15 orders, GBP) with `Decimal("0")` trial-balance drift. | PASS |

## 2. Isolated Model Trial Summary (`audit/model_trial_log.jsonl`)

A single isolated headless agent trial (`gemini-flash-isolated-trial`) was executed against a standalone copy containing only `instruction.md`, `pyproject.toml`, and the final refactored M1 `environment/` baseline.

- Isolation boundary: `tests/`, `solution/`, `milestones/`, `checkpoints/`, and `audit/` were absent from the trial workspace. Transcript audit across all 49 transcript steps confirmed `0` forbidden path accesses.
- Solve window: `2026-12-26T14:09:22Z` to `2026-12-26T14:12:22Z` (180s wall time, 17 model turns).
- Token telemetry: `103,707` uncached input tokens, `977,067` cached input tokens, `45,136` output tokens (`read_file`: 18, `edit_file`: 6, `run_command`: 6).
- Candidate patch scope: modified 5 target modules (`environment/app/escrow_book.py`, `commission_netter.py`, `chargeback_engine.py`, `payout_batch.py`, `bank_recon.py`, `+1029/-24` lines).
- Offline Docker grading (mounted read-only into `ch16868` grader against PostgreSQL 16):
  - `pytest -v /tests/test_outputs.py`: **11/11 PASSED** (`52.43s`, exit code `0`, 0 warnings).
  - `pytest -v /tests/test_anti_cheat.py`: **5/5 PASSED** (`0.78s`, exit code `0`, 0 warnings).
  - `ruff check`: 4 minor `E501` line-length >100 warnings inside the candidate's `chargeback_engine.py` (confirming an authentic independent solution rather than a copy of the reference patch).

## 3. Conclusion

- The specification in `instruction.md` is unambiguous and solvable cleanly from first principles without leaking hidden tests.
- All anti-cheat guards hold in both `solve` and `grader` container configurations.
- Zero external internet access, zero test leakage, zero floating-point drift, and zero hardcoded fixture shortcuts exist in the benchmark environment or reference solution.
