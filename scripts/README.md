# Scripts

Local research CLI entry points: `download_data.py`, `prepare_data.py`, `finalize_data.py`, and `validate_prepared.py`. See [Phase 3 methodology](../docs/phase3_data_engineering.md) and [acceptance gates](../docs/phase3_acceptance.md). Raw and processed data must remain local.

Engineering safeguard: `python scripts/check_repository_safety.py` checks the tracked Git index for raw or processed data, credentials and output artifacts. CI performs this check automatically.
