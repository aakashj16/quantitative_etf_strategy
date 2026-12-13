"""Frozen exploratory benchmark and ablation experiments; no parameter selection."""
from dataclasses import asdict, replace
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys

import numpy as np
import pandas as pd

from .ablation import ablation_configs
from .backtest import run_backtest
from .config_loader import load_research_config
from .evaluation import assert_accounting_reconciliation
from .prepared_data import FIELDS, load_prepared

BENCHMARKS = {
    "B0": ("NIFTYBEES buy and hold", {"NIFTYBEES.NS": 1.0}),
    "B1": ("GOLDBEES buy and hold", {"GOLDBEES.NS": 1.0}),
    "B2": ("Initial 50:50 Nifty and gold; no periodic rebalancing",
           {"NIFTYBEES.NS": 0.5, "GOLDBEES.NS": 0.5}),
    "B3": ("LIQUIDBEES buy and hold", {"LIQUIDBEES.NS": 1.0}),
}
METRICS = (
    "primary_final_value", "primary_cagr_pct", "gross_portfolio_final_value",
    "externally_funded_after_tax_final", "externally_funded_after_tax_cagr_pct",
    "total_assessed_realized_tax", "est_unrealized_terminal_tax",
    "max_dd_pct", "sharpe_rf", "sortino", "calmar", "orders", "fees_paid",
    "ann_turnover_pct", "excess_cagr_pct", "rolling_1y_beat_pct",
    "tax_funding_mode", "universe_mode", "liquid_yield_source",
    "liquid_entitlement_basis", "final_mode", "incomplete_valuation_days",
)


def experiment_configs(base, *, include_ablation=False):
    """Inherit all economic assumptions from the frozen YAML, changing only named rules."""
    if base.static_weights is not None:
        raise ValueError("Expected the dynamic frozen strategy")
    models = {k: replace(base, name=name, static_weights=dict(weights))
              for k, (name, weights) in BENCHMARKS.items()}
    models["M9c"] = replace(base, name="Complete V6")
    if include_ablation:
        for cfg in ablation_configs(base):
            key = cfg.name.split(":", 1)[0]
            if key in {"M0", "M1"}:
                continue  # B0 and B2 are identical configurations apart from name.
            if key == "M9c":
                if replace(cfg, name=base.name) != base:
                    raise ValueError("Frozen configuration differs from M9c")
                continue
            if key in models:
                raise ValueError("Duplicate experiment identifier")
            models[key] = cfg
    return models


def evaluate_suite(data, research, *, include_ablation=False):
    """Run all models on identical sessions and reconcile each terminal ledger."""
    cfgs = experiment_configs(research.strategy, include_ablation=include_ablation)
    close = data["close"]
    dates = close.loc[research.test_start:research.test_end].index
    if len(dates) < 2:
        raise ValueError("Insufficient evaluation sessions")
    results = {}
    for key, cfg in cfgs.items():
        result = run_backtest(data, cfg, test_start=research.test_start,
                              test_end=research.test_end,
                              benchmark_curve=results["B0"]["equity_curve"] if results else None)
        for field in ("equity_curve", "gross_equity_curve", "externally_funded_after_tax_curve"):
            curve = result[field]
            if not curve.index.equals(dates) or not np.isfinite(curve.to_numpy()).all():
                raise ValueError(f"{key}: incomplete or nonfinite {field}")
        if result["incomplete_valuation_days"]:
            raise ValueError(f"{key}: incomplete valuation")
        assert_accounting_reconciliation(result, close.loc[dates[-1]].to_dict())
        if cfg.static_weights is not None:
            trades = [t for t in result["trade_log"] if t["side"] in {"BUY", "SELL", "SELL_FOR_TAX"}]
            buys = [t for t in trades if t["side"] == "BUY"]
            if {t["sym"] for t in buys} != set(cfg.static_weights):
                raise ValueError(f"{key}: benchmark failed to acquire target assets")
            if any(t["date"] != str(dates[0].date()) for t in buys):
                raise ValueError(f"{key}: benchmark did not enter on first session")
            if not cfg.fund_taxes_from_portfolio and any(t["side"] != "BUY" for t in trades):
                raise ValueError(f"{key}: unexpected sale in buy-and-hold benchmark")
        results[key] = result

    equity = pd.DataFrame({k: v["equity_curve"] for k, v in results.items()})
    after_tax = pd.DataFrame({k: v["externally_funded_after_tax_curve"] for k, v in results.items()})
    # Include the initial capital in peak calculations, matching the engine.
    peaks = equity.cummax().clip(lower=research.strategy.starting_capital)
    drawdown = equity / peaks - 1.0
    rolling = equity.pct_change(252)
    metrics = pd.DataFrame([{"model": k, "name": cfgs[k].name,
                             **{m: v[m] for m in METRICS},
                             "accounting_reconciliation": "passed"}
                            for k, v in results.items()])
    # A benchmark compared with itself has zero excess return and never strictly beats itself.
    metrics.loc[metrics.model.eq("B0"), "excess_cagr_pct"] = 0.0
    if len(dates) >= 253:
        metrics.loc[metrics.model.eq("B0"), "rolling_1y_beat_pct"] = 0.0
    return dict(metrics=metrics, equity=equity, after_tax=after_tax,
                drawdown=drawdown, rolling_252=rolling, configs=cfgs,
                results=results)


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _git_metadata():
    def call(*args):
        try:
            return subprocess.check_output(["git", *args], text=True,
                                           stderr=subprocess.DEVNULL).strip()
        except (OSError, subprocess.CalledProcessError):
            return None
    head = call("rev-parse", "HEAD")
    status = call("status", "--porcelain", "--untracked-files=no")
    return {"commit": head, "tracked_worktree_dirty": None if status is None else bool(status)}


def run_experiments(prepared, configs, output, *, include_ablation=False, slippage_bps=None):
    """Write a local, explicitly exploratory report and reproducibility manifest."""
    root, cfg_root, out = Path(prepared), Path(configs), Path(output)
    if out.exists():
        raise FileExistsError(f"Choose a new output directory: {out}")
    inputs = [root / (f + ".csv") for f in FIELDS]
    inputs += [root / f for f in ("quality.json", "provenance.json",
                                  "liquid_distributions_provisional.csv")]
    inputs += [cfg_root / f for f in ("strategy.yaml", "backtest.yaml", "universe.yaml")]
    hashes = {str(p): _sha(p) for p in inputs}
    research = load_research_config(cfg_root, exploratory=True)
    research = replace(research, strategy=replace(research.strategy,
                       allow_reduced_universe=False, require_volume=True))
    if slippage_bps is not None:
        if slippage_bps not in (5, 10, 20, 30):
            raise ValueError("Use the fixed slippage sensitivity grid: 5, 10, 20, 30 bps")
        research = replace(research, strategy=replace(research.strategy, slippage_rate=slippage_bps / 10000))
    data, report = load_prepared(root, exploratory=True)
    if report.get("primary_ready") is not False or not report.get("blockers"):
        raise ValueError("Expected explicitly provisional research data")
    if data["close"].index[0] != pd.Timestamp(research.warmup_start):
        raise ValueError("Unexpected warm-up start")
    if data["close"].index[-1] != pd.Timestamp(research.test_end):
        raise ValueError("Unexpected terminal date")
    suite = evaluate_suite(data, research, include_ablation=include_ablation)
    if any(_sha(p) != hashes[str(p)] for p in inputs):
        raise ValueError("Input files changed during experiment")
    manifest = {
        "mode": "exploratory_only", "primary_ready": False,
        "slippage_sensitivity_bps": slippage_bps,
        "blockers": report["blockers"], "distribution_scenario": report.get("conflict_policy"),
        "input_sha256": hashes, "git": _git_metadata(),
        "environment": {"python": platform.python_version(), "numpy": np.__version__,
                        "pandas": pd.__version__},
        "warmup_start": research.warmup_start, "test_start": research.test_start,
        "test_end": research.test_end, "actual_first_session": str(suite["equity"].index[0].date()),
        "actual_last_session": str(suite["equity"].index[-1].date()),
        "sessions": len(suite["equity"]),
        "model_configs": {k: asdict(v) for k, v in suite["configs"].items()},
        "ablation_aliases": {"M0": "B0", "M1": "B2"},
        "notes": ["No parameter optimization", "252-session rolling return, not calendar-year return",
                  "Primary equity is pre-tax when taxes are externally funded",
                  "External after-tax estimate excludes hypothetical terminal liquidation tax",
                  "Static portfolios hold initial whole-unit purchases without periodic rebalancing",
                  "LIQUIDBEES accrual and reinvestment remain provisional"],
    }
    out.mkdir(parents=True)
    suite["metrics"].to_csv(out / "metrics.csv", index=False)
    for key in ("equity", "after_tax", "drawdown", "rolling_252"):
        suite[key].to_csv(out / (key + ".csv"), index_label="Date")
    for key, result in suite["results"].items():
        pd.DataFrame(result["trade_log"]).to_csv(out / (key + "_trades.csv"), index=False)
    manifest["output_sha256"] = {p.name: _sha(p) for p in sorted(out.glob("*.csv"))}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, allow_nan=False), encoding="utf-8")
    return suite["metrics"]
