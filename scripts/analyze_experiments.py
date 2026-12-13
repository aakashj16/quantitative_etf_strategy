"""Analyze an existing exploratory result directory without rerunning trades."""
import argparse
from quantitative_etf.experiment_analysis import analyze


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('results','prepared','output'):
        p.add_argument('--'+name,required=True)
    tables = analyze(**vars(p.parse_args()))
    print('EXPLORATORY ONLY — primary_ready=false')
    print('Analysis tables:', ', '.join(tables))
