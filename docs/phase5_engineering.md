# Phase 5 — Engineering validation

Started 2026-12-14 from approved Phase 4 commit 543ef7c434809486bc5b954ebfdaa457ec50cc60.

## Acceptance gates

- 5.1: **Validated on ARIA.** 34 tests passed with `-W error::DeprecationWarning` on Python 3.13.5, 61.42 seconds, zero warnings.
- 5.2: ARIA-reported direct versions recorded in `constraints/aria-py313-direct.txt`; CI validation pending. Not a transitive, hash-locked environment.
- 5.3: GitHub Actions synthetic-only CI implemented; hosted execution pending.
- 5.4: Python compilation check implemented; broader lint/format controls pending.
- 5.5: Six calendar edge-case tests validated; repository-safety unit tests added.
- 5.6: CLI failure handling and exit codes pending.
- 5.7: Tracked-file data protection implemented; local and CI validation pending.
- 5.8: Compare all 47 Phase 4 simulations against unchanged inputs and economic configurations before approval.

## Initial validation

Run from the repository root in the existing ARIA virtual environment:

```bash
python -m pytest -q -W error::DeprecationWarning
python -m pip check
python --version
python -m pip list --format=json
```

ARIA confirmed revision `c0e9808db2fa970a66ea737c91faa2b2087bfd52` on 2026-12-14, Python 3.13.5, strict test suite **34 passed in 61.42 seconds** with no deprecation warnings and `pip check` with no broken requirements. User-supplied package versions: numpy 2.5.5, pandas 2.3.3, PyYAML 6.0.4, pytest 9.2.0, yfinance 1.8.0, lxml 6.2.1, openpyxl 3.1.5. These seven direct versions are constrained for the CI reference environment, not the entire transitive dependency graph.

To test the added engineering checks locally:

```bash
python scripts/check_repository_safety.py
python -m compileall -q src scripts tests
python -m pytest -q -W error::DeprecationWarning
```

The GitHub Actions workflow runs on pushes to main and development branches, pull requests and explicit dispatch; it installs the reference direct versions, checks `pip check`, audits all tracked paths and runs synthetic/parser tests. It does **not** download market data, run exploratory performance jobs or publish user datasets. Wait for the GitHub-hosted job result before marking stages 5.2, 5.3 or 5.7 complete.

No code/data from the local environment is committed. Never add local paths or credentials to a dependency snapshot. The path guard is intentionally conservative: it rejects tracked .csv and .ipynb files, even synthetic ones, until an explicit reviewed exception is added. It cannot detect secrets in allowed textual source files, nor historical Git blobs; additional secret scanning and review are still necessary.

Final regression must compare daily equity, metrics, after-tax curves and trades, not just terminal wealth. Frozen strategy parameters remain unchanged. Phase 3B remains open and primary investment research remains blocked.

## GitHub-hosted CI issue (2026-12-14)

The initial GitHub Actions push run (ID 49225085038) failed during
`actions/setup-python` **before dependency installation or test execution**.
The job used Ubuntu 26.04.1 from the rolling `ubuntu-latest` label, and
`3.13.5` was unavailable for that image's x64 Python runtime. ARIA passed
37 tests, repository safety, compilation and `pip check` independently.

The workflow now explicitly uses `ubuntu-24.04`, retains exact Python
3.13.5 and the recorded direct dependency constraints, and upgrades GitHub
first-party checkout/setup-python actions to maintained Node 24 releases
(v6/v7). Hosted validation is pending the new workflow run. This change
does not modify investment logic or loosen test assertions.

