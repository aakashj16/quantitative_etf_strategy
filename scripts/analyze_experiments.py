"""Analyze an existing exploratory result directory without rerunning trades."""
import argparse
import sys

from quantitative_etf.experiment_analysis import analyze


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("results", "prepared", "output"):
        p.add_argument("--" + name, required=True)
    a = p.parse_args(argv)
    try:
        tables = analyze(**vars(a))
    except (OSError, ValueError) as exc:
        print(f"EXPLORATORY ANALYSIS FAILED: {exc}", file=sys.stderr)
        return 2
    print("EXPLORATORY ONLY — primary_ready=false")
    print("Analysis tables:", ", ".join(tables))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
