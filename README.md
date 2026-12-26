# Clearing & Escrow Netting Lab (`clearing_escrow_netting_lab`)

Harbor Ultra Long Horizon benchmark for cross-module payment clearing evolution in Python 3.12 + PostgreSQL 16.

## Overview

Starting from Milestone M1 (deterministic escrow schedules and double-entry capture journals across 2,200 orders, 45 merchants, and 3 currencies from `seed=20265168`), the task requires evolving four tightly coupled modules with exact `Decimal` minor-unit conservation and zero trial-balance drift:

1. `environment/app/escrow_book.py`: Multi-tranche escrow release schedules and cross-module release orchestration.
2. `environment/app/commission_netter.py`: Progressive marginal volume-tier commission netting (`TIER_1` to `TIER_4`) with `ROUND_HALF_EVEN`.
3. `environment/app/chargeback_engine.py`: 4-stage dispute chargeback clawback waterfall, retry idempotency, and carry-forward receivable sweep.
4. `environment/app/bank_recon.py`: Clawback-offsetting payout batches and strict 1-to-1 idempotent bank settlement file reconciliation.

## Layout

- `task.yaml`, `instruction.md`: Harbor task manifest and clearing specification.
- `Dockerfile`, `docker-compose.yml`, `requirements.txt`, `requirements.lock`: Offline 2-container stack (`python:3.12-slim` + `postgres:16-alpine`) with internal-only networking and baked `/vendor/wheels`.
- `environment/`: Starting M1 baseline (`app/`, `db/schema.sql`, `fixtures/seed_escrow.py`).
- `solution/reference.patch`, `solution/solve.sh`: Reference cross-module evolution patch and idempotent apply script.
- `tests/test_outputs.py`, `tests/test_anti_cheat.py`: Coupled invariant verifier and anti-cheat suite.
- `milestones/DAG.json`, `milestones/trace.jsonl`, `checkpoints/m1..m4/`: Acyclic milestone DAG, incremental checkpoint verifiers, and execution telemetry.
- `audit/`: Reproducibility, mutation testing (`run_mutants.py`), negative controls, isolated model trial log, anti-cheat report, SPDX/secret/PII scan, and `SHA256SUMS`.
- `LICENSE_AND_PROVENANCE.md`: MIT license, AI training/eval/modification grant, and pinned dependency provenance.

## Verification

```bash
bash audit/verify_all.sh
```
