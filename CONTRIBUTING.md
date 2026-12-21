# Contributing

Contributions are welcome for tests, documentation, dependency maintenance and research infrastructure. Please preserve the distinction between **engineering validation** and **investment-data certification**.

## Local setup

Follow [getting started](docs/getting_started.md) and use a feature branch based on `main`. Python 3.13.5 with the recorded CI reference constraints is the documented validated environment.

```bash
python -m pip install -e ".[dev,data]" -c constraints/ci-py313-ubuntu2404.txt
python scripts/check_repository_safety.py
python -m ruff check --select E9,F63,F7,F82 src scripts tests
python -m pytest -q -W error::DeprecationWarning
```

## Contribution rules

- Keep frozen research parameters and ETF universe unchanged unless a **separate, explicitly reviewed new research protocol** is approved. Do not optimise using the existing evaluation data.
- Add deterministic synthetic tests for proposed changes; use no broker keys, network market downloads or proprietary fixtures in CI.
- If changing simulation internals, compare **complete** daily equity, after-tax, trade and metric CSVs with the frozen historical baseline using `scripts/compare_experiment_runs.py`, with exact data and configuration hashes.
- Describe assumptions, numerical impacts, regression evidence and known limitations in the PR.
- Keep provider exports, local research results, private files, notebooks with embedded raw data and credentials out of Git. Check `git status --short` and `python scripts/check_repository_safety.py` before pushing.
- Report security vulnerabilities privately according to [SECURITY.md](SECURITY.md). Never open public issues containing a credential.

## Pull request review checklist

- [ ] New/changed behavior has appropriate automated tests.
- [ ] Strict pytest, Ruff and safety checks pass.
- [ ] Data provenance and research status remain explicit.
- [ ] No tracked market data, sensitive identifiers, secrets or unlicensed content.
- [ ] Any change to the backtesting engine is checked against the immutable exploratory reference (if available).
- [ ] Release status and documentation are not overstated.

A passing test suite does **not** certify exchange calendars, legal taxation or live tradability.
