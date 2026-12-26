# Checkpoint M2: Progressive Volume-Tier Commission Netting

Applies `checkpoints/m2/m2.patch` in an isolated workspace copy and verifies:
- Marginal bracket splitting across `TIER_1`..`TIER_4` with `ROUND_HALF_EVEN`.
- Atomic MTD volume updates and idempotent `net_and_release_tranche`.
- Full 2,200-order release with zero trial-balance drift across USD, EUR, and GBP.
