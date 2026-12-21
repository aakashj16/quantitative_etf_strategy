import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple
import numpy as np
import pandas as pd

from .constants import *
from .utils import DataValidationError, is_valid_price, get_indian_fy
from .orders import PendingOrder, _stricter_cap, merge_pending_orders
from .transaction_costs import calculate_zerodha_etf_cost_breakdown, calculate_zerodha_etf_cost
from .taxation import RealizedLot, DividendEvent, IndianETFTaxEngine
from .config import StrategyConfig
from .data_validator import validate_market_data
from .strategy import AdaptiveETFMomentumStrategyV6
from .evaluation import evaluate_performance
def _estimate_incremental_terminal_tax(
    strat: AdaptiveETFMomentumStrategyV6,
    investor_slab_rate: float,
    equity_ltcg_exemption_override: Optional[float],
    final_date: pd.Timestamp,
    final_close: Dict[str, float],
) -> float:
    hypothetical_lots: List[RealizedLot] = []
    dp_charged: Set[str] = set()
    for sym, lots in strat.state.tax_lots.items():
        p = strat._safe_price(sym, final_close)
        if p is None:
            continue
        for lot in lots:
            if lot.qty > 0:
                bd = calculate_zerodha_etf_cost_breakdown(
                    sym, "SELL", lot.qty * p, final_date,
                    strat.cfg.is_female_primary_holder, strat.cfg.slippage_rate,
                    include_dp_charge=(sym not in dp_charged),
                )
                dp_charged.add(sym)
                hypothetical_lots.append(
                    RealizedLot(
                        symbol=sym,
                        buy_date=lot.buy_date,
                        sell_date=final_date,
                        qty=lot.qty,
                        buy_tax_basis_total=lot.qty * lot.tax_unit_cost,
                        sell_tax_proceeds_total=(lot.qty * p) - bd["allowable_tax_cost"],
                    )
                )
    if not hypothetical_lots:
        return 0.0

    eng_real = IndianETFTaxEngine(investor_slab_rate, equity_ltcg_exemption_override=equity_ltcg_exemption_override)
    _, tax_realized = eng_real.compute_taxes(strat.state.realized_lots, strat.state.dividend_events)
    eng_comb = IndianETFTaxEngine(investor_slab_rate, equity_ltcg_exemption_override=equity_ltcg_exemption_override)
    _, tax_combined = eng_comb.compute_taxes(strat.state.realized_lots + hypothetical_lots, strat.state.dividend_events)
    return float(tax_combined - tax_realized)


def run_backtest(
    data: Dict[str, object],
    config: StrategyConfig,
    test_start: str = "2022-01-01",
    test_end: Optional[str] = None,
    benchmark_curve: Optional[pd.Series] = None,
) -> dict:
    (
        dq_report,
        sliced,
        available_offensive,
        liquid_tr_series,
        liquid_dist_series,
        ca_map,
        month_end_dates,
    ) = validate_market_data(
        data=data,
        test_start=test_start,
        test_end=test_end,
        required_warmup_bars=max(config.trend_window + 1, config.long_window + 1),
        allow_reduced_universe=config.allow_reduced_universe,
        allow_constant_liquid_yield_fallback=config.allow_constant_liquid_yield_fallback,
        static_weights=config.static_weights,
        strict_ohlc_and_spikes=config.strict_ohlc_and_spikes,
        strict_liquid_return_continuity=config.strict_liquid_return_continuity,
        require_volume=config.require_volume,
        require_complete_calendar=config.require_complete_calendar,
    )

    open_df: pd.DataFrame = sliced["open"]
    high_df: pd.DataFrame = sliced["high"]
    low_df: pd.DataFrame = sliced["low"]
    close_df: pd.DataFrame = sliced["close"]
    adj_close_df: pd.DataFrame = sliced["adj_close"]
    vol_df: Optional[pd.DataFrame] = sliced.get("volume")

    all_dates = close_df.index
    start_ts = pd.Timestamp(test_start)
    end_ts = pd.Timestamp(test_end) if test_end else all_dates[-1]
    test_dates = all_dates[(all_dates >= start_ts) & (all_dates <= end_ts)]

    strat = AdaptiveETFMomentumStrategyV6(config)
    live_tax_engine = IndianETFTaxEngine(
        investor_slab_rate=config.investor_slab_rate,
        equity_ltcg_exemption_override=config.equity_ltcg_exemption_override,
    )
    pending_order: Optional[PendingOrder] = None

    # Initialize LIQUIDBEES TR baseline from last pre-test observation if present
    pre_dates = all_dates[all_dates < start_ts]
    if len(pre_dates) > 0 and liquid_tr_series is not None and CASH_ETF in close_df.columns:
        valid_pre = liquid_tr_series.loc[pre_dates].dropna()
        if len(valid_pre) > 0:
            last_p_dt = valid_pre.index[-1]
            c_val = close_df.loc[last_p_dt, CASH_ETF]
            if is_valid_price(valid_pre.iloc[-1]) and is_valid_price(c_val):
                strat.state.last_accrued_liquid_tr = float(valid_pre.iloc[-1])
                strat.state.last_accrued_cash_close = float(c_val)

    # Day-1 open entry
    if config.static_weights is not None:
        pending_order = PendingOrder(
            target_weights=dict(config.static_weights),
            is_mandatory=True,
            reason="BENCHMARK_DAY1_OPEN",
            priority=PRIORITY_REBALANCE,
        )
    elif config.invest_at_test_start and len(pre_dates) > 0:
        last_pre_dt = pre_dates[-1]
        pending_order = strat.generate_signal(
            current_date=last_pre_dt,
            adj_close_hist=adj_close_df.loc[:last_pre_dt],
            high_hist=high_df.loc[:last_pre_dt],
            low_hist=low_df.loc[:last_pre_dt],
            close_hist=close_df.loc[:last_pre_dt],
            is_month_end=True,
            available_offensive=available_offensive,
            liquid_tr_hist=liquid_tr_series.loc[:last_pre_dt] if liquid_tr_series is not None else None,
            ca_map=ca_map,
        )

    gross_equity_points: List[Tuple[pd.Timestamp, float]] = []
    processed_fys: Set[int] = set()
    live_fy_reports: Dict[int, dict] = {}
    incomplete_valuation_days = 0
    use_const_liq_fallback = dq_report.liquid_yield_source == "EXPLICIT_CONSTANT_YIELD_SENSITIVITY_FALLBACK"

    for i, dt in enumerate(test_dates):
        pos_idx = all_dates.get_loc(dt)
        today_open = open_df.loc[dt].to_dict()
        today_vol = vol_df.loc[dt].to_dict() if vol_df is not None else None
        dp_charged_today: Set[str] = set()

        if ca_map:
            strat.apply_corporate_actions(dt, ca_map, today_open)

        strat.settle_pending_cash()

        if config.fund_taxes_from_portfolio and i > 0:
            prev_fy = get_indian_fy(test_dates[i - 1])
            curr_fy = get_indian_fy(dt)
            if curr_fy > prev_fy and prev_fy not in processed_fys:
                fy_lots = [l for l in strat.state.realized_lots if get_indian_fy(l.sell_date) == prev_fy]
                fy_divs = [d for d in strat.state.dividend_events if get_indian_fy(d.date) == prev_fy]
                rep = live_tax_engine.compute_single_fy(prev_fy, fy_lots, fy_divs)
                live_fy_reports[prev_fy] = rep
                processed_fys.add(prev_fy)
                if rep["tax_with_cess"] > 0.0:
                    strat.state.tax_payable_balance += rep["tax_with_cess"]

        pre_open_cash_qty = strat.state.positions.get(CASH_ETF, 0)

        if pending_order is not None and pos_idx > 0:
            prev_dt = all_dates[pos_idx - 1]
            pending_order = strat.revalidate_pending_order(
                trade_date=dt,
                order=pending_order,
                prev_adj_close=adj_close_df.loc[:prev_dt],
                prev_high=high_df.loc[:prev_dt],
                prev_low=low_df.loc[:prev_dt],
                prev_close=close_df.loc[:prev_dt],
                available_offensive=available_offensive,
                prev_liquid_tr=liquid_tr_series.loc[:prev_dt] if liquid_tr_series is not None else None,
                ca_map=ca_map,
            )

        if pending_order is not None:
            pending_order = strat.execute_order(
                dt, today_open, pending_order, available_offensive, today_vol, dp_charged_today
            )

        if config.fund_taxes_from_portfolio and strat.state.tax_payable_balance > 1e-9:
            strat.process_tax_payment(dt, today_open, available_offensive, today_vol, dp_charged_today)

        today_close = close_df.loc[dt].to_dict()
        is_month_end = dt in month_end_dates

        prev_c = float(close_df[CASH_ETF].iloc[pos_idx - 1]) if (CASH_ETF in close_df.columns and pos_idx > 0) else None
        curr_c = float(close_df[CASH_ETF].iloc[pos_idx]) if CASH_ETF in close_df.columns else None
        prev_tr = float(liquid_tr_series.iloc[pos_idx - 1]) if (liquid_tr_series is not None and pos_idx > 0) else None
        curr_tr = float(liquid_tr_series.iloc[pos_idx]) if liquid_tr_series is not None else None
        obs_dist = float(liquid_dist_series.iloc[pos_idx]) if liquid_dist_series is not None else None

        strat.accrue_liquid_non_price_return(
            dt=dt,
            entitled_qty=pre_open_cash_qty,
            prev_cash_close=prev_c,
            curr_cash_close=curr_c,
            prev_liquid_tr=prev_tr,
            curr_liquid_tr=curr_tr,
            observed_dist_per_unit=obs_dist,
            is_month_end=is_month_end,
            use_constant_fallback=use_const_liq_fallback,
        )
        strat.update_price_cache(today_close)

        eq, val_ok, _ = strat.evaluate_portfolio(today_close)
        if not val_ok:
            incomplete_valuation_days += 1
        gross_equity_points.append((dt, eq))

        new_order = strat.generate_signal(
            current_date=dt,
            adj_close_hist=adj_close_df.loc[:dt],
            high_hist=high_df.loc[:dt],
            low_hist=low_df.loc[:dt],
            close_hist=close_df.loc[:dt],
            is_month_end=is_month_end,
            available_offensive=available_offensive,
            liquid_tr_hist=liquid_tr_series.loc[:dt] if liquid_tr_series is not None else None,
            ca_map=ca_map,
        )
        if new_order is not None:
            pending_order = merge_pending_orders(pending_order, new_order)
        elif pending_order is not None:
            # BUG-V5-01 fix: immediately reconcile any existing pending order if mode shifted to CAUTION/HALT
            pending_order, _ = strat._reconcile_order_with_risk_state(pending_order, available_offensive)

    gross_eq_series = pd.Series(
        [val for _, val in gross_equity_points],
        index=[dt for dt, _ in gross_equity_points],
        name=config.name,
    )

    est_unrealized_tax = _estimate_incremental_terminal_tax(
        strat,
        config.investor_slab_rate,
        config.equity_ltcg_exemption_override,
        test_dates[-1],
        close_df.loc[test_dates[-1]].to_dict(),
    )

    if config.fund_taxes_from_portfolio:
        final_fy = get_indian_fy(test_dates[-1])
        terminal_fy_tax_provision = 0.0
        if final_fy not in processed_fys:
            fy_lots = [l for l in strat.state.realized_lots if get_indian_fy(l.sell_date) == final_fy]
            fy_divs = [d for d in strat.state.dividend_events if get_indian_fy(d.date) == final_fy]
            rep = live_tax_engine.compute_single_fy(final_fy, fy_lots, fy_divs)
            live_fy_reports[final_fy] = rep
            terminal_fy_tax_provision = float(rep["tax_with_cess"])

        fy_tax_breakdown = live_fy_reports
        total_assessed_tax = sum(float(r["tax_with_cess"]) for r in live_fy_reports.values())
        outstanding_tax_payable = float(strat.state.tax_payable_balance)
        taxes_paid_from_cash = float(strat.state.taxes_paid_from_cash)

        net_eq_series = gross_eq_series.copy()
        net_eq_series.iloc[-1] = gross_eq_series.iloc[-1] - outstanding_tax_payable - terminal_fy_tax_provision
        primary_curve = net_eq_series
        ext_after_tax_curve = net_eq_series.copy()
    else:
        ret_tax_engine = IndianETFTaxEngine(
            investor_slab_rate=config.investor_slab_rate,
            equity_ltcg_exemption_override=config.equity_ltcg_exemption_override,
        )
        fy_tax_breakdown, total_assessed_tax = ret_tax_engine.compute_taxes(
            strat.state.realized_lots, strat.state.dividend_events
        )
        taxes_paid_from_cash = 0.0
        outstanding_tax_payable = 0.0
        terminal_fy_tax_provision = float(total_assessed_tax)
        primary_curve = gross_eq_series

        ext_after_tax_curve = gross_eq_series.copy()
        for fy_end_yr in sorted(fy_tax_breakdown.keys()):
            fy_tax = float(fy_tax_breakdown[fy_end_yr]["tax_with_cess"])
            if fy_tax > 0.0:
                fy_cutoff = pd.Timestamp(year=fy_end_yr, month=3, day=31)
                mask = ext_after_tax_curve.index >= fy_cutoff
                if mask.any():
                    ext_after_tax_curve.loc[mask] -= fy_tax
                else:
                    ext_after_tax_curve.iloc[-1] -= fy_tax
    metrics = evaluate_performance(primary_curve, gross_eq_series, ext_after_tax_curve, config, strat, benchmark_curve)
    return {
        "name": config.name,
        "tax_funding_mode": (
            "INTERNALLY_FUNDED_FROM_PORTFOLIO"
            if config.fund_taxes_from_portfolio
            else "PRE_TAX_WITH_EXTERNALLY_FUNDED_TAX_ESTIMATE"
        ),
        "universe_mode": dq_report.universe_mode,
        "liquid_yield_source": dq_report.liquid_yield_source,
        "liquid_entitlement_basis": dq_report.liquid_entitlement_basis,
        **metrics,
        "total_assessed_realized_tax": round(total_assessed_tax, 2),
        "taxes_paid_from_cash": round(taxes_paid_from_cash, 2),
        "outstanding_tax_payable": round(outstanding_tax_payable, 2),
        "terminal_fy_tax_provision": round(terminal_fy_tax_provision, 2),
        "est_unrealized_terminal_tax": round(est_unrealized_tax, 2),
        "incomplete_valuation_days": incomplete_valuation_days,
        "final_mode": strat.state.mode,
        "ending_cash": round(strat.state.cash, 2),
        "state": strat.state,
        "fy_tax_breakdown": fy_tax_breakdown,
        "data_quality": dq_report,
        "gross_equity_curve": gross_eq_series,
        "equity_curve": primary_curve,
        "externally_funded_after_tax_curve": ext_after_tax_curve,
        "trade_log": strat.state.trade_log,
    }
