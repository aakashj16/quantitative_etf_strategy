# Local data directory

The repository intentionally contains **no provider market data**. `data/raw/` and `data/processed/` are for private local source snapshots and resulting research packages. Never commit Yahoo Finance exports, NSE reports, fund provider documents, private records or generated market-data files without an explicit licensing/security review.

## Expected engine data

The prepared-data adapter requires aligned daily matrices with the same dated index and all ten ETF columns for:

- `open.csv`, `high.csv`, `low.csv`, `close.csv`, `adj_close.csv`, `volume.csv`;
- `liquid_distributions_provisional.csv` (the `Distribution` column and identical date index);
- `quality.json` and `provenance.json` indicating **exploratory_audit / primary_ready=false**.

Reconstructed local Phase 3 snapshots can be organised into `data/processed/phase3_exploratory/lower/` and `upper/`. Distribution amounts are provisional and **not** certified LIQUIDBEES total returns or credited units.

See [reproducibility](../docs/reproducibility.md), [Phase 3 methodology](../docs/phase3_data_engineering.md) and [Phase 3B blockers](../docs/phase3_acceptance.md).

GitHub CI deliberately uses synthetic test fixtures rather than any licensed price dataset.
