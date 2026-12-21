"""Build local exploratory engine packages from archived market data; never certify them."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import zipfile
import numpy as np
import pandas as pd
from quantitative_etf.data_provenance import PROVENANCE_SCHEMA_VERSION, sha256_file
from quantitative_etf.exchange_calendar import SPECIAL_SESSIONS

SYMBOLS = [s + '.NS' for s in ('NIFTYBEES','JUNIORBEES','MID150BEES','BANKBEES','PSUBNKBEES','ITBEES','CPSEETF','INFRABEES','GOLDBEES','LIQUIDBEES')]
FIELDS = ['Open','High','Low','Close','Volume']
START, END = '2020-12-01', '2026-12-11'
# Historical calendar candidate: annual CMTR 42877,46623,50560,54757,59722,65587,71775;
# includes observed amendments and special sessions. Not a certified clearing calendar.
HOLIDAYS = {2020:'12-25',2021:'01-26 03-11 03-29 04-02 04-14 04-21 05-13 07-21 08-19 09-10 10-15 11-05 11-19',2022:'01-26 03-01 03-18 04-14 04-15 05-03 08-09 08-15 08-31 10-05 10-26 11-08',2023:'01-26 03-07 03-30 04-04 04-07 04-14 05-01 06-29 08-15 09-19 10-02 10-24 11-14 11-27 12-25',2024:'01-22 01-26 03-08 03-25 03-29 04-11 04-17 05-01 05-20 06-17 07-17 08-15 10-02 11-15 11-20 12-25',2025:'02-26 03-14 03-31 04-10 04-14 04-18 05-01 08-15 08-27 10-02 10-22 11-05 12-25',2026:'01-15 01-26 03-03 03-26 03-31 04-03 04-14 05-01 05-28 06-26 09-14 10-02 10-20 11-10 11-24 12-25'}
SPECIAL = ' '.join(SPECIAL_SESSIONS)


def valid(frame):
    x = frame[FIELDS].astype(float)
    return np.isfinite(x).all(axis=1) & (x > 0).all(axis=1) & (x.High >= x[['Open','Low','Close']].max(axis=1)) & (x.Low <= x[['Open','High','Close']].min(axis=1))


def report(payload, date, legacy=False):
    f = pd.read_excel(io.BytesIO(payload)) if payload.startswith(b'PK\x03\x04') else pd.read_csv(io.BytesIO(payload))
    f.columns = f.columns.str.strip()
    names = {'SYMBOL':'Symbol','SERIES':'Series','TIMESTAMP':'Date','OPEN':'Open','HIGH':'High','LOW':'Low','CLOSE':'Close','TOTTRDQTY':'Volume'} if legacy else {'SYMBOL':'Symbol','SERIES':'Series','DATE1':'Date','OPEN_PRICE':'Open','HIGH_PRICE':'High','LOW_PRICE':'Low','CLOSE_PRICE':'Close','TTL_TRD_QNTY':'Volume'}
    f = f.rename(columns=names)
    dates = pd.to_datetime(f.Date.astype(str).str.strip(),format='%d-%b-%Y',errors='raise')
    if f.empty or not dates.eq(pd.Timestamp(date)).all():
        raise ValueError('Stale or mixed-date exchange report')
    f['Date'] = dates
    f['Symbol'] = f.Symbol.str.strip().replace({'NETFMID150':'MID150BEES'}) + '.NS'
    f = f.loc[f.Series.str.strip().eq('EQ') & f.Symbol.isin(SYMBOLS),['Symbol','Date',*FIELDS]].copy()
    f[FIELDS] = f[FIELDS].apply(pd.to_numeric,errors='raise')
    if f.empty or f.Symbol.duplicated().any() or not valid(f).all():
        raise ValueError('Invalid or ambiguous exchange observations')
    return f


def build(yahoo, mid, nse, legacy, plan, fund, output):
    paths = dict(yahoo=yahoo,mid=mid,nse=nse,legacy=legacy,plan=plan,fund=fund)
    output = Path(output)
    if output.exists() and any(output.iterdir()):
        raise FileExistsError(output)
    with zipfile.ZipFile(yahoo) as z:
        base = {}
        for s in SYMBOLS:
            names = [n for n in z.namelist() if Path(n).name == s+'.csv']
            if len(names)!=1: raise ValueError('Missing or ambiguous Yahoo file: '+s)
            f = pd.read_csv(z.open(names[0]),parse_dates=['Date']).set_index('Date').sort_index()
            if f.index.has_duplicates: raise ValueError('Duplicate Yahoo date')
            if f['Stock Splits'].fillna(0).ne(0).any(): raise ValueError('Unresolved split event')
            if s != 'LIQUIDBEES.NS' and (f.Dividends.fillna(0).ne(0).any() or not np.isclose((f['Adj Close']/f.Close).dropna(),1,rtol=1e-6,atol=1e-6).all()):
                raise ValueError('Noncash adjustment requires review: '+s)
            base[s] = f[FIELDS]
    f = pd.read_csv(mid,parse_dates=['Date']).set_index('Date').sort_index()
    f.Volume = pd.to_numeric(f.Volume.astype(str).str.replace(',','',regex=False))
    if f.index.has_duplicates or not valid(f).all(): raise ValueError('Invalid Google MID history')
    old = base['MID150BEES.NS']; overlap = old.dropna().index.intersection(f.index)
    if not np.isclose(old.loc[overlap,FIELDS],f.loc[overlap,FIELDS],rtol=1e-6,atol=.011).all() or not old.loc[overlap,'Volume'].eq(f.loc[overlap,'Volume']).all(): raise ValueError('MID overlap conflict')
    base['MID150BEES.NS'] = f[FIELDS].combine_first(old)
    targets = json.loads(Path(plan).read_text())
    expected = {(d,s) for d,ss in targets.items() for s in ss}
    records = []
    with zipfile.ZipFile(nse) as z:
        for name in z.namelist():
            if name.endswith('.raw'):
                date = pd.to_datetime(Path(name).stem,format='%d%m%Y')
                records.append(report(z.read(name),date))
    with zipfile.ZipFile(legacy) as z:
        names = [n for n in z.namelist() if n.lower().endswith('.csv')]
        if len(names)!=1: raise ValueError('Expected one legacy CSV')
        records.append(report(z.read(names[0]),'2021-11-04',legacy=True))
    official = pd.concat(records,ignore_index=True)
    if official.duplicated(['Symbol','Date']).any(): raise ValueError('Duplicate official bar')
    actual = set(zip(official.Date.dt.strftime('%Y-%m-%d'),official.Symbol))
    if expected-actual: raise ValueError('Missing planned repairs: '+str(sorted(expected-actual)))
    changes = []
    for s in SYMBOLS:
        b = base[s]; a = official.loc[official.Symbol.eq(s)].set_index('Date')[FIELDS]
        common = b.index.intersection(a.index); x = b.loc[common,FIELDS]; y = a.loc[common,FIELDS]
        diff = (x-y).abs(); conflict = valid(x) & ((diff[FIELDS[:-1]].max(axis=1)>.011) | diff.Volume.gt(0))
        for d in common[conflict]:
            changes.append(dict(symbol=s,date=str(d.date()),original=x.loc[d].to_dict(),exchange=y.loc[d].to_dict()))
        # Prefer exchange bars for all overlapping and missing observations, retaining audit.
        base[s] = a.combine_first(b).loc[START:END].drop(pd.Timestamp('2026-01-15'),errors='ignore')
    sessions = pd.DatetimeIndex(sorted(set().union(*(set(b.index) for b in base.values()))))
    holidays = pd.to_datetime([f'{y}-{d}' for y,ds in HOLIDAYS.items() for d in ds.split()])
    candidate = pd.bdate_range(START,END).difference(holidays).union(pd.to_datetime(SPECIAL.split()))
    if not sessions.equals(candidate): raise ValueError('Historical calendar candidate mismatch')
    for s,b in base.items():
        if not valid(b.reindex(sessions)).all(): raise ValueError('Incomplete or nonexecutable prices: '+s)
    f = pd.read_html(fund)[0]; f.Date = pd.to_datetime(f.Date,format='%d/%m/%Y',errors='raise')
    f['amount'] = pd.to_numeric(f['Gross Dividend Rate'].astype(str).str.strip("'"))*pd.to_numeric(f.NAV)
    if not np.isfinite(f.amount).all() or (f.amount<0).any() or f.Date.min()>sessions[0] or f.Date.max()<sessions[-1]: raise ValueError('Invalid fund export')
    grouped = f.groupby('Date').amount; conflicts = grouped.nunique()[lambda x:x>1].index
    provenance = {k:hashlib.sha256(Path(p).read_bytes()).hexdigest() for k,p in paths.items()}
    for policy in ('lower','upper'):
        root = output/policy; root.mkdir(parents=True)
        rates = (grouped.min() if policy=='lower' else grouped.max()).loc[START:END]
        dist = rates.groupby(sessions[sessions.searchsorted(rates.index)]).sum().reindex(sessions,fill_value=0.)
        if not np.isclose(dist.sum(),rates.sum()): raise ValueError('Distribution conservation failed')
        written = []
        for field in FIELDS:
            frame = pd.DataFrame({s:base[s][field].reindex(sessions) for s in SYMBOLS})
            path = root/(field.lower()+'.csv')
            frame.to_csv(path,index_label='Date')
            written.append(path)
            if field=='Close':
                adj_path = root/'adj_close.csv'
                frame.to_csv(adj_path,index_label='Date')
                written.append(adj_path)
        dist_path = root/'liquid_distributions_provisional.csv'
        dist.rename('Distribution').to_csv(dist_path,index_label='Date')
        written.append(dist_path)
        rates_path = root/'liquid_rates_reported.csv'
        rates.rename('Gross_amount_assumed_INR').to_csv(rates_path,index_label='Date')
        written.append(rates_path)
        output_hashes = {p.name: sha256_file(p) for p in written}
        quality = dict(mode='exploratory_audit',primary_ready=False,sessions=len(sessions),quality={s:dict(invalid_dates=[],zero_volume_dates=[]) for s in SYMBOLS},unverified_splits=[],dividend_conflicts=list(conflicts.strftime('%Y-%m-%d')),fund_missing_session_dates=list(sessions.difference(rates.index).strftime('%Y-%m-%d')),fund_missing_calendar_dates=list(pd.date_range(START,END).difference(rates.index).strftime('%Y-%m-%d')),reported_distribution_sum=float(dist.sum()),conflict_policy=policy,exchange_rows=len(official),target_observations=len(expected),additional_conflicts_corrected=changes,blockers=['Historical calendar candidate not independently certified; January 2027 not verified','Noncash corporate actions not independently certified','Gross rate times NAV and next-session mapping provisional; cash accounting differs from compulsory unit reinvestment'])
        (root/'quality.json').write_text(json.dumps(quality,indent=2),encoding='utf-8')
        (root/'provenance.json').write_text(json.dumps(dict(schema_version=PROVENANCE_SCHEMA_VERSION,input_sha256=provenance,output_sha256=output_hashes,exchange_precedence='all available official bars',adjusted_price='close; provisional noncash no-action assumption',rate_policy=policy),indent=2),encoding='utf-8')
    return len(sessions),len(expected),len(official)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('yahoo','mid','nse','legacy','plan','fund','output'): p.add_argument('--'+key,required=True)
    print(build(**vars(p.parse_args())))
