"""Audit prepared data, optionally fetch official repairs or run exploratory engine."""
import argparse
import json
from pathlib import Path
from quantitative_etf.nse_reports import repair_plan, fetch_repairs
from quantitative_etf.prepared_data import run_prepared


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--prepared',required=True)
    p.add_argument('--configs',default='configs')
    p.add_argument('--fetch-nse',help='Local directory for official repair reports')
    p.add_argument('--run-exploratory',action='store_true')
    a = p.parse_args()
    plan = repair_plan(a.prepared)
    print(json.dumps({'repair_dates':len(plan),'symbol_date_checks':sum(map(len,plan.values()))},indent=2))
    if a.fetch_nse:
        status = fetch_repairs(plan,a.fetch_nse)
        print(json.dumps({'reports_with_errors':sum('error' in v for v in status.values()),'unresolved_rows':sum(len(v['missing_symbols']) for v in status.values())},indent=2))
    if a.run_exploratory:
        result, report = run_prepared(a.prepared,a.configs,exploratory=True)
        print(json.dumps({'mode':'exploratory_only','primary_ready':False,'final_value':float(result['primary_final_value']),'blockers':report['blockers']},indent=2))


if __name__ == '__main__':
    main()
