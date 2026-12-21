# Getting started

This guide provides a safe, data-free engineering walkthrough. For source-data preparation, see [reproducibility](reproducibility.md).

## Prerequisites

- Git and Python **3.13.5** (the CI reference version).
- An isolated virtual environment.
- Internet access for installing packages; **not needed** to execute the synthetic suite once dependencies are installed.
- No broker account, credentials or market-data downloads are required for the validation steps below.

The package declares `requires-python >=3.10`, but only the Python 3.13.5 reference setup and the previously tested local Debian environment are verified. Do not infer full compatibility for every supported interpreter or operating system.

## Install from source

```bash
git clone https://github.com/aakashj16/quantitative_etf_strategy.git
cd quantitative_etf_strategy
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev,data]" -c constraints/ci-py313-ubuntu2404.txt
python -m pip check
```

On Windows, activate the virtual environment through the equivalent PowerShell or Command Prompt command. The reference constraints were built for Ubuntu 24.04 x64 and are **not** a platform-neutral lock.

The project also provides `constraints/aria-py313-direct.txt`, the earlier direct-dependency snapshot. For the most reproducible documented environment, use the complete CI constraints as shown above. Avoid unplanned dependency upgrades when checking parity with previous experiments.

## Run data-free checks

```bash
python scripts/check_repository_safety.py
python -m ruff check --select E9,F63,F7,F82 src scripts tests
python -m compileall -q src scripts tests
python -m pytest -q -W error::DeprecationWarning
```

To inspect branch coverage:

```bash
python -m pytest -q -W error::DeprecationWarning \
  --cov=quantitative_etf --cov-branch \
  --cov-report=term-missing:skip-covered
```

The previously reported **67-test** baseline comes from Phase 5. The exact count can increase as documentation checks and subsequent tests are added; always use the current CI result for the revision you're running.

## Repository layout

| Path | Role |
| --- | --- |
| `src/quantitative_etf/` | Backtest engine, risk, orders, taxes, data validation and experiments |
| `configs/` | Frozen strategy, backtest and ETF universe YAML |
| `scripts/` | Data preparation, research CLI, auditing and safety tools |
| `tests/` | Synthetic and regression checks |
| `constraints/` | Tested dependency version constraints |
| `docs/` | Architecture, methodology and historical validation evidence |
| `data/raw/` | Local provider files; ignored by Git |
| `data/processed/` | Local prepared research packages; ignored by Git |
| `outputs/` | Local experiment results; ignored by Git |

## Running without data

Run the synthetic regression suite. **Do not** download arbitrary prices and declare the output primary-ready. The backtesting engine requires aligned sessions, complete price fields, volume under the frozen configuration, compatible corporate actions, and independent exchange-calendar evidence for certified research.

## Running with a local exploratory snapshot

If you already have the Phase 3 lower/upper scenario packages, follow [reproducibility](reproducibility.md). The prepared-data adapter requires `exploratory=True` and rejects primary research. Running the experiment CLI requires `--exploratory`.

## Common problems

| Symptom | What to check |
| --- | --- |
| Python/dependency resolution error | Version, environment activation, reference OS; run `python -m pip check` |
| Missing prepared data | The repository intentionally excludes prices; use a lawful, local dataset |
| Output directory already exists | Choose a **new** output path; tools protect existing experiment artifacts |
| Primary adapter rejects a dataset | Expected for the provisional Phase 3 data; do not bypass this gate |
| Failed strict test or regression comparison | Inspect inputs, manifest and revision; do not suppress warnings or weaken checks |
| Git safety scan flags a file | Remove sensitive data from the tracked index and review local history before publishing |

## Next reading

[Architecture](architecture.md) · [Methodology](research_methodology.md) · [Limitations](limitations.md).
