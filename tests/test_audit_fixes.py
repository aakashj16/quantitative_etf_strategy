"""Focused regression tests for audit fixes and coverage gaps."""
import json
import runpy
import subprocess
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quantitative_etf import nse_reports
from quantitative_etf.backtest import _estimate_incremental_terminal_tax
from quantitative_etf.config import StrategyConfig
from quantitative_etf.constants import CASH_ETF, GOLD_ETF, OFFENSIVE_ETFS
from quantitative_etf.data_loader import read_nse, read_yahoo
from quantitative_etf.data_provenance import PROVENANCE_SCHEMA_VERSION, sha256_file
from quantitative_etf.exchange_calendar import SPECIAL_SESSIONS
from quantitative_etf.experiment_analysis import analyze
from quantitative_etf.experiments import run_experiments
from quantitative_etf.portfolio import TaxLot
from quantitative_etf.prepared_data import FIELDS, SYMBOLS
from quantitative_etf.strategy import AdaptiveETFMomentumStrategyV6
from quantitative_etf.synthetic import build_synthetic_data
from quantitative_etf.taxation import IndianETFTaxEngine, RealizedLot
from quantitative_etf.transaction_costs import calculate_zerodha_etf_cost_breakdown


ROOT = Path(__file__).resolve().parents[1]


def test_accounting_checks_survive_python_o():
    """Verify explicit ValueError raises even when Python runs with -O."""
    code = (
        "from quantitative_etf.evaluation import assert_accounting_reconciliation\n"
        "from quantitative_etf.synthetic import build_synthetic_data\n"
        "from quantitative_etf.config import StrategyConfig\n"
        "from quantitative_etf.backtest import run_backtest\n"
        "d = build_synthetic_data(n_days=260, start='2021-01-01')\n"
        "res = run_backtest(d, StrategyConfig(), test_start='2021-11-01')\n"
        "close = d['close'].iloc[-1].to_dict()\n"
        "orig = float(res['gross_equity_curve'].iloc[-1])\n"
        "res['gross_equity_curve'].iloc[-1] = orig + 100.0\n"
        "try:\n"
        "    assert_accounting_reconciliation(res, close)\n"
        "    raise SystemExit(10)\n"
        "except ValueError as exc:\n"
        "    assert 'Physical equity conservation failed' in str(exc)\n"
        "res['gross_equity_curve'].iloc[-1] = orig\n"
        "res['state'].cash = -10.0\n"
        "try:\n"
        "    assert_accounting_reconciliation(res, close)\n"
        "    raise SystemExit(11)\n"
        "except ValueError as exc:\n"
        "    assert 'Physical equity conservation failed' in str(exc) or 'Negative cash' in str(exc)\n"
        "print('OK')\n"
    )
    proc = subprocess.run(
        [sys.executable, "-O", "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert "OK" in proc.stdout

    # Also confirm negative cash alone triggers the dedicated guard under -O.
    cash_code = (
        "from quantitative_etf.evaluation import assert_accounting_reconciliation\n"
        "from quantitative_etf.synthetic import build_synthetic_data\n"
        "from quantitative_etf.config import StrategyConfig\n"
        "from quantitative_etf.backtest import run_backtest\n"
        "d = build_synthetic_data(n_days=260, start='2021-01-01')\n"
        "res = run_backtest(d, StrategyConfig(), test_start='2021-11-01')\n"
        "res['state'].cash = -1.0\n"
        "res['state'].starting_capital -= 1.0\n"
        "try:\n"
        "    assert_accounting_reconciliation(res, d['close'].iloc[-1].to_dict())\n"
        "    raise SystemExit(12)\n"
        "except ValueError as exc:\n"
        "    assert 'Negative cash detected' in str(exc)\n"
        "print('CASH_OK')\n"
    )
    proc2 = subprocess.run(
        [sys.executable, "-O", "-c", cash_code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert proc2.returncode == 0, proc2.stderr
    assert "CASH_OK" in proc2.stdout


def test_keep_rank_buffer_tie_breaking_is_rank_ordered():
    """Higher-ranked held ETF wins regardless of dict insertion order in positions."""
    syn = build_synthetic_data(n_days=260, start="2021-01-01")
    dates = syn["close"].index
    # Use deterministic non-zero volatility so vol-adjusted scores are well-defined:
    # INFRABEES.NS ranks #1 (not held), BANKBEES.NS ranks #2 (held), NIFTYBEES.NS ranks #3 (held).
    adj = syn["adj_close"].copy()
    jitter = np.where(np.arange(len(dates)) % 2 == 0, 1.005, 0.995)
    for col in OFFENSIVE_ETFS:
        adj[col] = 100.0 * jitter
    adj["INFRABEES.NS"] = 100.0 * (1.003 ** np.arange(len(dates))) * jitter
    adj["BANKBEES.NS"] = 100.0 * (1.002 ** np.arange(len(dates))) * jitter
    adj["NIFTYBEES.NS"] = 100.0 * (1.001 ** np.arange(len(dates))) * jitter

    selections = []
    for order in (
        {"NIFTYBEES.NS": 10, "BANKBEES.NS": 10},
        {"BANKBEES.NS": 10, "NIFTYBEES.NS": 10},
    ):
        strat = AdaptiveETFMomentumStrategyV6(
            StrategyConfig(keep_rank_buffer=3, use_caution_brake=True, use_survival_floor=False)
        )
        strat.state.positions = dict(order)
        strat.state.peak_equity = 100000.0  # Triggers CAUTION (-15% drawdown) -> 1 slot
        strat.state.cash = 10000.0
        strat.state.peak_prices = {"NIFTYBEES.NS": 100.0, "BANKBEES.NS": 100.0}
        sig = strat.generate_signal(
            dates[-1],
            adj,
            adj * 1.01,
            adj * 0.99,
            adj,
            True,
            OFFENSIVE_ETFS,
            syn["liquid_total_return"],
        )
        assert sig is not None
        eq_chosen = [s for s in sig.target_weights if s in OFFENSIVE_ETFS]
        selections.append(eq_chosen)
    assert selections == [["BANKBEES.NS"], ["BANKBEES.NS"]]


def test_terminal_tax_proxy_charges_dp_fee_once_per_symbol():
    """Multiple open lots of the same symbol incur only one DP fee in terminal proxy."""
    strat = AdaptiveETFMomentumStrategyV6(
        StrategyConfig(slippage_rate=0.0, equity_ltcg_exemption_override=0.0)
    )
    final_dt = pd.Timestamp("2025-12-01")
    strat.state.tax_lots["BANKBEES.NS"] = [
        TaxLot(pd.Timestamp("2025-05-01"), 50, 100.0, 100.0),
        TaxLot(pd.Timestamp("2025-06-01"), 50, 100.0, 100.0),
    ]
    actual_tax = _estimate_incremental_terminal_tax(
        strat, 0.30, 0.0, final_dt, {"BANKBEES.NS": 200.0}
    )

    bd_once = calculate_zerodha_etf_cost_breakdown(
        "BANKBEES.NS", "SELL", 50 * 200.0, final_dt, False, 0.0, include_dp_charge=True
    )
    bd_next = calculate_zerodha_etf_cost_breakdown(
        "BANKBEES.NS", "SELL", 50 * 200.0, final_dt, False, 0.0, include_dp_charge=False
    )
    eng = IndianETFTaxEngine(0.30, equity_ltcg_exemption_override=0.0)
    _, expected_once = eng.compute_taxes(
        [
            RealizedLot("BANKBEES.NS", pd.Timestamp("2025-05-01"), final_dt, 50, 5000.0, 10000.0 - bd_once["allowable_tax_cost"]),
            RealizedLot("BANKBEES.NS", pd.Timestamp("2025-06-01"), final_dt, 50, 5000.0, 10000.0 - bd_next["allowable_tax_cost"]),
        ],
        [],
    )
    _, wrong_twice = eng.compute_taxes(
        [
            RealizedLot("BANKBEES.NS", pd.Timestamp("2025-05-01"), final_dt, 50, 5000.0, 10000.0 - bd_once["allowable_tax_cost"]),
            RealizedLot("BANKBEES.NS", pd.Timestamp("2025-06-01"), final_dt, 50, 5000.0, 10000.0 - bd_once["allowable_tax_cost"]),
        ],
        [],
    )
    assert actual_tax == pytest.approx(expected_once)
    assert actual_tax > wrong_twice + 2.0


def test_special_sessions_single_source_of_truth():
    finalize_mod = runpy.run_path(str(ROOT / "scripts" / "finalize_data.py"))
    assert nse_reports.SPECIAL_SESSIONS is SPECIAL_SESSIONS
    assert "2025-02-01" in SPECIAL_SESSIONS
    assert finalize_mod["SPECIAL"].split() == list(SPECIAL_SESSIONS)


def test_strategy_halt_recovery_caution_trim_and_gold_shield():
    syn = build_synthetic_data(n_days=260, start="2021-01-01")
    dates = syn["close"].index

    # 1. SURVIVAL_HALT recovery (permanent_survival_lock=False)
    strat = AdaptiveETFMomentumStrategyV6(StrategyConfig(permanent_survival_lock=False))
    strat.state.mode = "SURVIVAL_HALT"
    strat.state.cash = 45000.0
    # Mid-month stays halted.
    assert strat.generate_signal(
        dates[-1], syn["adj_close"], syn["high"], syn["low"], syn["close"], False, OFFENSIVE_ETFS
    ) is None
    assert strat.state.mode == "SURVIVAL_HALT"
    # Month-end when NIFTYBEES <= 200-DMA stays halted.
    below_close = syn["close"].copy()
    below_close.iloc[-1, below_close.columns.get_loc("NIFTYBEES.NS")] = 50.0
    assert strat.generate_signal(
        dates[-1], below_close, syn["high"], syn["low"], below_close, True, OFFENSIVE_ETFS, syn["liquid_total_return"]
    ) is None
    assert strat.state.mode == "SURVIVAL_HALT"
    # Month-end when NIFTYBEES > 200-DMA recovers to ACTIVE.
    rec_sig = strat.generate_signal(
        dates[-1], syn["adj_close"], syn["high"], syn["low"], syn["close"], True, OFFENSIVE_ETFS, syn["liquid_total_return"]
    )
    assert strat.state.mode == "ACTIVE"
    assert rec_sig is not None

    # 2. TEMP_HALT entry and recovery
    th = AdaptiveETFMomentumStrategyV6(StrategyConfig(use_temp_peak_halt=True, use_survival_floor=False))
    th.state.peak_equity = 100000.0
    th.state.cash = 70000.0
    th.state.positions = {"NIFTYBEES.NS": 50}
    enter_sig = th.generate_signal(
        dates[-1], syn["adj_close"], syn["high"], syn["low"], syn["close"], False, OFFENSIVE_ETFS
    )
    assert th.state.mode == "TEMP_HALT_PENDING"
    assert enter_sig is not None and enter_sig.reason == "TEMP_HALT_TRIGGERED"
    retry_sig = th.generate_signal(
        dates[-1], syn["adj_close"], syn["high"], syn["low"], syn["close"], False, OFFENSIVE_ETFS
    )
    assert retry_sig is not None and retry_sig.reason == "TEMP_HALT_RETRY"
    th.state.mode = "TEMP_HALT"
    assert th.generate_signal(
        dates[-1], syn["adj_close"], syn["high"], syn["low"], syn["close"], False, OFFENSIVE_ETFS
    ) is None
    assert th.generate_signal(
        dates[-1], below_close, syn["high"], syn["low"], below_close, True, OFFENSIVE_ETFS
    ) is None
    th.generate_signal(
        dates[-1], syn["adj_close"], syn["high"], syn["low"], syn["close"], True, OFFENSIVE_ETFS, syn["liquid_total_return"]
    )
    assert th.state.mode == "ACTIVE"

    # 3. Mid-month CAUTION multi-position trim + Gold preservation
    caut = AdaptiveETFMomentumStrategyV6(StrategyConfig(use_survival_floor=False))
    caut.state.peak_equity = 130000.0
    caut.state.cash = 1000.0
    caut.state.positions = {"NIFTYBEES.NS": 300, "BANKBEES.NS": 300, GOLD_ETF: 200}
    last_close = syn["close"].iloc[-1]
    caut.state.peak_prices = {
        "NIFTYBEES.NS": float(last_close["NIFTYBEES.NS"]),
        "BANKBEES.NS": float(last_close["BANKBEES.NS"]),
        GOLD_ETF: float(last_close[GOLD_ETF]),
    }
    mid_sig = caut.generate_signal(
        dates[-1], syn["adj_close"], syn["high"], syn["low"], syn["close"], False, OFFENSIVE_ETFS, syn["liquid_total_return"]
    )
    assert caut.state.mode == "CAUTION"
    assert mid_sig is not None and mid_sig.reason == "MID_MONTH_RISK_ACTION"
    assert "NIFTYBEES.NS" in mid_sig.forced_exit_symbols
    assert "BANKBEES.NS" in mid_sig.pending_trim_symbols
    assert GOLD_ETF in mid_sig.target_weights

    # 4. Gold shield selection vs cash fallback at month-end
    gs = AdaptiveETFMomentumStrategyV6(StrategyConfig(use_gold_shield=True))
    weak_eq = syn["close"].copy()
    for sym in OFFENSIVE_ETFS:
        weak_eq.iloc[-1, weak_eq.columns.get_loc(sym)] = 10.0
    gold_sig = gs.generate_signal(
        dates[-1], weak_eq, syn["high"], syn["low"], weak_eq, True, OFFENSIVE_ETFS, syn["liquid_total_return"]
    )
    assert gold_sig is not None and gold_sig.target_weights.get(GOLD_ETF) == pytest.approx(1.0)
    weak_all = weak_eq.copy()
    weak_all.iloc[-1, weak_all.columns.get_loc(GOLD_ETF)] = 5.0
    cash_sig = gs.generate_signal(
        dates[-1], weak_all, syn["high"], syn["low"], weak_all, True, OFFENSIVE_ETFS, syn["liquid_total_return"]
    )
    assert cash_sig is not None and cash_sig.target_weights.get(CASH_ETF) == pytest.approx(1.0)


def test_data_loader_read_nse_and_read_yahoo(tmp_path):
    legacy = tmp_path / "legacy.csv"
    legacy.write_text(
        "SYMBOL, SERIES , TIMESTAMP , OPEN , HIGH , LOW , CLOSE , TOTTRDQTY\n"
        "NETFMID150, EQ , 03-JAN-2022 , 100 , 102 , 99 , 101 , 1000\n"
        "NIFTYBEES, BE , 03-JAN-2022 , 200 , 201 , 199 , 200 , 500\n"
    )
    parsed_legacy = read_nse(legacy)
    assert list(parsed_legacy) == ["MID150BEES.NS"]
    assert parsed_legacy["MID150BEES.NS"]["Close"].iloc[0] == 101.0

    udiff = tmp_path / "udiff.csv"
    udiff.write_text(
        "TckrSymb,SctySrs,TradDt,OpnPric,HghPric,LwPric,ClsPric,TtlTradgVol,ISIN\n"
        "NIFTYBEES,EQ,2024-07-08,250,252,249,251,12000,INF204KB14I2\n"
    )
    parsed_udiff = read_nse(udiff)
    assert parsed_udiff["NIFTYBEES.NS"]["Close"].iloc[0] == 251.0

    bad_nse = tmp_path / "bad_nse.csv"
    bad_nse.write_text("FOO,BAR\n1,2\n")
    with pytest.raises(ValueError, match="Unrecognised NSE"):
        read_nse(bad_nse)

    yahoo_dir = tmp_path / "yahoo_dir"
    yahoo_dir.mkdir()
    yahoo_zip = tmp_path / "yahoo.zip"
    csv_body = "Date,Open,High,Low,Close,Volume,Adj Close\n2024-01-02,100,101,99,100,500,100\n"
    with zipfile.ZipFile(yahoo_zip, "w") as zf:
        for sym in ("NIFTYBEES.NS", "GOLDBEES.NS"):
            (yahoo_dir / f"{sym}.csv").write_text(csv_body)
            zf.writestr(f"nested/{sym}.csv", csv_body)
    from_dir = read_yahoo(yahoo_dir, ["NIFTYBEES.NS", "GOLDBEES.NS"])
    from_zip = read_yahoo(yahoo_zip, ["NIFTYBEES.NS", "GOLDBEES.NS"])
    assert from_dir["NIFTYBEES.NS"].equals(from_zip["NIFTYBEES.NS"])

    with pytest.raises(ValueError, match="Expected exactly one"):
        read_yahoo(yahoo_zip, ["MISSING.NS"])

    bad_yahoo = tmp_path / "bad_yahoo"
    bad_yahoo.mkdir()
    (bad_yahoo / "NIFTYBEES.NS.csv").write_text("Date,Close\n2024-01-02,100\n")
    with pytest.raises(ValueError, match="Expected Date"):
        read_yahoo(bad_yahoo, ["NIFTYBEES.NS"])


def test_experiment_analysis_end_to_end_synthetic(tmp_path):
    syn = build_synthetic_data(n_days=340, start="2021-01-01")
    dates = syn["close"].index
    prep = tmp_path / "prepared"
    prep.mkdir()
    written = []
    for field in FIELDS:
        p = prep / f"{field}.csv"
        syn[field].to_csv(p, index_label="Date")
        written.append(p)
    dist = pd.Series(0.0, index=dates, name="Distribution")
    dist_p = prep / "liquid_distributions_provisional.csv"
    dist.to_csv(dist_p, index_label="Date")
    written.append(dist_p)
    quality = {
        "mode": "exploratory_audit",
        "primary_ready": False,
        "sessions": len(dates),
        "quality": {s: {"invalid_dates": [], "zero_volume_dates": []} for s in SYMBOLS},
        "unverified_splits": [],
        "conflict_policy": "lower",
        "blockers": ["synthetic exploratory test"],
    }
    (prep / "quality.json").write_text(json.dumps(quality))
    prov = {
        "schema_version": PROVENANCE_SCHEMA_VERSION,
        "input_sha256": {"synthetic": "0" * 64},
        "output_sha256": {p.name: sha256_file(p) for p in written},
    }
    (prep / "provenance.json").write_text(json.dumps(prov))

    cfgs = tmp_path / "configs"
    cfgs.mkdir()
    (cfgs / "strategy.yaml").write_text((ROOT / "configs" / "strategy.yaml").read_text())
    (cfgs / "universe.yaml").write_text((ROOT / "configs" / "universe.yaml").read_text())
    (cfgs / "backtest.yaml").write_text(
        f"warmup_start: '{dates[0].date()}'\n"
        f"test_start: '{dates[210].date()}'\n"
        f"test_end: '{dates[-1].date()}'\n"
        "allow_reduced_universe: false\n"
        "allow_constant_liquid_yield_fallback: false\n"
        "strict_liquid_return_continuity: true\n"
        "require_volume: true\n"
        "require_complete_calendar: true\n"
        "fund_taxes_from_portfolio: false\n"
    )

    exp_out = tmp_path / "exp_out"
    run_experiments(prep, cfgs, exp_out, include_ablation=False)
    ana_out = tmp_path / "ana_out"
    tables = analyze(exp_out, prep, ana_out)
    assert set(tables) == {
        "annual_returns_pct",
        "risk",
        "drawdown_episodes",
        "regime_mean_daily_bps",
        "regime_session_counts",
        "ablation_deltas",
        "cost_tax",
    }
    manifest = json.loads((ana_out / "analysis_manifest.json").read_text())
    assert any("once-per-symbol DP fee" in n for n in manifest["notes"])
    assert (ana_out / "cost_tax.csv").is_file()
