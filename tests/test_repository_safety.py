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


def test_scanner_finds_high_confidence_tokens_without_leaking_contents(tmp_path):
    token = "gh" + "p_" + "A" * 24
    aws = "AK" + "IA" + "B" * 16
    pem = "-----BEGIN " + "PRIVATE KEY-----"
    path = tmp_path / "example.py"
    path.write_text(f"{token}\n{aws}\n{pem}\n", encoding="utf-8")
    failures = module.scan_tracked_text(["example.py"], tmp_path)
    assert [kind for _, kind in failures] == [
        "AWS access key", "GitHub token", "private key header"
    ]
    assert token not in repr(failures) and aws not in repr(failures)


def test_scanner_ignores_safe_text_and_gitkeep(tmp_path):
    (tmp_path / "good.md").write_text("No private credentials here.", encoding="utf-8")
    assert module.scan_tracked_text(["good.md", "data/raw/.gitkeep"], tmp_path) == []


def test_scanner_fails_closed_on_missing_tracked_text(tmp_path):
    failures = module.scan_tracked_text(["missing.py"], tmp_path)
    assert failures == [("missing.py", "unreadable or unsupported tracked text file")]


def test_scanner_checks_tracked_repository_contents():
    assert module.scan_tracked_text(module.tracked_paths(), ROOT) == []
