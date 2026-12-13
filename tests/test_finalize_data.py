from pathlib import Path
import runpy
import pandas as pd
import pytest

MODULE = runpy.run_path(str(Path(__file__).resolve().parents[1]/'scripts'/'finalize_data.py'))


def test_exchange_report_date_and_alias():
    payload = b'SYMBOL,SERIES,DATE1,OPEN_PRICE,HIGH_PRICE,LOW_PRICE,CLOSE_PRICE,TTL_TRD_QNTY\nNETFMID150,EQ,12-Sep-2022,100,102,99,101,500\n'
    frame = MODULE['report'](payload,'2022-09-12')
    assert frame.Symbol.tolist() == ['MID150BEES.NS']
    with pytest.raises(ValueError,match='Stale'):
        MODULE['report'](payload,'2022-09-13')


def test_legacy_and_nonexecutable_bar():
    payload = b'SYMBOL,SERIES,TIMESTAMP,OPEN,HIGH,LOW,CLOSE,TOTTRDQTY\nLIQUIDBEES,EQ,04-Nov-2021,100,102,99,101,500\n'
    frame = MODULE['report'](payload,'2021-11-04',legacy=True)
    assert frame.Symbol.tolist() == ['LIQUIDBEES.NS']
    assert not MODULE['valid'](frame.assign(Volume=0)).any()
    with pytest.raises(ValueError,match='Invalid'):
        MODULE['report'](payload.replace(b',500',b',0'),'2021-11-04',legacy=True)


def test_historical_calendar_candidate():
    holidays = pd.to_datetime([f'{y}-{d}' for y,ds in MODULE['HOLIDAYS'].items() for d in ds.split()])
    dates = pd.bdate_range(MODULE['START'],MODULE['END']).difference(holidays).union(pd.to_datetime(MODULE['SPECIAL'].split()))
    assert len(dates)==1496
    assert pd.Timestamp('2026-01-15') not in dates
    assert pd.Timestamp('2021-11-04') in dates
    assert pd.Timestamp('2026-02-01') in dates
