from datetime import timedelta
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

def test_v5_regression_suite() -> None:
    syn = _build_synthetic_data(n_days=420, start="2021-01-01")
    dates = syn["close"].index
    liquid_tr = syn["liquid_total_return"]

    # TESTS 1-4: Core valuation, LIQUIDBEES non-double-counting, negative TR, unpriceable flag
    s1 = AdaptiveETFMomentumStrategyV6(StrategyConfig())
    s1.state.cash = 0.0
    s1.state.positions = {"NIFTYBEES.NS": 250, "BANKBEES.NS": 250}
    s1.update_price_cache({"NIFTYBEES.NS": 100.0, "BANKBEES.NS": 100.0})
    assert math.isclose(s1.portfolio_value({"NIFTYBEES.NS": 100.0, "BANKBEES.NS": np.nan}), 50000.0)

    s2 = AdaptiveETFMomentumStrategyV6(StrategyConfig())
    s2.state.cash = 0.0
    s2.state.positions = {CASH_ETF: 50}
    s2.accrue_liquid_non_price_return(
        pd.Timestamp("2024-05-02"), 50, 1000.0, 1010.0, 1000.0, 1010.0, None, False
    )
    assert math.isclose(s2.portfolio_value({CASH_ETF: 1010.0}), 50500.0, rel_tol=1e-9)

    s3 = AdaptiveETFMomentumStrategyV6(StrategyConfig())
    s3.state.cash = 0.0
    s3.state.positions = {CASH_ETF: 50}
    s3.accrue_liquid_non_price_return(
        pd.Timestamp("2024-05-02"), 50, 1000.0, 1000.0, 1000.0, 995.0, None, False
    )
    assert math.isclose(s3.portfolio_value({CASH_ETF: 1000.0}), 49750.0, rel_tol=1e-9)

    s4 = AdaptiveETFMomentumStrategyV6(StrategyConfig())
    s4.state.positions = {"NIFTYBEES.NS": 100}
    v4, ok4, unp4 = s4.evaluate_portfolio({"NIFTYBEES.NS": np.nan})
    assert ok4 is False and math.isnan(v4) and "NIFTYBEES.NS" in unp4

    # TESTS 5-10: Survival retry, post-cost 50% cap, CAUTION single-ETF trim, priority merge, deferred buy, micro-block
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
    ord6 = PendingOrder(
        {"NIFTYBEES.NS": 0.5, GOLD_ETF: 0.5}, True, "CAUTION_50", PRIORITY_MANDATORY_RISK, max_equity_weight=0.50
    )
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

    # TEST 11 (BUG-V4-02): Failed ordinary monthly rebalance sell persists and completes next day
    s11 = AdaptiveETFMomentumStrategyV6(StrategyConfig())
    s11.state.cash = 25000.0
    s11.state.positions = {"NIFTYBEES.NS": 250}
    s11.update_price_cache({"NIFTYBEES.NS": 100.0, "JUNIORBEES.NS": 100.0})
    ord11 = PendingOrder({"JUNIORBEES.NS": 1.0}, False, "MONTHLY_ROTATION", PRIORITY_REBALANCE)
    rem11 = s11.execute_order(
        pd.Timestamp("2025-01-10"), {"NIFTYBEES.NS": np.nan, "JUNIORBEES.NS": 100.0}, ord11, OFFENSIVE_ETFS
    )
    assert rem11 is not None and rem11.status == "DEFERRED_MISSING_SELL_PRICE" and rem11.buys_only is False
    assert s11.state.positions["NIFTYBEES.NS"] == 250
    done11 = s11.execute_order(
        pd.Timestamp("2025-01-13"), {"NIFTYBEES.NS": 100.0, "JUNIORBEES.NS": 100.0}, rem11, OFFENSIVE_ETFS
    )
    assert done11 is None and s11.state.positions["NIFTYBEES.NS"] == 0 and s11.state.positions["JUNIORBEES.NS"] > 490

    # TEST 12 (BUG-V4-03): Blocked partial trim stays a 50% partial trim (NOT 100% full exit!)
    s12 = AdaptiveETFMomentumStrategyV6(StrategyConfig())
    s12.state.cash = 10000.0
    s12.state.positions = {"NIFTYBEES.NS": 400}
    s12.update_price_cache({"NIFTYBEES.NS": 100.0, CASH_ETF: 1000.0})
    ord12 = PendingOrder(
        {"NIFTYBEES.NS": 0.50, CASH_ETF: 0.50}, True, "CAUTION_TRIM", PRIORITY_MANDATORY_RISK,
        max_equity_weight=0.50, pending_trim_symbols={"NIFTYBEES.NS"}
    )
    rem12 = s12.execute_order(
        pd.Timestamp("2025-01-10"), {"NIFTYBEES.NS": np.nan, CASH_ETF: 1000.0}, ord12, OFFENSIVE_ETFS
    )
    assert rem12 is not None and rem12.status == "BLOCKED_MISSING_SELL_PRICE"
    assert "NIFTYBEES.NS" not in rem12.forced_exit_symbols and "NIFTYBEES.NS" in rem12.pending_trim_symbols
    done12 = s12.execute_order(
        pd.Timestamp("2025-01-13"), {"NIFTYBEES.NS": 100.0, CASH_ETF: 1000.0}, rem12, OFFENSIVE_ETFS
    )
    assert done12 is None and 240 <= s12.state.positions["NIFTYBEES.NS"] <= 250
    assert s12._aggregate_equity_weight({"NIFTYBEES.NS": 100.0, CASH_ETF: 1000.0}, OFFENSIVE_ETFS) <= 0.50

    # TESTS 13a & 13b (BUG-V4-04): Deferred purchase revalidation (200-DMA breach) AND expiry
    s13 = AdaptiveETFMomentumStrategyV6(StrategyConfig(max_deferred_order_sessions=5))
    df_below = syn["close"].copy()
    df_below.loc[dates[-1], "NIFTYBEES.NS"] = 50.0  # Crashed below 200-DMA
    def_ord = PendingOrder(
        {"NIFTYBEES.NS": 0.5, GOLD_ETF: 0.5}, False, "DEF", PRIORITY_DEFERRED_BUY,
        status="DEFERRED_MISSING_PRICE", buys_only=True, deferred_buy_symbols={"NIFTYBEES.NS"}
    )
    reval = s13.revalidate_pending_order(
        dates[-1], def_ord, df_below, syn["high"], syn["low"], df_below, OFFENSIVE_ETFS
    )
    assert reval is not None and "NIFTYBEES.NS" not in reval.target_weights and reval.target_weights.get(CASH_ETF) == 0.5

    exp_ord = PendingOrder(
        {GOLD_ETF: 0.5}, False, "EXP", PRIORITY_DEFERRED_BUY,
        status="DEFERRED_MISSING_PRICE", buys_only=True, deferred_sessions=5
    )
    assert s13.revalidate_pending_order(
        dates[-1], exp_ord, syn["adj_close"], syn["high"], syn["low"], syn["close"], OFFENSIVE_ETFS
    ) is None

    # TESTS 14 & 15 (BUG-V4-05): Reject missing open prices, empty calendar, partial volume coverage
    bad_open = {k: (v.copy() if hasattr(v, "copy") else v) for k, v in syn.items()}
    bad_open["open"]["NIFTYBEES.NS"] = np.nan
    bad_cal = {k: (v.copy() if hasattr(v, "copy") else v) for k, v in syn.items()}
    bad_cal["nse_calendar"] = pd.DatetimeIndex([])
    bad_vol = {k: (v.copy() if hasattr(v, "copy") else v) for k, v in syn.items()}
    bad_vol["volume"] = bad_vol["volume"][["NIFTYBEES.NS"]]
    for bad_fn in [
        lambda: run_backtest(bad_open, StrategyConfig(), test_start="2022-01-03"),
        lambda: run_backtest(bad_cal, StrategyConfig(), test_start="2022-01-03"),
        lambda: run_backtest(bad_vol, StrategyConfig(require_volume=True), test_start="2022-01-03"),
    ]:
        try:
            bad_fn()
            raise AssertionError("Should have raised DataValidationError")
        except DataValidationError:
            pass

    # TESTS 16a & 16b (BUG-V4-06): Unresolved 2-for-1 split rejected; declared 2-for-1 split preserves exact value
    syn_split = {k: (v.copy() if hasattr(v, "copy") else v) for k, v in syn.items()}
    split_dt = dates[300]
    for k in ["open", "high", "low", "close"]:
        syn_split[k].loc[split_dt:, "NIFTYBEES.NS"] *= 0.5  # Raw OHLC halves; adj_close stays smooth
    try:
        run_backtest(
            syn_split, StrategyConfig(static_weights={"NIFTYBEES.NS": 1.0}), test_start="2022-01-03"
        )
        raise AssertionError("Unresolved 2-for-1 split should have been rejected")
    except DataValidationError:
        pass

    syn_split["corporate_actions"] = [{"date": split_dt, "symbol": "NIFTYBEES.NS", "split_ratio": 2.0}]
    res_split = run_backtest(
        syn_split, StrategyConfig(static_weights={"NIFTYBEES.NS": 1.0}), test_start="2022-01-03"
    )
    assert res_split["max_dd_pct"] > -5.0, f"Fictitious split drawdown detected: {res_split['max_dd_pct']}"
    _assert_full_accounting_reconciliation(res_split, syn_split["close"].iloc[-1].to_dict())

    # TEST 17 (BUG-V4-07): Calendar with 3 extra expected sessions beyond dataset end raises DataValidationError
    syn_short_end = {k: (v.copy() if hasattr(v, "copy") else v) for k, v in syn.items()}
    extra_days = pd.bdate_range(dates[-1] + timedelta(days=1), periods=3)
    syn_short_end["nse_calendar"] = dates.append(extra_days)
    try:
        run_backtest(syn_short_end, StrategyConfig(), test_start="2022-01-03", test_end=str(extra_days[-1].date()))
        raise AssertionError("Missing terminal trading sessions should have been rejected")
    except DataValidationError:
        pass

    # TESTS 18a & 18b (BUG-V4-08): Uncertified sparse distributions rejected; certified sparse event log accepted
    syn_sparse = {k: (v.copy() if hasattr(v, "copy") else v) for k, v in syn.items()}
    syn_sparse.pop("liquid_total_return")
    sparse_s = pd.Series(np.nan, index=dates)
    sparse_s.iloc[-5] = 0.20
    syn_sparse["liquid_distributions"] = sparse_s
    try:
        run_backtest(syn_sparse, StrategyConfig(), test_start="2022-01-03")
        raise AssertionError("Uncertified sparse distribution series should have been rejected")
    except DataValidationError:
        pass

    syn_sparse["liquid_distributions_metadata"] = {
        "complete_event_record": True,
        "coverage_start": str(dates[0].date()),
        "coverage_end": str(dates[-1].date()),
    }
    res_sparse = run_backtest(syn_sparse, StrategyConfig(static_weights={CASH_ETF: 1.0}), test_start="2022-01-03")
    assert res_sparse["liquid_yield_source"] == "OBSERVED_LIQUID_DISTRIBUTIONS_EVENT_LOG"

    # TEST 19 (BUG-V4-09): Distribution entitlement applies strictly to pre-open held units
    s19 = AdaptiveETFMomentumStrategyV6(StrategyConfig())
    pre_open_qty_day1 = s19.state.positions.get(CASH_ETF, 0)  # 0 entering session
    s19.execute_order(
        pd.Timestamp("2025-01-10"), {CASH_ETF: 1000.0}, PendingOrder({CASH_ETF: 1.0}, False, "BUY_LIQ"), OFFENSIVE_ETFS
    )
    assert s19.state.positions[CASH_ETF] > 0
    s19.accrue_liquid_non_price_return(
        pd.Timestamp("2025-01-10"), pre_open_qty_day1, 1000.0, 1000.0, None, None, 0.20, False
    )
    assert math.isclose(s19.state.total_liquid_non_price_return, 0.0)  # Newly bought units earn Rs 0 today!
    pre_open_qty_day2 = s19.state.positions[CASH_ETF]  # Held entering Day 2 -> entitled even if sold at open
    s19.execute_order(
        pd.Timestamp("2025-01-13"), {CASH_ETF: 1000.0},
        PendingOrder({}, True, "EXIT_LIQ", forced_exit_symbols={CASH_ETF}), OFFENSIVE_ETFS
    )
    s19.accrue_liquid_non_price_return(
        pd.Timestamp("2025-01-13"), pre_open_qty_day2, 1000.0, 1000.0, None, None, 0.20, False
    )
    assert math.isclose(s19.state.total_liquid_non_price_return, pre_open_qty_day2 * 0.20)

    # TEST 20 (BUG-V4-10): Extreme negative LIQUIDBEES adjustment never drives cash below zero
    s20 = AdaptiveETFMomentumStrategyV6(StrategyConfig())
    s20.state.cash = 0.0
    s20.state.positions = {CASH_ETF: 1}
    s20.state.liquid_accrued_adjustment = -1200.0
    rem20 = s20.execute_order(
        pd.Timestamp("2025-01-15"), {CASH_ETF: 1000.0},
        PendingOrder({}, True, "EXIT", PRIORITY_SURVIVAL_HALT, forced_exit_symbols={CASH_ETF}), OFFENSIVE_ETFS
    )
    assert s20.state.cash >= 0.0 and rem20 is not None and rem20.status == "BLOCKED_NEGATIVE_CASH_GUARD"

    # TESTS 21a & 21b (BUG-V4-01): Simultaneous survival halt + tax payment in BOTH execution orders
    for order_first in [True, False]:
        s21 = AdaptiveETFMomentumStrategyV6(StrategyConfig())
        s21.state.cash = 1000.0
        s21.state.positions = {"NIFTYBEES.NS": 490}
        s21.state.tax_payable_balance = 500.0
        s21.state.mode = "SURVIVAL_HALT_PENDING"
        halt_ord = PendingOrder(
            {CASH_ETF: 1.0}, True, "SURVIVAL_HALT", PRIORITY_SURVIVAL_HALT,
            max_equity_weight=0.0, forced_exit_symbols={"NIFTYBEES.NS"}
        )
        px21 = {"NIFTYBEES.NS": 100.0, CASH_ETF: 1000.0}
        dp21: Set[str] = set()
        if order_first:
            rem21 = s21.execute_order(pd.Timestamp("2025-04-02"), px21, halt_ord, OFFENSIVE_ETFS, dp_charged_today=dp21)
            s21.process_tax_payment(pd.Timestamp("2025-04-02"), px21, OFFENSIVE_ETFS, dp_charged_today=dp21)
        else:
            s21.process_tax_payment(pd.Timestamp("2025-04-02"), px21, OFFENSIVE_ETFS, dp_charged_today=dp21)
            rem21 = s21.execute_order(pd.Timestamp("2025-04-02"), px21, halt_ord, OFFENSIVE_ETFS, dp_charged_today=dp21)
        assert rem21 is None and s21.state.mode == "SURVIVAL_HALT"
        assert s21.state.positions["NIFTYBEES.NS"] == 0
        assert math.isclose(s21.state.tax_payable_balance, 0.0) and math.isclose(s21.state.taxes_paid_from_cash, 500.0)

    # TEST 22 (BUG-V4-11): Incremental terminal tax combines same-FY realized + unrealized LTCG (no double exemption)
    s22 = AdaptiveETFMomentumStrategyV6(StrategyConfig(equity_ltcg_exemption_override=None, slippage_rate=0.0))
    s22.state.realized_lots.append(
        RealizedLot("NIFTYBEES.NS", pd.Timestamp("2023-05-01"), pd.Timestamp("2025-06-01"), 100, 100000.0, 220000.0)
    )
    s22.state.tax_lots["BANKBEES.NS"] = [TaxLot(pd.Timestamp("2023-05-01"), 100, 100.0, 100.0)]
    term_tax = _estimate_incremental_terminal_tax(
        s22, 0.30, None, pd.Timestamp("2025-12-01"), {"BANKBEES.NS": 200.0}
    )
    # Combined LTCG = 1,20,000 + ~9,980 = ~1,29,980 -> ~4,980 above 1.25L exemption -> ~Rs 647 tax (NOT Rs 0!)
    assert 600.0 < term_tax < 660.0, f"Unexpected incremental terminal tax: {term_tax}"

    # TEST 23 & 29 (BUG-V4-12 + Value Conservation): Multi-year internally & externally funded reconciliation
    syn_long = _build_synthetic_data(n_days=780, start="2021-01-01")
    res_ext = run_backtest(syn_long, StrategyConfig(fund_taxes_from_portfolio=False), test_start="2022-01-03")
    res_int = run_backtest(syn_long, StrategyConfig(fund_taxes_from_portfolio=True), test_start="2022-01-03")
    _assert_full_accounting_reconciliation(res_ext, syn_long["close"].iloc[-1].to_dict())
    _assert_full_accounting_reconciliation(res_int, syn_long["close"].iloc[-1].to_dict())
    assert res_int["primary_final_value"] <= res_ext["primary_final_value"] + 1e-6

    # TESTS 24-28: Future-data invariance, T+2 settlement, zero-volume guard, STT exclusion, 14-model ablation
    cutoff = "2022-05-31"
    syn_alt = {k: (v.copy() if hasattr(v, "copy") else v) for k, v in syn.items()}
    fmask = syn_alt["close"].index > cutoff
    for k in ["open", "high", "low", "close", "adj_close"]:
        syn_alt[k].loc[fmask] *= 3.0
    ra = run_backtest(syn, StrategyConfig(), test_start="2022-01-03", test_end=cutoff)
    rb = run_backtest(syn_alt, StrategyConfig(), test_start="2022-01-03", test_end=cutoff)
    assert ra["primary_final_value"] == rb["primary_final_value"] and ra["orders"] == rb["orders"]

    s25 = AdaptiveETFMomentumStrategyV6(StrategyConfig(pre_t1_settlement_lag_days=2))
    s25.state.cash = 0.0
    s25.state.positions = {"NIFTYBEES.NS": 500}
    c1 = s25.execute_order(
        pd.Timestamp("2022-06-15"), {"NIFTYBEES.NS": 100.0, "BANKBEES.NS": 100.0},
        PendingOrder({"BANKBEES.NS": 1.0}, False, "SW"), OFFENSIVE_ETFS
    )
    assert c1 is not None and c1.status == "PARTIAL_WAITING_SETTLEMENT"
    s25.settle_pending_cash()
    assert s25.state.pending_cash > 9000.0
    s25.settle_pending_cash()
    assert math.isclose(s25.state.pending_cash, 0.0)

    s26 = AdaptiveETFMomentumStrategyV6(StrategyConfig())
    rem26 = s26.execute_order(
        pd.Timestamp("2025-01-10"), {"NIFTYBEES.NS": 100.0},
        PendingOrder({"NIFTYBEES.NS": 1.0}, False, "BUY"), OFFENSIVE_ETFS, volumes={"NIFTYBEES.NS": 0.0}
    )
    assert rem26 is not None and s26.state.positions.get("NIFTYBEES.NS", 0) == 0

    s27 = AdaptiveETFMomentumStrategyV6(StrategyConfig(slippage_rate=0.0))
    s27.execute_order(pd.Timestamp("2024-08-01"), {"NIFTYBEES.NS": 100.0}, PendingOrder({"NIFTYBEES.NS": 1.0}, True, "B"), OFFENSIVE_ETFS)
    s27.execute_order(pd.Timestamp("2024-10-01"), {"NIFTYBEES.NS": 120.0}, PendingOrder({}, True, "S", forced_exit_symbols={"NIFTYBEES.NS"}), OFFENSIVE_ETFS)
    lot27 = s27.state.realized_lots[0]
    sbd = calculate_zerodha_etf_cost_breakdown("NIFTYBEES.NS", "SELL", lot27.qty * 120.0, pd.Timestamp("2024-10-01"), slippage_rate=0.0)
    assert sbd["stt"] > 0.0 and math.isclose(lot27.sell_tax_proceeds_total, lot27.qty * 120.0 - sbd["allowable_tax_cost"])

    ablation_df = run_ablation_study(syn, test_start="2022-01-03")
    assert len(ablation_df) == 14

    print("All 29 regression, integration & accounting-invariant tests + 14-row ablation smoke test PASSED.")
