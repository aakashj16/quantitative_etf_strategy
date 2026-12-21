"""Descriptive Phase 4 analysis; never selects or changes a strategy."""
import hashlib
import json
from pathlib import Path
import numpy as np
import pandas as pd

PAIRS = [('M2','M3'),('M3','M4'),('M4','M5'),('M5','M6'),('M6','M7a'),
         ('M7a','M7b'),('M7b','M8'),('M8','M9a'),('M8','M9b'),
         ('M9a','M9c'),('M9b','M9c'),('M9c','M9d')]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def daily_returns(equity, capital):
    if not len(equity) or not np.isfinite(equity.to_numpy()).all() or (equity <= 0).any().any():
        raise ValueError('Invalid equity curve')
    r = equity.pct_change()
    r.iloc[0] = equity.iloc[0] / capital - 1
    return r


def classify_regime(nifty, dates):
    # Prior close information only, including warm-up history.
    signal = nifty.pct_change(63, fill_method=None).shift(1).reindex(dates)
    if not np.isfinite(signal.to_numpy()).all():
        raise ValueError('Insufficient regime warm-up or missing benchmark prices')
    return pd.Series(np.select([signal > .05, signal < -.05], ['bullish','bearish'],
                               default='sideways'), index=dates, name='regime')


def analyze(results, prepared, output):
    root, prepared, out = map(Path, (results, prepared, output))
    if out.exists():
        raise FileExistsError(out)
    manifest = json.loads((root/'manifest.json').read_text())
    if manifest['mode'] != 'exploratory_only' or manifest['primary_ready'] is not False:
        raise ValueError('Expected exploratory experiment')
    for name, sha in manifest['output_sha256'].items():
        if Path(name).name != name or digest(root/name) != sha:
            raise ValueError('Output hash mismatch: '+name)
    price = prepared/'adj_close.csv'
    expected = [v for k,v in manifest['input_sha256'].items() if Path(k).name == price.name]
    if expected != [digest(price)]:
        raise ValueError('Benchmark price hash mismatch')
    e = pd.read_csv(root/'equity.csv',index_col='Date',parse_dates=True)
    m = pd.read_csv(root/'metrics.csv').set_index('model').loc[e.columns]
    if e.index.has_duplicates or not e.index.is_monotonic_increasing or len(e) != manifest['sessions']:
        raise ValueError('Invalid evaluation index')
    if str(e.index[0].date()) != manifest['actual_first_session'] or str(e.index[-1].date()) != manifest['actual_last_session']:
        raise ValueError('Evaluation dates mismatch')
    if not m.accounting_reconciliation.eq('passed').all() or not m.incomplete_valuation_days.eq(0).all():
        raise ValueError('Unreconciled portfolio')
    if not np.allclose(e.iloc[-1],m.primary_final_value,rtol=0,atol=.00501):
        raise ValueError('Terminal value mismatch')
    capital = manifest['model_configs']['M9c']['starting_capital']
    r = daily_returns(e,capital)
    dd = e/e.cummax().clip(lower=capital)-1
    roll = e.pct_change(252).dropna()
    if not np.allclose(dd.min()*100,m.max_dd_pct,rtol=0,atol=.00501):
        raise ValueError('Drawdown mismatch')
    nifty = pd.read_csv(price,index_col='Date',parse_dates=True)['NIFTYBEES.NS']
    regime = classify_regime(nifty,e.index)
    annual = (1+r).groupby(r.index.year).prod().sub(1).mul(100)
    risk = pd.DataFrame({'annualized_volatility_pct':r.std()*np.sqrt(252)*100,
                         'rolling_252_min_pct':roll.min()*100,
                         'rolling_252_median_pct':roll.median()*100,
                         'rolling_252_max_pct':roll.max()*100,
                         'rolling_252_beat_B0_pct':roll.gt(roll.B0,axis=0).mean()*100,
                         'rolling_252_beat_B2_pct':roll.gt(roll.B2,axis=0).mean()*100,
                         'terminal_drawdown_pct':dd.iloc[-1]*100})
    episodes=[]
    for k in e:
        trough=dd[k].idxmin(); before=e.loc[:trough,k]; peak=max(capital,before.max())
        recovery=e.loc[trough:,k]; recovery=recovery[recovery>=peak]
        episodes.append(dict(model=k,peak_date=str(before.idxmax().date()) if before.max()>=capital else 'initial',
                             trough_date=str(trough.date()),recovery_date=str(recovery.index[0].date()) if len(recovery) else None,
                             max_drawdown_pct=dd.loc[trough,k]*100))
    ablation=[]
    for a,b in PAIRS:
        if a not in m.index or b not in m.index: continue
        ablation.append(dict(parent=a,child=b,cagr_change_pp=m.loc[b,'primary_cagr_pct']-m.loc[a,'primary_cagr_pct'],
                             drawdown_improvement_pp=m.loc[b,'max_dd_pct']-m.loc[a,'max_dd_pct'],
                             fee_change=m.loc[b,'fees_paid']-m.loc[a,'fees_paid'],order_change=m.loc[b,'orders']-m.loc[a,'orders'],
                             identical_equity=bool(e[a].equals(e[b])),identical_trade_log=digest(root/(a+'_trades.csv'))==digest(root/(b+'_trades.csv'))))
    tax=m[['primary_final_value','fees_paid','total_assessed_realized_tax','externally_funded_after_tax_final','est_unrealized_terminal_tax','ann_turnover_pct','orders']].copy()
    tax['terminal_tax_adjusted_proxy']=tax.externally_funded_after_tax_final-tax.est_unrealized_terminal_tax
    tax['fees_plus_realized_tax']=tax.fees_paid+tax.total_assessed_realized_tax
    tables={'annual_returns_pct':annual,'risk':risk,'drawdown_episodes':pd.DataFrame(episodes).set_index('model'),
            'regime_mean_daily_bps':r.groupby(regime).mean()*10000,
            'regime_session_counts':regime.value_counts().rename('sessions').to_frame(),
            'ablation_deltas':pd.DataFrame(ablation),'cost_tax':tax}
    out.mkdir(parents=True)
    for name,table in tables.items(): table.to_csv(out/(name+'.csv'))
    (out/'analysis_manifest.json').write_text(json.dumps(dict(mode='exploratory_only',primary_ready=False,
        source_manifest_sha256=digest(root/'manifest.json'),benchmark_price_sha256=digest(price),
        regime_definition='Prior 63-session Nifty return >5% bullish, <-5% bearish, otherwise sideways',
        regime_status='Descriptive thresholds defined after initial benchmark results; not confirmatory',
        notes=['First session return includes entry costs','2026 is partial year','Rolling windows overlap',
               'Terminal tax proxy deducts estimated liquidation fees (slippage, statutory charges, and once-per-symbol DP fee) from tax proceeds, does not subtract liquidation fees from equity, and excludes external tax opportunity cost',
               'Ablation effects are conditional; no parameter selection'],
        blockers=manifest['blockers'],output_sha256={p.name:digest(p) for p in sorted(out.glob('*.csv'))}),indent=2))
    return tables
