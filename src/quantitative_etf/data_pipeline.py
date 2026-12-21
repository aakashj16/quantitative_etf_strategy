"""Prepare local audit artifacts; never declare provider-derived data certified."""
import json
from pathlib import Path
import pandas as pd
from .data_loader import FIELDS, read_yahoo, read_google, read_nse, normalize_bars
from .data_preprocessor import reconcile, price_issues, read_liquid_rates, align_liquid_rates
from .data_provenance import manifest
from .exchange_calendar import read_calendar

SYMBOLS = ['NIFTYBEES.NS','JUNIORBEES.NS','MID150BEES.NS','BANKBEES.NS','PSUBNKBEES.NS','ITBEES.NS','CPSEETF.NS','INFRABEES.NS','GOLDBEES.NS','LIQUIDBEES.NS']
CASH = 'LIQUIDBEES.NS'


def prepare(yahoo, google_mid, fund, output, *, patch=None, nse_files=(), calendar=None,
            start='2020-12-01', end='2026-12-11', conflict='error', exclusions=None):
    """Prepare exploratory frames and an exception report; no certified backtest is implied."""
    output = Path(output)
    if output.exists() and any(output.iterdir()):
        raise FileExistsError('Use an empty output directory to preserve earlier runs')
    bars = read_yahoo(yahoo, SYMBOLS)
    repairs = []
    supplements = [('MID150BEES.NS', read_google(google_mid), 'Google Finance')]
    if patch:
        f = pd.read_csv(patch)
        for symbol, g in f.groupby('Symbol'):
            supplements.append((symbol, normalize_bars(g[['Date',*FIELDS]]), 'Google Finance patch'))
    for file in nse_files:
        for symbol, g in read_nse(file).items():
            if symbol in bars:
                supplements.append((symbol, g, 'NSE:' + Path(file).name))
    for symbol, frame, source in supplements:
        if symbol not in bars:
            raise ValueError(f'Unexpected symbol: {symbol}')
        bars[symbol], edits = reconcile(bars[symbol], frame.loc[start:end], source)
        repairs.extend(dict(symbol=symbol, **edit) for edit in edits)
    exclusions = exclusions or {}
    if any(not isinstance(v,str) or not v.strip() for v in exclusions.values()):
        raise ValueError('Every exclusion requires a source/reason')
    observed = pd.DatetimeIndex([])
    for frame in bars.values():
        observed = observed.union(frame.loc[start:end].index)
    observed = observed.difference(pd.to_datetime(list(exclusions)))
    full_calendar = read_calendar(calendar, start, end) if calendar else None
    sessions = full_calendar[(full_calendar >= start) & (full_calendar <= end)] if full_calendar is not None else observed
    if sessions.empty:
        raise ValueError('No sessions in requested window')
    rates, conflicts = read_liquid_rates(fund, conflict)
    dist, absent_days, absent_sessions = align_liquid_rates(rates, sessions)
    quality = {s:price_issues(bars[s],sessions) for s in SYMBOLS}
    non_sessions = observed.difference(sessions)
    split_events = []
    for symbol, frame in bars.items():
        if 'Stock Splits' in frame:
            for dt, ratio in frame.loc[start:end,'Stock Splits'].dropna().items():
                if ratio != 0:
                    split_events.append(dict(symbol=symbol,date=str(dt.date()),split_ratio=float(ratio)))
    blockers = ['Corporate-action and adjusted-price scales require independent review',
                'Fund rate units and pre-open entitlement/credit timing are provisional']
    if full_calendar is None:
        blockers.append('No authoritative exchange calendar supplied')
    if len(non_sessions):
        blockers.append('Observed dates outside supplied exchange calendar')
    if conflicts:
        blockers.append('Conflicting fund distribution rates')
    if absent_days:
        blockers.append('Unreported calendar dates in fund export; verify bundled accruals')
    if any(q['invalid_dates'] for q in quality.values()):
        blockers.append('Missing or invalid price observations')
    if split_events:
        blockers.append('Split-normalised Yahoo prices require raw execution-price reconciliation')
    # Store reported gross rates separately from the provisional trading-session allocation.
    output.mkdir(parents=True, exist_ok=True)
    data = {}
    for field in FIELDS+['Adj Close']:
        key = field.lower().replace(' ','_')
        data[key] = pd.DataFrame({s:bars[s][field].reindex(sessions) for s in SYMBOLS})
    # Avoid using Yahoo cash adjusted prices as a second income source.
    data['adj_close'][CASH] = data['close'][CASH]
    written = []
    for key, frame in data.items():
        path = output/(key+'.csv')
        frame.to_csv(path, index_label='Date')
        written.append(path)
    dist_path = output/'liquid_distributions_provisional.csv'
    dist.rename('Distribution').to_csv(dist_path, index_label='Date')
    written.append(dist_path)
    rates_path = output/'liquid_rates_reported.csv'
    rates.rename('Gross_amount_assumed_INR').to_csv(rates_path, index_label='Date')
    written.append(rates_path)
    if full_calendar is not None:
        cal_path = output/'nse_calendar.csv'
        pd.Series(full_calendar,name='Date').to_csv(cal_path,index=False)
        written.append(cal_path)
    report = {'primary_ready':False,'mode':'exploratory_audit','sessions':len(sessions),'quality':quality,
              'repairs':repairs,'excluded_dates':exclusions,'unexpected_sessions':list(non_sessions.strftime('%Y-%m-%d')),
              'dividend_conflicts':conflicts,'fund_missing_calendar_dates':absent_days,'fund_missing_session_dates':absent_sessions,
              'reported_distribution_sum':float(dist.sum()),'unverified_splits':split_events,'blockers':blockers}
    inputs = dict(yahoo=yahoo,google_mid=google_mid,fund=fund,patch=patch,calendar=calendar)
    inputs.update({f'nse_{i}':p for i,p in enumerate(nse_files)})
    provenance = manifest(inputs,dict(start=start,end=end,conflict=conflict,rate_conversion='gross rate times NAV (unverified)',alignment='first session on or after reported date (exploratory)',exclusions=exclusions), outputs=written)
    (output/'quality.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    (output/'provenance.json').write_text(json.dumps(provenance,indent=2),encoding='utf-8')
    return report
