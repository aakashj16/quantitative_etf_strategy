# Phase 3 acceptance gates

Decision (2026-12-13): separate engineering readiness (3A) from investment research readiness (3B). Neither gate is waived. The strategy configuration, universe, evaluation period and investment rules remain frozen.

## Phase 3A — Engineering readiness

Status: approved (2026-12-13). All engineering acceptance checks passed on ARIA; the user confirmed the exact tested revision and explicitly approved the fast-forward merge. Phase 3B remains open.

| Acceptance criterion | Evidence / status |
| --- | --- |
| Multi-provider acquisition, parsing, normalization, and provenance | Implemented |
| Complete local ten-ETF snapshot, 1,496 observed sessions | Prepared; exploratory only |
| Official repair coverage | 711/711 targeted observations recovered |
| Existing regression and pipeline tests | 20 passed on ARIA before finalizer changes |
| Snapshot-specific parser and calendar tests | 3 passed separately |
| Combined test suite | 23 passed, 108 deprecation warnings, 50.26 seconds on ARIA |
| Modular engine runs for both distribution scenarios | Both passed; zero outstanding repair dates and symbol-date checks |
| Accounting reconciliation, zero incomplete valuation days, terminal date | Both passed; terminal date 2026-12-11 |
| Fail-closed primary adapter | Implemented; regression test included |
| No raw market data or personal output committed | Verified in reviewed remote tree; only .gitkeep placeholders in raw/processed/outputs |
| Review and merge | Approved by repository owner on 2026-12-13 |

Run from the repository root on ARIA, after updating the development branch and installing the data/dev extras. Extract the previously supplied local package under data/processed (never commit it).

```bash
git rev-parse HEAD
python -m pytest -q
python scripts/validate_prepared.py --prepared data/processed/phase3_exploratory/lower --run-exploratory --verify-accounting
python scripts/validate_prepared.py --prepared data/processed/phase3_exploratory/upper --run-exploratory --verify-accounting
```

Expected: 23 passing tests, zero planned price repairs, two successful exploratory runs, accounting reconciliation passed, no incomplete valuation days, terminal date 2026-12-11, primary_ready false. Investigate any divergence; equality of the scenario returns is not a pass condition. Record the exact commit and actual outputs before marking 3A complete. Existing NumPy timedelta deprecation warnings are tracked for Phase 5 compatibility work; failures are not waived.

### Integrated validation record (2026-12-13)

User-supplied ARIA terminal output confirms the 23-test suite passed in 50.26 seconds. Both lower and upper exploratory scenarios returned zero repair dates, zero symbol-date checks, successful accounting reconciliation, zero incomplete valuation days, terminal date 2026-12-11, and primary_ready false. Both reported the same terminal value; numerical performance is retained locally and is not a certification criterion. The three investment-research blockers remain in both outputs.

The user confirmed local git rev-parse HEAD equals `675bb5077695ceb3edc9bd185ded8768b873bd01` on 2026-12-13. The subsequent changes are documentation-only. The repository owner explicitly approved Phase 3A and its merge into main. The 108 warnings are NumPy timedelta deprecations; address them in Phase 5, not by suppressing warnings. This validation record is based on the supplied terminal output, not a separate independent rerun. No strategy code or configuration is changed by recording it.

## Phase 3B — Investment research readiness

Status: open. This is a mandatory gate for primary research, independent of the engineering merge.

| Work item | Required evidence |
| --- | --- |
| Historical trading calendar | Annual NSE capital-market holiday circulars and amendments, actual special sessions, January 2027 coverage required by engine |
| Settlement calendar | Historical clearing holidays and settlement cycle changes; distinguish trading from clearing sessions |
| Corporate actions and instrument identity | NSE/AMC records for all ten ETFs, ISIN continuity and old MID ticker; verify adjustments and raw execution price treatment |
| LIQUIDBEES accrual | AMC-confirmed rate units, gross/net treatment, missing dates and duplicate/conflicting records |
| LIQUIDBEES unit accounting | Settlement-date entitlement, fractional-unit reinvestment, credit and redemption rules, tax treatment; reconcile against official total-return or independently calculated holdings |
| Certified input package | Evidence-linked manifests, exact coverage, validated adjusted prices and return series, primary adapter rejects incomplete or uncertified data |
| Independent financial validation | Review settlement, costs, taxes, benchmarks, and accounting; rerun the frozen strategy with certified data |

Official starting points: NSE market holidays (https://www.nseindia.com/resources/exchange-communication-holidays), corporate filings (https://www.nseindia.com/companies-listing/corporate-filings-actions), security master and symbol changes (https://www.nseindia.com/market-data/securities-available-for-trading). See [data engineering methodology](phase3_data_engineering.md) for source and modeling limitations. The January 2027 holiday calendar was not located in the initial search; do not infer or certify it from weekdays.

Phase 4 exploratory experiments and Phase 5 engineering can proceed after 3A sign-off, provided all outputs are labeled exploratory and no strategy tuning is performed on the frozen evaluation period. Primary research claims, certified performance and any capital deployment remain blocked until 3B and subsequent research validation are complete. No investment recommendation is implied by passing engineering tests.
