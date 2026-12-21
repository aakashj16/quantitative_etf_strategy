# Reproducibility and data provenance

The project supports two kinds of reproducibility:

1. **Engineering reproducibility without licensed data**, using deterministic synthetic fixtures in CI.
2. **Exploratory investment-research reproduction**, requiring the researcher to supply the same local historical inputs and source manifests.

The second is not a claim that those sources or financial assumptions are certified.

## Reference environment

GitHub Actions uses Ubuntu 24.04 x64, Python 3.13.5 and the complete version-pinned `constraints/ci-py313-ubuntu2404.txt` (33 direct and transitive dependencies). The reference isn't a hash-locked lockfile, and full cross-platform reproduction is not guaranteed.

```bash
python -m pip install -e ".[dev,data]" -c constraints/ci-py313-ubuntu2404.txt
python -m pip check
python -m pytest -q -W error::DeprecationWarning
```

## Frozen research contract

| Setting | Value |
| --- | --- |
| Warm-up begins | 2020-12-01 |
| Evaluation period | 2022-01-01 through 2026-12-11 |
| Starting capital | ₹50,000 |
| ETFs | Eight offensive, one gold, one liquid |
| V6 slippage baseline | One-way 0.1% |
| Portfolio tax funding | External in the frozen backtest |
| Dataset certification | **False — exploratory only** |

Do not change frozen parameters to improve historical results. The realized evaluation sessions are exchange sessions rather than every calendar day.

## Where to put local data

```text
data/raw/         provider export ZIPs, official exchange reports, AMC source files
data/processed/   phase3_exploratory/lower/ and .../upper/
outputs/          per-run CSVs, trade logs and manifests
```

Do not commit proprietary market data or local outputs. The repository does not provide the ZIPs or AMC export used during Phase 3. See [Phase 3 data engineering](phase3_data_engineering.md) for the source contract, reconciliation, 711 targeted NSE repairs, 1,496 historical observed sessions, and unresolved fund-distribution details.

## Validate an existing local Phase 3 package

```bash
python scripts/validate_prepared.py \
  --prepared data/processed/phase3_exploratory/lower \
  --run-exploratory --verify-accounting
```

Run the same command with `upper` if present. An acceptable **exploratory** run reports no outstanding planned price repairs, a fully valued terminal date, successful accounting reconciliation, and `primary_ready: false`. It does **not** make the calendar, tax law or fund distributions authoritative.

The construction and verification steps for the original Phase 3 ZIPs are documented in [Phase 3 data engineering](phase3_data_engineering.md). Running `finalize_data.py` requires the archived Yahoo provider ZIP, Google Finance MID export, official NSE reports ZIP, 2021-11-04 legacy NSE ZIP, repair plan JSON, and AMC fund export. Paths must be supplied explicitly. Those source files are not available in a fresh clone.

## Run frozen experiments

```bash
python scripts/run_experiments.py \
  --prepared data/processed/phase3_exploratory/lower \
  --output outputs/reproduction_lower \
  --exploratory --include-ablation

python scripts/analyze_experiments.py \
  --results outputs/reproduction_lower \
  --prepared data/processed/phase3_exploratory/lower \
  --output outputs/reproduction_analysis_lower
```

Each CLI refuses to overwrite an existing result directory. Repeat with `upper` to examine the duplicate-rate uncertainty. See [Phase 4 protocol](phase4_experiment_protocol.md) for the previously tested slippage sensitivity grid.

## Compare a fresh run with an archived baseline

```bash
python scripts/compare_experiment_runs.py \
  --baseline outputs/phase4_lower \
  --candidate outputs/reproduction_lower
```

The comparator verifies input SHA256 fingerprints, frozen economic/model configurations, session boundaries and exact CSV bytes: metrics, equity, after-tax values, drawdowns, rolling returns and individual trade logs. The original Phase 4 baseline is **not** committed, so a fresh clone cannot execute this comparison without the original local outputs.

## What the manifest can and cannot prove

**Can:** document a Git revision, exact local-file checksums, scenario, model settings, output integrity and numeric equality between recorded runs.

**Cannot:** prove historical prices were correct, exchange or clearing calendars were complete, fund income was handled according to actual demat unit credit, assumptions were realistic, tax rules were complete, or future performance will match backtests.

**No live trading** or capital allocation is authorised by these instructions.
