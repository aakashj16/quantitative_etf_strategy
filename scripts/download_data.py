import argparse
from quantitative_etf.data_loader import download_yahoo
from quantitative_etf.data_pipeline import SYMBOLS

if __name__ == '__main__':
    p = argparse.ArgumentParser(description='Download Yahoo daily snapshots to a new local directory')
    p.add_argument('--output',required=True)
    p.add_argument('--start',default='2020-12-01')
    p.add_argument('--end',default='2026-12-11')
    a = p.parse_args()
    download_yahoo(a.output,SYMBOLS,a.start,a.end)
