# Phase 6 — Release acceptance checklist

Status: **pre-release acceptance review; publication not approved**. The repository declares version `0.2.0` in `pyproject.toml`, but no Phase 6 public release or tag has been approved here.

## A. Documentation quality

- [x] README states the exploratory-only classification prominently.
- [x] Source architecture and component responsibilities documented.
- [x] Environment installation and data-free tests documented.
- [x] Local-only experiment and provenance workflow documented.
- [x] Research methodology, limitations, contribution and security guidance drafted.
- [x] Relative documentation links validated by CI and ARIA (73 tests). Examples require manual review.
- [ ] Owner approves the public-facing wording and no proprietary data exposure.

## B. Engineering verification

- [x] Phase 5 engineering accepted and merged before starting this branch.
- [x] Historical ARIA baseline: 67 strict tests and 77% branch-inclusive coverage.
- [x] Historical 47/47 experiment comparisons and 72/72 exported CSVs identical.
- [x] GitHub CI with complete version-pinned 33-package reference environment passed.
- [ ] Phase 6 branch CI checks pass on the **final acceptance-documentation revision** (previous packaging revision passed).
- [ ] Confirm no tracked restricted data and no unexpected source/config changes.
- [x] GitHub CI built and audited both release candidates: 87 sdist files, 33 wheel files, 28 matching Python modules (run 50737573319). Manual release-asset review still required before tagging.

## C. Public release decision

**Recommended initial positioning:** `0.2.0` **research software / exploratory preview**, not an investment strategy launch. The precise tag and GitHub release title remain **owner decisions**.

- [ ] Owner approves version, tag name and release notes.
- [ ] Release tag points to the approved `main` merge commit.
- [ ] Final `main` CI passes after merging Phase 6.
- [ ] GitHub release created from the verified tag; release text states Phase 3B is open.
- [ ] Publication links verified and no protected local files shipped.

## D. Non-negotiable investment gate

Phase 3B remains open. A public **code/documentation** release may be considered while making these gaps prominent, but **certified financial performance, capital deployment and primary research claims are prohibited** until the independent Phase 3B reviews and a separate investment approval.

## Proposed release-note outline

### Features

Modular ETF backtesting; frozen V6 strategy; defensive risk states; order/settlement/tax estimates; exploratory benchmarks, ablations and sensitivity; source-data provenance and fail-closed input adapters; synthetic CI and regression safeguards.

### Verified engineering checks

67 tests / 77% branch-inclusive coverage at Phase 5 acceptance; 47 exploratory simulations and 72 result CSVs preserved byte-for-byte.

### Known limitations

Historical inputs not certified; LIQUIDBEES distribution/reinvestment model provisional; taxes/execution modeled rather than independently audited; no broker integration; no investment recommendation.

### Data policy

No raw provider price files or empirical market-data exports are shipped.

## Packaging audit procedure

From the repository root in the Python 3.13.5 reference environment:

```bash
python -m pip install 'build==1.3.0' 'pyproject_hooks==1.3.3'
python -m build --sdist --wheel --outdir dist
python scripts/audit_distribution.py \\
  --sdist dist/quantitative_etf_strategy-0.2.0.tar.gz \\
  --wheel dist/quantitative_etf_strategy-0.2.0-py3-none-any.whl
```

The auditor rejects unexpected archives, source-module mismatches, path traversal, symlinks, excessive sizes, suspicious credentials, or inclusion of market-data artifacts. Both archives must carry a matching Python package; the source distribution must contain the project's public documentation. The CI workflow builds and audits release candidates but **does not publish**, tag or upload them.
