import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple
import numpy as np
import pandas as pd

from .constants import *
from .utils import DataValidationError, is_valid_price, get_indian_fy
from .orders import PendingOrder, _stricter_cap, merge_pending_orders
from .transaction_costs import calculate_zerodha_etf_cost_breakdown, calculate_zerodha_etf_cost
from .portfolio import PortfolioState, TaxLot
from .taxation import RealizedLot, DividendEvent, IndianETFTaxEngine
class ExecutionMixin:
    def _is_bar_tradeable(
        self, sym: str, open_prices: Dict[str, float], volumes: Optional[Dict[str, float]]
    ) -> bool:
        if not is_valid_price(open_prices.get(sym)):
            return False
        if volumes is not None and sym in volumes:
            vol = volumes.get(sym)
            if vol is None or not np.isfinite(vol) or float(vol) <= 0.0:
                return False
        return True

    def _record_fifo_lot_sale(
        self,
        sym: str,
        sell_date: pd.Timestamp,
        sell_qty: int,
        gross_sell_price: float,
        allowable_sell_cost: float,
    ) -> None:
        lots = self.state.tax_lots.get(sym, [])
        remaining = sell_qty
        unit_allowable = allowable_sell_cost / sell_qty
        while remaining > 0 and lots:
            lot = lots[0]
            matched = min(remaining, lot.qty)
            self.state.gross_realized_price_pnl += matched * (gross_sell_price - lot.gross_unit_price)
            self.state.realized_lots.append(
                RealizedLot(
                    symbol=sym,
                    buy_date=lot.buy_date,
                    sell_date=sell_date,
                    qty=matched,
                    buy_tax_basis_total=matched * lot.tax_unit_cost,
                    sell_tax_proceeds_total=matched * (gross_sell_price - unit_allowable),
                )
            )
            lot.qty -= matched
            remaining -= matched
            if lot.qty == 0:
                lots.pop(0)

    def _settlement_rules_for_date(self, trade_date: pd.Timestamp) -> Tuple[float, int]:
        if trade_date >= FULL_PROCEEDS_EFFECTIVE_DATE:
            return 1.0, 0
        if trade_date >= NSE_T1_FULL_MIGRATION_DATE:
            return 0.80, 1
        return 0.80, self.cfg.pre_t1_settlement_lag_days

    def process_tax_payment(
        self,
        trade_date: pd.Timestamp,
        open_prices: Dict[str, float],
        offensive_symbols: List[str],
        volumes: Optional[Dict[str, float]] = None,
        dp_charged_today: Optional[Set[str]] = None,
    ) -> None:
        if self.state.tax_payable_balance <= 1e-9:
            return

        dp_set = dp_charged_today if dp_charged_today is not None else set()
        paid_now = min(self.state.cash, self.state.tax_payable_balance)
        if paid_now > 0.0:
            self.state.cash -= paid_now
            self.state.tax_payable_balance -= paid_now
            self.state.taxes_paid_from_cash += paid_now

        if self.state.tax_payable_balance <= 1e-9:
            return

        same_day_ratio, lag_sessions = self._settlement_rules_for_date(trade_date)
        sell_priority = [CASH_ETF, GOLD_ETF] + list(offensive_symbols)

        for sym in sell_priority:
            if self.state.tax_payable_balance <= 1e-9:
                break
            qty = self.state.positions.get(sym, 0)
            if qty <= 0 or not self._is_bar_tradeable(sym, open_prices, volumes):
                continue

            price = float(open_prices[sym])
            needed_gross = self.state.tax_payable_balance / max(same_day_ratio, 0.01)
            est_units = min(qty, max(1, int(math.ceil((needed_gross * 1.02) / price))))
            bd = calculate_zerodha_etf_cost_breakdown(
                sym, "SELL", est_units * price, trade_date,
                self.cfg.is_female_primary_holder, self.cfg.slippage_rate,
                include_dp_charge=(sym not in dp_set),
            )
            adj = self.state.liquid_accrued_adjustment if (sym == CASH_ETF and est_units == qty) else 0.0
            effective_net = est_units * price - bd["total_cost"] + adj
            if effective_net <= 0.0 or (self.state.cash + effective_net < 0.0):
                continue

            dp_set.add(sym)
            if sym == CASH_ETF and est_units == qty and adj != 0.0:
                self.state.liquid_accrued_adjustment = 0.0
                if adj > 0.0:
                    self.state.dividend_events.append(DividendEvent(date=trade_date, symbol=CASH_ETF, amount=adj))

            self.state.cash += effective_net * same_day_ratio
            if same_day_ratio < 1.0 and lag_sessions > 0:
                self.state.pending_cash_queue.append([lag_sessions, effective_net * (1.0 - same_day_ratio)])

            self.state.positions[sym] -= est_units
            self.state.total_fees_paid += bd["total_cost"]
            self.state.total_traded_value += est_units * price
            self._record_fifo_lot_sale(sym, trade_date, est_units, price, bd["allowable_tax_cost"])
            if self.state.positions[sym] == 0:
                self.state.peak_prices.pop(sym, None)

            self.state.trade_log.append(
                {
                    "date": str(trade_date.date()),
                    "sym": sym,
                    "side": "SELL_FOR_TAX",
                    "qty": est_units,
                    "price": round(price, 2),
                    "cost": round(bd["total_cost"], 2),
                }
            )

            pay_after = min(self.state.cash, self.state.tax_payable_balance)
            if pay_after > 0.0:
                self.state.cash -= pay_after
                self.state.tax_payable_balance -= pay_after
                self.state.taxes_paid_from_cash += pay_after

    def execute_order(
        self,
        trade_date: pd.Timestamp,
        open_prices: Dict[str, float],
        order: PendingOrder,
        offensive_symbols: List[str],
        volumes: Optional[Dict[str, float]] = None,
        dp_charged_today: Optional[Set[str]] = None,
    ) -> Optional[PendingOrder]:
        """
        Executes a PendingOrder while ALWAYS enforcing live portfolio risk state (BUG-V5-01),
        honoring cancelled_buy_symbols (BUG-V5-02), and persisting blocked ordinary micro-sales (BUG-V5-03).
        """
        self.update_price_cache(open_prices)
        # BUG-V5-01 fix: enforce LIVE risk-state limits on every execution!
        order, effective_max_eq = self._reconcile_order_with_risk_state(order, offensive_symbols)

        current_equity, val_complete, _ = self.evaluate_portfolio(open_prices)
        # Live cap reductions are mandatory even on older buy-only orders.
        current_weight = self._aggregate_equity_weight(open_prices, offensive_symbols)
        if effective_max_eq is not None and np.isfinite(current_weight) and current_weight > effective_max_eq + 1e-9:
            order.is_mandatory = True
            order.buys_only = False
            order.priority = max(order.priority, PRIORITY_MANDATORY_RISK)
            order.pending_trim_symbols.update(s for s in offensive_symbols if self.state.positions.get(s, 0) > 0)
            target_sum = sum(order.target_weights.get(s, 0.0) for s in offensive_symbols)
            if target_sum > effective_max_eq:
                for s in offensive_symbols:
                    if s in order.target_weights:
                        order.target_weights[s] *= effective_max_eq / target_sum
                order.target_weights[CASH_ETF] = order.target_weights.get(CASH_ETF, 0.0) + target_sum - effective_max_eq
        same_day_ratio, lag_sessions = self._settlement_rules_for_date(trade_date)
        dp_set = dp_charged_today if dp_charged_today is not None else set()

        blocked_mandatory_full_sells: Set[str] = set()
        blocked_mandatory_trims: Set[str] = set()
        blocked_ordinary_sells: Set[str] = set()
        blocked_ordinary_uneconomic_sells: Set[str] = set()
        blocked_micro_or_negcash_sells: Set[str] = set()
        blocked_negcash_reason = False

        # ------------------------------------------------------------------
        # STEP A: EXECUTE SELLS
        # ------------------------------------------------------------------
        if not order.buys_only:
            for sym in list(self.state.positions.keys()):
                qty = self.state.positions.get(sym, 0)
                if qty <= 0:
                    continue

                is_forced_full = sym in order.forced_exit_symbols
                # Do not liquidate existing partial holdings merely because further buys were cancelled
                if (
                    sym in order.cancelled_buy_symbols
                    and not is_forced_full
                    and sym not in order.pending_trim_symbols
                ):
                    continue

                target_w = 0.0 if is_forced_full else order.target_weights.get(sym, 0.0)

                if not self._is_bar_tradeable(sym, open_prices, volumes):
                    est_p = self._safe_price(sym, open_prices)
                    needs_sell = False
                    if is_forced_full or target_w == 0.0:
                        needs_sell = True
                    elif est_p is not None and val_complete and current_equity > 0:
                        curr_val = qty * est_p
                        target_val = current_equity * target_w
                        if order.is_mandatory and (curr_val / current_equity) > target_w + 1e-4:
                            needs_sell = True
                        elif (curr_val - target_val) > self.cfg.optional_trim_threshold:
                            needs_sell = True

                    if needs_sell:
                        if order.is_mandatory:
                            if is_forced_full or target_w == 0.0:
                                blocked_mandatory_full_sells.add(sym)
                            else:
                                blocked_mandatory_trims.add(sym)
                        else:
                            blocked_ordinary_sells.add(sym)
                    continue

                price = float(open_prices[sym])
                ref_equity = current_equity if val_complete else (qty * price + self.state.cash)
                if order.is_mandatory and effective_max_eq is not None and sym in offensive_symbols and target_w > 0.0:
                    target_qty = int((ref_equity * 0.9975 * target_w) // price)
                else:
                    target_qty = int((ref_equity * target_w) // price)

                if is_forced_full or target_w == 0.0:
                    sell_qty = qty
                elif qty > target_qty:
                    trim_val = (qty - target_qty) * price
                    if order.is_mandatory or trim_val > self.cfg.optional_trim_threshold:
                        sell_qty = qty - target_qty
                    else:
                        sell_qty = 0
                else:
                    sell_qty = 0

                if sell_qty <= 0:
                    continue

                gross_proceeds = sell_qty * price
                bd = calculate_zerodha_etf_cost_breakdown(
                    sym, "SELL", gross_proceeds, trade_date,
                    self.cfg.is_female_primary_holder, self.cfg.slippage_rate,
                    include_dp_charge=(sym not in dp_set),
                )
                cost = bd["total_cost"]

                full_cash_exit = (sym == CASH_ETF and sell_qty == qty)
                adj = self.state.liquid_accrued_adjustment if full_cash_exit else 0.0
                effective_net = gross_proceeds - cost + adj
                projected_cash = (
                    self.state.cash + effective_net * same_day_ratio
                    if effective_net >= 0.0
                    else self.state.cash + effective_net
                )

                if projected_cash < -1e-9 or (gross_proceeds <= cost and not order.is_mandatory):
                    if projected_cash < -1e-9:
                        blocked_negcash_reason = True
                    if order.is_mandatory:
                        blocked_micro_or_negcash_sells.add(sym)
                        self.state.blocked_micro_positions.add(sym)
                    else:
                        # BUG-V5-03 fix: track blocked ordinary sell so rebalance is NOT reported complete
                        blocked_ordinary_uneconomic_sells.add(sym)
                    self.state.trade_log.append(
                        {
                            "date": str(trade_date.date()),
                            "sym": sym,
                            "side": "BLOCKED_NEGATIVE_CASH_SELL" if projected_cash < -1e-9 else "BLOCKED_MICRO_SELL",
                            "qty": sell_qty,
                            "price": round(price, 2),
                            "cost": round(cost, 2),
                        }
                    )
                    continue

                dp_set.add(sym)
                self.state.blocked_micro_positions.discard(sym)

                if full_cash_exit and adj != 0.0:
                    self.state.liquid_accrued_adjustment = 0.0
                    if adj > 0.0:
                        self.state.dividend_events.append(DividendEvent(date=trade_date, symbol=CASH_ETF, amount=adj))

                if effective_net >= 0.0:
                    self.state.cash += effective_net * same_day_ratio
                    if same_day_ratio < 1.0 and lag_sessions > 0:
                        self.state.pending_cash_queue.append([lag_sessions, effective_net * (1.0 - same_day_ratio)])
                else:
                    self.state.cash += effective_net

                self.state.positions[sym] -= sell_qty
                self.state.total_fees_paid += cost
                self.state.total_traded_value += gross_proceeds
                self._record_fifo_lot_sale(sym, trade_date, sell_qty, price, bd["allowable_tax_cost"])
                if self.state.positions[sym] == 0:
                    self.state.peak_prices.pop(sym, None)

                self.state.trade_log.append(
                    {
                        "date": str(trade_date.date()),
                        "sym": sym,
                        "side": "SELL",
                        "qty": sell_qty,
                        "price": round(price, 2),
                        "cost": round(cost, 2),
                    }
                )

        if blocked_mandatory_full_sells or blocked_mandatory_trims or blocked_micro_or_negcash_sells:
            if blocked_mandatory_full_sells or blocked_mandatory_trims:
                status = "BLOCKED_MISSING_SELL_PRICE"
            elif blocked_negcash_reason:
                status = "BLOCKED_NEGATIVE_CASH_GUARD"
            else:
                status = "BLOCKED_UNECONOMIC_MICRO_POSITION"

            still_forced = set(order.forced_exit_symbols) | blocked_mandatory_full_sells
            for s in blocked_micro_or_negcash_sells:
                if order.target_weights.get(s, 0.0) == 0.0 or s in order.forced_exit_symbols:
                    still_forced.add(s)
            still_trims = (set(order.pending_trim_symbols) | blocked_mandatory_trims) - still_forced

            return PendingOrder(
                target_weights=dict(order.target_weights),
                is_mandatory=True,
                reason=order.reason,
                priority=order.priority,
                status=status,
                buys_only=False,
                max_equity_weight=effective_max_eq,
                forced_exit_symbols=still_forced,
                pending_trim_symbols=still_trims,
                cancelled_buy_symbols=set(order.cancelled_buy_symbols),
                deferred_sessions=order.deferred_sessions,
            )

        if self.state.mode == "SURVIVAL_HALT_PENDING" and not self.has_risky_holdings(offensive_symbols):
            self.state.mode = "SURVIVAL_HALT"
        elif self.state.mode == "TEMP_HALT_PENDING" and not self.has_risky_holdings(offensive_symbols):
            self.state.mode = "TEMP_HALT"

        # ------------------------------------------------------------------
        # STEP B: PLAN & EXECUTE WHOLE-UNIT BUYS (WITH LIVE EXPOSURE CAP)
        # ------------------------------------------------------------------
        updated_equity, eq_complete, _ = self.evaluate_portfolio(open_prices)
        if not eq_complete or not np.isfinite(updated_equity):
            updated_equity = self.state.cash + self.state.pending_cash

        available_cash_sim = max(0.0, self.state.cash - self.state.tax_payable_balance)
        deferred_buys: Set[str] = set()
        planned_buys: Dict[str, int] = {}

        for sym, weight in order.target_weights.items():
            if weight <= 0.0 or sym in order.forced_exit_symbols or sym in order.cancelled_buy_symbols:
                continue
            if sym in order.unverified_buy_symbols or not self._is_bar_tradeable(sym, open_prices, volumes):
                deferred_buys.add(sym)
                continue

            price = float(open_prices[sym])
            current_qty = self.state.positions.get(sym, 0)
            shortfall = (updated_equity * weight) - (current_qty * price)
            if shortfall < price:
                continue

            buy_qty = int(min(shortfall, available_cash_sim) // price)
            while buy_qty > 0:
                tv = buy_qty * price
                c = calculate_zerodha_etf_cost(
                    sym, "BUY", tv, trade_date, self.cfg.is_female_primary_holder, self.cfg.slippage_rate
                )
                if tv + c <= available_cash_sim:
                    available_cash_sim -= (tv + c)
                    planned_buys[sym] = buy_qty
                    break
                buy_qty -= 1

        # Exact post-cost aggregate equity exposure check using LIVE effective_max_eq (BUG-V5-01)
        if effective_max_eq is not None and planned_buys:
            while True:
                total_buy_cost = sum(
                    calculate_zerodha_etf_cost(
                        s, "BUY", q * float(open_prices[s]), trade_date,
                        self.cfg.is_female_primary_holder, self.cfg.slippage_rate,
                    )
                    for s, q in planned_buys.items() if q > 0
                )
                proj_equity = updated_equity - total_buy_cost
                proj_agg_eq_val = 0.0
                for s in offensive_symbols:
                    q_tot = self.state.positions.get(s, 0) + planned_buys.get(s, 0)
                    if q_tot > 0:
                        p = self._safe_price(s, open_prices)
                        if p is not None:
                            proj_agg_eq_val += q_tot * p

                if proj_equity <= 0.0 or (proj_agg_eq_val / proj_equity) <= effective_max_eq:
                    break

                eq_planned = [s for s in offensive_symbols if planned_buys.get(s, 0) > 0]
                if not eq_planned:
                    break
                largest_eq = max(eq_planned, key=lambda s: planned_buys[s] * float(open_prices[s]))
                planned_buys[largest_eq] -= 1
                if planned_buys[largest_eq] == 0:
                    del planned_buys[largest_eq]

        for sym, buy_qty in planned_buys.items():
            if buy_qty <= 0:
                continue
            price = float(open_prices[sym])
            trade_val = buy_qty * price
            bd = calculate_zerodha_etf_cost_breakdown(
                sym, "BUY", trade_val, trade_date, self.cfg.is_female_primary_holder, self.cfg.slippage_rate
            )
            cost = bd["total_cost"]
            if trade_val + cost > self.state.cash:
                continue

            self.state.cash -= (trade_val + cost)
            self.state.positions[sym] = self.state.positions.get(sym, 0) + buy_qty
            self.state.tax_lots.setdefault(sym, []).append(
                TaxLot(
                    buy_date=trade_date,
                    qty=buy_qty,
                    gross_unit_price=price,
                    tax_unit_cost=(trade_val + bd["allowable_tax_cost"]) / buy_qty,
                )
            )
            if sym not in self.state.peak_prices:
                self.state.peak_prices[sym] = price
            self.state.total_fees_paid += cost
            self.state.total_traded_value += trade_val
            self.state.trade_log.append(
                {
                    "date": str(trade_date.date()),
                    "sym": sym,
                    "side": "BUY",
                    "qty": buy_qty,
                    "price": round(price, 2),
                    "cost": round(cost, 2),
                }
            )

        if effective_max_eq is not None:
            actual_eq_w = self._aggregate_equity_weight(open_prices, offensive_symbols)
            if np.isfinite(actual_eq_w) and actual_eq_w > effective_max_eq + 1e-9:
                return PendingOrder(
                    target_weights=dict(order.target_weights),
                    is_mandatory=True,
                    reason="EXPOSURE_CAP_RECONCILIATION",
                    priority=max(order.priority, PRIORITY_MANDATORY_RISK),
                    status="BLOCKED_EXPOSURE_CAP",
                    buys_only=False,
                    max_equity_weight=effective_max_eq,
                    pending_trim_symbols={s for s in offensive_symbols if self.state.positions.get(s, 0) > 0},
                    cancelled_buy_symbols=set(order.cancelled_buy_symbols),
                )

        if blocked_ordinary_sells or blocked_ordinary_uneconomic_sells:
            status = (
                "DEFERRED_MISSING_SELL_PRICE"
                if blocked_ordinary_sells
                else "BLOCKED_UNECONOMIC_ORDINARY_SELL"
            )
            return PendingOrder(
                target_weights=dict(order.target_weights),
                is_mandatory=False,
                reason=order.reason,
                priority=PRIORITY_REBALANCE,
                status=status,
                buys_only=False,
                max_equity_weight=effective_max_eq,
                deferred_buy_symbols=deferred_buys,
                cancelled_buy_symbols=set(order.cancelled_buy_symbols),
                deferred_sessions=order.deferred_sessions,
            )

        waiting_settlement = False
        final_eq, final_ok, _ = self.evaluate_portfolio(open_prices)
        if self.state.pending_cash > 0.0 and final_ok:
            for sym, weight in order.target_weights.items():
                if weight <= 0.0 or sym in order.forced_exit_symbols or sym in order.cancelled_buy_symbols:
                    continue
                p = self._safe_price(sym, open_prices)
                if p is not None and ((final_eq * weight) - (self.state.positions.get(sym, 0) * p)) >= p:
                    waiting_settlement = True
                    break

        if deferred_buys or waiting_settlement:
            return PendingOrder(
                target_weights=dict(order.target_weights),
                is_mandatory=False,
                reason="DEFERRED_BUY_OR_SETTLEMENT",
                priority=PRIORITY_DEFERRED_BUY,
                status="DEFERRED_MISSING_PRICE" if deferred_buys else "PARTIAL_WAITING_SETTLEMENT",
                buys_only=True,
                max_equity_weight=effective_max_eq,
                deferred_buy_symbols=deferred_buys,
                cancelled_buy_symbols=set(order.cancelled_buy_symbols),
                deferred_sessions=order.deferred_sessions,
            )

        return None
