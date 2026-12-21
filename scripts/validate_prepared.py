"""Audit prepared data, optionally fetch official repairs or run exploratory engine."""
import argparse
import json
import numpy as np
import pandas as pd
from pathlib import Path
from quantitative_etf.nse_reports import repair_plan, fetch_repairs
from quantitative_etf.prepared_data import run_prepared
from quantitative_etf.evaluation import assert_accounting_reconciliation


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--prepared',required=True)
    p.add_argument('--configs',default='configs')
    p.add_argument('--fetch-nse',help='Local directory for official repair reports')
    p.add_argument('--run-exploratory',action='store_true')
    p.add_argument('--verify-accounting',action='store_true',help='Require complete valuation and reconcile terminal equity')
    p.add_argument('--allow-legacy-provenance',action='store_true',help='Allow legacy provenance.json files that omit output_sha256 checksums')
    a = p.parse_args()
    if a.verify_accounting and not a.run_exploratory:
        p.error('--verify-accounting requires --run-exploratory')
    plan = repair_plan(a.prepared)
    print(json.dumps({'repair_dates':len(plan),'symbol_date_checks':sum(map(len,plan.values()))},indent=2))
    if a.fetch_nse:
        status = fetch_repairs(plan,a.fetch_nse)
        print(json.dumps({'reports_with_errors':sum('error' in v for v in status.values()),'unresolved_rows':sum(len(v['missing_symbols']) for v in status.values())},indent=2))
    if a.run_exploratory:
        result, report = run_prepared(
            a.prepared, a.configs, exploratory=True,
            allow_legacy_provenance=a.allow_legacy_provenance,
        )
        summary = {
            'mode':'exploratory_only',
            'primary_ready':False,
            'provenance_status':report.get('provenance_status'),
            'final_value':float(result['primary_final_value']),
            'blockers':report['blockers'],
        }
        if a.verify_accounting:
            close = pd.read_csv(Path(a.prepared)/'close.csv',index_col='Date',parse_dates=['Date'])
            curve = result['gross_equity_curve']
            if curve.empty or curve.index[-1] != close.index[-1] or not np.isfinite(curve.to_numpy()).all():
                raise ValueError('Incomplete or invalid terminal valuation')
            if result['incomplete_valuation_days'] != 0:
                raise ValueError('Incomplete valuation days in exploratory run')
            assert_accounting_reconciliation(result,close.loc[curve.index[-1]].to_dict())
            summary.update(accounting_reconciliation='passed',incomplete_valuation_days=0,terminal_date=str(curve.index[-1].date()))
        print(json.dumps(summary,indent=2))


if __name__ == '__main__':
    main()
