# Phase 5 — Engineering validation

**Current decision record (2026-12-14):** The final ARIA checks and GitHub Actions completed successfully. [Engineering acceptance review](phase5_acceptance.md) documents exact evidence, remaining limitations and the explicit owner approval gate. The sections below preserve the chronological implementation log.

Started 2026-12-14 from approved Phase 4 commit 543ef7c434809486bc5b954ebfdaa457ec50cc60.

## Acceptance gates

- 5.1: **Validated on ARIA.** 34 tests passed with `-W error::DeprecationWarning` on Python 3.13.5, 61.42 seconds, zero warnings.
- 5.2: **Reference environment validated in GitHub CI**: exact ARIA-tested direct versions on Python 3.13.5/Ubuntu 24.04. A hash-locked transitive environment is still pending.
- 5.3: **Validated**: GitHub Actions run 49226264426 succeeded, including all dependency, safety, compilation and strict pytest steps.
- 5.4: **Validated** severe-error Ruff lint on ARIA and GitHub CI; full formatting and style standardisation remain pending.
- 5.5: Calendar, repository-safety, manifest compatibility and CLI tests validated (48 strict tests). Coverage measurement now added to CI; baseline measurement pending.
- 5.6: **Validated**: CLI failure-path tests included in the 48 passing ARIA tests and successful CI workflow.
- 5.7: **Initial tracked-path protection validated** on ARIA and CI. High-confidence tracked-text secret signatures now added; CI validation pending, historical secrets remain out of scope.
- 5.8: **Validated on ARIA**: all 47 Phase 4 models and 72 CSV outputs matched byte-for-byte across five original-vs-current experiment groups.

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

The GitHub Actions workflow runs on pushes to main and development branches, pull requests and explicit dispatch; it installs the reference direct versions, checks `pip check`, audits all tracked paths and runs synthetic/parser tests. It does **not** download market data, run exploratory performance jobs or publish user datasets. The GitHub-hosted run 49226264426 passed all CI job steps on 2026-12-14. Direct dependency constraints do not yet constitute a full transitive hash-locked dependency environment.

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


## Phase 4 to Phase 5 behavioural regression

The byte-for-byte comparator `scripts/compare_experiment_runs.py` compares each original Phase 4 manifest with a fresh Phase 5 experiment directory. It checks that input SHA256 fingerprints, all frozen economic configurations, dates, scenario and slippage settings match, and that all reported CSV output bytes match exactly. This covers portfolio metrics, daily equity curves, after-tax curves, drawdowns, rolling returns and trade logs. It explicitly permits a changed Git commit, because the revision is expected to differ for an engineering-only refactor. This criterion is deliberately stricter than approximate terminal-value equality.

From the repository root on ARIA, with the original Phase 4 output directories and Phase 3 provisional data retained:

```bash
for scenario in lower upper; do
  python scripts/run_experiments.py --prepared "data/processed/phase3_exploratory/$scenario" --output "outputs/phase5_regression_$scenario" --exploratory --include-ablation || break
  python scripts/compare_experiment_runs.py --baseline "outputs/phase4_$scenario" --candidate "outputs/phase5_regression_$scenario" || break
done

for bps in 5 20 30; do
  python scripts/run_experiments.py --prepared data/processed/phase3_exploratory/lower --output "outputs/phase5_slippage_${bps}bps" --exploratory --slippage-bps "$bps" || break
  python scripts/compare_experiment_runs.py --baseline "outputs/phase4_slippage_${bps}bps" --candidate "outputs/phase5_slippage_${bps}bps" || break
done
```

This yields five checked experiment groups covering the 47 original portfolio simulations. All local outputs remain ignored by Git. Do not use `--output` paths that already exist; this runner explicitly refuses overwrites. Any mismatch must be investigated; never relax the comparator merely to obtain a pass. Phase 3B remains open.


## Regression manifest compatibility, 2026-12-14

ARIA ran 41 strict tests successfully in 246.10 seconds. The first
lower-scenario rerun of 16 models completed, but its comparison stopped at
`Experiment contract changed: slippage_sensitivity_bps`: the earliest Phase
4 baseline predates the optional metadata field and omits it, while the new
runner records JSON `null`. The historical absence and explicit null both
mean no diagnostic override. The real slippage rate remains protected by the
byte-for-byte `model_configs` comparison. The comparator was amended to
normalize **only this missing optional field** and to reject any non-null
slippage mismatch; required contract fields and output hashes still fail closed.

All three slippage sensitivity comparisons passed exactly (five models and
ten CSVs per scenario): 5, 20 and 30 bps. That confirms 15/47 simulations.
The lower run is already present at `outputs/phase5_regression_lower`.
Do **not** rerun the same output path; recheck it using:

```bash
python scripts/compare_experiment_runs.py --baseline outputs/phase4_lower --candidate outputs/phase5_regression_lower
python scripts/run_experiments.py --prepared data/processed/phase3_exploratory/upper --output outputs/phase5_regression_upper --exploratory --include-ablation
python scripts/compare_experiment_runs.py --baseline outputs/phase4_upper --candidate outputs/phase5_regression_upper
```

ARIA reported both lower and upper 16-model groups passing with 21 byte-identical CSV files each, plus all three five-model slippage groups with ten byte-identical CSV files each. No further Phase 4 reruns are required for this acceptance criterion.
The strict full suite is expected to have 44 tests after the three new
metadata compatibility checks. Do not change or overwrite baseline Phase 4
outputs.

## Full Phase 5 behavioural regression acceptance (2026-12-14)

User-provided ARIA terminal output from commit `14844bf3614fc1256958ee34f1922c79ee4638fe`:
- `python -m pytest -q -W error::DeprecationWarning`: **44 passed in 62.87 seconds**, no warnings.
- `lower`: 16 models, 21 CSV files byte-identical.
- `upper`: 16 models, 21 CSV files byte-identical.
- 5-bp, 20-bp, 30-bp slippage runs: each five models, ten CSV files byte-identical.
- **47/47 historical simulations and 72/72 output CSVs** identical. This includes full daily equity/after-tax curves and order logs, not only terminal results.
- GitHub Actions run `49231141538` for the tested commit: **success**.

These checks demonstrate stability against the **frozen exploratory Phase 4 dataset**, not correctness of the financial-data source or future investment performance.

## New engineering checks (validation pending)

The next commit adds Ruff, pinned to 0.17.7, as a development-only dependency. CI first checks severe syntax/undefined-name rules across all Python sources, then selected import/style and severe-error rules on the maintained engineering entry points. These are incremental linting gates, not a claim that the entire legacy codebase is fully formatted. On ARIA, install the new development dependency with `python -m pip install -e '.[dev,data]' -c constraints/aria-py313-direct.txt`; this does not require changing NumPy, Pandas or other pinned direct dependencies. Strict tests should then report **48 passes**.

For expected invalid input, the `run_experiments.py` and `analyze_experiments.py` CLIs now print a concise failure to stderr and exit 2 rather than displaying a traceback. Unexpected programming exceptions still surface rather than being disguised. The successful CLI output, economic logic and experiment CSV format remain unchanged. Four subprocess tests cover these failure modes. Phase 3B remains open.

## Engineering validation evidence — 2026-12-14

On commit `11e0dd0e7a0ff5c6694abd1e32d4d345c9f03b7a`, the user reported:
- `ruff check --select E9,F63,F7,F82 src scripts tests`: all checks passed;
- `check_repository_safety.py`: passed;
- `pytest -q -W error::DeprecationWarning`: **48 passed, 66.20 seconds**;
- `pip check`: no broken requirements.

GitHub Actions `49232276736`: **completed successfully**, including severe lint, safety and strict pytest. No new trading engine changes.

## Branch-coverage and tracked-text controls (validation pending)

Phase 5 now measures branch coverage across the `quantitative_etf` package with pytest-cov 7.1.0 and emits an ephemeral `coverage.xml` report in CI. A coverage percentage threshold is intentionally *not* enforced until a real baseline can be reviewed, avoiding an arbitrary and misleading pass/fail number. Subprocess CLIs are not necessarily included in Python package coverage with pytest-cov 7.x. This is an engineering test diagnostic, not proof of risk-management correctness.

The tracked-file safeguard now scans eligible text source/docs for high-confidence AWS, GitHub token and private-key signatures. It reports only the path and pattern name, never matching token content. It fails closed on unreadable or oversized tracked text files. This is not comprehensive secret detection, does not scan all Git history, and cannot substitute for a dedicated security audit or credential rotation.

ARIA verification after syncing the new commit:

```bash
python -m pip install -e '.[dev,data]' -c constraints/aria-py313-direct.txt
python scripts/check_repository_safety.py
python -m pytest -q -W error::DeprecationWarning --cov=quantitative_etf --cov-branch --cov-report=term-missing:skip-covered
```

Expected: **52 passing tests**, subject to host verification. Compare the observed coverage baseline before deciding a meaningful coverage threshold. All experiment artifacts must remain local and untracked. Phase 3B is still open.

## Coverage baseline and risk-prioritised tests (2026-12-14)

ARIA reported **52 strict tests passed in 96.27 seconds, 72% overall
branch-inclusive coverage**, no deprecation warnings, and no broken dependencies.
The tracked-file and high-confidence signature checks also passed.

Critical module coverage: portfolio 96%, backtest 94%, execution 87%,
risk management 76%, taxation 74%, data validation 72%, strategy 62%.
The exploratory data orchestration `data_pipeline.py` had 0% coverage,
though the separate Phase 3 finalizer already has independent tests.
We prioritised four synthetic integration tests for the preparation
orchestrator: missing MID150BEES repair and provisional gating; calendar
session reconciliation; exclusion reasons and output immutability; and
split warnings plus multiple-provider provenance. These tests include
no external requests or licensed data and are **not yet validated**.

Subsequent priority: risk-state transitions, tax decision paths, and
data validation failures. Do not enforce an arbitrary coverage minimum
or weaken safety logic to increase coverage. Primary research remains
blocked pending Phase 3B.

## Financial safety branch tests — candidate, 2026-12-14

GitHub Actions run 49279867153 passed on the synthetic data preparation test commit,
and ARIA subsequently reported **56 tests passed** with no deprecation warnings.
Branch-inclusive coverage increased from 72% to **76%**, with
`data_pipeline.py` moving from 0% to **92%**. No broad coverage target is set.

The next candidate tests validate safety invariants on synthetic positions and tax
lots: a stale buy cannot bypass SURVIVAL_HALT, CAUTION cancels purchases exceeding
the equity cap, mandatory exits survive deferred-order expiry while discretionary
buys do not, non-mandatory expired orders are logged, 12-month equity anniversary
classification, gold/liquid policy date boundaries, short-term loss carry-forward
and dividend taxation not reduced by capital losses. These are frozen tax-engine
regression tests, **not** independent validation that statutory tax treatment is
current, complete or personalised.

Test count expectation: **67** (56 existing + 11 new test cases via parametrization).
CI/ARIA verification is still required. Do not change investor parameters or core
risk/tax functions based merely on these tests. Phase 3B remains open.

## Complete transitive version snapshot for CI (2026-12-14)

GitHub Actions run `49281249987` successfully installed and tested the
full environment on Ubuntu 24.04 x64 with CPython 3.13.5. The installation
log includes exact installed versions of the full dependency graph.
Those were recorded in `constraints/ci-py313-ubuntu2404.txt`, excluding
the editable project itself and pip. It includes both direct and transitive
libraries such as `coverage`, `curl-cffi`, `pytest-cov`, `python-dateutil`,
`urllib3`, `yfinance`, `ruff` and their tested versions. This **version-
pinned snapshot is more complete** than the original direct-only constraints.

The next CI job must prove the pinned complete constraints resolve and
all tests pass on the same runner image. Do not call the snapshot a
cryptographically hash-locked or portable dependency lock: there are no
wheel hashes, interpreter/OS constraints remain material, and the package
index may change. Pip/build tooling may also vary.

ARIA may verify with `python -m pip check` and the existing strict pytest
suite without changing its installed packages. Do not automatically
`pip install -U`; preserving the original ARIA research environment
is preferable to gratuitous dependency upgrades. The reference versions
are derived from the successful CI installation log, not guesses.
