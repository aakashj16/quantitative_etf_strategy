import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple
import numpy as np
import pandas as pd

from .constants import *
from .utils import DataValidationError, is_valid_price, get_indian_fy
from .taxation import RealizedLot, DividendEvent, IndianETFTaxEngine
from .config import StrategyConfig
@dataclass
class TaxLot:
    buy_date: pd.Timestamp
    qty: int
    gross_unit_price: float
    tax_unit_cost: float


@dataclass
class PortfolioState:
    starting_capital: float
    cash: float
    pending_cash_queue: List[List[float]] = field(default_factory=list)
    liquid_accrued_adjustment: float = 0.0
    last_accrued_liquid_tr: Optional[float] = None
    last_accrued_cash_close: Optional[float] = None
    positions: Dict[str, int] = field(default_factory=dict)
    tax_lots: Dict[str, List[TaxLot]] = field(default_factory=dict)
    peak_prices: Dict[str, float] = field(default_factory=dict)
    last_known_prices: Dict[str, float] = field(default_factory=dict)
    mode: str = "ACTIVE"
    peak_equity: float = 50000.0
    cooldown_month: Dict[str, Tuple[int, int]] = field(default_factory=dict)
    last_valuation_complete: bool = True
    unpriceable_holdings: Set[str] = field(default_factory=set)
    blocked_micro_positions: Set[str] = field(default_factory=set)
    tax_payable_balance: float = 0.0
    taxes_paid_from_cash: float = 0.0
    total_fees_paid: float = 0.0
    total_traded_value: float = 0.0
    gross_realized_price_pnl: float = 0.0
    total_liquid_non_price_return: float = 0.0
    realized_lots: List[RealizedLot] = field(default_factory=list)
    dividend_events: List[DividendEvent] = field(default_factory=list)
    trade_log: List[dict] = field(default_factory=list)

    @property
    def pending_cash(self) -> float:
        return sum(item[1] for item in self.pending_cash_queue)

class PortfolioMixin:
    def __init__(self, config: StrategyConfig):
        self.cfg = config
        self.state = PortfolioState(
            starting_capital=config.starting_capital,
            cash=config.starting_capital,
            peak_equity=config.starting_capital,
        )

    def settle_pending_cash(self) -> None:
        still_locked: List[List[float]] = []
        for entry in self.state.pending_cash_queue:
            entry[0] -= 1
            if entry[0] <= 0:
                self.state.cash += entry[1]
            else:
                still_locked.append(entry)
        self.state.pending_cash_queue = still_locked

    def accrue_liquid_non_price_return(
        self,
        dt: pd.Timestamp,
        entitled_qty: int,
        prev_cash_close: Optional[float],
        curr_cash_close: Optional[float],
        prev_liquid_tr: Optional[float],
        curr_liquid_tr: Optional[float],
        observed_dist_per_unit: Optional[float],
        is_month_end: bool,
        use_constant_fallback: bool = False,
    ) -> None:
        """
        Credits non-price return strictly to pre-open entitled units.
        BUG-V5-04 fix: Bridges any explicitly permitted TR gap via last_accrued_liquid_tr
        and last_accrued_cash_close so zero investment income is dropped.
        """
        adj_amount = 0.0
        base_tr = prev_liquid_tr if is_valid_price(prev_liquid_tr) else self.state.last_accrued_liquid_tr
        base_close = prev_cash_close if is_valid_price(prev_cash_close) else self.state.last_accrued_cash_close

        if entitled_qty > 0:
            if observed_dist_per_unit is not None and np.isfinite(observed_dist_per_unit):
                adj_amount = entitled_qty * float(observed_dist_per_unit)
            elif (
                is_valid_price(base_close)
                and is_valid_price(curr_cash_close)
                and is_valid_price(base_tr)
                and is_valid_price(curr_liquid_tr)
            ):
                tr_ratio = float(curr_liquid_tr) / float(base_tr)
                price_ratio = float(curr_cash_close) / float(base_close)
                adj_amount = entitled_qty * float(base_close) * (tr_ratio - price_ratio)
            elif use_constant_fallback and is_valid_price(curr_cash_close):
                daily_rate = (1.0 + self.cfg.constant_liquid_yield_fallback) ** (1.0 / 252.0) - 1.0
                adj_amount = entitled_qty * float(curr_cash_close) * daily_rate

        # Update last valid baseline whenever today's TR and close are both valid
        if is_valid_price(curr_liquid_tr) and is_valid_price(curr_cash_close):
            self.state.last_accrued_liquid_tr = float(curr_liquid_tr)
            self.state.last_accrued_cash_close = float(curr_cash_close)

        if adj_amount != 0.0:
            self.state.liquid_accrued_adjustment += adj_amount
            self.state.total_liquid_non_price_return += adj_amount

        held_after_open = self.state.positions.get(CASH_ETF, 0)
        if (is_month_end or held_after_open == 0) and self.state.liquid_accrued_adjustment > 0.0:
            payout = self.state.liquid_accrued_adjustment
            self.state.cash += payout
            self.state.liquid_accrued_adjustment = 0.0
            self.state.dividend_events.append(DividendEvent(date=dt, symbol=CASH_ETF, amount=payout))

    def _safe_price(self, sym: str, prices: Dict[str, float]) -> Optional[float]:
        raw = prices.get(sym)
        if is_valid_price(raw):
            return float(raw)
        cached = self.state.last_known_prices.get(sym)
        if is_valid_price(cached):
            return float(cached)
        return None

    def update_price_cache(self, prices: Dict[str, float]) -> Set[str]:
        stale_held: Set[str] = set()
        for sym, p in prices.items():
            if is_valid_price(p):
                self.state.last_known_prices[sym] = float(p)
        for sym, qty in self.state.positions.items():
            if qty > 0 and not is_valid_price(prices.get(sym)):
                stale_held.add(sym)
        return stale_held

    def evaluate_portfolio(self, prices: Dict[str, float]) -> Tuple[float, bool, Set[str]]:
        holdings_val = 0.0
        unpriceable: Set[str] = set()
        for sym, qty in self.state.positions.items():
            if qty > 0:
                p = self._safe_price(sym, prices)
                if p is None:
                    unpriceable.add(sym)
                else:
                    holdings_val += qty * p
        if unpriceable:
            self.state.last_valuation_complete = False
            self.state.unpriceable_holdings = unpriceable
            return np.nan, False, unpriceable
        self.state.last_valuation_complete = True
        self.state.unpriceable_holdings = set()
        return (
            self.state.cash
            + self.state.pending_cash
            + self.state.liquid_accrued_adjustment
            + holdings_val,
            True,
            set(),
        )

    def portfolio_value(self, prices: Dict[str, float]) -> float:
        val, _, _ = self.evaluate_portfolio(prices)
        return val

    def has_risky_holdings(self, offensive_symbols: List[str]) -> bool:
        risky = set(offensive_symbols) | {GOLD_ETF}
        return any(self.state.positions.get(sym, 0) > 0 for sym in risky)

    def _aggregate_equity_weight(self, prices: Dict[str, float], offensive_symbols: List[str]) -> float:
        total_eq, complete, _ = self.evaluate_portfolio(prices)
        if not complete or not np.isfinite(total_eq) or total_eq <= 0.0:
            return np.nan
        eq_val = 0.0
        for sym in offensive_symbols:
            qty = self.state.positions.get(sym, 0)
            if qty > 0:
                p = self._safe_price(sym, prices)
                if p is not None:
                    eq_val += qty * p
        return eq_val / total_eq
