import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple
import numpy as np
import pandas as pd

from .constants import *
from .utils import DataValidationError, is_valid_price, get_indian_fy
class IndicatorMixin:
    def _compute_metrics(
        self,
        adj_close_hist: pd.DataFrame,
        high_hist: pd.DataFrame,
        low_hist: pd.DataFrame,
        close_hist: pd.DataFrame,
        symbol: str,
        require_fresh_today: bool = True,
        ca_map: Optional[Dict[Tuple[pd.Timestamp, str], float]] = None,
    ) -> Optional[dict]:
        """
        Point-in-time momentum, trend, and split-consistent 20-day ATR (fixes BUG-V5-06).
        """
        if symbol not in adj_close_hist.columns or symbol not in close_hist.columns:
            return None
        if require_fresh_today:
            if not is_valid_price(adj_close_hist[symbol].iloc[-1]) or not is_valid_price(
                close_hist[symbol].iloc[-1]
            ):
                return None

        adj_raw = adj_close_hist[symbol].replace([np.inf, -np.inf], np.nan)
        adj_s = adj_raw[adj_raw > 0].dropna()
        if len(adj_s) < max(self.cfg.trend_window + 1, self.cfg.long_window + 1):
            return None

        curr_adj = float(adj_s.iloc[-1])
        sma_200 = float(adj_s.iloc[-self.cfg.trend_window :].mean())
        ret_short = (curr_adj / float(adj_s.iloc[-(self.cfg.short_window + 1)])) - 1.0
        ret_long = (curr_adj / float(adj_s.iloc[-(self.cfg.long_window + 1)])) - 1.0

        daily_rets = adj_s.iloc[-(self.cfg.vol_window + 1) :].pct_change().dropna()
        vol = float(daily_rets.std() * np.sqrt(252))
        if not np.isfinite(vol) or vol <= 0.0:
            return None

        blend_ret = 0.5 * ret_short + 0.5 * ret_long
        score = (blend_ret / vol) if self.cfg.use_vol_adjustment else blend_ret

        # BUG-V5-06 fix: normalize pre-split OHLC bars onto current per-unit price basis (point-in-time)
        atr = np.nan
        if symbol in high_hist.columns and symbol in low_hist.columns:
            df_ohlc = pd.DataFrame(
                {
                    "H": high_hist[symbol].replace([np.inf, -np.inf], np.nan),
                    "L": low_hist[symbol].replace([np.inf, -np.inf], np.nan),
                    "C": close_hist[symbol].replace([np.inf, -np.inf], np.nan),
                }
            ).dropna()
            df_ohlc = df_ohlc[(df_ohlc["H"] > 0) & (df_ohlc["L"] > 0) & (df_ohlc["C"] > 0)]
            if len(df_ohlc) >= self.cfg.atr_window + 1:
                if ca_map:
                    curr_dt = df_ohlc.index[-1]
                    sym_splits = [
                        (ca_dt, ratio)
                        for (ca_dt, s), ratio in ca_map.items()
                        if s == symbol and ca_dt <= curr_dt and abs(ratio - 1.0) > 1e-12
                    ]
                    if sym_splits:
                        divisor = pd.Series(1.0, index=df_ohlc.index, dtype=float)
                        for ca_dt, ratio in sym_splits:
                            divisor.loc[divisor.index < ca_dt] *= ratio
                        df_ohlc = df_ohlc.div(divisor, axis=0)

                prev_c = df_ohlc["C"].shift(1)
                tr = pd.concat(
                    [
                        df_ohlc["H"] - df_ohlc["L"],
                        (df_ohlc["H"] - prev_c).abs(),
                        (df_ohlc["L"] - prev_c).abs(),
                    ],
                    axis=1,
                ).max(axis=1)
                atr = float(tr.iloc[-self.cfg.atr_window :].mean())

        return {
            "adj_close": curr_adj,
            "sma_200": sma_200,
            "ret_long": ret_long,
            "score": score,
            "atr": atr,
        }

    def _compute_cash_hurdle_6m(self, liquid_tr_hist: Optional[pd.Series]) -> Optional[float]:
        if liquid_tr_hist is not None:
            s = liquid_tr_hist.replace([np.inf, -np.inf], np.nan)
            s = s[s > 0].dropna()
            if len(s) >= self.cfg.long_window + 1:
                return (float(s.iloc[-1]) / float(s.iloc[-(self.cfg.long_window + 1)])) - 1.0
        if self.cfg.allow_constant_liquid_yield_fallback:
            return (1.0 + self.cfg.constant_liquid_yield_fallback) ** (self.cfg.long_window / 252.0) - 1.0
        return None
