# Checkpoint M1: Escrow Baseline

Validates the starting Harbor workspace (`environment/`):
- PostgreSQL 16 schema with `NUMERIC(20, 0)` minor-unit columns and DB constraints.
- Deterministic `seed=20265168` dataset (2,200 orders, 45 merchants, 3 currencies).
- Exact `Decimal` escrow release schedule conservation with zero float paths.
- Confirms M2-M4 evolution has not been prematurely applied in the starting baseline.
