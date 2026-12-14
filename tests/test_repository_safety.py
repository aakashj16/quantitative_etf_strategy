from quantitative_etf.synthetic import build_synthetic_data
from pathlib import Path
import importlib.util

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "repository_safety", ROOT / "scripts" / "check_repository_safety.py"
)
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


def test_reject_tracked_market_data():
    paths = [
        "data/raw/private.csv", "data/processed/prices.parquet",
        "data/sample/actual.xlsx", "outputs/metrics.csv",
        "docs/private_data.csv", "notebooks/backtest.ipynb",
        "src/foo/.env", "credentials.json", "secrets/api_token.txt",
        "keys/private.pem", "path/../secret.csv",
    ]
    assert module.unsafe_paths(paths) == paths


def test_permitted_synthetic_sources_and_placeholders():
    paths = [
        "data/raw/.gitkeep", "data/processed/.gitkeep",
        "data/sample/.gitkeep", "outputs/.gitkeep",
        "tests/test_repository_safety.py", "src/quantitative_etf/synthetic.py",
        "docs/phase5_engineering.md", ".github/workflows/ci.yml",
        ".env.example",
    ]
    assert module.unsafe_paths(paths) == []


def test_no_tracked_restricted_files():
    assert module.unsafe_paths(module.tracked_paths()) == []
