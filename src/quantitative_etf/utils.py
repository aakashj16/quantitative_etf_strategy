import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple
import numpy as np
import pandas as pd


class DataValidationError(ValueError):
    """Raised when market data fails completeness, point-in-time, or integrity checks."""


def is_valid_price(value: object) -> bool:
    if value is None:
        return False
    try:
        val = float(value)
    except (TypeError, ValueError):
        return False
    return bool(np.isfinite(val) and val > 0.0)


def get_indian_fy(dt: pd.Timestamp) -> int:
    return dt.year + 1 if dt.month >= 4 else dt.year
