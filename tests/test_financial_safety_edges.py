"""Risk-state and tax-ledger safety cases using synthetic positions and lots.

These tests preserve the frozen research assumptions; they are NOT an
independent legal or financial certification of the tax model.
"""
import pandas as pd
import pytest

from quantitative_etf.config import StrategyConfig
from quantitative_etf.constants import CASH_ETF, GOLD_ETF, OFFENSIVE_ETFS, PRIORITY_REBALANCE
from quantitative_etf.orders import PendingOrder
from quantitative_etf.strategy import AdaptiveETFMomentumStrategyV6
from quantitative_etf.taxation import DividendEvent, IndianETFTaxEngine, RealizedLot


NIFTY = "NIFTYBEES.NS"
BANK = "BANKBEES.NS"


def lot(symbol, buy, sell, cost=2000.0, proceeds=3000.0):
    return RealizedLot(
        symbol, pd.Timestamp(buy), pd.Timestamp(sell),
        qty=10, buy_tax_basis_total=cost, sell_tax_proceeds_total=proceeds,
    )


def test_halt_reconciles_stale_purchase_to_cash_and_forced_exits():
    strategy = AdaptiveETFMomentumStrategyV6(StrategyConfig())
    strategy.state.mode = "SURVIVAL_HALT_PENDING"
    strategy.state.positions = {NIFTY: 12, GOLD_ETF: 3}
    stale_order = PendingOrder(
        {NIFTY: 0.5, BANK: 0.5}, False, "STALE_MONTHLY_BUY",
        PRIORITY_REBALANCE, buys_only=True, deferred_sessions=2,
        forced_exit_symbols={BANK},
    )
    updated, cap = strategy._reconcile_order_with_risk_state(
        stale_order, OFFENSIVE_ETFS
    )
    assert updated.target_weights == {CASH_ETF: 1.0}
    assert updated.is_mandatory and not updated.buys_only
    assert cap == 0.0 and updated.max_equity_weight == 0.0
    assert updated.forced_exit_symbols == {NIFTY, GOLD_ETF, BANK}
    assert updated.priority > PRIORITY_REBALANCE
    assert updated.deferred_sessions == 2
    assert strategy.state.mode == "SURVIVAL_HALT_PENDING"


def test_caution_caps_outdated_buy_and_cancels_extra_equity():
    strategy = AdaptiveETFMomentumStrategyV6(StrategyConfig())
    strategy.state.mode = "CAUTION"
    strategy.state.positions = {NIFTY: 10}
    old = PendingOrder(
        {NIFTY: 0.35, BANK: 0.25, GOLD_ETF: 0.25, CASH_ETF: 0.15},
        False, "PRE_CAUTION_ORDER", deferred_buy_symbols={BANK},
    )
    updated, cap = strategy._reconcile_order_with_risk_state(
        old, OFFENSIVE_ETFS
    )
    assert cap == pytest.approx(0.5)
    assert updated.target_weights[NIFTY] == pytest.approx(0.35)
    assert BANK not in updated.target_weights
    assert BANK in updated.cancelled_buy_symbols
    assert BANK not in updated.deferred_buy_symbols
    assert updated.target_weights[CASH_ETF] == pytest.approx(0.40)
    assert sum(updated.target_weights.values()) == pytest.approx(1.0)
    assert strategy.state.mode == "CAUTION"


def test_mandatory_deferred_exit_survives_expiry_but_discretionary_buy_does_not():
    strategy = AdaptiveETFMomentumStrategyV6(
        StrategyConfig(max_deferred_order_sessions=1)
    )
    old = PendingOrder(
        {NIFTY: 0.5, CASH_ETF: 0.5}, True, "MANDATORY_EXIT",
        status="DEFERRED_MISSING_SELL_PRICE",
        forced_exit_symbols={BANK},
        deferred_buy_symbols={NIFTY},
        deferred_sessions=1,
    )
    empty = pd.DataFrame()
    updated = strategy.revalidate_pending_order(
        pd.Timestamp("2025-05-16"), old, empty, empty, empty, empty,
        OFFENSIVE_ETFS,
    )
    assert updated is not None and updated.is_mandatory
    assert updated.forced_exit_symbols == {BANK}
    assert updated.target_weights == {CASH_ETF: 1.0}
    assert NIFTY in updated.cancelled_buy_symbols
    assert NIFTY not in updated.deferred_buy_symbols
    assert not strategy.state.trade_log


def test_discretionary_deferred_order_expires_and_logs_cancellation():
    strategy = AdaptiveETFMomentumStrategyV6(
        StrategyConfig(max_deferred_order_sessions=1)
    )
    old = PendingOrder(
        {NIFTY: 1.0}, False, "DISCRETIONARY_BUY",
        status="DEFERRED_MISSING_PRICE", deferred_sessions=1,
    )
    empty = pd.DataFrame()
    assert strategy.revalidate_pending_order(
        pd.Timestamp("2025-05-16"), old, empty, empty, empty, empty,
        OFFENSIVE_ETFS,
    ) is None
    assert strategy.state.trade_log[-1]["side"] == "CANCELLED_EXPIRED_ORDER"
    assert strategy.state.trade_log[-1]["sym"] == "PORTFOLIO"


@pytest.mark.parametrize(
    ("sale_date", "term", "bucket"),
    [
        ("2025-01-15", "STCG", "EQ_STCG_20"),
        ("2025-01-16", "LTCG", "EQ_LTCG_12_5"),
    ],
)
def test_equity_anniversary_boundary_uses_strict_more_than_12_months(
    sale_date, term, bucket
):
    tax = IndianETFTaxEngine()
    assert tax._classify_and_adjust_lot(
        lot(NIFTY, "2024-01-15", sale_date)
    ) == (term, bucket, 1000.0)


@pytest.mark.parametrize(
    ("symbol", "buy", "sell", "expected"),
    [
        (GOLD_ETF, "2023-05-01", "2025-03-31", ("STCG", "SLAB_STCG", 1000.0)),
        (GOLD_ETF, "2023-05-01", "2025-04-02", ("LTCG", "GOLD_LTCG_12_5", 1000.0)),
        (CASH_ETF, "2023-05-01", "2025-07-01", ("STCG", "SLAB_STCG", 1000.0)),
    ],
)
def test_gold_and_liquid_date_regime_boundaries(symbol, buy, sell, expected):
    assert IndianETFTaxEngine()._classify_and_adjust_lot(
        lot(symbol, buy, sell)
    ) == expected


def test_short_term_loss_carried_forward_and_consumed_before_tax():
    tax = IndianETFTaxEngine()
    reports, total = tax.compute_taxes(
        [
            lot(NIFTY, "2025-03-01", "2025-05-15", cost=2000, proceeds=1000),
            lot(NIFTY, "2026-03-01", "2026-05-15", cost=2000, proceeds=2500),
        ],
        [],
    )
    assert total == pytest.approx(0.0)
    assert reports[2026]["carried_fwd_stcl"] == pytest.approx(1000.0)
    assert reports[2027]["carried_fwd_stcl"] == pytest.approx(500.0)
    assert reports[2027]["taxable_stcg"] == pytest.approx(0.0)
    assert tax.compute_taxes([], []) == ({}, 0.0)
    assert tax.cf_stcl == []


def test_dividend_income_remains_taxable_despite_realized_capital_loss():
    tax = IndianETFTaxEngine()
    reports, total = tax.compute_taxes(
        [lot(NIFTY, "2025-03-01", "2025-05-15", cost=2000, proceeds=1000)],
        [DividendEvent(pd.Timestamp("2025-05-15"), CASH_ETF, 100.0)],
    )
    assert reports[2026]["carried_fwd_stcl"] == pytest.approx(1000.0)
    assert reports[2026]["dividend_income"] == pytest.approx(100.0)
    assert reports[2026]["tax_with_cess"] == pytest.approx(31.20)
    assert total == pytest.approx(31.20)
