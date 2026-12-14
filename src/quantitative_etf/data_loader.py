"""Local market data readers. No provider data is redistributed."""
from datetime import timedelta
from pathlib import Path
import zipfile
import pandas as pd
import numpy as np

FIELDS = ['Open', 'High', 'Low', 'Close', 'Volume']


def normalize_bars(frame):
    df = frame.copy()
    df.columns = df.columns.str.strip()
    if not set(['Date', *FIELDS]).issubset(df.columns):
        raise ValueError('Expected Date, Open, High, Low, Close, Volume')
    df['Date'] = pd.to_datetime(df['Date'], errors='raise').dt.normalize()
    if df.Date.dt.tz is not None:
        df['Date'] = df.Date.dt.tz_localize(None)
    if df.Date.isna().any() or df.Date.duplicated().any():
        raise ValueError('Missing or duplicate session dates')
    for key in FIELDS + [k for k in ['Adj Close', 'Dividends', 'Stock Splits'] if k in df]:
        df[key] = pd.to_numeric(df[key].astype('string').str.replace(',', '', regex=False), errors='raise').astype(float)
    return df.set_index('Date').sort_index()


def read_yahoo(path, symbols):
    """Read a directory or ZIP of per-symbol Yahoo CSVs; never extract archives."""
    path = Path(path)
    if path.is_dir():
        return {s: normalize_bars(pd.read_csv(path / (s + '.csv'))) for s in symbols}
    with zipfile.ZipFile(path) as archive:
        result = {}
        for s in symbols:
            matches = [n for n in archive.namelist() if Path(n).name == s + '.csv']
            if len(matches) != 1:
                raise ValueError(f'Expected exactly one Yahoo CSV for {s}')
            with archive.open(matches[0]) as stream:
                result[s] = normalize_bars(pd.read_csv(stream))
        return result


def read_google(path):
    return normalize_bars(pd.read_csv(path))


def read_nse(path):
    """Import capital market bhavcopy (legacy or UDiFF). Reject ambiguous series."""
    df = pd.read_csv(path)
    df.columns = df.columns.str.strip()
    if 'TckrSymb' in df:
        df = df.rename(columns={'TckrSymb':'Symbol','SctySrs':'Series','TradDt':'Date','OpnPric':'Open','HghPric':'High','LwPric':'Low','ClsPric':'Close','TtlTradgVol':'Volume','ISIN':'ISIN'})
    else:
        df = df.rename(columns={'SYMBOL':'Symbol','SERIES':'Series','TIMESTAMP':'Date','OPEN':'Open','HIGH':'High','LOW':'Low','CLOSE':'Close','TOTTRDQTY':'Volume'})
    if not {'Symbol','Series','Date',*FIELDS}.issubset(df.columns):
        raise ValueError('Unrecognised NSE bhavcopy schema')
    df = df.loc[df.Series.astype(str).str.strip().eq('EQ')].copy()
    df['Symbol'] = df.Symbol.astype(str).str.strip().replace({'NETFMID150':'MID150BEES'}) + '.NS'
    return {s: normalize_bars(g[['Date',*FIELDS]]) for s,g in df.groupby('Symbol')}


def download_yahoo(directory, symbols, start, end):
    """Download snapshots locally; end is inclusive. Never overwrite raw input."""
    import yfinance as yf
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    for symbol in symbols:
        target = directory / (symbol + '.csv')
        if target.exists():
            raise FileExistsError(target)
        frame = yf.Ticker(symbol).history(start=start, end=str((pd.Timestamp(end)+timedelta(days=1)).date()), interval='1d', auto_adjust=False, actions=True, repair=False, keepna=True)
        if frame.empty:
            raise ValueError(f'No Yahoo data for {symbol}')
        frame = frame.reset_index()
        if frame.Date.dt.tz is not None:
            frame['Date'] = frame.Date.dt.tz_localize(None)
        normalize_bars(frame)
        frame.to_csv(target, index=False)
