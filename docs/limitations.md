# Limitations and investment-readiness gates

**Current classification: engineering-valid, investment-data certification incomplete.** The project is intended for research and software-engineering demonstration, not investment advice or automated trading.

## Phase 3B remains open

The following evidence is required before claiming certified investment-research inputs:

| Area | Outstanding validation |
| --- | --- |
| Exchange trading calendar | Official year-specific NSE holiday circulars and amendments; special sessions; sufficient future calendar to support the engine's month-end logic |
| Clearing and settlement | Historic clearing holidays and T+2/T+1 migration versus trading-session assumptions |
| Corporate actions | Official ETF split, dividend and identity records for all ten tickers, including MID150BEES legacy symbol/ISIN continuity |
| LIQUIDBEES distribution units | AMC-confirmed interpretation of rate, gross/net status, duplicates and missing dates |
| LIQUIDBEES accounting | Entitlement dates, fractional unit reinvestment, demat credit and redemption rules, and total-return reconciliation |
| Adjusted execution prices | Independently supported adjustment factors and raw tradable prices |
| Tax and fees | Applicable historical legal rules, investor-specific exemptions, broker fees and execution assumptions |
| Full certified package | Independent evidence-linked manifest, complete calendar and corporate-action inputs; primary adapter remains fail-closed |

The two provisional LIQUIDBEES scenarios only bound conflicting duplicate rate records, **not** the entire uncertainty from income and reinvestment modeling.

## Modeling limitations

- End-of-day data and assumed opening fills cannot guarantee real execution at modeled prices, particularly in thinly traded ETFs.
- Slippage, liquidity, market impact and broker charges are assumptions; stress scenarios can change the trading path and final holdings.
- Tax estimates are simplified and may omit exemptions, surcharge, investor circumstances and liquidation costs; legal tax rules need independent audit.
- Annualized and rolling metrics are sample-dependent. Regime thresholds were chosen after initial evaluation, and rolling windows overlap.
- The analysis period is frozen and no new out-of-sample/live validation has been performed.
- A broker connection, live order management, investment suitability controls and operational trade monitoring have **not** been implemented.

## Engineering limitations

- The CI reference pins 33 dependency versions for Python 3.13.5/Ubuntu 24.04 but does not pin package hashes or fully validate every allowed Python version.
- Overall branch-inclusive coverage was 77% at Phase 5 acceptance, not 100%; some strategy and validation branches remain untested.
- Credential scanning detects selected high-confidence patterns in tracked current files; it does not prove the entire Git history is secret-free.
- CI runs synthetic tests only. It deliberately does not download market data or store historical price files.

## Research/publication policy

Do not describe exploratory backtests as certified historical performance or a proven investment edge. Do not publish raw vendor files, AMC exports with licensing restrictions or privately identifiable records. Keep uncertainty and incomplete data checks visible in charts, blog posts and repository descriptions.

## Paths to readiness

Finish Phase 3B with official documentation, independent calendar/action certification, fund-unit accounting and financial review; rerun the **unchanged frozen strategy** on certified inputs; independently review the economic claims before considering real capital. Phase 6 documentation can be completed without treating Phase 3B as passed.

For supporting evidence, see the [Phase 3 acceptance gates](phase3_acceptance.md), [Phase 4 validation](phase4_validation.md), and [Phase 5 engineering acceptance review](phase5_acceptance.md).
