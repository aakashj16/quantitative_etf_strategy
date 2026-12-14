"""CLI behaviour checks using no market files or external network calls."""
import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


def run_cli(name, *args):
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / name), *map(str, args)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


def test_run_requires_explicit_exploratory_flag(tmp_path):
    result = run_cli(
        "run_experiments.py", "--prepared", tmp_path / "no_data",
        "--output", tmp_path / "result",
    )
    assert result.returncode == 2
    assert "--exploratory" in result.stderr
    assert "Traceback" not in result.stderr
    assert not (tmp_path / "result").exists()


def test_run_missing_input_is_concise_and_fail_closed(tmp_path):
    destination = tmp_path / "result"
    result = run_cli(
        "run_experiments.py", "--prepared", tmp_path / "no_data",
        "--output", destination, "--exploratory",
    )
    assert result.returncode == 2
    assert "EXPLORATORY RUN FAILED" in result.stderr
    assert "Traceback" not in result.stderr
    assert not destination.exists()


def test_run_refuses_existing_output_without_overwriting(tmp_path):
    destination = tmp_path / "existing"
    destination.mkdir()
    marker = destination / "important.txt"
    marker.write_text("keep")
    result = run_cli(
        "run_experiments.py", "--prepared", tmp_path / "no_data",
        "--output", destination, "--exploratory",
    )
    assert result.returncode == 2
    assert "Choose a new output directory" in result.stderr
    assert marker.read_text() == "keep"


def test_analysis_missing_source_is_concise_and_fail_closed(tmp_path):
    destination = tmp_path / "analysis"
    result = run_cli(
        "analyze_experiments.py", "--results", tmp_path / "no_results",
        "--prepared", tmp_path / "no_data", "--output", destination,
    )
    assert result.returncode == 2
    assert "EXPLORATORY ANALYSIS FAILED" in result.stderr
    assert "Traceback" not in result.stderr
    assert not destination.exists()
