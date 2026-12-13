import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple
import numpy as np
import pandas as pd
from .constants import *  # Frozen market constants and order priorities
from .utils import get_indian_fy


@dataclass
class RealizedLot:
    symbol: str
    buy_date: pd.Timestamp
    sell_date: pd.Timestamp
    qty: int
    buy_tax_basis_total: float
    sell_tax_proceeds_total: float

    @property
    def raw_taxable_gain(self) -> float:
        return self.sell_tax_proceeds_total - self.buy_tax_basis_total


@dataclass
class DividendEvent:
    date: pd.Timestamp
    symbol: str
    amount: float


class IndianETFTaxEngine:
    def __init__(
        self,
        investor_slab_rate: float = 0.30,
        cess_rate: float = 0.04,
        equity_ltcg_exemption_override: Optional[float] = 0.0,
    ):
        self.investor_slab_rate = investor_slab_rate
        self.cess_rate = cess_rate
        self.equity_ltcg_exemption_override = equity_ltcg_exemption_override
        self.cf_stcl: List[List[float]] = []
        self.cf_ltcl: List[List[float]] = []

    def reset(self) -> None:
        self.cf_stcl = []
        self.cf_ltcl = []

    @staticmethod
    def _classify_etf(symbol: str) -> str:
        if symbol == GOLD_ETF:
            return "GOLD"
        if symbol == CASH_ETF:
            return "LIQUID"
        return "EQUITY"

    @staticmethod
    def _exceeds_calendar_months(buy_date: pd.Timestamp, sell_date: pd.Timestamp, months: int) -> bool:
        return bool(sell_date > (buy_date + pd.DateOffset(months=months)))

    def _classify_and_adjust_lot(self, lot: RealizedLot) -> Tuple[str, str, float]:
        asset_class = self._classify_etf(lot.symbol)
        gain = lot.raw_taxable_gain

        if asset_class == "EQUITY":
            if self._exceeds_calendar_months(lot.buy_date, lot.sell_date, 12):
                return "LTCG", ("EQ_LTCG_12_5" if lot.sell_date >= TAX_BUDGET_2024 else "EQ_LTCG_10"), gain
            return "STCG", ("EQ_STCG_20" if lot.sell_date >= TAX_BUDGET_2024 else "EQ_STCG_15"), gain

        if asset_class == "GOLD":
            if lot.buy_date >= SEC50AA_START_DATE and lot.sell_date < SEC50AA_GOLD_EXEMPT_DATE:
                return "STCG", "SLAB_STCG", gain
            if lot.sell_date < TAX_BUDGET_2024:
                if self._exceeds_calendar_months(lot.buy_date, lot.sell_date, 36):
                    buy_fy, sell_fy = get_indian_fy(lot.buy_date), get_indian_fy(lot.sell_date)
                    if buy_fy in CII_BY_FY and sell_fy in CII_BY_FY:
                        gain = lot.sell_tax_proceeds_total - lot.buy_tax_basis_total * (
                            CII_BY_FY[sell_fy] / CII_BY_FY[buy_fy]
                        )
                    return "LTCG", "OTHER_LTCG_20", gain
                return "STCG", "SLAB_STCG", gain
            if self._exceeds_calendar_months(lot.buy_date, lot.sell_date, 12):
                return "LTCG", "GOLD_LTCG_12_5", gain
            return "STCG", "SLAB_STCG", gain

        if lot.buy_date >= SEC50AA_START_DATE:
            return "STCG", "SLAB_STCG", gain
        if lot.sell_date < TAX_BUDGET_2024 and self._exceeds_calendar_months(lot.buy_date, lot.sell_date, 36):
            buy_fy, sell_fy = get_indian_fy(lot.buy_date), get_indian_fy(lot.sell_date)
            if buy_fy in CII_BY_FY and sell_fy in CII_BY_FY:
                gain = lot.sell_tax_proceeds_total - lot.buy_tax_basis_total * (
                    CII_BY_FY[sell_fy] / CII_BY_FY[buy_fy]
                )
            return "LTCG", "OTHER_LTCG_20", gain
        if lot.sell_date >= TAX_BUDGET_2024 and self._exceeds_calendar_months(lot.buy_date, lot.sell_date, 24):
            return "LTCG", "GOLD_LTCG_12_5", gain
        return "STCG", "SLAB_STCG", gain

    def compute_single_fy(
        self,
        fy: int,
        fy_lots: List[RealizedLot],
        fy_dividends: List[DividendEvent],
    ) -> dict:
        bucket_rates = {
            "SLAB_STCG": self.investor_slab_rate,
            "EQ_STCG_20": 0.20,
            "EQ_STCG_15": 0.15,
            "OTHER_LTCG_20": 0.20,
            "GOLD_LTCG_12_5": 0.125,
            "EQ_LTCG_12_5": 0.125,
            "EQ_LTCG_10": 0.10,
        }

        self.cf_stcl = [item for item in self.cf_stcl if (fy - int(item[0])) <= 8 and item[1] > 1e-6]
        self.cf_ltcl = [item for item in self.cf_ltcl if (fy - int(item[0])) <= 8 and item[1] > 1e-6]

        st_buckets = {"SLAB_STCG": 0.0, "EQ_STCG_20": 0.0, "EQ_STCG_15": 0.0}
        lt_buckets = {"OTHER_LTCG_20": 0.0, "GOLD_LTCG_12_5": 0.0, "EQ_LTCG_12_5": 0.0, "EQ_LTCG_10": 0.0}

        for lot in fy_lots:
            term, bname, gain = self._classify_and_adjust_lot(lot)
            if term == "STCG":
                st_buckets[bname] += gain
            else:
                lt_buckets[bname] += gain

        curr_stcl = sum(abs(v) for v in st_buckets.values() if v < 0)
        for k in st_buckets:
            if st_buckets[k] < 0:
                st_buckets[k] = 0.0
        curr_ltcl = sum(abs(v) for v in lt_buckets.values() if v < 0)
        for k in lt_buckets:
            if lt_buckets[k] < 0:
                lt_buckets[k] = 0.0

        def consume(queue: List[List[float]], needed: float) -> float:
            used = 0.0
            for entry in queue:
                if used >= needed:
                    break
                take = min(entry[1], needed - used)
                entry[1] -= take
                used += take
            return used

        st_priority = sorted(st_buckets.keys(), key=lambda k: bucket_rates[k], reverse=True)
        lt_priority = ["OTHER_LTCG_20", "GOLD_LTCG_12_5", "EQ_LTCG_12_5", "EQ_LTCG_10"]

        for b in st_priority:
            if st_buckets[b] > 0 and curr_stcl > 0:
                off = min(st_buckets[b], curr_stcl)
                st_buckets[b] -= off
                curr_stcl -= off
            if st_buckets[b] > 0 and self.cf_stcl:
                st_buckets[b] -= consume(self.cf_stcl, st_buckets[b])

        for b in lt_priority:
            if lt_buckets[b] > 0 and curr_ltcl > 0:
                off = min(lt_buckets[b], curr_ltcl)
                lt_buckets[b] -= off
                curr_ltcl -= off
            if lt_buckets[b] > 0 and self.cf_ltcl:
                lt_buckets[b] -= consume(self.cf_ltcl, lt_buckets[b])

        for b in lt_priority:
            if lt_buckets[b] > 0 and curr_stcl > 0:
                off = min(lt_buckets[b], curr_stcl)
                lt_buckets[b] -= off
                curr_stcl -= off
            if lt_buckets[b] > 0 and self.cf_stcl:
                lt_buckets[b] -= consume(self.cf_stcl, lt_buckets[b])

        if curr_stcl > 1e-6:
            self.cf_stcl.append([fy, curr_stcl])
        if curr_ltcl > 1e-6:
            self.cf_ltcl.append([fy, curr_ltcl])

        statutory_ex = 125000.0 if fy >= 2025 else 100000.0
        eq_ex = (
            statutory_ex
            if self.equity_ltcg_exemption_override is None
            else min(statutory_ex, max(0.0, self.equity_ltcg_exemption_override))
        )
        for b in ["EQ_LTCG_12_5", "EQ_LTCG_10"]:
            if lt_buckets[b] > 0 and eq_ex > 0:
                ex = min(lt_buckets[b], eq_ex)
                lt_buckets[b] -= ex
                eq_ex -= ex

        cg_base = sum(v * bucket_rates[b] for b, v in st_buckets.items() if v > 0) + sum(
            v * bucket_rates[b] for b, v in lt_buckets.items() if v > 0
        )
        div_inc = sum(max(0.0, d.amount) for d in fy_dividends)
        fy_tax = (cg_base + div_inc * self.investor_slab_rate) * (1.0 + self.cess_rate)

        return {
            "fy_label": f"FY{fy - 1}-{str(fy)[-2:]}",
            "taxable_stcg": round(sum(st_buckets.values()), 2),
            "taxable_ltcg": round(sum(lt_buckets.values()), 2),
            "dividend_income": round(div_inc, 2),
            "tax_with_cess": round(fy_tax, 2),
            "carried_fwd_stcl": round(sum(x[1] for x in self.cf_stcl), 2),
            "carried_fwd_ltcl": round(sum(x[1] for x in self.cf_ltcl), 2),
        }

    def compute_taxes(
        self,
        realized_lots: List[RealizedLot],
        dividend_events: List[DividendEvent],
    ) -> Tuple[Dict[int, dict], float]:
        self.reset()
        all_fys: Set[int] = set()
        lots_by_fy: Dict[int, List[RealizedLot]] = {}
        divs_by_fy: Dict[int, List[DividendEvent]] = {}
        for lot in realized_lots:
            fy = get_indian_fy(lot.sell_date)
            all_fys.add(fy)
            lots_by_fy.setdefault(fy, []).append(lot)
        for div in dividend_events:
            fy = get_indian_fy(div.date)
            all_fys.add(fy)
            divs_by_fy.setdefault(fy, []).append(div)

        fy_reports: Dict[int, dict] = {}
        total_tax = 0.0
        for fy in sorted(all_fys):
            rep = self.compute_single_fy(fy, lots_by_fy.get(fy, []), divs_by_fy.get(fy, []))
            fy_reports[fy] = rep
            total_tax += rep["tax_with_cess"]
        return fy_reports, total_tax
