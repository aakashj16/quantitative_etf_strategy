import math
from dataclasses import dataclass, field, replace
from typing import Dict, List, Optional, Set, Tuple
import numpy as np
import pandas as pd

from .constants import *
from .config import StrategyConfig
from .backtest import run_backtest
def ablation_configs(base: StrategyConfig) -> List[StrategyConfig]:
    """Return the original frozen 14-model design with shared base assumptions."""
    if base.static_weights is not None:
        raise ValueError('Ablation requires a dynamic base configuration')
    m0_cfg = replace(base, name="M0: NIFTYBEES Buy & Hold", static_weights={"NIFTYBEES.NS": 1.0})
    models = [
        replace(base, name="M1: Static 50/50 Nifty+Gold", static_weights={"NIFTYBEES.NS": 0.5, GOLD_ETF: 0.5}),
        replace(base, 
            name="M2: Monthly Relative Momentum",
            use_200dma=False, use_cash_filter=False, use_vol_adjustment=False,
            use_gold_shield=False, use_equity_trailing_stop=False, use_gold_trailing_stop=False,
            keep_rank_buffer=0, use_caution_brake=False, use_survival_floor=False,
        ),
        replace(base, 
            name="M3: M2 + 200-DMA Filter",
            use_200dma=True, use_cash_filter=False, use_vol_adjustment=False,
            use_gold_shield=False, use_equity_trailing_stop=False, use_gold_trailing_stop=False,
            keep_rank_buffer=0, use_caution_brake=False, use_survival_floor=False,
        ),
        replace(base, 
            name="M4: M3 + Cash-Return Hurdle",
            use_200dma=True, use_cash_filter=True, use_vol_adjustment=False,
            use_gold_shield=False, use_equity_trailing_stop=False, use_gold_trailing_stop=False,
            keep_rank_buffer=0, use_caution_brake=False, use_survival_floor=False,
        ),
        replace(base, 
            name="M5: M4 + Volatility Adjustment",
            use_200dma=True, use_cash_filter=True, use_vol_adjustment=True,
            use_gold_shield=False, use_equity_trailing_stop=False, use_gold_trailing_stop=False,
            keep_rank_buffer=0, use_caution_brake=False, use_survival_floor=False,
        ),
        replace(base, 
            name="M6: M5 + Gold Shield",
            use_200dma=True, use_cash_filter=True, use_vol_adjustment=True,
            use_gold_shield=True, use_equity_trailing_stop=False, use_gold_trailing_stop=False,
            keep_rank_buffer=0, use_caution_brake=False, use_survival_floor=False,
        ),
        replace(base, 
            name="M7a: M6 + Equity Trailing Stop ONLY",
            use_200dma=True, use_cash_filter=True, use_vol_adjustment=True,
            use_gold_shield=True, use_equity_trailing_stop=True, use_gold_trailing_stop=False,
            keep_rank_buffer=0, use_caution_brake=False, use_survival_floor=False,
        ),
        replace(base, 
            name="M7b: M7a + Gold Trailing Stop",
            use_200dma=True, use_cash_filter=True, use_vol_adjustment=True,
            use_gold_shield=True, use_equity_trailing_stop=True, use_gold_trailing_stop=True,
            keep_rank_buffer=0, use_caution_brake=False, use_survival_floor=False,
        ),
        replace(base, 
            name="M8: M7b + Top-3 Rank Buffer",
            use_200dma=True, use_cash_filter=True, use_vol_adjustment=True,
            use_gold_shield=True, use_equity_trailing_stop=True, use_gold_trailing_stop=True,
            keep_rank_buffer=3, use_caution_brake=False, use_survival_floor=False,
        ),
        replace(base, 
            name="M9a: M8 + Caution Brake (-15%) ONLY",
            use_200dma=True, use_cash_filter=True, use_vol_adjustment=True,
            use_gold_shield=True, use_equity_trailing_stop=True, use_gold_trailing_stop=True,
            keep_rank_buffer=3, use_caution_brake=True, use_survival_floor=False,
        ),
        replace(base, 
            name="M9b: M8 + Hard Survival Floor (-25%) ONLY",
            use_200dma=True, use_cash_filter=True, use_vol_adjustment=True,
            use_gold_shield=True, use_equity_trailing_stop=True, use_gold_trailing_stop=True,
            keep_rank_buffer=3, use_caution_brake=False, use_survival_floor=True,
        ),
        replace(base, 
            name="M9c: Complete V6 (Caution + Hard Floor)",
            use_200dma=True, use_cash_filter=True, use_vol_adjustment=True,
            use_gold_shield=True, use_equity_trailing_stop=True, use_gold_trailing_stop=True,
            keep_rank_buffer=3, use_caution_brake=True, use_survival_floor=True,
            use_temp_peak_halt=False,
        ),
        replace(base, 
            name="M9d: M9c + Temporary Peak Halt (-20%)",
            use_200dma=True, use_cash_filter=True, use_vol_adjustment=True,
            use_gold_shield=True, use_equity_trailing_stop=True, use_gold_trailing_stop=True,
            keep_rank_buffer=3, use_caution_brake=True, use_survival_floor=True,
            use_temp_peak_halt=True,
        ),
    ]

    return [m0_cfg, *models]


def run_ablation_study(
    data: Dict[str, object],
    test_start: str = "2022-01-01",
    test_end: Optional[str] = None,
    allow_reduced_universe: bool = False,
    allow_constant_liquid_yield_fallback: bool = False,
    fund_taxes_from_portfolio: bool = False,
) -> pd.DataFrame:
    """Preserves the frozen 14-model single-variable ablation framework."""
    common = dict(
        allow_reduced_universe=allow_reduced_universe,
        allow_constant_liquid_yield_fallback=allow_constant_liquid_yield_fallback,
        fund_taxes_from_portfolio=fund_taxes_from_portfolio,
    )

    m0_cfg, *models = ablation_configs(StrategyConfig(**common))
    m0_res = run_backtest(data, m0_cfg, test_start=test_start, test_end=test_end)
    bench_curve = m0_res['equity_curve']

    cols = [
        "name", "universe_mode", "primary_final_value", "primary_cagr_pct",
        "externally_funded_after_tax_final", "total_assessed_realized_tax", "est_unrealized_terminal_tax",
        "max_dd_pct", "sharpe_rf", "sortino", "calmar", "orders",
        "fees_paid", "ann_turnover_pct", "excess_cagr_pct", "rolling_1y_beat_pct",
    ]
    rows = [{k: m0_res[k] for k in cols}]
    for cfg in models:
        res = run_backtest(data, cfg, test_start=test_start, test_end=test_end, benchmark_curve=bench_curve)
        rows.append({k: res[k] for k in cols})
    return pd.DataFrame(rows)
