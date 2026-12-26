# Checkpoint M3: Dispute Chargeback Clawbacks & Carry-Forward Offset

Applies `checkpoints/m3/m3.patch` in an isolated workspace copy and verifies:
- 4-stage recovery waterfall (order escrow DESC, merchant escrow DESC, payable, CLAWBACK_RECEIVABLE).
- Dispute retry idempotency and 409 conflict rejection on altered retries.
- Partial tranche release coupling and automatic clawback carry-forward sweep on subsequent releases.
