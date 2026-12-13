import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple
import numpy as np
import pandas as pd
from .constants import *  # Frozen market constants and order priorities


def calculate_zerodha_etf_cost_breakdown(
    symbol: str,
    side: str,
    trade_value: float,
    trade_date: pd.Timestamp,
    is_female_primary_holder: bool = False,
    slippage_rate: float = 0.001,
    include_dp_charge: bool = True,
) -> Dict[str, float]:
    if trade_value <= 0.0 or not np.isfinite(trade_value):
        return {"total_cost": 0.0, "stt": 0.0, "allowable_tax_cost": 0.0, "slippage": 0.0}

    brokerage = 0.0
    if symbol == CASH_ETF:
        if trade_date < NSE_FEE_REV_2023:
            exch_rate, ipft_rate = 0.0000345, 0.00000001
        elif trade_date < NSE_FEE_REV_APR2024:
            exch_rate, ipft_rate = 0.0000325, 0.000001
        elif trade_date < NSE_FEE_REV_OCT2024:
            exch_rate, ipft_rate = 0.0000322, 0.000001
        else:
            exch_rate, ipft_rate = 0.0000297, 0.00000001
    else:
        if trade_date < NSE_FEE_REV_2023:
            exch_rate, ipft_rate = 0.0000345, 0.00000001
        elif trade_date < NSE_FEE_REV_APR2024:
            exch_rate, ipft_rate = 0.0000325, 0.000001
        elif trade_date < NSE_FEE_REV_OCT2024:
            exch_rate, ipft_rate = 0.0000322, 0.000001
        elif trade_date < NSE_FEE_REV_MAR2026:
            exch_rate, ipft_rate = 0.0000297, 0.000001
        else:
            exch_rate, ipft_rate = 0.0000307, 0.00000001

    exchange_txn = trade_value * exch_rate
    ipft_fee = trade_value * ipft_rate
    sebi_fee = trade_value * 0.000001
    gst = 0.18 * (brokerage + exchange_txn + sebi_fee + ipft_fee)
    stamp_duty = trade_value * 0.00015 if side == "BUY" else 0.0
    stt = (trade_value * 0.00001) if (side == "SELL" and symbol not in ZERO_STT_ETFS) else 0.0

    dp_charge = 0.0
    if side == "SELL" and include_dp_charge:
        if symbol == CASH_ETF:
            dp_base = 9.25 if is_female_primary_holder else 9.50
        elif trade_date < ZERODHA_DP_REV_2024:
            dp_base = 13.50
        else:
            dp_base = 12.75 if is_female_primary_holder else 13.00
        dp_charge = dp_base * 1.18

    slippage = trade_value * slippage_rate
    total_cost = brokerage + exchange_txn + ipft_fee + sebi_fee + gst + stamp_duty + stt + dp_charge + slippage
    allowable_tax_cost = total_cost - stt  # Section 48 excludes STT

    return {
        "total_cost": total_cost,
        "stt": stt,
        "allowable_tax_cost": allowable_tax_cost,
        "slippage": slippage,
    }


def calculate_zerodha_etf_cost(
    symbol: str,
    side: str,
    trade_value: float,
    trade_date: pd.Timestamp,
    is_female_primary_holder: bool = False,
    slippage_rate: float = 0.001,
    include_dp_charge: bool = True,
) -> float:
    return calculate_zerodha_etf_cost_breakdown(
        symbol, side, trade_value, trade_date, is_female_primary_holder, slippage_rate, include_dp_charge
    )["total_cost"]
