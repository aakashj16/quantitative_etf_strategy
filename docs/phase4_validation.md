# Phase 4 — Exploratory validation record

Date: 2026-12-13. Status: implementation and exploratory validation complete; owner review and merge approval pending. No primary investment research or capital deployment approval.

## Evidence

- Initial benchmark and ablation runner revision: `5e5ce99a34a8eb648649026ed109df0e4e8482ac`.
- Descriptive analysis and sensitivity runner revision: `8064b7d8412cbf7c3d0e6ffa9008d737c4641290`.
- User-supplied ARIA output: 28 tests passed, 118 deprecation warnings, 52.67 seconds. Warnings concern NumPy timedelta compatibility; track for Phase 5 rather than suppressing them.
- Initial experiments: 16 models for each of two provisional distribution scenarios (32 runs). Additional execution-cost experiments: five models at each of 5, 20 and 30 bps one-way slippage (15 runs). All 47 reported passing terminal accounting reconciliation and zero incomplete valuation days.
- Both descriptive analysis executions completed, with seven tables each. Independent recomputation from supplied local equity, metrics, trade logs and prepared benchmark prices reproduced all 14 tables, including annual returns, risk, drawdown episodes, regime statistics, ablation deltas and cost/tax summaries.
- The robustness archive passed ZIP integrity checks. All 44 CSV output hashes matched their manifests; both analysis manifests matched the earlier source manifests and benchmark input hashes. All sensitivity manifests identify the expected revision and a clean tracked worktree. The sensitivity input hashes match the original lower-scenario manifest, and model configurations match the baseline except for slippage. Daily equity, after-tax terminal values, drawdown and rolling returns were independently checked; all 15 trade counts matched. Rounded individual trade costs differ from aggregate costs by at most INR 0.09 across the additional runs, consistent with per-order rounding.
- This is validation of user-executed simulations and independent recomputation from supplied outputs, not an independent rerun of the engine or certification of market data.

## Acceptance checklist

| Stage | Status |
| --- | --- |
| 4.1 Benchmark comparison | Validated |
| 4.2 Ablation studies | Validated |
| 4.3 Descriptive market regime analysis | Validated |
| 4.4 Risk and return analysis | Validated |
| 4.5 Transaction and taxation analysis | Validated under provisional assumptions |
| 4.6 Distribution-conflict and fixed slippage sensitivity | Validated under tested scenarios |
| 4.7 Reproducible experiment reporting | Validated |
| Owner approval and merge | Pending |

All numerical market data and empirical portfolio outputs remain local. The tracked raw, processed and output directories contain only placeholders.

## Interpretation boundaries

The experiment is descriptive, not a confirmatory or prospective test. Passing engineering tests does not establish economic superiority. The frozen V6 strategy and configuration are not changed or selected based on the observed results. Fixed execution-cost scenarios can produce different trade paths; no monotonic return response or exact break-even slippage should be inferred. The 50:50 benchmark is an initial allocation with drifting weights, not a rebalanced portfolio. Rolling windows overlap. Regime thresholds were specified after initial results. The terminal tax proxy excludes liquidation fees and opportunity cost of externally funded taxes, and is not personalized tax advice. Distribution bounds cover duplicate-rate conflicts only, not all fund-income uncertainty. No actual market execution or capacity is demonstrated.

Phase 3B remains open: independently certify historical trading and clearing calendars (including required January 2027 coverage), corporate actions and instrument identity, and LIQUIDBEES rate units, entitlement and fractional-unit reinvestment. Rerun the frozen experiments after those gates are satisfied. The primary adapter remains fail-closed. Do not deploy capital based on these exploratory results.

## Next phase

After explicit owner approval and merge, Phase 5 addresses dependency compatibility, reproducible environments, synthetic-data CI, automated tests, linting, CLI failure handling and protection against committing restricted data. Do not use live market downloads in routine CI or change strategy parameters to improve historical performance.
