import json
import pandas as pd
import pytest
from quantitative_etf.data_provenance import PROVENANCE_SCHEMA_VERSION, sha256_file
from quantitative_etf.prepared_data import load_prepared, FIELDS, SYMBOLS
from quantitative_etf.nse_reports import parse_security_report, repair_plan


def write_provenance(tmp_path, *, include_outputs=True, schema_version=PROVENANCE_SCHEMA_VERSION):
    payload = {'input_sha256': {'synthetic': '0' * 64}}
    if schema_version is not None:
        payload['schema_version'] = schema_version
    if include_outputs:
        names = [f + '.csv' for f in FIELDS] + ['liquid_distributions_provisional.csv']
        payload['output_sha256'] = {name: sha256_file(tmp_path / name) for name in names}
    (tmp_path / 'provenance.json').write_text(json.dumps(payload))


def package(tmp_path):
    dates = pd.to_datetime(['2025-01-30','2025-02-03'])
    frame = pd.DataFrame(100.0,index=dates,columns=SYMBOLS)
    for field in FIELDS:
        frame.to_csv(tmp_path/(field+'.csv'),index_label='Date')
    pd.Series([0.1,0.2],index=dates,name='Distribution').to_csv(tmp_path/'liquid_distributions_provisional.csv',index_label='Date')
    report = {'mode':'exploratory_audit','sessions':2,'primary_ready':False,'quality':{s:{'invalid_dates':[],'zero_volume_dates':[]} for s in SYMBOLS},'unverified_splits':[],'blockers':['provisional']}
    (tmp_path/'quality.json').write_text(json.dumps(report))
    write_provenance(tmp_path)
    return frame


def test_primary_fails_closed(tmp_path):
    package(tmp_path)
    with pytest.raises(ValueError,match='Primary'):
        load_prepared(tmp_path)


def test_explicit_exploratory_contract(tmp_path):
    frame = package(tmp_path)
    frame.iloc[1,0] = float('nan')
    frame.to_csv(tmp_path/'open.csv',index_label='Date')
    write_provenance(tmp_path)
    data, report = load_prepared(tmp_path,exploratory=True)
    assert set(data) == set(FIELDS)|{'liquid_distributions'}
    assert data['volume'].iloc[1,0] == 0
    assert pd.isna(data['open'].iloc[1,0])
    assert not report['primary_ready']
    assert report['provenance_verified'] is True


def test_distribution_alignment_rejected(tmp_path):
    package(tmp_path)
    pd.Series([0.1],index=pd.to_datetime(['2025-01-30']),name='Distribution').to_csv(tmp_path/'liquid_distributions_provisional.csv',index_label='Date')
    write_provenance(tmp_path)
    with pytest.raises(ValueError,match='Distribution index'):
        load_prepared(tmp_path,exploratory=True)


def test_provenance_checksum_and_legacy_checks(tmp_path):
    package(tmp_path)
    data, report = load_prepared(tmp_path, exploratory=True)
    assert report['provenance_status'] == 'verified_v2'
    assert 'close' in data

    # Flip one byte in close.csv and confirm strict load fails.
    close_path = tmp_path / 'close.csv'
    raw = close_path.read_bytes()
    close_path.write_bytes(raw.replace(b'100.0', b'100.1', 1))
    with pytest.raises(ValueError, match='checksum mismatch'):
        load_prepared(tmp_path, exploratory=True)
    close_path.write_bytes(raw)

    # Corrupted, unsupported, or missing provenance.json must fail.
    (tmp_path / 'provenance.json').write_text('{bad json')
    with pytest.raises(ValueError, match='provenance.json'):
        load_prepared(tmp_path, exploratory=True)
    write_provenance(tmp_path, schema_version=99)
    with pytest.raises(ValueError, match='schema_version'):
        load_prepared(tmp_path, exploratory=True)
    (tmp_path / 'provenance.json').unlink()
    with pytest.raises(ValueError, match='provenance.json'):
        load_prepared(tmp_path, exploratory=True)

    # Legacy manifest without output_sha256 fails by default, passes only with opt-in.
    write_provenance(tmp_path, include_outputs=False, schema_version=None)
    with pytest.raises(ValueError, match='allow_legacy_provenance'):
        load_prepared(tmp_path, exploratory=True)
    with pytest.warns(UserWarning, match='without output_sha256'):
        _, legacy_report = load_prepared(tmp_path, exploratory=True, allow_legacy_provenance=True)
    assert legacy_report['provenance_verified'] is False
    assert legacy_report['provenance_status'] == 'legacy_unverified_outputs'


def test_official_report_rejects_stale_date():
    payload = b'SYMBOL,SERIES,DATE1,OPEN_PRICE,HIGH_PRICE,LOW_PRICE,CLOSE_PRICE,TTL_TRD_QNTY\nNETFMID150, EQ,12-Sep-2022,100,102,99,101,500\n'
    assert parse_security_report(payload,'2022-09-12').Symbol.iloc[0] == 'MID150BEES.NS'
    with pytest.raises(ValueError,match='Stale'):
        parse_security_report(payload,'2022-09-13')


def test_repair_plan_special_session(tmp_path):
    frame = package(tmp_path)
    frame.index = pd.to_datetime(['2026-01-30','2026-02-02'])
    frame.to_csv(tmp_path/'close.csv',index_label='Date')
    assert len(repair_plan(tmp_path)['2026-02-01']) == 10


def test_official_repair_zero_volume_and_conflict():
    from quantitative_etf.nse_reports import reconcile_official
    date = pd.Timestamp('2025-01-30')
    old = pd.DataFrame([[100,100,100,100,0,100]],index=[date],columns=['Open','High','Low','Close','Volume','Adj Close'])
    new = pd.DataFrame([[101,103,100,102,1000]],index=[date],columns=['Open','High','Low','Close','Volume'])
    repaired, edits = reconcile_official(old,new,'synthetic')
    assert repaired.loc[date,'Volume'] == 1000
    assert repaired.loc[date,'Adj Close'] == 102
    assert edits[0]['previous_volume'] == 0
    with pytest.raises(ValueError,match='conflicting valid'):
        reconcile_official(repaired,old.assign(Volume=500),'synthetic')
