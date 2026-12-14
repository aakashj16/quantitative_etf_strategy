"""Fail-closed byte-for-byte regression check for local Phase 4 experiment outputs.

Compare the exact metrics, daily equity, after-tax, drawdown, rolling return and
trade CSVs, excluding run-specific provenance such as Git commit. Never accepts
a primary/certified label or an incomplete result manifest.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys


CORE_CSV = {"metrics.csv", "equity.csv", "after_tax.csv", "drawdown.csv", "rolling_252.csv"}
CONTRACT_KEYS = (
    "mode", "primary_ready", "distribution_scenario",
    "warmup_start", "test_start", "test_end", "actual_first_session",
    "actual_last_session", "sessions", "model_configs", "ablation_aliases",
)


def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_manifest(root):
    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("mode") != "exploratory_only" or manifest.get("primary_ready") is not False:
        raise ValueError(f"{root}: expected exploratory_only, primary_ready=false")
    configs = manifest.get("model_configs")
    if not isinstance(configs, dict) or not configs or not all(
        isinstance(name, str) and name.isalnum() for name in configs
    ):
        raise ValueError(f"{root}: invalid model configuration list")
    expected_files = CORE_CSV | {f"{model}_trades.csv" for model in configs}
    declared = manifest.get("output_sha256")
    if not isinstance(declared, dict) or set(declared) != expected_files:
        raise ValueError(f"{root}: unexpected or missing CSV artifacts")
    if not isinstance(manifest.get("input_sha256"), dict) or not manifest["input_sha256"]:
        raise ValueError(f"{root}: missing input fingerprints")
    for filename, digest in declared.items():
        path = root / filename
        if not path.is_file() or sha256(path) != digest:
            raise ValueError(f"{root}: missing or corrupted output: {filename}")
    return manifest


def compare_runs(baseline, candidate):
    """Reject changed inputs, settings or any differences in exported simulations."""
    base, new = Path(baseline), Path(candidate)
    if base.resolve() == new.resolve():
        raise ValueError("Baseline and candidate must be different directories")
    expected, actual = read_manifest(base), read_manifest(new)
    if expected["input_sha256"] != actual["input_sha256"]:
        raise ValueError("Input fingerprints differ; results are not comparable")
    for key in CONTRACT_KEYS:
        if key not in expected or key not in actual or expected[key] != actual[key]:
            raise ValueError(f"Experiment contract changed: {key}")
    # The initial Phase 4 runs predate this optional manifest field. An absent
    # value means the same thing as explicit JSON null: no diagnostic override.
    # The *actual* slippage_rate is already checked in model_configs above.
    # Any non-null override must still match exactly across both runs.
    if expected.get("slippage_sensitivity_bps") != actual.get("slippage_sensitivity_bps"):
        raise ValueError("Experiment contract changed: slippage_sensitivity_bps")
    if expected["output_sha256"] != actual["output_sha256"]:
        differences = sorted(
            name for name in expected["output_sha256"]
            if expected["output_sha256"][name] != actual["output_sha256"].get(name)
        )
        raise ValueError("Simulation outputs differ: " + ", ".join(differences))
    return len(expected["model_configs"]), len(expected["output_sha256"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", required=True, help="Unmodified Phase 4 output directory")
    parser.add_argument("--candidate", required=True, help="Fresh Phase 5 output directory")
    args = parser.parse_args(argv)
    try:
        models, files = compare_runs(args.baseline, args.candidate)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"REGRESSION FAILED: {exc}", file=sys.stderr)
        return 1
    print(f"REGRESSION PASSED: {models} models, {files} CSV files identical")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
