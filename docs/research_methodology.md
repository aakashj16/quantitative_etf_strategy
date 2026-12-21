# Research methodology

The goal is to evaluate whether a frozen rules-based momentum strategy provides an economically meaningful advantage over simpler diversified alternatives, **not** to select the historically best-looking model.

## Research question

Does risk-aware momentum allocation add enough value after transaction costs, downside risk and estimated taxes to justify complexity relative to passive Indian ETFs?

## Assets and design

The frozen universe contains eight offensive ETFs (NIFTYBEES, JUNIORBEES, MID150BEES, BANKBEES, PSUBNKBEES, ITBEES, CPSEETF, INFRABEES), plus GOLDBEES and LIQUIDBEES. The V6 model uses momentum windows and risk-adjusted ranking, trend/cash gates, slot weights, trailing-stop rules, caution state and a permanent capital-survival safeguard.

Parameters are stored in `configs/` and are not retuned against the evaluated period.

## Comparison specification

| ID | Portfolio |
| --- | --- |
| B0 | 100% NIFTYBEES buy and hold |
| B1 | 100% GOLDBEES buy and hold |
| B2 | Initial 50:50 NIFTYBEES/GOLDBEES, **without periodic rebalancing** |
| B3 | 100% LIQUIDBEES buy and hold |
| M9c | Frozen complete V6 |

Optional ablations isolate conditional contributions from components. M0 is represented by B0 and M1 by B2; 16 unique portfolio configurations remain. Sequential component effects are **not** independent causal estimates. Identical backtests for different flags mean the added flag had no impact *in this sample*, not that it is universally redundant.

## Outcome measures

- Returns: terminal equity, CAGR, annual and rolling 252-session returns.
- Risk: maximum drawdown, Sharpe, Sortino, Calmar, volatility and drawdown episodes.
- Trading: order counts, turnover, fees/slippage, tax-lot reports and simplified terminal tax estimates.
- Robustness: two provisional LIQUIDBEES duplicate-rate conflict policies and a fixed one-way slippage grid of **5, 10, 20 and 30 basis points**.
- Data/integrity: matching sessions, full-universe prices, terminal accounting reconciliation, manifest SHA256 checks and fail-closed validation.

A result with missing valuations or unreconciled accounts fails acceptance. Tax estimates use configured assumptions (including a modeled 30% slab and zero equity LTCG exemption override); they are not an individualized or current-law calculation.

## Descriptive regime analysis

The prior **63-session** NIFTYBEES return (lagged one session) defines bullish (> +5%), bearish (< -5%) and sideways (otherwise) categories. The thresholds were introduced **after inspecting initial benchmark results**; therefore regime findings are *descriptive* rather than preregistered confirmation.

Rolling 252-session observations overlap; a high beat percentage is not an independent frequency or a probability of future outperformance.

## Engineering results versus financial conclusions

The Phase 4 record reports 47 exploratory portfolio simulations across lower/upper distribution policies and slippage sensitivities. Phase 5 demonstrated exact reproduction of 47 simulations and 72 result CSVs. These are **strong software reproducibility results**, not verification of expected real-world profits.

The observed V6 strategy did not establish a compelling after-tax advantage over the simple diversified benchmark across the full execution-cost grid. That conclusion is provisional and pertains only to the tested historical and tax assumptions. The strategy is not recommended for real-money execution.

See [Phase 4 experiment validation](phase4_validation.md), [Phase 3B acceptance requirements](phase3_acceptance.md), and [limitations](limitations.md).
