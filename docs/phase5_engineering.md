# Phase 5 — Engineering validation

Started 2026-12-14 from approved Phase 4 commit 543ef7c434809486bc5b954ebfdaa457ec50cc60.

## Acceptance gates

- 5.1: Date arithmetic compatibility candidate committed; strict regression validation pending.
- 5.2: Capture and review the tested environment; establish reproducible dependency constraints.
- 5.3: Synthetic-data CI, no live financial downloads.
- 5.4: Incremental lint and formatting checks.
- 5.5: Coverage and critical edge cases; six calendar tests added.
- 5.6: CLI failure handling and exit codes.
- 5.7: Guard against tracked private data and credentials.
- 5.8: Compare all 47 Phase 4 simulations against unchanged inputs and economic configurations before approval.

## Initial validation

Run from the repository root in the existing ARIA virtual environment:

```bash
python -m pytest -q -W error::DeprecationWarning
python -m pip check
python --version
python -m pip list --format=json
```

Expected: 34 passing tests, no deprecation warnings. The candidate fix is not yet verified on ARIA. Review dependency names and versions before creating a lock; do not publish private package information, local paths or credentials. Do not upgrade the environment before capturing the baseline.

Final regression must compare daily equity, metrics, after-tax curves and trades, not just terminal wealth. Frozen strategy parameters remain unchanged. Phase 3B remains open and primary investment research remains blocked.
