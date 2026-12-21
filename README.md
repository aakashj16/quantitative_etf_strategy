# Quantitative ETF Strategy

**Reproducible research and engineering for a rules-based Indian ETF momentum strategy.**

An open-source Python project for comparing systematic ETF allocation rules with simpler investment benchmarks. It combines a modular backtesting engine, explicit risk controls, Indian-market execution and tax modeling, reproducible experiments, and a synthetic-data CI pipeline.

> **Research status: exploratory only.** The historical market-data package is *not independently certified*. This repository is an engineering and research portfolio project, **not a trading service, investment recommendation, verified return claim, or deployment-ready strategy**. Phase 3B investment-research readiness remains open.

## At a glance

| Area | Implemented |
| --- | --- |
| Markets | Indian exchange-traded funds; 8 offensive sector/index ETFs, gold and liquid ETF |
| Strategy | Frozen V6 momentum ranking, trend/cash filters, portfolio allocation, trailing stops and drawdown controls |
| Engine | Daily bar simulation, order lifecycle, settlement-aware cash management, trading charges and estimated Indian ETF taxation |
| Research | Passive benchmarks, ablation studies, rolling metrics, regime analysis, cost/tax breakdowns and fixed slippage sensitivities |
| Engineering | Python package, test suite, Ruff, branch coverage, CI, dependency constraints, provenance manifests and tracked-file safeguards |
| Research-data status | Local-only exploratory snapshots; independent calendar, corporate-action and LIQUIDBEES accounting certification outstanding |

The **frozen research evaluation window** is January 2022–11 December 2026, with warm-up observations from 1 December 2020. Those dates are historical research settings, not an ongoing live-performance track record.

## Architecture

```text
Local provider exports / official exchange reports / AMC records
                          |
                  Data preparation
            normalization + repairs + audit
                          |
           Local exploratory-only snapshot
      OHLCV, provisional distributions, manifests
                          |
                 Configuration loader
             frozen YAML + explicit gates
                          |
                 Daily backtest engine
      indicators -> signals -> risk -> orders
          -> execution -> portfolio -> tax
                          |
           Experiment and evaluation layer
      benchmarks -> ablations -> sensitivity
                          |
               Local research artifacts
        metrics, curves, logs, hashes, reports
```

The prepared-data adapter **rejects primary use of provisional inputs** and verifies `provenance.json` output checksums by default (legacy Phase 3 snapshots without `output_sha256` require explicit opt-in via `--allow-legacy-provenance`). The CI suite uses synthetic fixtures and does not retrieve live market data.

## Modeling and configuration notes

- **No runtime AI/ML:** The strategy executes 100% deterministic rules (momentum ranking, trend/cash filters, ATR trailing stops, and drawdown controls) with no AI or machine learning model at runtime. AI tools were used only as development assistants.
- **Tax exemption default:** `equity_ltcg_exemption_override` in `src/quantitative_etf/config.py` defaults to `0.0`, turning off the annual equity LTCG exemption inside backtests on the assumption that an investor uses that exemption outside this strategy.
- **Config defaults vs YAML:** Direct Python calls to `StrategyConfig()` default to `require_volume=False` and `require_complete_calendar=False`, whereas `configs/backtest.yaml` sets both to `true`. Load frozen settings via `load_research_config('configs')` rather than bare `StrategyConfig()` defaults. Mandatory risk-cap trims also apply a fixed `0.9975` weight buffer in `src/quantitative_etf/execution.py` so post-cost equity stays within cap.

## Quick start

Requirements: **Python 3.13.5** for the validated reference environment; Git; optional local market-data files for exploratory research. Other Python versions permitted by package metadata have **not** been validated to the same standard.

```bash
git clone https://github.com/aakashj16/quantitative_etf_strategy.git
cd quantitative_etf_strategy
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev,data]" -c constraints/ci-py313-ubuntu2404.txt
python -m pip check
python scripts/check_repository_safety.py
python -m pytest -q -W error::DeprecationWarning
```

The **version-pinned constraints** above reproduce the Ubuntu 24.04/Python 3.13.5 CI reference environment, but are not a hash-locked, cross-platform package lock. On Windows use your shell's virtual-environment activation command and review platform compatibility.

For a source-only introduction without licensed datasets, the synthetic tests are the supported entry point. **Real research runs require independently obtained local source files; no price-history package is included.**

## Local exploratory analysis

If you have already prepared the audited Phase 3 snapshot locally:

```bash
python scripts/validate_prepared.py \
  --prepared data/processed/phase3_exploratory/lower \
  --run-exploratory --verify-accounting

python scripts/run_experiments.py \
  --prepared data/processed/phase3_exploratory/lower \
  --output outputs/phase6_demo_lower \
  --exploratory --include-ablation

python scripts/analyze_experiments.py \
  --results outputs/phase6_demo_lower \
  --prepared data/processed/phase3_exploratory/lower \
  --output outputs/phase6_analysis_lower
```

These commands **do not download** or create the required market-data snapshot. They will fail if the local files are absent or uncertified assumptions are not explicitly acknowledged. Output directories must be new. No data or result files should be committed.

## Documentation

- [Installation and getting started](docs/getting_started.md)
- [System architecture](docs/architecture.md)
- [Reproducing experiments](docs/reproducibility.md)
- [Research methodology and interpretation](docs/research_methodology.md)
- [Limitations and investment-readiness gates](docs/limitations.md)
- [Phase 6 release checklist](docs/release_checklist.md)
- [Contributor guide](CONTRIBUTING.md) · [Security policy](SECURITY.md)
- [Technical phase records](docs/README.md)

## Validation record

At current maintenance checks (December 2026), **91 synthetic/regression tests pass** (updating the Phase 5 acceptance baseline of 67 tests and 77% overall branch-inclusive coverage). The owner also checked **47 exploratory simulations** and **72 output CSVs** byte-for-byte against their earlier baseline. These checks support engineering reproducibility, **not certified market-data accuracy, legal tax correctness, executable trading performance, or future returns**. See the [Phase 5 acceptance review](docs/phase5_acceptance.md) and [Phase 6 acceptance review](docs/phase6_acceptance.md).

## License

[MIT License](LICENSE). No licensed historical price data or externally sourced proprietary datasets are distributed.
