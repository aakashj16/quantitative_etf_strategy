"""NSE security-report repair plan and local archive acquisition.

A report must contain the requested trade date, not a stale prior-session file.
No prices are interpolated and no unverified file is promoted automatically.
"""
import io
import json
import time
from pathlib import Path
from urllib.request import Request, urlopen
import pandas as pd
import numpy as np
from .prepared_data import SYMBOLS

SPECIAL_SESSIONS = ('2023-11-12','2024-01-20','2024-03-02','2024-05-18','2026-02-01','2026-11-08')
KNOWN_HOLIDAY = '2026-01-15'  # NSE/CMTR/72260


def repair_plan(directory):
    root = Path(directory)
    quality = json.loads((root/'quality.json').read_text())
    close = pd.read_csv(root/'close.csv', index_col='Date', parse_dates=['Date'])
    dates = set(close.index.strftime('%Y-%m-%d'))
    start, end = min(dates), max(dates)
    plan = {}
    def add(date, symbol, reason):
        if date != KNOWN_HOLIDAY:
            plan.setdefault(date, {}).setdefault(symbol, []).append(reason)
    for symbol, q in quality['quality'].items():
        for date in q['invalid_dates']:
            add(date, symbol, 'missing_or_invalid_price')
        for date in q['zero_volume_dates']:
            add(date, symbol, 'verify_zero_volume')
    for date in SPECIAL_SESSIONS:
        if start <= date <= end and date not in dates:
            for symbol in SYMBOLS:
                add(date, symbol, 'missing_special_session')
    return dict(sorted(plan.items()))


def parse_security_report(payload, expected_date):
    """Parse sec_bhavdata_full CSV or the occasional XLSX served under CSV URL."""
    stream = io.BytesIO(payload)
    if payload.startswith(b'PK\x03\x04'):
        frame = pd.read_excel(stream)
    else:
        frame = pd.read_csv(stream)
    frame.columns = frame.columns.str.strip()
    fields = {'SYMBOL':'Symbol','SERIES':'Series','DATE1':'Date','OPEN_PRICE':'Open','HIGH_PRICE':'High','LOW_PRICE':'Low','CLOSE_PRICE':'Close','TTL_TRD_QNTY':'Volume'}
    if not set(fields).issubset(frame.columns):
        raise ValueError('Unexpected NSE security report schema')
    frame = frame.rename(columns=fields)[list(fields.values())]
    dates = pd.to_datetime(frame.Date.astype(str).str.strip(), format='%d-%b-%Y', errors='raise').dt.normalize()
    if frame.empty or not dates.eq(pd.Timestamp(expected_date)).all():
        raise ValueError('Stale or mixed-date NSE report')
    frame['Date'] = dates
    frame['Symbol'] = frame.Symbol.astype(str).str.strip().replace({'NETFMID150':'MID150BEES'}) + '.NS'
    frame = frame[frame.Series.astype(str).str.strip().eq('EQ') & frame.Symbol.isin(SYMBOLS)].copy()
    if frame.empty or frame.Symbol.duplicated().any():
        raise ValueError('Missing or ambiguous ETF rows in NSE report')
    cols = ['Open','High','Low','Close','Volume']
    frame[cols] = frame[cols].apply(pd.to_numeric, errors='raise')
    if not np.isfinite(frame[cols].to_numpy()).all() or (frame[cols[:-1]] <= 0).any().any() or (frame.Volume < 0).any():
        raise ValueError('Invalid NSE ETF prices or volume')
    if (frame.High < frame[['Open','Low','Close']].max(axis=1)).any() or (frame.Low > frame[['Open','High','Close']].min(axis=1)).any():
        raise ValueError('Invalid NSE OHLC ordering')
    return frame.drop(columns='Series')


def fetch_repairs(plan, directory, *, delay=1.0, timeout=25):
    """Fetch one official file per date; keep failures explicit and raw files local."""
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    status = {}
    rows = []
    for date, targets in sorted(plan.items()):
        stamp = pd.Timestamp(date).strftime('%d%m%Y')
        url = f'https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_{stamp}.csv'
        path = root/(stamp+'.raw')
        try:
            if path.exists():
                payload = path.read_bytes()
            else:
                req = Request(url, headers={'User-Agent':'Mozilla/5.0','Accept':'text/csv,application/octet-stream,*/*'})
                with urlopen(req, timeout=timeout) as response:
                    payload = response.read(20_000_001)
                if len(payload)>20_000_000:
                    raise ValueError('Unexpected oversized report')
                time.sleep(delay)
            frame = parse_security_report(payload, date)
            if not path.exists():
                path.write_bytes(payload)
            found = frame[frame.Symbol.isin(targets)].copy()
            found['Source'] = url
            rows.append(found)
            status[date] = {'source':url,'missing_symbols':sorted(set(targets)-set(found.Symbol)), 'verified_rows':len(found)}
        except (OSError, ValueError, ImportError) as exc:
            status[date] = {'source':url,'error':str(exc),'missing_symbols':sorted(targets)}
    if rows:
        pd.concat(rows,ignore_index=True).to_csv(root/'verified_repairs.csv',index=False)
    (root/'fetch_status.json').write_text(json.dumps(status,indent=2),encoding='utf-8')
    return status


def read_local_reports(directory):
    """Reparse downloaded raw files, never trust an edited repair summary."""
    for path in sorted(Path(directory).glob('*.raw')):
        date = pd.to_datetime(path.stem, format='%d%m%Y', errors='raise')
        yield path.name, parse_security_report(path.read_bytes(), date)


def reconcile_official(base, supplement, source, *, cash=False):
    """Repair absent/invalid/zero-volume bars with exchange observations only.

    A disagreement on a valid positive-volume bar is a blocking conflict.
    Raw prices are not used to infer a nontrivial adjustment factor.
    """
    fields = ['Open','High','Low','Close','Volume']
    prices = fields[:-1]
    result = base.reindex(base.index.union(supplement.index)).copy()
    if 'Adj Close' not in result:
        result['Adj Close'] = np.nan
    if not cash:
        ratios = (base['Adj Close']/base.Close).dropna() if 'Adj Close' in base else pd.Series(dtype=float)
        if not np.isclose(ratios,1,rtol=1e-6,atol=1e-6).all():
            raise ValueError('Nontrivial adjustment factor requires corporate-action review')
    edits = []
    for date, row in supplement.iterrows():
        old = result.loc[date,fields].astype(float)
        valid = np.isfinite(old).all() and (old[prices]>0).all() and old.Volume>0
        valid = valid and old.High >= max(old.Open,old.Low,old.Close) and old.Low <= min(old.Open,old.High,old.Close)
        if valid:
            if not np.isclose(old[prices],row[prices].astype(float),rtol=1e-6,atol=0.011).all() or old.Volume != row.Volume:
                raise ValueError(f'{source}: conflicting valid observation on {date.date()}')
            continue
        result.loc[date,fields] = row[fields].astype(float)
        result.loc[date,'Adj Close'] = float(row.Close)
        edits.append(dict(date=str(date.date()),source=source,reason='exchange_repair',previous_volume=None if pd.isna(old.Volume) else float(old.Volume)))
    return result.sort_index(), edits
