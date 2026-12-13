import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple
import numpy as np
import pandas as pd

from quantitative_etf.constants import *
from quantitative_etf.config import StrategyConfig
from quantitative_etf.orders import PendingOrder, merge_pending_orders
from quantitative_etf.strategy import AdaptiveETFMomentumStrategyV6
from quantitative_etf.backtest import run_backtest, _estimate_incremental_terminal_tax
from quantitative_etf.ablation import run_ablation_study
from quantitative_etf.taxation import RealizedLot, DividendEvent, IndianETFTaxEngine
from quantitative_etf.portfolio import TaxLot
from quantitative_etf.transaction_costs import calculate_zerodha_etf_cost_breakdown, calculate_zerodha_etf_cost
from quantitative_etf.utils import DataValidationError, is_valid_price, get_indian_fy
from quantitative_etf.synthetic import _build_synthetic_data
from quantitative_etf.evaluation import _assert_full_accounting_reconciliation

def test_v6_regression_suite() -> None:
    syn = _build_synthetic_data(n_days=420, start="2021-01-01")
    dates = syn["close"].index
    liquid_tr = syn["liquid_total_return"]

    # TESTS 1-10: Core V1-V4 valuation, LIQUIDBEES non-double-counting, survival retry, CAUTION, merges
    s1 = AdaptiveETFMomentumStrategyV6(StrategyConfig())
    s1.state.cash = 0.0
    s1.state.positions = {"NIFTYBEES.NS": 250, "BANKBEES.NS": 250}
    s1.update_price_cache({"NIFTYBEES.NS": 100.0, "BANKBEES.NS": 100.0})
    assert math.isclose(s1.portfolio_value({"NIFTYBEES.NS": 100.0, "BANKBEES.NS": np.nan}), 50000.0)

    s2 = AdaptiveETFMomentumStrategyV6(StrategyConfig())
    s2.state.cash = 0.0
    s2.state.positions = {CASH_ETF: 50}
    s2.accrue_liquid_non_price_return(pd.Timestamp("2024-05-02"), 50, 1000.0, 1010.0, 1000.0, 1010.0, None, False)
    assert math.isclose(s2.portfolio_value({CASH_ETF: 1010.0}), 50500.0, rel_tol=1e-9)

    s3 = AdaptiveETFMomentumStrategyV6(StrategyConfig())
    s3.state.cash = 0.0
    s3.state.positions = {CASH_ETF: 50}
    s3.accrue_liquid_non_price_return(pd.Timestamp("2024-05-02"), 50, 1000.0, 1000.0, 1000.0, 995.0, None, False)
    assert math.isclose(s3.portfolio_value({CASH_ETF: 1000.0}), 49750.0, rel_tol=1e-9)

    s4 = AdaptiveETFMomentumStrategyV6(StrategyConfig())
    s4.state.positions = {"NIFTYBEES.NS": 100}
    v4, ok4, unp4 = s4.evaluate_portfolio({"NIFTYBEES.NS": np.nan})
    assert ok4 is False and math.isnan(v4) and "NIFTYBEES.NS" in unp4

    s5 = AdaptiveETFMomentumStrategyV6(StrategyConfig())
    s5.state.cash = 0.0
    s5.state.positions = {"NIFTYBEES.NS": 250}
    df_cr = syn["close"].copy()
    df_cr.loc[dates[-2], "NIFTYBEES.NS"] = 140.0
    ord5 = s5.generate_signal(
        dates[-2], df_cr.loc[:dates[-2]], syn["high"].loc[:dates[-2]],
        syn["low"].loc[:dates[-2]], df_cr.loc[:dates[-2]], False, OFFENSIVE_ETFS, liquid_tr.loc[:dates[-2]]
    )
    rem5 = s5.execute_order(dates[-1], {"NIFTYBEES.NS": np.nan, CASH_ETF: 1000.0}, ord5, OFFENSIVE_ETFS)
    assert rem5 is not None and rem5.status == "BLOCKED_MISSING_SELL_PRICE" and s5.state.mode == "SURVIVAL_HALT_PENDING"
    assert s5.execute_order(pd.Timestamp("2025-01-10"), {"NIFTYBEES.NS": 140.0, CASH_ETF: 1000.0}, rem5, OFFENSIVE_ETFS) is None
    assert s5.state.mode == "SURVIVAL_HALT" and s5.state.positions["NIFTYBEES.NS"] == 0

    s6 = AdaptiveETFMomentumStrategyV6(StrategyConfig())
    ord6 = PendingOrder({"NIFTYBEES.NS": 0.5, GOLD_ETF: 0.5}, True, "C50", PRIORITY_MANDATORY_RISK, max_equity_weight=0.50)
    s6.execute_order(pd.Timestamp("2025-01-10"), {"NIFTYBEES.NS": 100.0, GOLD_ETF: 50.0}, ord6, OFFENSIVE_ETFS)
    assert s6._aggregate_equity_weight({"NIFTYBEES.NS": 100.0, GOLD_ETF: 50.0}, OFFENSIVE_ETFS) <= 0.50

    s7 = AdaptiveETFMomentumStrategyV6(StrategyConfig())
    s7.state.peak_equity = 70000.0
    s7.state.cash = 10000.0
    s7.state.positions = {"NIFTYBEES.NS": 450}
    df_caut = syn["close"].copy()
    df_caut.loc[dates[-1], "NIFTYBEES.NS"] = 100.0
    s7.state.peak_prices = {"NIFTYBEES.NS": 100.0}
    ord7 = s7.generate_signal(dates[-1], df_caut, syn["high"], syn["low"], df_caut, False, OFFENSIVE_ETFS, liquid_tr)
    s7.execute_order(pd.Timestamp("2025-01-10"), {"NIFTYBEES.NS": 100.0, CASH_ETF: 1000.0}, ord7, OFFENSIVE_ETFS)
    assert s7._aggregate_equity_weight({"NIFTYBEES.NS": 100.0, CASH_ETF: 1000.0}, OFFENSIVE_ETFS) <= 0.50

    m_stops = merge_pending_orders(
        PendingOrder({"BANKBEES.NS": 0.5, CASH_ETF: 0.5}, True, "S1", PRIORITY_MANDATORY_RISK, forced_exit_symbols={"NIFTYBEES.NS"}),
        PendingOrder({"NIFTYBEES.NS": 0.5, CASH_ETF: 0.5}, True, "S2", PRIORITY_MANDATORY_RISK, forced_exit_symbols={"BANKBEES.NS"}),
    )
    assert m_stops.forced_exit_symbols == {"NIFTYBEES.NS", "BANKBEES.NS"} and m_stops.target_weights == {CASH_ETF: 1.0}

    s9 = AdaptiveETFMomentumStrategyV6(StrategyConfig())
    rem9 = s9.execute_order(
        pd.Timestamp("2025-01-10"), {"NIFTYBEES.NS": np.nan, GOLD_ETF: 50.0},
        PendingOrder({"NIFTYBEES.NS": 0.5, GOLD_ETF: 0.5}, False, "B2"), OFFENSIVE_ETFS
    )
    assert rem9 is not None and rem9.status == "DEFERRED_MISSING_PRICE" and "NIFTYBEES.NS" in rem9.deferred_buy_symbols

    s10 = AdaptiveETFMomentumStrategyV6(StrategyConfig())
    s10.state.cash = 0.0
    s10.state.positions = {"NIFTYBEES.NS": 1}
    s10.state.mode = "SURVIVAL_HALT_PENDING"
    rem10 = s10.execute_order(
        pd.Timestamp("2025-01-15"), {"NIFTYBEES.NS": 10.0, CASH_ETF: 1000.0},
        PendingOrder({CASH_ETF: 1.0}, True, "HALT", PRIORITY_SURVIVAL_HALT, forced_exit_symbols={"NIFTYBEES.NS"}),
        OFFENSIVE_ETFS,
    )
    assert rem10 is not None and rem10.status == "BLOCKED_NEGATIVE_CASH_GUARD" and s10.state.cash >= 0.0

    # TESTS 11-29: V5 regression suite (ordinary sell retry, partial trim, splits, sparse dist, tax, settlement, ablation)
    s11 = AdaptiveETFMomentumStrategyV6(StrategyConfig())
    s11.state.cash = 25000.0
    s11.state.positions = {"NIFTYBEES.NS": 250}
    s11.update_price_cache({"NIFTYBEES.NS": 100.0, "JUNIORBEES.NS": 100.0})
    rem11 = s11.execute_order(
        pd.Timestamp("2025-01-10"), {"NIFTYBEES.NS": np.nan, "JUNIORBEES.NS": 100.0},
        PendingOrder({"JUNIORBEES.NS": 1.0}, False, "ROT", PRIORITY_REBALANCE), OFFENSIVE_ETFS
    )
    assert rem11 is not None and rem11.status == "DEFERRED_MISSING_SELL_PRICE"
    assert s11.execute_order(pd.Timestamp("2025-01-13"), {"NIFTYBEES.NS": 100.0, "JUNIORBEES.NS": 100.0}, rem11, OFFENSIVE_ETFS) is None
    assert s11.state.positions["NIFTYBEES.NS"] == 0 and s11.state.positions["JUNIORBEES.NS"] > 490

    s12 = AdaptiveETFMomentumStrategyV6(StrategyConfig())
    s12.state.cash = 10000.0
    s12.state.positions = {"NIFTYBEES.NS": 400}
    s12.update_price_cache({"NIFTYBEES.NS": 100.0, CASH_ETF: 1000.0})
    rem12 = s12.execute_order(
        pd.Timestamp("2025-01-10"), {"NIFTYBEES.NS": np.nan, CASH_ETF: 1000.0},
        PendingOrder({"NIFTYBEES.NS": 0.5, CASH_ETF: 0.5}, True, "TRIM", PRIORITY_MANDATORY_RISK, max_equity_weight=0.5, pending_trim_symbols={"NIFTYBEES.NS"}),
        OFFENSIVE_ETFS,
    )
    assert rem12 is not None and "NIFTYBEES.NS" not in rem12.forced_exit_symbols
    assert s12.execute_order(pd.Timestamp("2025-01-13"), {"NIFTYBEES.NS": 100.0, CASH_ETF: 1000.0}, rem12, OFFENSIVE_ETFS) is None
    assert 240 <= s12.state.positions["NIFTYBEES.NS"] <= 250

    syn_split = {k: (v.copy() if hasattr(v, "copy") else v) for k, v in syn.items()}
    split_dt = dates[300]
    for k in ["open", "high", "low", "close"]:
        syn_split[k].loc[split_dt:, "NIFTYBEES.NS"] *= 0.5
    syn_split["corporate_actions"] = [{"date": split_dt, "symbol": "NIFTYBEES.NS", "split_ratio": 2.0}]
    res_split = run_backtest(syn_split, StrategyConfig(static_weights={"NIFTYBEES.NS": 1.0}), test_start="2022-01-03")
    assert res_split["max_dd_pct"] > -5.0
    _assert_full_accounting_reconciliation(res_split, syn_split["close"].iloc[-1].to_dict())

    for order_first in [True, False]:
        s21 = AdaptiveETFMomentumStrategyV6(StrategyConfig())
        s21.state.cash = 1000.0
        s21.state.positions = {"NIFTYBEES.NS": 490}
        s21.state.tax_payable_balance = 500.0
        s21.state.mode = "SURVIVAL_HALT_PENDING"
        halt_ord = PendingOrder({CASH_ETF: 1.0}, True, "HALT", PRIORITY_SURVIVAL_HALT, max_equity_weight=0.0, forced_exit_symbols={"NIFTYBEES.NS"})
        px21 = {"NIFTYBEES.NS": 100.0, CASH_ETF: 1000.0}
        dp21: Set[str] = set()
        if order_first:
            rem21 = s21.execute_order(pd.Timestamp("2025-04-02"), px21, halt_ord, OFFENSIVE_ETFS, dp_charged_today=dp21)
            s21.process_tax_payment(pd.Timestamp("2025-04-02"), px21, OFFENSIVE_ETFS, dp_charged_today=dp21)
        else:
            s21.process_tax_payment(pd.Timestamp("2025-04-02"), px21, OFFENSIVE_ETFS, dp_charged_today=dp21)
            rem21 = s21.execute_order(pd.Timestamp("2025-04-02"), px21, halt_ord, OFFENSIVE_ETFS, dp_charged_today=dp21)
        assert rem21 is None and s21.state.mode == "SURVIVAL_HALT" and s21.state.positions["NIFTYBEES.NS"] == 0 and math.isclose(s21.state.tax_payable_balance, 0.0)

    s22 = AdaptiveETFMomentumStrategyV6(StrategyConfig(equity_ltcg_exemption_override=None, slippage_rate=0.0))
    s22.state.realized_lots.append(RealizedLot("NIFTYBEES.NS", pd.Timestamp("2023-05-01"), pd.Timestamp("2025-06-01"), 100, 100000.0, 220000.0))
    s22.state.tax_lots["BANKBEES.NS"] = [TaxLot(pd.Timestamp("2023-05-01"), 100, 100.0, 100.0)]
    term_tax = _estimate_incremental_terminal_tax(s22, 0.30, None, pd.Timestamp("2025-12-01"), {"BANKBEES.NS": 200.0})
    assert 600.0 < term_tax < 660.0

    syn_long = _build_synthetic_data(n_days=780, start="2021-01-01")
    res_ext = run_backtest(syn_long, StrategyConfig(fund_taxes_from_portfolio=False), test_start="2022-01-03")
    res_int = run_backtest(syn_long, StrategyConfig(fund_taxes_from_portfolio=True), test_start="2022-01-03")
    _assert_full_accounting_reconciliation(res_ext, syn_long["close"].iloc[-1].to_dict())
    _assert_full_accounting_reconciliation(res_int, syn_long["close"].iloc[-1].to_dict())

    # ------------------------------------------------------------------
    # NEW V6 REGRESSION TESTS FOR ALL 7 REPORTED V5 DEFECTS (TESTS 30-36)
    # ------------------------------------------------------------------

    # TESTS 30a & 30b (BUG-V5-01): Entering CAUTION mode while at 40% equity caps older ACTIVE-mode buy orders <= 50%
    for buys_only_flag in [False, True]:
        s30 = AdaptiveETFMomentumStrategyV6(StrategyConfig())
        s30.state.peak_equity = 65000.0
        s30.state.cash = 30000.0
        s30.state.positions = {"NIFTYBEES.NS": 200}  # Rs 20,000 (40% equity), total Rs 50,000 (-23.08% dd)
        s30.state.peak_prices = {"NIFTYBEES.NS": 100.0}
        df30 = syn["close"].copy()
        df30.loc[dates[-1], ["NIFTYBEES.NS", "BANKBEES.NS"]] = 100.0
        old_active_order = PendingOrder(
            target_weights={"NIFTYBEES.NS": 0.5, "BANKBEES.NS": 0.5},
            is_mandatory=False,
            reason="OLD_ACTIVE_MONTHLY",
            priority=PRIORITY_REBALANCE,
            buys_only=buys_only_flag,
            max_equity_weight=None,
        )
        sig30 = s30.generate_signal(dates[-1], df30, syn["high"], syn["low"], df30, False, OFFENSIVE_ETFS, liquid_tr)
        assert s30.state.mode == "CAUTION" and sig30 is None
        px30 = {"NIFTYBEES.NS": 100.0, "BANKBEES.NS": 100.0, CASH_ETF: 1000.0}
        s30.execute_order(pd.Timestamp("2025-01-10"), px30, old_active_order, OFFENSIVE_ETFS)
        eq_w30 = s30._aggregate_equity_weight(px30, OFFENSIVE_ETFS)
        assert eq_w30 <= 0.50, f"CAUTION cap bypassed (buys_only={buys_only_flag}): {eq_w30:.4%}"

    # TESTS 31a & 31b (BUG-V5-02): Revalidate partially filled buy legs AND mandatory-order discretionary buys + cash hurdle
    s31 = AdaptiveETFMomentumStrategyV6(StrategyConfig())
    s31.state.cash = 25000.0
    s31.state.positions = {"NIFTYBEES.NS": 250}
    s31.update_price_cache({"NIFTYBEES.NS": 100.0, "JUNIORBEES.NS": 100.0, CASH_ETF: 1000.0})
    ord_rot = PendingOrder({"JUNIORBEES.NS": 1.0}, False, "MONTHLY_REBALANCE", PRIORITY_REBALANCE)
    rem31 = s31.execute_order(
        dates[-2], {"NIFTYBEES.NS": np.nan, "JUNIORBEES.NS": 100.0, CASH_ETF: 1000.0}, ord_rot, OFFENSIVE_ETFS
    )
    assert rem31 is not None and rem31.status == "DEFERRED_MISSING_SELL_PRICE"
    qty_jr_day1 = s31.state.positions["JUNIORBEES.NS"]
    assert qty_jr_day1 > 200
    df_jr_crash = syn["close"].copy()
    df_jr_crash.loc[dates[-2], "JUNIORBEES.NS"] = 50.0  # Far below 200-DMA (~137)
    reval31 = s31.revalidate_pending_order(
        dates[-1], rem31, df_jr_crash.loc[:dates[-2]], syn["high"].loc[:dates[-2]],
        syn["low"].loc[:dates[-2]], df_jr_crash.loc[:dates[-2]], OFFENSIVE_ETFS, liquid_tr.loc[:dates[-2]]
    )
    assert reval31 is not None and "JUNIORBEES.NS" in reval31.cancelled_buy_symbols
    done31 = s31.execute_order(
        dates[-1], {"NIFTYBEES.NS": 100.0, "JUNIORBEES.NS": 50.0, CASH_ETF: 1000.0}, reval31, OFFENSIVE_ETFS
    )
    assert done31 is not None and done31.status == "PARTIAL_WAITING_SETTLEMENT"
    assert s31.state.positions["NIFTYBEES.NS"] == 0
    assert s31.state.pending_cash > 0
    s31.settle_pending_cash()
    assert s31.state.pending_cash > 0
    s31.settle_pending_cash()
    assert math.isclose(s31.state.pending_cash, 0.0)
    assert s31.execute_order(dates[-1] + pd.offsets.BDay(2), {"NIFTYBEES.NS": 100.0, "JUNIORBEES.NS": 50.0, CASH_ETF: 1000.0}, done31, OFFENSIVE_ETFS) is None
    assert s31.state.positions["JUNIORBEES.NS"] == qty_jr_day1  # Zero additional JUNIORBEES bought!
    assert s31.state.positions.get(CASH_ETF, 0) > 0  # Freed proceeds parked in LIQUIDBEES!

    # Mandatory order with discretionary buy failing 6-month cash hurdle
    s31b = AdaptiveETFMomentumStrategyV6(StrategyConfig())
    s31b.state.positions = {"NIFTYBEES.NS": 250}
    df_slow = syn["adj_close"].copy()
    df_slow["BANKBEES.NS"] = 100.0 * (1.00005 ** np.arange(len(dates)))  # Above 200-DMA, but < 6% cash hurdle
    mand_with_buy = PendingOrder(
        {"BANKBEES.NS": 0.5, CASH_ETF: 0.5}, True, "MAND_WITH_BUY", PRIORITY_MANDATORY_RISK,
        status="BLOCKED_MISSING_SELL_PRICE", forced_exit_symbols={"NIFTYBEES.NS"}
    )
    reval31b = s31b.revalidate_pending_order(
        dates[-1], mand_with_buy, df_slow.loc[:dates[-2]], syn["high"].loc[:dates[-2]],
        syn["low"].loc[:dates[-2]], df_slow.loc[:dates[-2]], OFFENSIVE_ETFS, liquid_tr.loc[:dates[-2]]
    )
    assert reval31b is not None and "NIFTYBEES.NS" in reval31b.forced_exit_symbols
    assert "BANKBEES.NS" in reval31b.cancelled_buy_symbols and "BANKBEES.NS" not in reval31b.target_weights

    # TEST 32 (BUG-V5-03): Ordinary sell blocked by fees/negative cash persists explicitly (NOT None) and later expires
    s32 = AdaptiveETFMomentumStrategyV6(StrategyConfig(max_deferred_order_sessions=2))
    s32.state.cash = 0.0
    s32.state.positions = {"NIFTYBEES.NS": 1}
    rem32 = s32.execute_order(
        pd.Timestamp("2025-01-15"), {"NIFTYBEES.NS": 10.0, CASH_ETF: 1000.0},
        PendingOrder({CASH_ETF: 1.0}, False, "ORD_SELL", PRIORITY_REBALANCE), OFFENSIVE_ETFS
    )
    assert rem32 is not None and rem32.status == "BLOCKED_UNECONOMIC_ORDINARY_SELL" and s32.state.cash >= 0.0
    rem32.deferred_sessions = 2
    assert s32.revalidate_pending_order(dates[-1], rem32, syn["adj_close"], syn["high"], syn["low"], syn["close"], OFFENSIVE_ETFS, liquid_tr) is None

    # TESTS 33a, 33b, 33c (BUG-V5-04): Missing LIQUIDBEES TR rejected in strict mode; bridged accurately if allowed; missing daily dist rejected
    syn_gap = {k: (v.copy() if hasattr(v, "copy") else v) for k, v in syn.items()}
    syn_gap["liquid_total_return"].iloc[300] = np.nan
    try:
        run_backtest(syn_gap, StrategyConfig(static_weights={CASH_ETF: 1.0}, strict_liquid_return_continuity=True), test_start="2022-01-03")
        raise AssertionError("Strict mode must reject missing LIQUIDBEES total return observation")
    except DataValidationError:
        pass

    res_full_liq = run_backtest(syn, StrategyConfig(static_weights={CASH_ETF: 1.0}), test_start="2022-01-03")
    res_gap_liq = run_backtest(
        syn_gap, StrategyConfig(static_weights={CASH_ETF: 1.0}, strict_liquid_return_continuity=False), test_start="2022-01-03"
    )
    assert abs(res_full_liq["primary_final_value"] - res_gap_liq["primary_final_value"]) < 0.05, (
        f"Gap reconciliation lost income: full={res_full_liq['primary_final_value']}, gap={res_gap_liq['primary_final_value']}"
    )

    syn_bad_dist = {k: (v.copy() if hasattr(v, "copy") else v) for k, v in syn.items()}
    syn_bad_dist.pop("liquid_total_return")
    dist_s = pd.Series(0.0, index=dates)
    dist_s.iloc[300] = np.nan  # Unexplained missing daily observation
    syn_bad_dist["liquid_distributions"] = dist_s
    try:
        run_backtest(syn_bad_dist, StrategyConfig(static_weights={CASH_ETF: 1.0}), test_start="2022-01-03")
        raise AssertionError("Incomplete daily liquid_distributions must be rejected")
    except DataValidationError:
        pass

    # TESTS 34a & 34b (BUG-V5-05): Bidirectional calendar validation (unexpected price date & missing warm-up calendar)
    syn_unexp = {k: (v.copy() if hasattr(v, "copy") else v) for k, v in syn.items()}
    syn_unexp["nse_calendar"] = dates.delete(300)  # Price data now has 1 unexpected session not in calendar
    syn_no_warm_cal = {k: (v.copy() if hasattr(v, "copy") else v) for k, v in syn.items()}
    syn_no_warm_cal["nse_calendar"] = dates[dates >= pd.Timestamp("2022-01-03")]  # Omits warm-up
    for bad_cal_fn in [
        lambda: run_backtest(syn_unexp, StrategyConfig(), test_start="2022-01-03"),
        lambda: run_backtest(syn_no_warm_cal, StrategyConfig(), test_start="2022-01-03"),
    ]:
        try:
            bad_cal_fn()
            raise AssertionError("Calendar validation should have rejected dataset")
        except DataValidationError:
            pass

    # TEST 35 (BUG-V5-06): Split-consistent ATR matches split-normalised OHLC exactly (ratio == 1.0, NOT 4.43x)
    s35 = AdaptiveETFMomentumStrategyV6(StrategyConfig())
    ca_test = {(split_dt, "NIFTYBEES.NS"): 2.0}
    eval_dt = dates[305]
    m_raw_with_ca = s35._compute_metrics(
        syn_split["adj_close"].loc[:eval_dt], syn_split["high"].loc[:eval_dt],
        syn_split["low"].loc[:eval_dt], syn_split["close"].loc[:eval_dt],
        "NIFTYBEES.NS", True, ca_map=ca_test
    )
    # Build genuinely pre-normalised OHLC where pre-split prices are already halved
    norm_h = syn["high"].loc[:eval_dt].copy()
    norm_l = syn["low"].loc[:eval_dt].copy()
    norm_c = syn["close"].loc[:eval_dt].copy()
    for df_n in [norm_h, norm_l, norm_c]:
        df_n["NIFTYBEES.NS"] *= 0.5
    m_norm = s35._compute_metrics(
        syn_split["adj_close"].loc[:eval_dt], norm_h, norm_l, norm_c, "NIFTYBEES.NS", True, ca_map=None
    )
    assert math.isclose(m_raw_with_ca["atr"], m_norm["atr"], rel_tol=1e-9), (
        f"ATR split distortion: with_ca={m_raw_with_ca['atr']}, norm={m_norm['atr']}"
    )

    # TEST 36 (BUG-V5-07): Mid-month cutoff (2022-05-18) must NOT trigger artificial month-end payout
    res_mid_full = run_backtest(
        syn, StrategyConfig(static_weights={CASH_ETF: 1.0}), test_start="2022-01-03", test_end="2022-05-18"
    )
    syn_trunc = {
        k: (v.loc[: "2022-05-18"].copy() if hasattr(v, "loc") else (v[v <= pd.Timestamp("2022-05-18")] if k == "nse_calendar" else v))
        for k, v in syn.items()
    }
    res_mid_trunc = run_backtest(
        syn_trunc, StrategyConfig(static_weights={CASH_ETF: 1.0}), test_start="2022-01-03", test_end="2022-05-18"
    )
    div_dates_full = [str(d.date.date()) for d in res_mid_full["state"].dividend_events]
    div_dates_trunc = [str(d.date.date()) for d in res_mid_trunc["state"].dividend_events]
    assert "2022-05-18" not in div_dates_full and "2022-04-29" in div_dates_full
    assert div_dates_full == div_dates_trunc
    assert res_mid_full["primary_final_value"] == res_mid_trunc["primary_final_value"]

    # Smoke-test all 14 ablation models on synthetic data
    ablation_df = run_ablation_study(syn, test_start="2022-01-03")
    assert len(ablation_df) == 14

    print("All 36 regression, integration & accounting-invariant tests + 14-row ablation smoke test PASSED.")
