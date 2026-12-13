import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple
import numpy as np
import pandas as pd
from .constants import *  # Frozen market constants and order priorities


def _build_synthetic_data(n_days: int = 420, start: str = "2021-01-01") -> Dict[str, object]:
    dates = pd.bdate_range(start, periods=n_days)
    close_dict = {}
    for idx, sym in enumerate(OFFENSIVE_ETFS):
        slope = 1.0 + 0.0005 * (idx + 1)
        close_dict[sym] = 100.0 * (slope ** np.arange(n_days))
    close_dict[GOLD_ETF] = 50.0 * (1.0003 ** np.arange(n_days))
    close_dict[CASH_ETF] = np.full(n_days, 1000.0)

    close_df = pd.DataFrame(close_dict, index=dates)
    vol_df = pd.DataFrame({s: np.full(n_days, 100000.0) for s in ALL_ETFS}, index=dates)
    liquid_tr = pd.Series(1000.0 * ((1.06 ** (1.0 / 252.0)) ** np.arange(n_days)), index=dates)

    return {
        "open": close_df.copy(),
        "high": close_df * 1.01,
        "low": close_df * 0.99,
        "close": close_df,
        "adj_close": close_df.copy(),
        "volume": vol_df,
        "liquid_total_return": liquid_tr,
        "nse_calendar": dates,
    }


build_synthetic_data = _build_synthetic_data
