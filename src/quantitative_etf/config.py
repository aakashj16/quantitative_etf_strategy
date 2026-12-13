import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple
import numpy as np
import pandas as pd

@dataclass
class StrategyConfig:
    name: str = "Complete V6 Strategy"
    starting_capital: float = 50000.0
    max_slots: int = 2
    short_window: int = 63
    long_window: int = 126
    vol_window: int = 63
    trend_window: int = 200
    use_200dma: bool = True
    use_cash_filter: bool = True
    use_vol_adjustment: bool = True
    use_gold_shield: bool = True
    use_equity_trailing_stop: bool = True
    use_gold_trailing_stop: bool = True
    trailing_stop_pct: float = 0.08
    max_stop_pct: float = 0.10
    gold_stop_pct: float = 0.10
    atr_window: int = 20
    atr_multiplier: float = 2.5
    keep_rank_buffer: int = 3
    use_caution_brake: bool = True
    caution_drawdown: float = -0.15
    caution_recovery: float = -0.10
    caution_max_equity_weight: float = 0.50
    use_survival_floor: bool = True
    hard_capital_floor_pct: float = -0.25
    permanent_survival_lock: bool = True
    use_temp_peak_halt: bool = False
    temp_peak_halt_pct: float = -0.20
    optional_trim_threshold: float = 3000.0
    max_deferred_order_sessions: int = 5
    slippage_rate: float = 0.001
    is_female_primary_holder: bool = False
    investor_slab_rate: float = 0.30
    equity_ltcg_exemption_override: Optional[float] = 0.0
    fund_taxes_from_portfolio: bool = False
    risk_free_rate_annual: float = 0.06
    constant_liquid_yield_fallback: float = 0.06
    allow_constant_liquid_yield_fallback: bool = False
    allow_reduced_universe: bool = False
    strict_ohlc_and_spikes: bool = True
    strict_liquid_return_continuity: bool = True
    require_volume: bool = False
    require_complete_calendar: bool = False
    pre_t1_settlement_lag_days: int = 2
    invest_at_test_start: bool = True
    static_weights: Optional[Dict[str, float]] = None
