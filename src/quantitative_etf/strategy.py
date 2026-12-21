import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple
import numpy as np
import pandas as pd

from .constants import *
from .utils import DataValidationError, is_valid_price, get_indian_fy
from .orders import PendingOrder, _stricter_cap, merge_pending_orders
from .portfolio import PortfolioMixin
from .corporate_actions import CorporateActionsMixin
from .indicators import IndicatorMixin
from .risk_management import RiskManagementMixin
from .execution import ExecutionMixin
class AdaptiveETFMomentumStrategyV6(PortfolioMixin, CorporateActionsMixin, IndicatorMixin, RiskManagementMixin, ExecutionMixin):
    def generate_signal(
        self,
        current_date: pd.Timestamp,
        adj_close_hist: pd.DataFrame,
        high_hist: pd.DataFrame,
        low_hist: pd.DataFrame,
        close_hist: pd.DataFrame,
        is_month_end: bool,
        available_offensive: List[str],
        liquid_tr_hist: Optional[pd.Series] = None,
        ca_map: Optional[Dict[Tuple[pd.Timestamp, str], float]] = None,
    ) -> Optional[PendingOrder]:
        if self.cfg.static_weights is not None:
            return None

        latest_close = close_hist.iloc[-1].to_dict()
        stale_held = self.update_price_cache(latest_close)
        equity, val_complete, _ = self.evaluate_portfolio(latest_close)
        current_ym = (current_date.year, current_date.month)
        hard_floor_value = self.cfg.starting_capital * (1.0 + self.cfg.hard_capital_floor_pct)

        if val_complete and not stale_held and self.state.mode in {"ACTIVE", "CAUTION"}:
            self.state.peak_equity = max(self.state.peak_equity, equity)

        drawdown_from_peak = (
            ((equity / self.state.peak_equity) - 1.0)
            if (val_complete and self.state.peak_equity > 0)
            else 0.0
        )
        risky_held = {s for s in (set(available_offensive) | {GOLD_ETF}) if self.state.positions.get(s, 0) > 0}

        # 1. HARD CAPITAL SURVIVAL FLOOR
        if self.cfg.use_survival_floor:
            if self.state.mode == "SURVIVAL_HALT_PENDING":
                return PendingOrder(
                    target_weights={CASH_ETF: 1.0},
                    is_mandatory=True,
                    reason="SURVIVAL_HALT_RETRY",
                    priority=PRIORITY_SURVIVAL_HALT,
                    max_equity_weight=0.0,
                    forced_exit_symbols=risky_held,
                )
            if self.state.mode == "SURVIVAL_HALT":
                if self.cfg.permanent_survival_lock:
                    return None
                if val_complete and not stale_held and equity >= hard_floor_value and is_month_end:
                    nifty_stats = self._compute_metrics(adj_close_hist, high_hist, low_hist, close_hist, "NIFTYBEES.NS", True, ca_map)
                    if nifty_stats and nifty_stats["adj_close"] > nifty_stats["sma_200"]:
                        self.state.mode = "ACTIVE"
                        self.state.peak_equity = equity
                        drawdown_from_peak = 0.0
                    else:
                        return None
                else:
                    return None
            elif val_complete and not stale_held and equity <= hard_floor_value:
                self.state.mode = "SURVIVAL_HALT_PENDING"
                return PendingOrder(
                    target_weights={CASH_ETF: 1.0},
                    is_mandatory=True,
                    reason="SURVIVAL_HALT_TRIGGERED",
                    priority=PRIORITY_SURVIVAL_HALT,
                    max_equity_weight=0.0,
                    forced_exit_symbols=risky_held,
                )

        # 2. OPTIONAL TEMPORARY PEAK-DRAWDOWN HALT
        if self.cfg.use_temp_peak_halt:
            if self.state.mode == "TEMP_HALT_PENDING":
                return PendingOrder(
                    target_weights={CASH_ETF: 1.0},
                    is_mandatory=True,
                    reason="TEMP_HALT_RETRY",
                    priority=PRIORITY_TEMP_HALT,
                    max_equity_weight=0.0,
                    forced_exit_symbols=risky_held,
                )
            if self.state.mode == "TEMP_HALT":
                if not is_month_end or stale_held or not val_complete:
                    return None
                nifty_stats = self._compute_metrics(adj_close_hist, high_hist, low_hist, close_hist, "NIFTYBEES.NS", True, ca_map)
                if nifty_stats and nifty_stats["adj_close"] > nifty_stats["sma_200"]:
                    self.state.mode = "ACTIVE"
                    self.state.peak_equity = equity
                    drawdown_from_peak = 0.0
                else:
                    return None
            elif val_complete and not stale_held and drawdown_from_peak <= self.cfg.temp_peak_halt_pct:
                self.state.mode = "TEMP_HALT_PENDING"
                return PendingOrder(
                    target_weights={CASH_ETF: 1.0},
                    is_mandatory=True,
                    reason="TEMP_HALT_TRIGGERED",
                    priority=PRIORITY_TEMP_HALT,
                    max_equity_weight=0.0,
                    forced_exit_symbols=risky_held,
                )

        # 3. ISOLATED DAILY TRAILING STOP-LOSSES (SPLIT-CONSISTENT ATR)
        stopped_today: Set[str] = set()
        for sym, qty in list(self.state.positions.items()):
            if qty <= 0 or sym == CASH_ETF:
                continue
            if sym == GOLD_ETF and not self.cfg.use_gold_trailing_stop:
                continue
            if sym != GOLD_ETF and not self.cfg.use_equity_trailing_stop:
                continue

            raw_price = latest_close.get(sym)
            if not is_valid_price(raw_price):
                continue

            price = float(raw_price)
            new_peak = max(self.state.peak_prices.get(sym, price), price)
            self.state.peak_prices[sym] = new_peak

            if sym == GOLD_ETF:
                stop_pct = self.cfg.gold_stop_pct
            else:
                stats = self._compute_metrics(adj_close_hist, high_hist, low_hist, close_hist, sym, True, ca_map)
                if stats is not None and np.isfinite(stats["atr"]):
                    atr_pct = (self.cfg.atr_multiplier * stats["atr"]) / new_peak
                    stop_pct = min(self.cfg.max_stop_pct, max(self.cfg.trailing_stop_pct, atr_pct))
                else:
                    stop_pct = self.cfg.trailing_stop_pct

            if price < new_peak * (1.0 - stop_pct):
                stopped_today.add(sym)
                self.state.cooldown_month[sym] = current_ym

        # 4. CONTINUOUS DAILY -15% CAUTION BRAKE
        caution_needs_trim = False
        if self.cfg.use_caution_brake and val_complete and not stale_held:
            if self.state.mode == "ACTIVE" and drawdown_from_peak <= self.cfg.caution_drawdown:
                self.state.mode = "CAUTION"
            elif self.state.mode == "CAUTION" and drawdown_from_peak >= self.cfg.caution_recovery:
                self.state.mode = "ACTIVE"

            if self.state.mode == "CAUTION":
                agg_eq_w = self._aggregate_equity_weight(latest_close, available_offensive)
                if np.isfinite(agg_eq_w) and agg_eq_w > self.cfg.caution_max_equity_weight + 1e-6:
                    caution_needs_trim = True

        # Mid-month mandatory risk response
        if not is_month_end:
            if not stopped_today and not caution_needs_trim:
                return None

            surviving_eq = [
                s for s, q in self.state.positions.items()
                if q > 0 and s in available_offensive and s not in stopped_today
            ]
            forced_exits = set(stopped_today)
            pending_trims: Set[str] = set()
            target: Dict[str, float] = {}
            slot_weight = 1.0 / self.cfg.max_slots

            if self.state.mode == "CAUTION":
                if len(surviving_eq) > 1:
                    scored = []
                    for s in surviving_eq:
                        st = self._compute_metrics(adj_close_hist, high_hist, low_hist, close_hist, s, False, ca_map)
                        scored.append((s, st["score"] if st else -999.0))
                    scored.sort(key=lambda x: x[1], reverse=True)
                    for dropped_sym, _ in scored[1:]:
                        forced_exits.add(dropped_sym)
                    surviving_eq = [scored[0][0]]
                if surviving_eq:
                    target[surviving_eq[0]] = self.cfg.caution_max_equity_weight
                    if caution_needs_trim:
                        pending_trims.add(surviving_eq[0])
            else:
                for s in surviving_eq:
                    target[s] = slot_weight

            if self.state.positions.get(GOLD_ETF, 0) > 0 and GOLD_ETF not in stopped_today:
                gold_p = self._safe_price(GOLD_ETF, latest_close)
                if gold_p is not None and val_complete and equity > 0:
                    gold_w = (self.state.positions[GOLD_ETF] * gold_p) / equity
                    gold_slots = 2 if gold_w > 0.70 else 1
                    preserved_gold = min(max(0.0, 1.0 - sum(target.values())), gold_slots * slot_weight)
                    if preserved_gold > 0:
                        target[GOLD_ETF] = preserved_gold

            cash_w = max(0.0, 1.0 - sum(target.values()))
            if cash_w > 0:
                target[CASH_ETF] = cash_w

            return PendingOrder(
                target_weights=target,
                is_mandatory=True,
                reason="MID_MONTH_RISK_ACTION",
                priority=PRIORITY_MANDATORY_RISK,
                max_equity_weight=self.cfg.caution_max_equity_weight if self.state.mode == "CAUTION" else None,
                forced_exit_symbols=forced_exits,
                pending_trim_symbols=pending_trims,
            )

        # 5. MONTHLY REBALANCE LOGIC
        cash_hurdle_6m = self._compute_cash_hurdle_6m(liquid_tr_hist)
        if self.cfg.use_cash_filter and cash_hurdle_6m is None:
            if stopped_today:
                return PendingOrder(
                    target_weights={CASH_ETF: 1.0},
                    is_mandatory=True,
                    reason="STOP_ONLY_CASH_HURDLE_MISSING",
                    priority=PRIORITY_MANDATORY_RISK,
                    forced_exit_symbols=set(stopped_today),
                )
            return None

        candidates = []
        for sym in available_offensive:
            if self.state.cooldown_month.get(sym) == current_ym:
                continue
            stats = self._compute_metrics(adj_close_hist, high_hist, low_hist, close_hist, sym, True, ca_map)
            if stats is None:
                continue
            passes_trend = (stats["adj_close"] > stats["sma_200"]) if self.cfg.use_200dma else True
            passes_cash = (stats["ret_long"] > cash_hurdle_6m) if self.cfg.use_cash_filter else True
            if passes_trend and passes_cash:
                candidates.append((sym, stats["score"]))

        candidates.sort(key=lambda x: x[1], reverse=True)
        ranked_symbols = [sym for sym, _ in candidates]

        allowed_eq_slots = 1 if (self.cfg.use_caution_brake and self.state.mode == "CAUTION") else self.cfg.max_slots
        selected_eq: List[str] = []
        rank_pos = {sym: idx for idx, sym in enumerate(ranked_symbols)}
        currently_held_eq = sorted(
            [
                s for s, q in self.state.positions.items()
                if q > 0 and s in available_offensive and s not in stopped_today
            ],
            key=lambda s: (rank_pos.get(s, len(ranked_symbols)), s),
        )
        if self.cfg.keep_rank_buffer > 0:
            for sym in currently_held_eq:
                if sym in ranked_symbols[: self.cfg.keep_rank_buffer] and len(selected_eq) < allowed_eq_slots:
                    selected_eq.append(sym)
        for sym in ranked_symbols:
            if sym not in selected_eq and len(selected_eq) < allowed_eq_slots:
                selected_eq.append(sym)

        target_weights: Dict[str, float] = {}
        slot_weight = 1.0 / self.cfg.max_slots
        for sym in selected_eq:
            target_weights[sym] = slot_weight

        unused_slots = self.cfg.max_slots - len(selected_eq)
        if unused_slots > 0:
            use_gold = False
            if (
                self.cfg.use_gold_shield
                and GOLD_ETF not in stopped_today
                and self.state.cooldown_month.get(GOLD_ETF) != current_ym
            ):
                gold_stats = self._compute_metrics(adj_close_hist, high_hist, low_hist, close_hist, GOLD_ETF, True, ca_map)
                if gold_stats and gold_stats["adj_close"] > gold_stats["sma_200"]:
                    use_gold = True
            defensive_sym = GOLD_ETF if use_gold else CASH_ETF
            target_weights[defensive_sym] = target_weights.get(defensive_sym, 0.0) + unused_slots * slot_weight

        is_mandatory = bool(stopped_today) or caution_needs_trim or (self.state.mode == "CAUTION")
        return PendingOrder(
            target_weights=target_weights,
            is_mandatory=is_mandatory,
            reason="MONTHLY_REBALANCE",
            priority=PRIORITY_MANDATORY_RISK if is_mandatory else PRIORITY_REBALANCE,
            max_equity_weight=self.cfg.caution_max_equity_weight if self.state.mode == "CAUTION" else None,
            forced_exit_symbols=set(stopped_today),
            pending_trim_symbols=set(selected_eq) if caution_needs_trim else set(),
        )
