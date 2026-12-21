# System architecture

The codebase separates financial decision rules from data preparation, execution and evaluation. This is a backtest/research system, **not** a broker-connected trading platform.

## End-to-end flow

```text
[Source adapters] --> [Audit and local snapshot]
 Yahoo/Google          fields, dates, provenance,
 official NSE          repairs, distribution bounds
 AMC exports                    |
                               v
                      [prepared_data.py]
                    exploratory-only guard
                               |
                 [config_loader.py] <-- frozen YAML
                               |
                               v
                         [backtest.py]
                 session loop and orchestration
                               |
  +----------------------------+----------------------------+
  |                            |                            |
[indicators.py]         [strategy.py]                 [risk_management.py]
 momenta, trend,        target weights,                caution / survival /
 ATR, score             monthly signals               stops / halt states
  |                            |                            |
  +----------------------------+----------------------------+
                               |
                      [orders.py / execution.py]
                 priorities, defer/retry, settlement,
                 transaction costs and executable prices
                               |
                       [portfolio.py]
                   cash, holdings, valuations
                               |
                [taxation.py / evaluation.py]
                 taxable lots and research metrics
                               |
                 [experiments.py / ablation.py]
             benchmarks, ablations, full-model runs
                               |
                 [experiment_analysis.py]
          descriptive risk / regimes / cost and tax
                               |
                      [outputs/ (local)]
             CSVs, trade logs, reproducibility manifests
```

## Data layer

- `data_loader.py`: normalise and load provider snapshots; the optional downloader accesses Yahoo and is **not** called in CI.
- `data_preprocessor.py`, `exchange_calendar.py`, `nse_reports.py`: reconciliation, calendar evidence and exchange-report handling.
- `data_pipeline.py`: provisional orchestration and provenance.
- `scripts/finalize_data.py`: local reconstruction of the Phase 3 two-scenario exploratory snapshot from archived source files, including official-repair cross-checks and a **candidate, not independently certified**, trading calendar.
- `prepared_data.py`: validates dates/ETF columns and distributions; does not promote provisional data to certified inputs.

All source files and produced numerical data remain on the researcher's machine. Neither the repository nor GitHub Actions contains or distributes historical price exports.

## Configuration and simulation

The immutable research inputs are defined by the version-controlled `configs/strategy.yaml`, `configs/backtest.yaml`, and `configs/universe.yaml`. The loader enforces the full ten-symbol universe, valid date order and unambiguous settings; exploratory mode **explicitly** relaxes calendar certification without declaring data production-ready.

The daily engine uses observed session data to maintain positions and pending orders. Signals, monthly rebalances, caution/survival risk states, trailing stops, deferred orders, settlement and portfolio valuation are modeled as separate responsibilities. Portfolio and tax calculations use their own modules.

The engine does not place market orders with Zerodha or any broker. Price execution, fees, liquidity, legal taxation and settlement assumptions require independent validation before applying results to actual investments.

## Experiment layer

`experiments.py` defines baseline buy-and-hold portfolios (NIFTYBEES, GOLDBEES, an initially 50:50 Nifty/Gold portfolio, LIQUIDBEES) and the frozen V6 strategy. Optional ablation configurations reuse the existing strategy controls. `experiment_analysis.py` computes **descriptive** annual, rolling, regime, drawdown and cost/tax summaries. Slippage sensitivity experiments alter only the explicitly selected simulation assumption in memory, not the frozen YAML.

A result folder includes a `manifest.json` with model configurations, Git revision, input/output SHA256 hashes, test dates and the remaining research blockers. An engineering regression tool compares those files and the numerical CSVs byte-for-byte.

## Trust boundaries

| Boundary | Safeguard |
| --- | --- |
| Provisional inputs → certified research | **Not allowed:** adapter remains fail-closed |
| Raw source data → repository | `.gitignore` plus tracked-path/credential signature safety checks |
| Historical research → executable broker trades | **Not implemented** |
| CI → data downloads | CI uses synthetic fixtures, no live provider calls |
| Strategy refactor → changed research behaviour | Historical comparison of all stored daily curves, trades and metric CSVs |
| Economic research → investment decision | Requires Phase 3B validation and additional independent review |

See [research methodology](research_methodology.md) and [limitations](limitations.md) for details.
