# Draft release notes — v0.2.0

**Status: DRAFT. Not published, tagged or approved.**

## Quantitative ETF Strategy — exploratory research software preview

This project provides a modular Python framework to study a frozen, rules-based Indian ETF momentum strategy and compare it with simpler passive benchmarks. It is designed as an auditable **quantitative research and data-science engineering portfolio project**, not a brokerage product or financial recommendation.

### Features

- Modular daily ETF backtesting, indicators, portfolio/risk controls, deferred orders, settlement modeling and estimated transaction/tax calculations.
- A frozen ten-ETF universe with Nifty and sector exposures, gold and a liquid ETF.
- Local data preparation and provenance workflows, optional official source reconciliation, and fail-closed handling of provisional data.
- Exploratory benchmark comparisons, ablation studies, historical risk analysis and execution-cost sensitivity.
- Automated synthetic-data tests, coverage measurement, Python linting, repository safety checks, and exact historical run-comparison tools.
- Public installation, architecture, methodology, limitations, contributor and security documentation.

### Engineering validation

At the Phase 6 development-branch review, **83 strict tests passed** on ARIA and in GitHub CI. The tested CI build produced audited Python wheel and source distribution candidates; 28 package source modules matched the repository files exactly.

Previously, Phase 5 confirmed exact historical behavioural reproducibility across **47** local exploratory simulations and **72** result CSV files. This verifies *engineering consistency*, not historical-data accuracy or future investment performance.

### Important limitations

- The underlying market-data research package is **not certified**. Phase 3B validation of calendars, corporate actions, LIQUIDBEES reinvested distributions, execution assumptions and historical taxation remains outstanding.
- Market-data files and empirical backtest outputs are not distributed.
- No real-money trading, broker integration, or investment suitability controls are provided.
- No claim is made of a profitable strategy or expected returns; past hypothetical outcomes do not predict the future.
- The dependency reference is version-pinned for a specific Python/Ubuntu platform but is not a fully hash-locked, cross-platform lock.

### Install and learn

Start with the [README](../README.md), [getting started](getting_started.md), [architecture](architecture.md), [reproducibility](reproducibility.md) and [limitations](limitations.md).

**Publication gate:** These notes are for review only. Any GitHub release, version tag or external package publication requires explicit owner approval.
