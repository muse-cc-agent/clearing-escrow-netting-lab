# License and Provenance Statement

## Task Identification

| Field | Value |
| --- | --- |
| Task ID | `clearing_escrow_netting_lab` (Order `#16868`) |
| Track / Category | `B4` Payment Clearing & Cross-Module Feature Evolution (Expert) |
| Repository | `clearing_escrow_netting_lab/` |
| Delivery Date (UTC) | `2026-12-26` |
| Contributor | `MuseCCSolver <info@raphaphilippines.org>` |

## Originality and Provenance

All task specifications, starting workspace scaffolds (`environment/`), PostgreSQL schema (`environment/db/schema.sql`), deterministic synthetic dataset generator (`environment/fixtures/seed_escrow.py`, `seed=20265168`), reference solutions (`solution/reference.patch`, `solution/solve.sh`), grading and anti-cheat tests (`tests/`), milestone DAG and checkpoints (`milestones/`, `checkpoints/`), and audit harnesses (`audit/`) in this repository were authored clean-room by the contributor specifically for this delivery.

This delivery was not created by stripping implementations from an existing third-party repository or re-packaging confidential employer, client, or proprietary source code. All merchant identifiers, order schedules, dispute records, and bank settlement feeds are 100% synthetic and deterministically generated offline.

## License Grant and AI Training / Evaluation Rights

All original materials in this repository are licensed under the MIT License (full text below).

In addition to the permissions in the MIT License, the contributor grants the commissioning party, the platform, and their designated licensees a perpetual, irrevocable, worldwide, non-exclusive, royalty-free, transferable, and sublicensable license to use, copy, store, distribute, publicly display, modify, adapt, translate, reformat, and create derivative works from all original materials in this repository for:

- Training, pre-training, post-training, fine-tuning, reinforcement learning, and distillation of artificial intelligence and machine learning models.
- Automated and human benchmark evaluation, scoring, calibration, and safety or anti-cheat auditing.
- Redaction, re-packaging, synthetic augmentation, and incorporation into internal or commercial benchmark datasets.

## Data Hygiene and Compliance Attestation

Before delivery, the repository was scanned with `harbor_kit/check_licenses.py` (`--strict-unknown`). The contributor attests that this repository contains:

- No real production data, live PSP/bank accounts, customer records, or internal corporate logs.
- No live credentials, API tokens, cloud access keys, GitHub personal access tokens, or private cryptographic keys.
- No real personal identifying information (phone numbers, national IDs, physical addresses, or private emails).
- No unauthorized third-party proprietary code or strong copyleft dependencies (zero GPL, AGPL, or SSPL).

## Third-Party Dependencies and Assets

All external packages and base container images are pinned and documented below. See `audit/spdx_inventory.json` for the machine-readable SPDX inventory.

| Component | Version | Ecosystem | SPDX License | Source URL | Usage Scope |
| --- | --- | --- | --- | --- | --- |
| `python:3.12-slim` | `3.12` | Docker / Python | `PSF-2.0` | `https://hub.docker.com/_/python` | Offline Python runtime container |
| `postgres:16-alpine` | `16` | Docker / Database | `PostgreSQL` | `https://hub.docker.com/_/postgres` | Offline clearing ledger database |
| `fastapi` | `0.115.6` | Python | `MIT` | `https://pypi.org/project/fastapi/0.115.6/` | Clearing service HTTP/ASGI API |
| `uvicorn` | `0.32.1` | Python | `BSD-3-Clause` | `https://pypi.org/project/uvicorn/0.32.1/` | ASGI server |
| `pydantic` | `2.10.3` | Python | `MIT` | `https://pypi.org/project/pydantic/2.10.3/` | Request/response schema validation |
| `sqlalchemy` | `2.0.36` | Python | `MIT` | `https://pypi.org/project/SQLAlchemy/2.0.36/` | SQL execution and session management |
| `psycopg` | `3.2.3` | Python | `LGPL-3.0-only` | `https://pypi.org/project/psycopg/3.2.3/` | PostgreSQL 16 driver (weak copyleft, unmodified library dependency) |
| `pyyaml` | `6.0.2` | Python | `MIT` | `https://pypi.org/project/PyYAML/6.0.2/` | Harbor manifest & Compose parsing |
| `pytest` | `8.3.4` | Python | `MIT` | `https://pypi.org/project/pytest/8.3.4/` | Grading and anti-cheat test runner |
| `mutmut` | `3.2.3` | Python | `BSD-3-Clause` | `https://pypi.org/project/mutmut/3.2.3/` | Mutation testing toolchain |
| `ruff` | `0.8.4` | Python | `MIT` | `https://pypi.org/project/ruff/0.8.4/` | Static lint & formatting audit |

## Verification Artifacts

- `audit/compliance_scan.txt`: automated license policy, secret regex, and PII scan summary (zero hits).
- `audit/spdx_inventory.json`: structured SPDX dependency inventory.
- `audit/SHA256SUMS`: deterministic SHA-256 integrity manifest covering repository files.
- `audit/mutation_report.json`: domain mutation test results across M1-M4.
- `audit/milestones_report.json`, `milestones/DAG.json`, `milestones/trace.jsonl`: milestone DAG replay and telemetry validation.
- `audit/model_trial_log.jsonl` and `audit/anti_cheat_audit.md`: isolated model trial and anti-cheat audit records.

## MIT License

Copyright (c) 2026 MuseCCSolver

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
