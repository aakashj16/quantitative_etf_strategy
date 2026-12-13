import numpy as np
import pandas as pd
import pytest
from quantitative_etf.experiment_analysis import classify_regime, daily_returns


def test_daily_returns_include_initial_entry_cost():
    equity = pd.DataFrame({'B0':[99.,110.]})
    r = daily_returns(equity,100.)
    assert r.iloc[0,0] == pytest.approx(-.01)
    assert (1+r).prod().iloc[0] == pytest.approx(1.1)


def test_regime_uses_prior_close_only():
    dates = pd.bdate_range('2021-01-01',periods=100)
    nifty = pd.Series(np.linspace(100,120,100),index=dates)
    original = classify_regime(nifty,dates[64:])
    changed = nifty.copy()
    changed.iloc[-1] = 1.
    assert original.equals(classify_regime(changed,dates[64:]))
    assert original.eq('bullish').all()
    with pytest.raises(ValueError,match='warm-up'):
        classify_regime(nifty,dates[:2])
