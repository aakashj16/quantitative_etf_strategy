"""Synthetic filesystem tests; no licensed market data or network access."""
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "compare_experiment_runs.py"
SPEC = importlib.util.spec_from_file_location("compare_experiment_runs", SCRIPT)
checker = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(checker)


def make_run(root, *, baseline=None):
    root.mkdir()
    files = {
        "metrics.csv": "model,primary_final_value\nB0,100.0\n",
        "equity.csv": "Date,B0\n2022-01-03,100.0\n",
        "after_tax.csv": "Date,B0\n2022-01-03,99.0\n",
        "drawdown.csv": "Date,B0\n2022-01-03,0\n",
        "rolling_252.csv": "Date,B0\n2022-01-03,\n",
        "B0_trades.csv": "date,sym,side\n2022-01-03,NIFTYBEES.NS,BUY\n",
    }
    for name, data in files.items():
        (root / name).write_text(data, encoding="utf-8")
    manifest = {
        "mode": "exploratory_only",
        "primary_ready": False,
        "distribution_scenario": "lower",
        "slippage_sensitivity_bps": None,
        "warmup_start": "2020-12-01", "test_start": "2022-01-01",
        "test_end": "2026-12-11", "actual_first_session": "2022-01-03",
        "actual_last_session": "2026-12-11", "sessions": 1226,
        "model_configs": {"B0": {"static_weights": {"NIFTYBEES.NS": 1.0}}},
        "ablation_aliases": {"M0": "B0", "M1": "B2"},
        "input_sha256": {"configs/strategy.yaml": "known-hash"},
        "output_sha256": {name: hashlib.sha256(data.encode()).hexdigest()
                          for name, data in files.items()},
        "git": {"commit": "different-on-every-run"},
    }
    if baseline is not None:
        manifest["git"]["commit"] = baseline
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return manifest


def test_same_simulations_different_git_commits_pass(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    make_run(a, baseline="old")
    make_run(b, baseline="new")
    assert checker.compare_runs(a, b) == (1, 6)
    assert checker.main(["--baseline", str(a), "--candidate", str(b)]) == 0


def test_changed_trade_history_fails_even_if_terminal_value_same(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    make_run(a)
    make_run(b)
    (b / "B0_trades.csv").write_text("date,sym,side\n2022-01-03,GOLDBEES.NS,BUY\n")
    with pytest.raises(ValueError, match="corrupted output"):
        checker.compare_runs(a, b)


def test_changed_prices_or_config_fail_closed(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    make_run(a)
    manifest = make_run(b)
    manifest["input_sha256"]["configs/strategy.yaml"] = "different"
    (b / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="Input fingerprints"):
        checker.compare_runs(a, b)
    manifest["input_sha256"]["configs/strategy.yaml"] = "known-hash"
    manifest["model_configs"]["B0"]["static_weights"]["NIFTYBEES.NS"] = .5
    (b / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="model_configs"):
        checker.compare_runs(a, b)


def test_missing_or_extra_artifacts_fail_closed(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    make_run(a)
    manifest = make_run(b)
    (b / "after_tax.csv").unlink()
    with pytest.raises(ValueError, match="missing or corrupted output"):
        checker.compare_runs(a, b)
    manifest["output_sha256"]["unapproved.csv"] = "fake"
    (b / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="unexpected or missing CSV"):
        checker.compare_runs(a, b)


def test_older_phase4_missing_slippage_metadata_matches_explicit_null(tmp_path):
    """Old baseline lacks the optional field; fixed model configs still match."""
    a, b = tmp_path / "old_baseline", tmp_path / "new_candidate"
    baseline = make_run(a)
    make_run(b)
    baseline.pop("slippage_sensitivity_bps")
    (a / "manifest.json").write_text(json.dumps(baseline), encoding="utf-8")
    assert checker.compare_runs(a, b) == (1, 6)


def test_non_default_slippage_metadata_must_match(tmp_path):
    a, b = tmp_path / "baseline", tmp_path / "candidate"
    original = make_run(a)
    candidate = make_run(b)
    original.pop("slippage_sensitivity_bps")
    (a / "manifest.json").write_text(json.dumps(original), encoding="utf-8")
    candidate["slippage_sensitivity_bps"] = 5
    (b / "manifest.json").write_text(json.dumps(candidate), encoding="utf-8")
    with pytest.raises(ValueError, match="slippage_sensitivity_bps"):
        checker.compare_runs(a, b)
    original["slippage_sensitivity_bps"] = 20
    (a / "manifest.json").write_text(json.dumps(original), encoding="utf-8")
    with pytest.raises(ValueError, match="slippage_sensitivity_bps"):
        checker.compare_runs(a, b)


def test_required_contract_field_cannot_be_missing(tmp_path):
    a, b = tmp_path / "baseline", tmp_path / "candidate"
    original = make_run(a)
    make_run(b)
    original.pop("sessions")
    (a / "manifest.json").write_text(json.dumps(original), encoding="utf-8")
    with pytest.raises(ValueError, match="sessions"):
        checker.compare_runs(a, b)
