"""Run the preregistered Phase 4 exploratory comparison locally."""
import argparse
from quantitative_etf.experiments import run_experiments


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--prepared", required=True)
    p.add_argument("--configs", default="configs")
    p.add_argument("--output", required=True)
    p.add_argument("--include-ablation", action="store_true")
    p.add_argument("--exploratory", action="store_true", required=True,
                   help="Explicit acknowledgement that the data are not certified")
    p.add_argument("--slippage-bps", type=int, choices=(5, 10, 20, 30),
                   help="Diagnostic execution-cost sensitivity; never changes frozen YAML")
    a = p.parse_args()
    metrics = run_experiments(a.prepared, a.configs, a.output,
                              include_ablation=a.include_ablation, slippage_bps=a.slippage_bps)
    cols = ["model", "primary_final_value", "primary_cagr_pct", "max_dd_pct",
            "sharpe_rf", "fees_paid", "orders", "accounting_reconciliation"]
    print("EXPLORATORY ONLY — primary_ready=false")
    print(metrics[cols].to_string(index=False))


if __name__ == "__main__":
    main()
