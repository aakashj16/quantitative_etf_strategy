import pandas as pd
import numpy as np
import pytest
from quantitative_etf.data_loader import normalize_bars, read_nse
from quantitative_etf.data_preprocessor import reconcile, read_liquid_rates, align_liquid_rates, price_issues
from quantitative_etf.exchange_calendar import read_calendar
from quantitative_etf.data_provenance import fingerprint


def bars(dates, closes):
    return normalize_bars(pd.DataFrame({'Date':dates,'Open':closes,'High':closes,'Low':closes,'Close':closes,'Volume':[100]*len(dates),'Adj Close':closes}))


def test_reconcile_missing_only():
    base = bars(['2025-01-01','2025-01-02'],[100,np.nan])
    patch = bars(['2025-01-01','2025-01-02'],[100,102])
    merged, edits = reconcile(base,patch,'synthetic')
    assert merged.Close.tolist() == [100,102]
    assert edits == [{'date':'2025-01-02','source':'synthetic'}]
    assert pd.isna(base.Close.iloc[1])
    assert not price_issues(merged,merged.index)['invalid_dates']


def test_reconcile_conflict_rejected():
    with pytest.raises(ValueError,match='conflict'):
        reconcile(bars(['2025-01-01'],[100]),bars(['2025-01-01'],[110]),'synthetic')


def test_duplicate_session_rejected():
    with pytest.raises(ValueError,match='duplicate'):
        bars(['2025-01-01','2025-01-01'],[100,100])


def test_nse_legacy_alias(tmp_path):
    p=tmp_path/'nse.csv'
    p.write_text('SYMBOL,SERIES,TIMESTAMP,OPEN,HIGH,LOW,CLOSE,TOTTRDQTY\nNETFMID150,EQ,03-JAN-2022,100,102,99,101,1000\n')
    assert read_nse(p)['MID150BEES.NS'].Close.iloc[0]==101


def test_fund_conflict_and_alignment(tmp_path):
    p=tmp_path/'fund.xls'
    p.write_text('<table><tr><th>Date</th><th>NAV</th><th>Gross Dividend Rate</th></tr><tr><td>03/01/2025</td><td>1000</td><td>0.0001</td></tr><tr><td>05/01/2025</td><td>1000</td><td>0.0002</td></tr><tr><td>05/01/2025</td><td>1000</td><td>0.0003</td></tr><tr><td>06/01/2025</td><td>1000</td><td>0.0001</td></tr></table>')
    with pytest.raises(ValueError,match='Conflicting'):
        read_liquid_rates(p)
    rate, conflicts = read_liquid_rates(p,'lower')
    assert conflicts == ['2025-01-05']
    result, missing, _ = align_liquid_rates(rate,pd.to_datetime(['2025-01-03','2025-01-06']))
    assert missing == ['2025-01-04']
    assert result.tolist() == pytest.approx([0.1,0.3])
    assert result.sum() == pytest.approx(rate.sum())


def test_calendar_and_fingerprint(tmp_path):
    p=tmp_path/'calendar.csv'
    p.write_text('Date,Source\n2025-01-01,synthetic\n2025-01-31,synthetic\n2025-02-03,synthetic\n')
    assert len(read_calendar(p,'2025-01-01','2025-01-31'))==3
    first=fingerprint(p)['sha256']
    p.write_text('Date,Source\n2025-01-01,synthetic\n2025-01-31,synthetic\n')
    assert fingerprint(p)['sha256']!=first
    with pytest.raises(ValueError,match='extend'):
        read_calendar(p,'2025-01-01','2025-01-31')
