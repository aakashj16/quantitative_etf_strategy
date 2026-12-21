"""Load audited local research data without silently promoting it to primary research."""
import json
from pathlib import Path
from dataclasses import replace
import numpy as np
import pandas as pd
from .data_provenance import verify_provenance

FIELDS = ('open', 'high', 'low', 'close', 'adj_close', 'volume')
SYMBOLS = ('NIFTYBEES.NS','JUNIORBEES.NS','MID150BEES.NS','BANKBEES.NS','PSUBNKBEES.NS','ITBEES.NS','CPSEETF.NS','INFRABEES.NS','GOLDBEES.NS','LIQUIDBEES.NS')


def _read(path):
    frame = pd.read_csv(path, index_col='Date', parse_dates=['Date'])
    if not isinstance(frame.index, pd.DatetimeIndex) or frame.index.hasnans or frame.index.has_duplicates or not frame.index.is_monotonic_increasing:
        raise ValueError(f'Invalid session index: {path.name}')
    return frame.apply(pd.to_numeric, errors='raise')


def load_prepared(directory, *, exploratory=False, allow_legacy_provenance=False):
    """Return the exact engine input contract and the associated audit report.

    Only explicitly exploratory use of provisional distributions is supported.
    Primary certification requires a separately verified data package, not a flag
    that converts an exploratory audit into certified data.
    """
    root = Path(directory)
    report = json.loads((root/'quality.json').read_text(encoding='utf-8'))
    if not exploratory:
        raise ValueError('Primary research is not supported by this provisional data adapter')
    if report.get('mode') != 'exploratory_audit':
        raise ValueError('Expected an exploratory audit package')
    required_outputs = [key + '.csv' for key in FIELDS] + ['liquid_distributions_provisional.csv']
    prov_status = verify_provenance(
        root, required_outputs, allow_legacy_provenance=allow_legacy_provenance
    )
    report = {**report, **prov_status}
    data = {key: _read(root/(key+'.csv')) for key in FIELDS}
    dates = data['close'].index
    if len(dates) != report['sessions'] or not len(dates):
        raise ValueError('Audit session count differs from data')
    for key, frame in data.items():
        if not frame.index.equals(dates) or set(frame.columns) != set(SYMBOLS):
            raise ValueError(f'{key}: inconsistent dates or incomplete universe')
        if np.isinf(frame.to_numpy()).any():
            raise ValueError(f'{key}: infinite observation')
    if (data['volume'] < 0).any().any():
        raise ValueError('Negative trading volume')
    # A missing bar must not become an executable order or a fabricated price.
    prices = [data[k] for k in FIELDS[:-1]]
    missing = prices[0].isna()
    for frame in prices[1:]:
        missing = missing | frame.isna()
    data['volume'] = data['volume'].mask(missing, 0)
    dist = _read(root/'liquid_distributions_provisional.csv')
    if list(dist.columns) != ['Distribution'] or not dist.index.equals(dates):
        raise ValueError('Distribution index differs from price sessions')
    if not np.isfinite(dist.to_numpy()).all() or (dist < 0).any().any():
        raise ValueError('Invalid distribution amount')
    data['liquid_distributions'] = dist['Distribution']
    # Never apply unverified split events or pass an observed calendar as authoritative.
    if report.get('unverified_splits'):
        raise ValueError('Resolve split-adjusted execution prices before running')
    return data, report


def run_prepared(directory, configs='configs', *, exploratory=False, allow_legacy_provenance=False):
    from .config_loader import load_research_config
    research = load_research_config(configs, exploratory=exploratory)
    data, report = load_prepared(
        directory, exploratory=exploratory, allow_legacy_provenance=allow_legacy_provenance
    )
    # Exploratory calendar assumptions do not justify silently dropping any ETF.
    research = replace(research, strategy=replace(research.strategy, allow_reduced_universe=False, require_volume=True))
    result = research.run(data)
    return result, report
