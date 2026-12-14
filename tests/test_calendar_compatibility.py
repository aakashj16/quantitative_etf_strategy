from datetime import timedelta

import pandas as pd
import pytest

from quantitative_etf.data_validator import _determine_true_month_ends
from quantitative_etf.exchange_calendar import read_calendar


@pytest.mark.parametrize("last,expected", [
    ("2025-01-30", False),
    ("2025-01-31", True),
    ("2025-05-30", True),
    ("2024-02-29", True),
])
def test_month_end_boundaries(last, expected):
    dates = pd.bdate_range(pd.Timestamp(last).replace(day=1), last)
    assert (pd.Timestamp(last) in _determine_true_month_ends(dates, None)) == expected


def test_calendar_coverage_boundary(tmp_path):
    path = tmp_path / "calendar.csv"
    path.write_text("Date,Source\n2025-01-08,synthetic\n2025-02-03,synthetic\n")
    assert len(read_calendar(path, "2025-01-01", "2025-01-31")) == 2
    path.write_text("Date,Source\n2025-01-09,synthetic\n2025-02-03,synthetic\n")
    with pytest.raises(ValueError, match="cover"):
        read_calendar(path, "2025-01-01", "2025-01-31")


def test_native_day_arithmetic():
    stamp = pd.Timestamp("2024-02-28")
    assert stamp + timedelta(days=1) == pd.Timestamp("2024-02-29")
    assert stamp + timedelta(days=7) == pd.Timestamp("2024-03-06")
