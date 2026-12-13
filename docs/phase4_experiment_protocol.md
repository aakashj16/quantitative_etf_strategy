# Phase 4 — Exploratory experimentation protocol

Status: initial benchmark and ablation implementation validated on ARIA on 2026-12-13; descriptive analysis and execution-cost sensitivity added. Phase 3B remains open. Do not use these results to deploy capital.

## Fixed design

Use the frozen YAML configuration and local Phase 3 snapshot, with full ten-ETF universe, required volume, 2020-12-01 warm-up start, 2022-01-01 through 2026-12-11 evaluation, INR 50,000 starting capital, 0.1% slippage and external tax funding. The only validation relaxation is the uncertified trading calendar. Do not optimize on this evaluation window.

| ID | Portfolio |
| --- | --- |
| B0 | NIFTYBEES buy and hold |
| B1 | GOLDBEES buy and hold |
| B2 | Initial 50:50 NIFTYBEES/GOLDBEES buy and hold; weights drift |
| B3 | LIQUIDBEES buy and hold |
| M9c | Frozen complete V6 |

Benchmarks use the engine's first-session open, whole units, fees and residual cash; no periodic rebalancing or assumed fractional ETF purchase. LIQUIDBEES income is still modeled using the provisional cash approximation, not actual reinvested units. All models share economic assumptions. Tax estimates are not terminal liquidation proceeds. No claim of certified performance.

The optional ablation suite reuses the existing 14-model specification; M0 and M1 alias B0 and B2, and M9c is the unchanged full strategy. The combined suite contains 16 distinct models. M9a and M9b each compare against M8, not each other; M9c compares against both. M9d is a diagnostic only, not a proposed strategy change. Sequential ablation effects are conditional on preceding components and not independent causal effects.

## Run locally

From the repository root with the existing Phase 3 package and installed dependencies:

```bash
python -m pytest -q
python scripts/run_experiments.py --prepared data/processed/phase3_exploratory/lower --output outputs/phase4_lower --exploratory --include-ablation
python scripts/run_experiments.py --prepared data/processed/phase3_exploratory/upper --output outputs/phase4_upper --exploratory --include-ablation
```

Omit --include-ablation to run only the five benchmarks. Output directories must not already exist. Keep all output files local. The manifest records input and output hashes, full model configurations, source revision, tracked dirty status, environment versions, actual dates and research blockers. The runner requires exact aligned session indices and reconciles every terminal ledger. It rejects incomplete valuation and verifies initial static benchmark purchases. Metrics include primary and externally funded after-tax values, CAGR, drawdown, Sharpe, Sortino, Calmar, turnover, fees, realized tax estimates, hypothetical unrealized terminal tax, excess CAGR and rolling 252-session benchmark beat rate. Drawdown is anchored to initial capital. Rolling returns are session-based, not exact calendar years.

## Subsequent work

- Validate the new tests and both scenario runs on ARIA; inspect the output manifests.
- Produce comparative performance and ablation reports without selecting new parameters.
- Add preregistered market regime definitions (using lagged benchmark information), rolling and downside risk analysis, cost/tax decomposition and fixed execution-cost sensitivity scenarios.
- Document limitations, especially non-independent rolling windows, overlapping market regimes, historical calendar and corporate actions, and LIQUIDBEES entitlement and reinvestment.
- Phase 4 sign-off requires reproducible local results and review; Phase 3B remains mandatory before primary investment research.

## Integrated validation and descriptive analysis

User-supplied terminal output: 26 tests passed (118 existing-class deprecation warnings), 57.12 seconds; 32/32 portfolio runs reconciled. Both manifests identify commit `5e5ce99a34a8eb648649026ed109df0e4e8482ac` with clean tracked worktree. All 42 output CSV checksums and 18 prepared-data input checksums were independently matched; terminal values, maximum drawdowns and rolling returns were independently recalculated. Each scenario has 1,226 evaluation sessions. No raw market data or performance figures are committed.

The analysis module was executed independently on both supplied result packages. It verifies output hashes and benchmark input hash and generates annual returns, volatility, rolling 252-session returns and beat rates, drawdown episodes, conditional regime statistics, ablation deltas and cost/tax summaries. The prior 63-session Nifty return (strictly lagged by one session) defines bullish (>5%), bearish (<-5%) or sideways (otherwise). These descriptive thresholds were chosen after the initial benchmark results, not preregistered confirmatory hypotheses. Regime means are daily basis points, not continuous holding-period returns. The first return includes entry costs. Tax estimates assume the configured 30% slab and zero equity LTCG exemption override; they are not personalized tax calculations. The terminal tax-adjusted proxy subtracts estimated incremental terminal tax from externally funded after-tax equity, excludes liquidation fees and the opportunity cost of external tax funding.

```bash
python scripts/analyze_experiments.py --results outputs/phase4_lower --prepared data/processed/phase3_exploratory/lower --output outputs/phase4_analysis_lower
python scripts/analyze_experiments.py --results outputs/phase4_upper --prepared data/processed/phase3_exploratory/upper --output outputs/phase4_analysis_upper
```

## Execution-cost sensitivity

Run the fixed one-way slippage grid of 5, 10, 20 and 30 basis points. The original 10-bp lower scenario is the baseline; the other three scenarios run the same five portfolios with only slippage overridden in memory. No YAML changes, no strategy selection, no parameter tuning. This is sensitivity to modeled slippage, not proof of executable market capacity. The full strategy may change its holdings when costs alter risk-state transitions.

```bash
for bps in 5 20 30; do
  python scripts/run_experiments.py --prepared data/processed/phase3_exploratory/lower --output "outputs/phase4_slippage_${bps}bps" --exploratory --slippage-bps "$bps" || break
done
```

The new sensitivity CLI and combined test suite require execution on ARIA. Existing Phase 3A evidence remains unchanged. Phase 3B remains open.
