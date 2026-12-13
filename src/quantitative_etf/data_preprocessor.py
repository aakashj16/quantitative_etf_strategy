"""Reconcile observed prices and preserve unresolved quality exceptions."""
import pandas as pd
import numpy as np
from .data_loader import FIELDS, normalize_bars


def reconcile(base, supplement, source):
    """Fill absent OHLCV only; never overwrite valid observations."""
    common = base.index.intersection(supplement.index)
    existing = base.loc[common,FIELDS]
    incoming = supplement.loc[common,FIELDS]
    both = existing.notna() & incoming.notna()
    matches = np.isclose(existing, incoming, rtol=1e-6, atol=0.011)
    # Volume requires exact agreement when both providers have real observations.
    matches[:, -1] = existing.Volume.eq(incoming.Volume) | existing.Volume.eq(0)
    if (both.to_numpy() & ~matches).any():
        raise ValueError(f'{source}: overlapping observations conflict')
    result = base.reindex(base.index.union(supplement.index)).copy()
    mask = result[FIELDS[:-1]].isna().all(axis=1)
    fill = result.index[mask].intersection(supplement.index)
    result.loc[fill,FIELDS] = supplement.loc[fill,FIELDS]
    if 'Adj Close' not in result:
        result['Adj Close'] = np.nan
    # Caller must review corporate actions before accepting this provisional scale.
    result.loc[fill,'Adj Close'] = result.loc[fill,'Close']
    return result.sort_index(), [dict(date=str(d.date()), source=source) for d in fill]


def price_issues(df, dates):
    f = df.reindex(dates)[FIELDS + ['Adj Close']]
    bad = (~np.isfinite(f)).any(axis=1) | (f[FIELDS[:-1]+['Adj Close']] <= 0).any(axis=1) | (f.Volume < 0)
    bad |= (f.High < f[['Open','Close','Low']].max(axis=1)) | (f.Low > f[['Open','Close','High']].min(axis=1))
    return {'invalid_dates': [str(d.date()) for d in f.index[bad]],
            'zero_volume_dates': [str(d.date()) for d in f.index[f.Volume.eq(0)]]}


def read_liquid_rates(path, conflict='error'):
    """Read fund HTML-as-XLS export. Rate is provisionally a fraction of NAV."""
    frames = pd.read_html(path)
    tables = [f for f in frames if {'Date','NAV','Gross Dividend Rate'}.issubset(f.columns)]
    if len(tables) != 1:
        raise ValueError('Expected one Nippon NAV/dividend table')
    f = tables[0].copy()
    f['Date'] = pd.to_datetime(f.Date, format='%d/%m/%Y', errors='raise')
    f['amount'] = pd.to_numeric(f['Gross Dividend Rate'].astype(str).str.strip("'"), errors='raise') * pd.to_numeric(f.NAV, errors='raise')
    if f.Date.isna().any() or not np.isfinite(f.amount).all() or (f.amount < 0).any():
        raise ValueError('Invalid fund dividend observation')
    grouped = f.groupby('Date').amount
    conflicts = grouped.nunique()[lambda x:x>1].index
    if conflict not in ('error','lower','upper'):
        raise ValueError('Unknown conflict policy')
    if len(conflicts) and conflict == 'error':
        raise ValueError(f'Conflicting fund observations: {list(conflicts.date)}')
    rates = grouped.max() if conflict == 'upper' else grouped.min()
    return rates, [str(d.date()) for d in conflicts]


def align_liquid_rates(rates, sessions):
    """Exploratory only: map reported amounts to the first session on/after date.

    Missing calendar dates are not imputed; report them separately. This is not
    certified ex-date or actual unit-credit accounting.
    """
    start, end = sessions[0], sessions[-1]
    if rates.index.min() > start or rates.index.max() < end:
        raise ValueError('Fund export does not cover requested price history')
    rates = rates.loc[start:end]
    missing = pd.date_range(start,end).difference(rates.index)
    loc = sessions.searchsorted(rates.index)
    mapped = rates.groupby(sessions[loc]).sum().reindex(sessions, fill_value=0.0)
    if not np.isclose(mapped.sum(), rates.sum(), atol=1e-9):
        raise ValueError('Distribution conservation failed')
    return mapped, [str(d.date()) for d in missing], [str(d.date()) for d in sessions.difference(rates.index)]
