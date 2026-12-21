"""Explicit calendar inputs; an observed price union is not an exchange calendar."""
from datetime import timedelta
import pandas as pd

SPECIAL_SESSIONS = (
    '2023-11-12',
    '2024-01-20',
    '2024-03-02',
    '2024-05-18',
    '2025-02-01',
    '2026-02-01',
    '2026-11-08',
)


def read_calendar(path, start, end):
    df = pd.read_csv(path)
    if not {'Date','Source'}.issubset(df.columns) or df.Source.isna().any() or df.Source.astype(str).str.strip().eq('').any():
        raise ValueError('Calendar must contain Date and non-empty Source references')
    dates = pd.DatetimeIndex(pd.to_datetime(df.Date, errors='raise')).normalize()
    if dates.hasnans or dates.has_duplicates or not dates.is_monotonic_increasing:
        raise ValueError('Calendar must contain unique sorted session dates')
    if dates.empty or dates[0] > pd.Timestamp(start) + timedelta(days=7) or dates[-1] <= pd.Timestamp(end) + pd.offsets.MonthEnd(0):
        raise ValueError('Calendar must cover warm-up and extend into the month after test end')
    return dates
