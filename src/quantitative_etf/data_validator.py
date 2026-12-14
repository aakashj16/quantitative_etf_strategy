from datetime import timedelta
import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple
import numpy as np
import pandas as pd

from .constants import *
from .utils import DataValidationError, is_valid_price, get_indian_fy
from .corporate_actions import _parse_corporate_actions
@dataclass
class DataQualityReport:
    universe_mode: str
    included_symbols: List[str]
    missing_symbols: List[str]
    test_start_actual: str
    test_end_actual: str
    test_sessions: int
    warmup_sessions: int
    liquid_yield_source: str
    liquid_entitlement_basis: str
    calendar_validated: bool
    volume_validated: bool
    corporate_actions_applied: int
    warnings: List[str] = field(default_factory=list)
    non_finite_count: int = 0
    ohlc_violation_count: int = 0
    zero_volume_count: int = 0
    spike_anomaly_count: int = 0
    calendar_gap_count: int = 0

def _determine_true_month_ends(
    all_dates: pd.DatetimeIndex,
    full_nse_calendar: Optional[pd.DatetimeIndex],
) -> Set[pd.Timestamp]:
    """
    BUG-V5-07 fix: Identifies true month-end trading sessions independently of mid-month cutoffs.
    """
    ref_dates = full_nse_calendar if (full_nse_calendar is not None and len(full_nse_calendar) > 0) else all_dates
    month_maxes = pd.Series(ref_dates, index=ref_dates).groupby([ref_dates.year, ref_dates.month]).max()
    last_ref_dt = ref_dates[-1]
    last_ym = (last_ref_dt.year, last_ref_dt.month)

    true_ends: Set[pd.Timestamp] = set()
    for (yr, mo), dt in month_maxes.items():
        if (yr, mo) == last_ym:
            # Final month in calendar/data is only a true month-end if no Mon-Fri weekdays remain in that month
            month_last_day = dt + pd.offsets.MonthEnd(0)
            rem_bdays = pd.bdate_range(dt + timedelta(days=1), month_last_day)
            if len(rem_bdays) == 0:
                true_ends.add(pd.Timestamp(dt))
        else:
            true_ends.add(pd.Timestamp(dt))
    return true_ends


def _sanitize_data_slice(
    data: Dict[str, object],
    data_end_ts: pd.Timestamp,
    calendar_end_ts: pd.Timestamp,
) -> Tuple[Dict[str, object], Optional[pd.DatetimeIndex]]:
    sliced: Dict[str, object] = {}
    for key in ["open", "high", "low", "close", "adj_close", "volume"]:
        if key in data and isinstance(data[key], pd.DataFrame):
            sliced[key] = data[key].loc[:data_end_ts].copy()
    for key in ["liquid_total_return", "liquid_distributions"]:
        if key in data and isinstance(data[key], pd.Series):
            sliced[key] = data[key].loc[:data_end_ts].copy()
    if "liquid_distributions_metadata" in data:
        sliced["liquid_distributions_metadata"] = data["liquid_distributions_metadata"]

    full_cal: Optional[pd.DatetimeIndex] = None
    if "nse_calendar" in data and data["nse_calendar"] is not None:
        full_cal = pd.DatetimeIndex(data["nse_calendar"]).sort_values().unique()
        sliced["nse_calendar"] = full_cal[full_cal <= calendar_end_ts]
    return sliced, full_cal


def validate_market_data(
    data: Dict[str, object],
    test_start: str,
    test_end: Optional[str],
    required_warmup_bars: int = 201,
    allow_reduced_universe: bool = False,
    allow_constant_liquid_yield_fallback: bool = False,
    static_weights: Optional[Dict[str, float]] = None,
    strict_ohlc_and_spikes: bool = True,
    strict_liquid_return_continuity: bool = True,
    require_volume: bool = False,
    max_missing_pct: float = 0.05,
    max_end_date_gap_days: int = 7,
    require_complete_calendar: bool = False,
) -> Tuple[
    DataQualityReport,
    Dict[str, object],
    List[str],
    Optional[pd.Series],
    Optional[pd.Series],
    Dict[Tuple[pd.Timestamp, str], float],
    Set[pd.Timestamp],
]:
    required_frames = ["open", "high", "low", "close", "adj_close"]
    for key in required_frames:
        if key not in data or not isinstance(data[key], pd.DataFrame) or data[key].empty:
            raise DataValidationError(f"Missing or empty required DataFrame: '{key}'.")
        idx = data[key].index
        if not isinstance(idx, pd.DatetimeIndex):
            raise DataValidationError(f"DataFrame '{key}' must have a DatetimeIndex.")
        if not idx.is_monotonic_increasing:
            raise DataValidationError(f"DataFrame '{key}' index must be sorted chronologically.")
        if idx.has_duplicates:
            raise DataValidationError(f"DataFrame '{key}' contains duplicate dates.")

    raw_dates = data["close"].index
    for key in ["open", "high", "low", "adj_close"]:
        if not data[key].index.equals(raw_dates):
            raise DataValidationError(f"Date index mismatch between 'close' and '{key}'.")

    start_ts = pd.Timestamp(test_start)
    if test_end is not None:
        requested_end_ts = pd.Timestamp(test_end)
        if raw_dates[-1] < requested_end_ts - timedelta(days=max_end_date_gap_days):
            raise DataValidationError(
                f"Dataset ends on {raw_dates[-1].date()}, which does not cover requested test_end {requested_end_ts.date()}."
            )
        data_end_ts = min(requested_end_ts, raw_dates[-1])
        calendar_end_ts = requested_end_ts
    else:
        data_end_ts = raw_dates[-1]
        calendar_end_ts = raw_dates[-1]

    sliced, full_cal = _sanitize_data_slice(data, data_end_ts, calendar_end_ts)
    ca_map = _parse_corporate_actions(data.get("corporate_actions"), data_end_ts)

    open_df: pd.DataFrame = sliced["open"]
    high_df: pd.DataFrame = sliced["high"]
    low_df: pd.DataFrame = sliced["low"]
    close_df: pd.DataFrame = sliced["close"]
    adj_close_df: pd.DataFrame = sliced["adj_close"]
    common_dates = close_df.index

    test_dates = common_dates[(common_dates >= start_ts) & (common_dates <= data_end_ts)]
    warmup_dates = common_dates[common_dates < start_ts]

    if len(test_dates) < 2:
        raise DataValidationError(
            f"Test period ({test_start} to {data_end_ts.date()}) has fewer than 2 trading sessions ({len(test_dates)})."
        )

    # Universe completeness
    if static_weights is not None:
        required_symbols = list(static_weights.keys())
        missing_cols = [s for s in required_symbols if s not in close_df.columns]
        if missing_cols:
            raise DataValidationError(f"Static benchmark missing required ETFs: {missing_cols}")
        available_offensive = [s for s in OFFENSIVE_ETFS if s in close_df.columns]
        universe_mode = "STATIC_BENCHMARK"
    else:
        missing_cols = [s for s in ALL_ETFS if s not in close_df.columns]
        if missing_cols and not allow_reduced_universe:
            raise DataValidationError(
                f"Incomplete ETF universe. Missing {len(missing_cols)}/10 required columns: {missing_cols}."
            )
        if CASH_ETF not in close_df.columns:
            raise DataValidationError(f"Mandatory cash instrument '{CASH_ETF}' is missing.")
        available_offensive = [s for s in OFFENSIVE_ETFS if s in close_df.columns]
        if not available_offensive:
            raise DataValidationError("No offensive equity ETFs available in dataset.")
        required_symbols = available_offensive + ([GOLD_ETF] if GOLD_ETF in close_df.columns else []) + [CASH_ETF]
        universe_mode = (
            "FULL_10_ETF"
            if not missing_cols
            else f"REDUCED ({len(ALL_ETFS) - len(missing_cols)}/10; missing={missing_cols})"
        )

    # BUG-V5-05 fix: Bidirectional exchange-calendar validation across test AND warm-up periods
    warnings: List[str] = []
    calendar_validated = False
    if "nse_calendar" in sliced:
        nse_cal: pd.DatetimeIndex = sliced["nse_calendar"]
        if len(nse_cal) == 0:
            raise DataValidationError("Supplied 'nse_calendar' is empty.")
        if nse_cal[-1] < calendar_end_ts - timedelta(days=max_end_date_gap_days):
            raise DataValidationError(
                f"Supplied 'nse_calendar' ends on {nse_cal[-1].date()}, before requested test_end {calendar_end_ts.date()}."
            )

        expected_test = nse_cal[(nse_cal >= start_ts) & (nse_cal <= calendar_end_ts)]
        if len(expected_test) < 2:
            raise DataValidationError("Supplied 'nse_calendar' has fewer than 2 sessions in requested test period.")
        missing_test = expected_test.difference(test_dates)
        if len(missing_test) > 0:
            raise DataValidationError(
                f"Dataset is missing {len(missing_test)} expected NSE test sessions through {calendar_end_ts.date()} "
                f"(first missing: {missing_test[0].date()})."
            )
        unexpected_test = test_dates.difference(expected_test)
        if len(unexpected_test) > 0:
            raise DataValidationError(
                f"Dataset contains {len(unexpected_test)} unexpected non-calendar test sessions "
                f"(first unexpected: {unexpected_test[0].date()})."
            )

        if static_weights is None and len(warmup_dates) > 0:
            if nse_cal[0] > warmup_dates[0]:
                raise DataValidationError(
                    f"Supplied 'nse_calendar' starts on {nse_cal[0].date()}, after warm-up start {warmup_dates[0].date()}."
                )
            expected_warmup = nse_cal[(nse_cal >= warmup_dates[0]) & (nse_cal < start_ts)]
            missing_warmup = expected_warmup.difference(warmup_dates)
            if len(missing_warmup) > 0:
                raise DataValidationError(
                    f"Dataset is missing {len(missing_warmup)} expected NSE warm-up sessions "
                    f"(first missing: {missing_warmup[0].date()})."
                )
            unexpected_warmup = warmup_dates.difference(expected_warmup)
            if len(unexpected_warmup) > 0:
                raise DataValidationError(
                    f"Dataset contains {len(unexpected_warmup)} unexpected non-calendar warm-up sessions "
                    f"(first unexpected: {unexpected_warmup[0].date()})."
                )
        calendar_validated = True
    else:
        warnings.append("Authoritative NSE exchange calendar not supplied; holiday/non-session dates not certified.")

    # An observed session in the following month establishes the preceding month-end.
    calendar_extends = full_cal is not None and len(full_cal) > 0 and full_cal[-1] > calendar_end_ts + pd.offsets.MonthEnd(0)
    if not calendar_extends:
        if require_complete_calendar:
            raise DataValidationError("Supply an authoritative NSE calendar extending into the month after test_end.")
        warnings.append("Calendar does not extend into the month after test_end; final month-end is exploratory.")
    month_end_dates = _determine_true_month_ends(common_dates, full_cal)

    day_gaps = test_dates.to_series().diff().dt.days.dropna()
    calendar_gap_count = int((day_gaps > 7).sum())
    if calendar_gap_count > 0:
        warnings.append(f"Detected {calendar_gap_count} calendar gaps exceeding 7 days in test period.")

    # Per-symbol Open/High/Low/Close/AdjClose and Corporate-Action validation
    non_finite_count = 0
    ohlc_violation_count = 0
    spike_anomaly_count = 0
    zero_volume_count = 0

    for sym in required_symbols:
        for key in required_frames:
            arr = sliced[key][sym].to_numpy(dtype=float)
            non_finite_count += int(np.isinf(arr).sum())

        o_ser = open_df[sym].replace([np.inf, -np.inf], np.nan)
        h_ser = high_df[sym].replace([np.inf, -np.inf], np.nan)
        l_ser = low_df[sym].replace([np.inf, -np.inf], np.nan)
        c_ser = close_df[sym].replace([np.inf, -np.inf], np.nan)
        a_ser = adj_close_df[sym].replace([np.inf, -np.inf], np.nan)

        valid_open = (o_ser > 0) & o_ser.notna()
        valid_close_adj = (c_ser > 0) & (a_ser > 0) & c_ser.notna() & a_ser.notna()
        valid_hl = (h_ser > 0) & (l_ser > 0) & h_ser.notna() & l_ser.notna()

        if static_weights is None:
            warmup_valid = int(valid_close_adj.loc[warmup_dates].sum())
            if warmup_valid < required_warmup_bars:
                raise DataValidationError(
                    f"Symbol '{sym}' has only {warmup_valid} valid warm-up bars before {test_start} "
                    f"(need {required_warmup_bars})."
                )

        valid_open_cnt = int(valid_open.loc[test_dates].sum())
        if valid_open_cnt == 0:
            raise DataValidationError(f"Symbol '{sym}' has zero valid opening prices in the test period.")
        if (1.0 - valid_open_cnt / len(test_dates)) > max_missing_pct:
            raise DataValidationError(f"Symbol '{sym}' missing too many test opening prices.")

        test_close_mask = valid_close_adj.loc[test_dates]
        valid_close_cnt = int(test_close_mask.sum())
        if valid_close_cnt == 0:
            raise DataValidationError(f"Symbol '{sym}' has zero valid closing prices in the test period.")
        if (1.0 - valid_close_cnt / len(test_dates)) > max_missing_pct:
            raise DataValidationError(f"Symbol '{sym}' missing too many test closing prices.")

        if static_weights is None and (1.0 - int(valid_hl.loc[test_dates].sum()) / len(test_dates)) > max_missing_pct:
            raise DataValidationError(f"Symbol '{sym}' missing too many test high/low prices.")

        valid_test_dates = test_dates[test_close_mask.to_numpy()]
        if valid_test_dates[0] > test_dates[min(5, len(test_dates) - 1)]:
            raise DataValidationError(f"Symbol '{sym}' starts late on {valid_test_dates[0].date()}.")
        if valid_test_dates[-1] < test_dates[max(0, len(test_dates) - 6)]:
            raise DataValidationError(f"Symbol '{sym}' ends early on {valid_test_dates[-1].date()}.")

        fin = valid_open & valid_hl & (c_ser > 0) & c_ser.notna()
        if fin.any():
            bad_ohlc = fin & (
                (h_ser < np.maximum(o_ser, c_ser) - 1e-6)
                | (l_ser > np.minimum(o_ser, c_ser) + 1e-6)
                | (h_ser < l_ser - 1e-6)
            )
            bad_cnt = int(bad_ohlc.sum())
            if bad_cnt > 0:
                ohlc_violation_count += bad_cnt
                if strict_ohlc_and_spikes:
                    raise DataValidationError(f"Symbol '{sym}' has {bad_cnt} invalid OHLC candle violations.")
                for k in ["open", "high", "low", "close"]:
                    sliced[k].loc[bad_ohlc, sym] = np.nan
                warnings.append(f"Quarantined {bad_cnt} invalid OHLC bars in {sym}.")

        both_df = pd.DataFrame({"c": c_ser, "a": a_ser}).dropna()
        both_df = both_df[(both_df["c"] > 0) & (both_df["a"] > 0)]
        if len(both_df) >= 2:
            raw_ratio = both_df["c"] / both_df["c"].shift(1)
            adj_ratio = both_df["a"] / both_df["a"].shift(1)
            adj_spikes = (adj_ratio - 1.0).abs() > 0.40
            if int(adj_spikes.sum()) > 0:
                spike_anomaly_count += int(adj_spikes.sum())
                if strict_ohlc_and_spikes:
                    raise DataValidationError(
                        f"Symbol '{sym}' has an extreme >40% adjusted-close move on {adj_spikes[adj_spikes].index[0].date()}."
                    )

            if sym != CASH_ETF:
                split_series = pd.Series(
                    [ca_map.get((dt, sym), 1.0) for dt in both_df.index],
                    index=both_df.index,
                    dtype=float,
                )
                expected_raw_ratio = adj_ratio / split_series
                discrepancy = (raw_ratio / expected_raw_ratio - 1.0).abs().iloc[1:]
                bad_ca = discrepancy > 0.15
                if int(bad_ca.sum()) > 0:
                    first_ca = bad_ca[bad_ca].index[0]
                    raise DataValidationError(
                        f"Unresolved corporate action or split-adjustment mismatch in '{sym}' on {first_ca.date()}."
                    )

    if non_finite_count > 0:
        warnings.append(f"Detected {non_finite_count} infinite observations; they will be rejected at runtime.")

    # Volume validation
    volume_validated = False
    if "volume" in sliced:
        vol_df: pd.DataFrame = sliced["volume"]
        missing_vol_cols = [s for s in required_symbols if s not in vol_df.columns]
        if missing_vol_cols:
            if require_volume:
                raise DataValidationError(f"Incomplete volume data; missing columns: {missing_vol_cols}.")
            warnings.append(f"Volume DataFrame missing symbols {missing_vol_cols}; volume not fully validated.")
        else:
            for sym in required_symbols:
                v_ser = vol_df[sym].loc[test_dates].replace([np.inf, -np.inf], np.nan)
                valid_v = v_ser.notna() & (v_ser >= 0)
                if (1.0 - int(valid_v.sum()) / len(test_dates)) > max_missing_pct and require_volume:
                    raise DataValidationError(f"Symbol '{sym}' missing too many volume observations.")
                if int((v_ser > 0).sum()) == 0 and require_volume:
                    raise DataValidationError(f"Symbol '{sym}' has zero positive-volume sessions in test period.")
            zero_volume_count = int((vol_df[required_symbols].loc[test_dates].fillna(0) <= 0).sum().sum())
            if zero_volume_count > 0:
                warnings.append(f"Detected {zero_volume_count} zero-volume sessions; execution will defer fills.")
            volume_validated = True
    elif require_volume:
        raise DataValidationError("Trading volume DataFrame is required when require_volume=True.")
    else:
        warnings.append("Volume data not supplied; zero-volume execution filtering disabled.")

    # BUG-V5-04 fix: Strict continuity for LIQUIDBEES distributions & total return (zero silent income drops)
    needs_liquid_return = (static_weights is None) or (CASH_ETF in static_weights)
    liquid_tr_series: Optional[pd.Series] = None
    liquid_dist_series: Optional[pd.Series] = None
    liquid_yield_source = "NOT_APPLICABLE"
    liquid_entitlement_basis = "NOT_APPLICABLE"

    if needs_liquid_return:
        # Reject gaps rather than attributing cumulative returns to changing holdings.
        cash_raw_complete = close_df[CASH_ETF]
        if not (np.isfinite(cash_raw_complete) & (cash_raw_complete > 0)).all():
            raise DataValidationError("LIQUIDBEES raw close must be complete through warm-up and test.")
        for key in ("liquid_total_return", "liquid_distributions"):
            if key in sliced:
                series = sliced[key]
                if series.index.has_duplicates or not series.index.is_monotonic_increasing:
                    raise DataValidationError(f"{key} requires sorted unique dates.")
                if not series.index.difference(common_dates).empty:
                    raise DataValidationError(f"{key} contains non-session observations.")
                if np.isinf(series).any() or (key == "liquid_total_return" and series.isna().any()):
                    raise DataValidationError(f"{key} contains missing or non-finite supplied observations.")
        if "liquid_distributions" in sliced:
            ldist_clean = sliced["liquid_distributions"].reindex(common_dates).replace([np.inf, -np.inf], np.nan)
            if (ldist_clean.dropna() < 0).any():
                raise DataValidationError("'liquid_distributions' contains negative values.")

            meta = sliced.get("liquid_distributions_metadata")
            req_start = warmup_dates[0] if (static_weights is None and len(warmup_dates) > 0) else test_dates[0]
            is_certified_sparse = (
                isinstance(meta, dict)
                and meta.get("complete_event_record") is True
                and "coverage_start" in meta
                and "coverage_end" in meta
                and pd.Timestamp(meta["coverage_start"]) <= req_start
                and pd.Timestamp(meta["coverage_end"]) >= data_end_ts
            )

            if is_certified_sparse:
                liquid_dist_series = ldist_clean.fillna(0.0)
                liquid_yield_source = "OBSERVED_LIQUID_DISTRIBUTIONS_EVENT_LOG"
            else:
                # Non-certified daily distribution series MUST have zero missing values in test period!
                missing_dist_test = int(ldist_clean.isna().sum())
                if missing_dist_test > 0:
                    raise DataValidationError(
                        f"Daily 'liquid_distributions' has {missing_dist_test} missing observations in warm-up/test period "
                        "without certified sparse metadata. Missing daily observations are never silently treated as zero."
                    )
                if static_weights is None and int(ldist_clean.loc[warmup_dates].notna().sum()) < 127:
                    raise DataValidationError("'liquid_distributions' lacks sufficient warm-up coverage.")
                liquid_dist_series = ldist_clean.fillna(0.0)
                liquid_yield_source = "OBSERVED_LIQUID_DISTRIBUTIONS_DAILY"

            cash_c = close_df[CASH_ETF].replace([np.inf, -np.inf], np.nan).ffill()
            tr_vals = [1000.0]
            for i in range(1, len(common_dates)):
                p_prev = float(cash_c.iloc[i - 1])
                p_curr = float(cash_c.iloc[i])
                d_curr = float(liquid_dist_series.iloc[i])
                tr_vals.append(tr_vals[-1] * (((p_curr + d_curr) / p_prev) if p_prev > 0 else 1.0))
            liquid_tr_series = pd.Series(tr_vals, index=common_dates)
            liquid_entitlement_basis = "PRE_OPEN_HELD_UNITS_EX_DATE"

        elif "liquid_total_return" in sliced:
            ltr_clean = sliced["liquid_total_return"].reindex(common_dates).replace([np.inf, -np.inf], np.nan)
            if (ltr_clean.dropna() <= 0).any():
                raise DataValidationError("'liquid_total_return' contains non-positive values.")

            missing_ltr_test = int(ltr_clean.isna().sum())
            if missing_ltr_test > 0:
                raise DataValidationError(
                    f"'liquid_total_return' has {missing_ltr_test} missing warm-up/test observation(s). "
                    "Supply a complete series covering warm-up and test; gap bridging is disabled."
                )
            test_ltr_valid = len(test_dates) - missing_ltr_test
            if test_ltr_valid == 0 or (missing_ltr_test / len(test_dates)) > max_missing_pct:
                raise DataValidationError("'liquid_total_return' lacks sufficient test-period coverage.")
            if static_weights is None and int(ltr_clean.loc[warmup_dates].notna().sum()) < 127:
                raise DataValidationError("'liquid_total_return' lacks sufficient warm-up coverage (need >= 127).")

            liquid_tr_series = ltr_clean
            liquid_yield_source = "OBSERVED_LIQUID_TOTAL_RETURN_SERIES"
            liquid_entitlement_basis = "PRE_OPEN_HELD_UNITS_TR_APPROXIMATION"

        else:
            cash_adj = adj_close_df[CASH_ETF].replace([np.inf, -np.inf], np.nan).dropna()
            cash_raw = close_df[CASH_ETF].replace([np.inf, -np.inf], np.nan).dropna()
            aligned_c = pd.concat([cash_adj.rename("adj"), cash_raw.rename("raw")], axis=1).dropna()
            has_tr_growth = False
            if len(aligned_c) >= 60:
                adj_tot = float(aligned_c["adj"].iloc[-1]) / float(aligned_c["adj"].iloc[0]) - 1.0
                raw_tot = float(aligned_c["raw"].iloc[-1]) / float(aligned_c["raw"].iloc[0]) - 1.0
                if abs(adj_tot - raw_tot) > 0.005 or adj_tot >= 0.005:
                    has_tr_growth = True

            if has_tr_growth:
                ltr_adj = adj_close_df[CASH_ETF].replace([np.inf, -np.inf], np.nan)
                missing_adj_test = int(ltr_adj.isna().sum())
                if missing_adj_test > 0 or (ltr_adj <= 0).any():
                    raise DataValidationError(
                        f"LIQUIDBEES Adj Close total-return series has missing/non-positive observations in warm-up/test."
                    )
                liquid_tr_series = ltr_adj
                liquid_yield_source = "OBSERVED_ADJ_CLOSE_TOTAL_RETURN"
                liquid_entitlement_basis = "PRE_OPEN_HELD_UNITS_TR_APPROXIMATION"
            elif allow_constant_liquid_yield_fallback:
                liquid_tr_series = None
                liquid_yield_source = "EXPLICIT_CONSTANT_YIELD_SENSITIVITY_FALLBACK"
                liquid_entitlement_basis = "PRE_OPEN_HELD_UNITS_CONSTANT_APPROXIMATION"
                warnings.append("Using explicitly authorised constant-yield sensitivity fallback for LIQUIDBEES.")
            else:
                raise DataValidationError(
                    "Observed LIQUIDBEES distribution or total-return series is missing (Adj Close is flat)."
                )

    report = DataQualityReport(
        universe_mode=universe_mode,
        included_symbols=required_symbols,
        missing_symbols=missing_cols,
        test_start_actual=str(test_dates[0].date()),
        test_end_actual=str(test_dates[-1].date()),
        test_sessions=len(test_dates),
        warmup_sessions=len(warmup_dates),
        liquid_yield_source=liquid_yield_source,
        liquid_entitlement_basis=liquid_entitlement_basis,
        calendar_validated=calendar_validated,
        volume_validated=volume_validated,
        corporate_actions_applied=len(ca_map),
        warnings=warnings,
        non_finite_count=non_finite_count,
        ohlc_violation_count=ohlc_violation_count,
        zero_volume_count=zero_volume_count,
        spike_anomaly_count=spike_anomaly_count,
        calendar_gap_count=calendar_gap_count,
    )
    return report, sliced, available_offensive, liquid_tr_series, liquid_dist_series, ca_map, month_end_dates
