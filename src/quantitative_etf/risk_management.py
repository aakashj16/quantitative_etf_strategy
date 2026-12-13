import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple
import numpy as np
import pandas as pd

from .constants import *
from .utils import DataValidationError, is_valid_price, get_indian_fy
from .orders import PendingOrder, _stricter_cap, merge_pending_orders
class RiskManagementMixin:
    def _reconcile_order_with_risk_state(
        self,
        order: PendingOrder,
        offensive_symbols: List[str],
    ) -> Tuple[PendingOrder, Optional[float]]:
        """
        BUG-V5-01 fix: Always reconciles any pending order against LIVE self.state.mode
        at execution time so an older ACTIVE-mode purchase can never bypass CAUTION or HALT limits.
        """
        mode = self.state.mode
        targets = dict(order.target_weights)
        forced = set(order.forced_exit_symbols)
        cancelled_buys = set(order.cancelled_buy_symbols)
        effective_cap = order.max_equity_weight

        if mode in {"SURVIVAL_HALT_PENDING", "SURVIVAL_HALT", "TEMP_HALT_PENDING", "TEMP_HALT"}:
            risky_held = {s for s in (set(offensive_symbols) | {GOLD_ETF}) if self.state.positions.get(s, 0) > 0}
            return (
                PendingOrder(
                    target_weights={CASH_ETF: 1.0},
                    is_mandatory=True,
                    reason=f"{order.reason}|RECONCILED_{mode}",
                    priority=max(order.priority, PRIORITY_TEMP_HALT),
                    status=order.status,
                    buys_only=False,
                    max_equity_weight=0.0,
                    forced_exit_symbols=forced | risky_held,
                    deferred_sessions=order.deferred_sessions,
                ),
                0.0,
            )

        if mode == "CAUTION" and self.cfg.use_caution_brake:
            effective_cap = _stricter_cap(effective_cap, self.cfg.caution_max_equity_weight)
            eq_targets = {s: w for s, w in targets.items() if s in offensive_symbols and w > 0.0}
            eq_sum = sum(eq_targets.values())
            if effective_cap is not None and eq_sum > effective_cap + 1e-9:
                # Prefer keeping an already-held offensive ETF up to effective_cap; route excess to CASH_ETF
                held_in_targets = [s for s in eq_targets if self.state.positions.get(s, 0) > 0]
                keeper = held_in_targets[0] if held_in_targets else next(iter(eq_targets.keys()))
                freed_weight = 0.0
                for s in list(eq_targets.keys()):
                    if s == keeper:
                        old_w = targets[s]
                        new_w = min(old_w, effective_cap)
                        targets[s] = new_w
                        freed_weight += max(0.0, old_w - new_w)
                    else:
                        freed_weight += targets.pop(s, 0.0)
                        cancelled_buys.add(s)
                if freed_weight > 0.0:
                    targets[CASH_ETF] = targets.get(CASH_ETF, 0.0) + freed_weight

            reconciled = PendingOrder(
                target_weights=targets,
                is_mandatory=order.is_mandatory,
                reason=order.reason,
                priority=order.priority,
                status=order.status,
                buys_only=order.buys_only,
                max_equity_weight=effective_cap,
                forced_exit_symbols=forced,
                pending_trim_symbols=set(order.pending_trim_symbols),
                deferred_buy_symbols=set(order.deferred_buy_symbols) - cancelled_buys,
                cancelled_buy_symbols=cancelled_buys,
                deferred_sessions=order.deferred_sessions,
                unverified_buy_symbols=set(order.unverified_buy_symbols),
            )
            return reconciled, effective_cap

        return order, effective_cap

    def revalidate_pending_order(
        self,
        trade_date: pd.Timestamp,
        order: PendingOrder,
        prev_adj_close: pd.DataFrame,
        prev_high: pd.DataFrame,
        prev_low: pd.DataFrame,
        prev_close: pd.DataFrame,
        available_offensive: List[str],
        prev_liquid_tr: Optional[pd.Series] = None,
        ca_map: Optional[Dict[Tuple[pd.Timestamp, str], float]] = None,
    ) -> Optional[PendingOrder]:
        """
        BUG-V5-01 & BUG-V5-02 fix:
          - Always reconciles pending orders with current risk state (CAUTION / HALT).
          - Revalidates EVERY non-cash target purchase leg on deferred orders (even partially
            filled orders and discretionary buys attached to mandatory exits) against 200-DMA,
            6-month cash hurdle, and cooldown.
          - Mandatory sell/trim exits never expire, while non-mandatory deferred orders expire
            after max_deferred_order_sessions.
        """
        # Always enforce current risk state even on fresh PENDING orders
        order, _ = self._reconcile_order_with_risk_state(order, available_offensive)

        if order.status == "PENDING" or self.cfg.static_weights is not None:
            return order

        order.unverified_buy_symbols.clear()
        order.deferred_sessions += 1
        if order.deferred_sessions > self.cfg.max_deferred_order_sessions:
            if not order.is_mandatory:
                self.state.trade_log.append(
                    {
                        "date": str(trade_date.date()),
                        "sym": "PORTFOLIO",
                        "side": "CANCELLED_EXPIRED_ORDER",
                        "qty": 0,
                        "price": 0.0,
                        "cost": 0.0,
                    }
                )
                return None
            # Mandatory order: keep mandatory exits/trims, expire discretionary non-cash buy legs
            updated_targets = dict(order.target_weights)
            cancelled = set(order.cancelled_buy_symbols)
            for sym in list(updated_targets.keys()):
                if sym != CASH_ETF and sym not in order.forced_exit_symbols and sym not in order.pending_trim_symbols:
                    if self.state.positions.get(sym, 0) == 0:
                        freed = updated_targets.pop(sym, 0.0)
                        updated_targets[CASH_ETF] = updated_targets.get(CASH_ETF, 0.0) + freed
                    cancelled.add(sym)
            order.target_weights = updated_targets
            order.cancelled_buy_symbols = cancelled
            order.deferred_buy_symbols -= cancelled
            return order

        # Revalidate EVERY non-cash target purchase leg independently (BUG-V5-02)
        current_ym = (trade_date.year, trade_date.month)
        halted = self.state.mode in {"SURVIVAL_HALT_PENDING", "SURVIVAL_HALT", "TEMP_HALT_PENDING", "TEMP_HALT"}
        cash_hurdle_6m = self._compute_cash_hurdle_6m(prev_liquid_tr) if self.cfg.use_cash_filter else None
        hurdle_fresh = (prev_liquid_tr is not None and len(prev_liquid_tr) > 0
                        and prev_liquid_tr.index[-1] == prev_close.index[-1]
                        and is_valid_price(prev_liquid_tr.iloc[-1]))
        prev_close_dict = prev_close.iloc[-1].to_dict()
        prev_eq, prev_eq_ok, _ = self.evaluate_portfolio(prev_close_dict)

        updated_targets = dict(order.target_weights)
        updated_deferred = set(order.deferred_buy_symbols)
        updated_cancelled = set(order.cancelled_buy_symbols)

        for sym in list(updated_targets.keys()):
            if sym == CASH_ETF or updated_targets.get(sym, 0.0) <= 0.0:
                continue
            if sym in order.forced_exit_symbols or sym in updated_cancelled:
                continue

            invalid_reason = None
            if not is_valid_price(prev_close_dict.get(sym)) or sym not in prev_adj_close or not is_valid_price(prev_adj_close[sym].iloc[-1]):
                order.unverified_buy_symbols.add(sym)
                continue
            if halted:
                invalid_reason = "HALT_MODE"
            elif self.state.cooldown_month.get(sym) == current_ym:
                invalid_reason = "COOLDOWN"
            elif sym in available_offensive:
                stats = self._compute_metrics(prev_adj_close, prev_high, prev_low, prev_close, sym, True, ca_map)
                if stats is None:
                    order.unverified_buy_symbols.add(sym)
                    continue
                if stats is not None:
                    if self.cfg.use_200dma and stats["adj_close"] <= stats["sma_200"]:
                        invalid_reason = "BELOW_200DMA"
                    elif self.cfg.use_cash_filter and (cash_hurdle_6m is None or (not hurdle_fresh and not self.cfg.allow_constant_liquid_yield_fallback)):
                        order.unverified_buy_symbols.add(sym)
                        continue
                    elif self.cfg.use_cash_filter and stats["ret_long"] <= cash_hurdle_6m:
                        invalid_reason = "BELOW_CASH_HURDLE"
            elif sym == GOLD_ETF and self.cfg.use_gold_shield:
                stats = self._compute_metrics(prev_adj_close, prev_high, prev_low, prev_close, sym, True, ca_map)
                if stats is None:
                    order.unverified_buy_symbols.add(sym)
                    continue
                if stats is not None and stats["adj_close"] <= stats["sma_200"]:
                    invalid_reason = "BELOW_200DMA"

            if invalid_reason is not None:
                old_w = updated_targets[sym]
                held_qty = self.state.positions.get(sym, 0)
                if held_qty > 0 and prev_eq_ok and prev_eq > 0.0:
                    p = self._safe_price(sym, prev_close_dict)
                    held_w = min(old_w, (held_qty * p) / prev_eq) if p is not None else 0.0
                    updated_targets[sym] = held_w
                    freed_w = max(0.0, old_w - held_w)
                else:
                    updated_targets.pop(sym, None)
                    freed_w = old_w

                updated_cancelled.add(sym)
                updated_deferred.discard(sym)
                if freed_w > 0.0:
                    updated_targets[CASH_ETF] = updated_targets.get(CASH_ETF, 0.0) + freed_w

                self.state.trade_log.append(
                    {
                        "date": str(trade_date.date()),
                        "sym": sym,
                        "side": f"CANCELLED_DEFERRED_BUY_{invalid_reason}",
                        "qty": 0,
                        "price": 0.0,
                        "cost": 0.0,
                    }
                )

        order.target_weights = updated_targets
        order.deferred_buy_symbols = updated_deferred
        order.cancelled_buy_symbols = updated_cancelled
        return order
