import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple
import numpy as np
import pandas as pd

from .utils import DataValidationError, is_valid_price, get_indian_fy
from .portfolio import PortfolioState, TaxLot
def evaluate_performance(primary_curve, gross_eq_series, ext_after_tax_curve, config, strat, benchmark_curve):

    clean_eq = primary_curve.dropna()
    years = max((clean_eq.index[-1] - clean_eq.index[0]).days / 365.25, 1.0 / 252.0)
    final_val = float(clean_eq.iloc[-1])
    gross_final_val = float(gross_eq_series.dropna().iloc[-1])
    ext_after_tax_final = float(ext_after_tax_curve.dropna().iloc[-1])

    cagr = (final_val / config.starting_capital) ** (1.0 / years) - 1.0 if final_val > 0 else -1.0
    ext_after_tax_cagr = (
        (ext_after_tax_final / config.starting_capital) ** (1.0 / years) - 1.0 if ext_after_tax_final > 0 else -1.0
    )

    anchored_eq = pd.concat([pd.Series([config.starting_capital]), clean_eq], ignore_index=True)
    max_dd = float(((anchored_eq / anchored_eq.cummax()) - 1.0).min())

    daily_rets = anchored_eq.pct_change().dropna()
    daily_rf = (1.0 + config.risk_free_rate_annual) ** (1.0 / 252.0) - 1.0
    excess_rets = daily_rets - daily_rf
    sharpe_rf = (
        float((excess_rets.mean() / excess_rets.std()) * np.sqrt(252))
        if len(excess_rets) > 1 and excess_rets.std() > 0
        else 0.0
    )
    downside_dev = float(np.sqrt(np.mean(np.minimum(excess_rets, 0.0) ** 2)))
    sortino = float((excess_rets.mean() / downside_dev) * np.sqrt(252)) if downside_dev > 0 else np.nan
    calmar = float(cagr / abs(max_dd)) if max_dd < -1e-9 else np.nan

    avg_equity = float(clean_eq.mean())
    ann_turnover_pct = (strat.state.total_traded_value / avg_equity) / years * 100.0 if avg_equity > 0 else 0.0

    excess_cagr_pct = np.nan
    rolling_1y_beat_pct = np.nan
    if benchmark_curve is not None:
        aligned = pd.concat([clean_eq.rename("strat"), benchmark_curve.dropna().rename("bench")], axis=1).dropna()
        if len(aligned) >= 2:
            b_years = max((aligned.index[-1] - aligned.index[0]).days / 365.25, 1.0 / 252.0)
            b_cagr = (float(aligned["bench"].iloc[-1]) / config.starting_capital) ** (1.0 / b_years) - 1.0
            excess_cagr_pct = round((cagr - b_cagr) * 100.0, 2)
        if len(aligned) >= 253:
            s_roll = aligned["strat"].pct_change(252).dropna()
            b_roll = aligned["bench"].pct_change(252).dropna()
            rolling_1y_beat_pct = round(float((s_roll > b_roll).mean() * 100.0), 1)
    return {
        "gross_portfolio_final_value": round(gross_final_val, 2),
        "primary_final_value": round(final_val, 2),
        "primary_cagr_pct": round(cagr * 100.0, 2),
        "externally_funded_after_tax_final": round(ext_after_tax_final, 2),
        "externally_funded_after_tax_cagr_pct": round(ext_after_tax_cagr * 100.0, 2),
        "max_dd_pct": round(max_dd * 100.0, 2),
        "sharpe_rf": round(sharpe_rf, 2),
        "sortino": round(sortino, 2) if np.isfinite(sortino) else np.nan,
        "calmar": round(calmar, 2) if np.isfinite(calmar) else np.nan,
        "orders": len([t for t in strat.state.trade_log if t["side"] in {"BUY", "SELL", "SELL_FOR_TAX"}]),
        "fees_paid": round(strat.state.total_fees_paid, 2),
        "ann_turnover_pct": round(ann_turnover_pct, 1),
        "excess_cagr_pct": excess_cagr_pct,
        "rolling_1y_beat_pct": rolling_1y_beat_pct,
    }

def _assert_full_accounting_reconciliation(res: dict, final_close: Dict[str, float]) -> None:
    st: PortfolioState = res["state"]
    unrealized_pnl = 0.0
    for sym, lots in st.tax_lots.items():
        p = final_close.get(sym)
        if is_valid_price(p):
            for lot in lots:
                unrealized_pnl += lot.qty * (float(p) - lot.gross_unit_price)

    expected_gross = (
        st.starting_capital
        - st.total_fees_paid
        - st.taxes_paid_from_cash
        + st.gross_realized_price_pnl
        + unrealized_pnl
        + st.total_liquid_non_price_return
    )
    actual_gross = float(res["gross_equity_curve"].iloc[-1])
    if abs(expected_gross - actual_gross) >= 1e-4:
        raise ValueError(
            f"Physical equity conservation failed: expected={expected_gross:.4f}, actual={actual_gross:.4f}"
        )
    if st.cash < -1e-9:
        raise ValueError(f"Negative cash detected: {st.cash}")

    if res["tax_funding_mode"] == "INTERNALLY_FUNDED_FROM_PORTFOLIO":
        tax_sum = (
            res["taxes_paid_from_cash"]
            + res["outstanding_tax_payable"]
            + res["terminal_fy_tax_provision"]
        )
        if abs(res["total_assessed_realized_tax"] - tax_sum) >= 0.05:
            raise ValueError(
                f"Internal tax reconciliation failed: expected={tax_sum:.2f}, "
                f"actual={res['total_assessed_realized_tax']:.2f}"
            )
        expected_net = actual_gross - res["outstanding_tax_payable"] - res["terminal_fy_tax_provision"]
        actual_net = float(res["equity_curve"].iloc[-1])
        if abs(actual_net - expected_net) >= 0.05:
            raise ValueError(
                f"Net equity reconciliation failed: expected={expected_net:.4f}, actual={actual_net:.4f}"
            )

assert_accounting_reconciliation = _assert_full_accounting_reconciliation
