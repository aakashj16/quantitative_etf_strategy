import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple
import numpy as np
import pandas as pd

from .constants import *
from .utils import DataValidationError, is_valid_price, get_indian_fy
from .portfolio import PortfolioState, TaxLot
def _parse_corporate_actions(
    raw_ca: object,
    end_ts: pd.Timestamp,
) -> Dict[Tuple[pd.Timestamp, str], float]:
    ca_map: Dict[Tuple[pd.Timestamp, str], float] = {}
    if raw_ca is None:
        return ca_map
    rows = raw_ca.to_dict("records") if isinstance(raw_ca, pd.DataFrame) else list(raw_ca)
    for row in rows:
        dt = pd.Timestamp(row["date"])
        sym = str(row["symbol"])
        ratio = float(row["split_ratio"])
        if not np.isfinite(ratio) or ratio <= 0.0:
            raise DataValidationError(f"Invalid split_ratio={ratio} for {sym} on {dt.date()}.")
        if dt <= end_ts:
            ca_map[(dt, sym)] = ratio
    return ca_map

class CorporateActionsMixin:
    def apply_corporate_actions(
        self,
        dt: pd.Timestamp,
        ca_map: Dict[Tuple[pd.Timestamp, str], float],
        open_prices: Dict[str, float],
    ) -> None:
        for (ca_dt, sym), ratio in ca_map.items():
            if ca_dt != dt or abs(ratio - 1.0) < 1e-12:
                continue

            if sym in self.state.peak_prices:
                self.state.peak_prices[sym] /= ratio
            if sym in self.state.last_known_prices:
                self.state.last_known_prices[sym] /= ratio

            old_qty = self.state.positions.get(sym, 0)
            if old_qty <= 0:
                continue

            new_lots: List[TaxLot] = []
            total_new_qty = 0
            frac_cash_in_lieu = 0.0
            ref_price = (
                float(open_prices[sym])
                if is_valid_price(open_prices.get(sym))
                else self.state.last_known_prices.get(sym, 0.0)
            )

            for lot in self.state.tax_lots.get(sym, []):
                scaled_qty_f = lot.qty * ratio
                scaled_qty = int(math.floor(scaled_qty_f + 1e-9))
                frac = scaled_qty_f - scaled_qty
                new_gross_p = lot.gross_unit_price / ratio
                new_tax_c = lot.tax_unit_cost / ratio
                if scaled_qty > 0:
                    new_lots.append(TaxLot(lot.buy_date, scaled_qty, new_gross_p, new_tax_c))
                    total_new_qty += scaled_qty
                if frac > 1e-9 and ref_price > 0.0:
                    frac_cash_in_lieu += frac * ref_price
                    self.state.gross_realized_price_pnl += frac * (ref_price - new_gross_p)

            self.state.positions[sym] = total_new_qty
            self.state.tax_lots[sym] = new_lots
            if frac_cash_in_lieu > 0.0:
                self.state.cash += frac_cash_in_lieu

            self.state.trade_log.append(
                {
                    "date": str(dt.date()),
                    "sym": sym,
                    "side": "CORP_ACTION_SPLIT",
                    "qty": total_new_qty - old_qty,
                    "price": round(ref_price, 2),
                    "cost": 0.0,
                }
            )
