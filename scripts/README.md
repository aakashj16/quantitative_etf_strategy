# CLI scripts

These commands operate on **local** inputs. Run from the repository root in an activated virtual environment.

| Script | Purpose |
| --- | --- |
| `download_data.py` | Optional Yahoo snapshot download; accesses network and does not certify data |
| `prepare_data.py` | Preliminary local multi-source preparation and exploratory audit |
| `finalize_data.py` | Reconstruct recorded Phase 3 lower/upper packages from existing source archives and official repairs |
| `validate_prepared.py` | Inspect repairs, optionally request NSE reports, or run the exploratory engine with accounting verification |
| `run_experiments.py` | Run benchmarks and optional ablations; requires `--exploratory` |
| `analyze_experiments.py` | Analyse an existing local exploratory experiment |
| `compare_experiment_runs.py` | Fail-closed, exact comparison of two runs and their manifests |
| `check_repository_safety.py` | Check tracked files for restricted paths and selected credential signatures |

For practical commands, start with [getting started](../docs/getting_started.md) and [reproducibility](../docs/reproducibility.md). For provider requirements and Phase 3 source archives, consult [Phase 3 data engineering](../docs/phase3_data_engineering.md).

Never run the downloader inside CI, present provisional results as certified, or commit local input/output datasets.
