from dataclasses import replace
import numpy as np
import pandas as pd
import pytest

from quantitative_etf.config import StrategyConfig
from quantitative_etf.config_loader import ResearchConfig
from quantitative_etf.experiments import experiment_configs, evaluate_suite
from quantitative_etf.synthetic import build_synthetic_data


def test_benchmark_configs_inherit_frozen_economics():
    base = StrategyConfig(slippage_rate=.002, require_volume=True,
                          require_complete_calendar=False)
    configs = experiment_configs(base, include_ablation=True)
    assert len(configs) == 16
    assert configs["B2"].static_weights == {"NIFTYBEES.NS": .5, "GOLDBEES.NS": .5}
    assert configs["B3"].static_weights == {"LIQUIDBEES.NS": 1.}
    assert replace(configs["M9c"], name=base.name) == base
    assert all(c.slippage_rate == .002 and c.require_volume for c in configs.values())
    assert not configs["M2"].use_200dma
    assert configs["M3"].use_200dma
    assert configs["M9d"].use_temp_peak_halt
    assert not base.use_temp_peak_halt


def test_benchmark_suite_same_dates_and_accounting():
    data = build_synthetic_data(n_days=300)
    data.pop("nse_calendar")
    dates = data["close"].index
    cfg = StrategyConfig(require_volume=True)
    research = ResearchConfig(cfg, str(dates[0].date()), str(dates[210].date()),
                              str(dates[-1].date()))
    suite = evaluate_suite(data, research)
    assert list(suite["equity"]) == ["B0", "B1", "B2", "B3", "M9c"]
    assert suite["equity"].index.equals(dates[210:])
    assert np.isfinite(suite["equity"].to_numpy()).all()
    assert suite["metrics"].accounting_reconciliation.eq("passed").all()
    assert suite["metrics"].incomplete_valuation_days.eq(0).all()
    assert suite["drawdown"].le(0).all().all()
    assert suite["rolling_252"].isna().all().all()
    assert suite["metrics"].set_index("model").loc["B0", "orders"] == 1
    assert suite["metrics"].set_index("model").loc["B2", "orders"] == 2


def test_static_base_rejected():
    with pytest.raises(ValueError, match="dynamic"):
        experiment_configs(StrategyConfig(static_weights={"NIFTYBEES.NS": 1.}))
