# Checkpoint M4: Payout Batching & Idempotent Bank Reconciliation

Applies `checkpoints/m4/m4.patch` (identical to `solution/reference.patch`) in an isolated workspace copy and verifies:
- Clawback-offsetting payout batches (`create_payout_batch`).
- Strict 1-to-1 bank settlement file matching (`reconcile_bank_file`) for captures, payouts, and chargebacks.
- Exact file replay no-op, tampered replay rejection, cross-file duplicate line ignoring, and full API lifecycle.
