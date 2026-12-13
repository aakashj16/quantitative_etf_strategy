# Phase 3 — Data engineering methodology

See [Phase 3 acceptance gates](phase3_acceptance.md) for the separate engineering and investment-research sign-offs.

The frozen V6 strategy is unchanged. This phase builds a local exploratory dataset; it does not certify investment results. Never commit raw or processed market data, provider exports, or personal research output.

## Reproduce the December 2026 snapshot

Install with `python -m pip install -e ".[dev,data]"`. Place the original archives and exports under data/raw. Run from the repository root:

```bash
python scripts/finalize_data.py \
  --yahoo data/raw/yahoo_v6_data.zip \
  --mid "data/raw/NSE: MID150BEES.csv" \
  --nse data/raw/phase3_nse_results.zip \
  --legacy data/raw/cm04NOV2021bhav.csv.zip \
  --plan data/raw/phase3_nse_repair_plan.json \
  --fund data/raw/NAVAprilHistory-9713122026.xls \
  --output data/processed/phase3_exploratory
pytest -q
python scripts/validate_prepared.py --prepared data/processed/phase3_exploratory/lower --run-exploratory --verify-accounting
python scripts/validate_prepared.py --prepared data/processed/phase3_exploratory/upper --run-exploratory --verify-accounting
```

The snapshot-specific builder validates the dates inside each official NSE report, including the legacy Bhavcopy for 2021-11-04. It requires all targeted repairs, prefers exchange observations over vendor data for every available official row, records material conflicts and source hashes, and rejects nonpositive volume or invalid OHLC. The earlier Google Finance patch is superseded by official reports. It emits lower and upper distribution-conflict scenarios, each with a quality report and provenance manifest.

## Historical calendar candidate

The candidate is based on NSE capital-market annual holiday circulars CMTR/42877, 46623, 50560, 54757, 59722, 65587 and 71775, plus observed amendments and special sessions. Source URL pattern: https://nsearchives.nseindia.com/content/circulars/CMTR71775.pdf . The January 2024 special session is confirmed by MSD/60340; March 2024 by MSD/60677. The 2026-01-15 holiday is excluded. Historical amendments have not all been independently documented, and January 2027 is not certified. The candidate is NOT passed to the engine as an authoritative calendar. Trading sessions are not necessarily clearing sessions.

## Corporate actions and cash income

Yahoo reports no split events for this snapshot and no noncash dividend/adjustment factors. Independent exchange/AMC verification for all noncash securities is outstanding, especially the historical MID symbol. Raw close is provisionally used as adjusted close. The fund export's gross rate is provisionally multiplied by NAV; duplicate rates are bounded by min/max, and non-session reported amounts are mapped to the next observed session. Missing calendar dates remain documented, not asserted to be zero accrual. These bounds measure duplicate-rate sensitivity only, not total model uncertainty.

Nippon India documents daily compulsory unit reinvestment, periodic demat credit and fractional-unit redemption restrictions: https://investeasy.nipponindiaim.com/rmfGsamnew/documents/FacilityforredemptionoffractionalUnitsofLiquidBeES_new.pdf . Its 2022 and 2023 presentations describe entitlement beginning at settlement: https://mf.nipponindiaim.com/FundsAndPerformance/Presentation/Liquid-BeES-Presentation-May-2022.pdf and https://mf.nipponindiaim.com/FundsAndPerformance/Presentation/NipponIndia-ETF-Nifty-1D-Rate-Liquid-BeES-Presentation-April-2023.pdf . The engine's cash payout approximation is not equivalent to actual fractional-unit accounting. Gross rate units, missing accrual dates, tax and settlement/credit timing require verification before primary research.

## Validation status

The prior combined 20-test suite passed on ARIA. The three new snapshot parser/calendar tests passed separately in the development environment, and the builder ran on the supplied archives. The original V6 engine completed both provisional scenarios; this is not a substitute for the modular engine run. The user subsequently reported 23 passing tests (108 deprecation warnings, 50.26 seconds) and two successful modular exploratory runs with passing accounting reconciliation, no incomplete valuation days, and the expected terminal date. See the acceptance record for the remaining exact-revision confirmation and merge approval. The primary adapter remains fail-closed. No market data or performance figures are redistributed in this repository.
