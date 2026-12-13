"""Run local data preparation, writing an audit rather than a certified dataset."""
import argparse
import json
from quantitative_etf.data_pipeline import prepare


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('yahoo','google-mid','fund','output'):
        p.add_argument('--'+name,required=True)
    p.add_argument('--patch')
    p.add_argument('--nse',action='append',default=[])
    p.add_argument('--calendar')
    p.add_argument('--start',default='2020-12-01')
    p.add_argument('--end',default='2026-12-11')
    p.add_argument('--conflict',choices=['error','lower','upper'],default='error')
    p.add_argument('--exclusions',help='JSON mapping of excluded date to documented reason')
    a = p.parse_args()
    report = prepare(a.yahoo,a.google_mid,a.fund,a.output,patch=a.patch,nse_files=a.nse,calendar=a.calendar,start=a.start,end=a.end,conflict=a.conflict,exclusions=json.loads(a.exclusions) if a.exclusions else None)
    print(json.dumps({k:report[k] for k in ('mode','primary_ready','sessions','blockers')},indent=2))


if __name__ == '__main__':
    main()
