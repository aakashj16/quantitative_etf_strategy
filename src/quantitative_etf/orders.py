import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple
import numpy as np
import pandas as pd

from .constants import *
@dataclass
class PendingOrder:
    target_weights: Dict[str, float]
    is_mandatory: bool
    reason: str
    priority: int = PRIORITY_REBALANCE
    status: str = "PENDING"
    buys_only: bool = False
    max_equity_weight: Optional[float] = None
    forced_exit_symbols: Set[str] = field(default_factory=set)
    pending_trim_symbols: Set[str] = field(default_factory=set)
    deferred_buy_symbols: Set[str] = field(default_factory=set)
    cancelled_buy_symbols: Set[str] = field(default_factory=set)  # Blocks further buying on failed revalidation
    deferred_sessions: int = 0
    unverified_buy_symbols: Set[str] = field(default_factory=set)

def _stricter_cap(cap_a: Optional[float], cap_b: Optional[float]) -> Optional[float]:
    if cap_a is None:
        return cap_b
    if cap_b is None:
        return cap_a
    return min(cap_a, cap_b)


def merge_pending_orders(
    existing: Optional[PendingOrder],
    incoming: Optional[PendingOrder],
) -> Optional[PendingOrder]:
    if existing is None:
        return incoming
    if incoming is None:
        return existing

    if incoming.priority > existing.priority:
        merged_forced = set(incoming.forced_exit_symbols) | (
            existing.forced_exit_symbols if existing.is_mandatory else set()
        )
        merged_trims = (
            set(incoming.pending_trim_symbols)
            | (existing.pending_trim_symbols if existing.is_mandatory else set())
        ) - merged_forced
        merged_targets = {k: v for k, v in incoming.target_weights.items() if k not in merged_forced}
        if incoming.priority < PRIORITY_TEMP_HALT and merged_forced:
            non_cash_sum = sum(v for k, v in merged_targets.items() if k != CASH_ETF)
            merged_targets[CASH_ETF] = max(0.0, 1.0 - non_cash_sum)
        return PendingOrder(
            target_weights=merged_targets,
            is_mandatory=incoming.is_mandatory or existing.is_mandatory,
            reason=f"{incoming.reason}|SUPERSEDED_{existing.reason}",
            priority=incoming.priority,
            status="PENDING",
            buys_only=False if (incoming.is_mandatory or not incoming.buys_only or merged_trims) else incoming.buys_only,
            max_equity_weight=_stricter_cap(existing.max_equity_weight, incoming.max_equity_weight),
            forced_exit_symbols=merged_forced,
            pending_trim_symbols=merged_trims,
        )

    if existing.priority > incoming.priority:
        return existing

    merged_forced = existing.forced_exit_symbols | incoming.forced_exit_symbols
    merged_trims = (existing.pending_trim_symbols | incoming.pending_trim_symbols) - merged_forced
    merged_targets = dict(incoming.target_weights)
    for sym in merged_forced:
        merged_targets.pop(sym, None)

    non_cash = {k: v for k, v in merged_targets.items() if k != CASH_ETF}
    cap = _stricter_cap(existing.max_equity_weight, incoming.max_equity_weight)
    if cap is not None:
        eq_syms = [s for s in non_cash if s in OFFENSIVE_ETFS]
        eq_sum = sum(non_cash[s] for s in eq_syms)
        if eq_sum > cap and eq_sum > 0:
            scale = cap / eq_sum
            for s in eq_syms:
                non_cash[s] *= scale

    cash_w = max(0.0, 1.0 - sum(non_cash.values()))
    final_targets = dict(non_cash)
    if cash_w > 0.0:
        final_targets[CASH_ETF] = cash_w

    return PendingOrder(
        target_weights=final_targets,
        is_mandatory=existing.is_mandatory or incoming.is_mandatory,
        reason=f"{existing.reason}+MERGED+{incoming.reason}",
        priority=existing.priority,
        status="PENDING",
        buys_only=(existing.buys_only and incoming.buys_only and not merged_forced and not merged_trims),
        max_equity_weight=cap,
        forced_exit_symbols=merged_forced,
        pending_trim_symbols=merged_trims,
        deferred_buy_symbols=(existing.deferred_buy_symbols | incoming.deferred_buy_symbols) - merged_forced,
        cancelled_buy_symbols=(existing.cancelled_buy_symbols | incoming.cancelled_buy_symbols) - merged_forced,
    )
