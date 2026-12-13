from pathlib import Path
import shutil
import pytest
import yaml
from quantitative_etf.config_loader import load_research_config
from quantitative_etf.config import StrategyConfig
from quantitative_etf.synthetic import build_synthetic_data
import pandas as pd

CONFIGS = Path(__file__).resolve().parents[1] / 'configs'


def test_frozen_parameters_and_research_policy():
    research = load_research_config(CONFIGS)
    cfg = research.strategy
    default = StrategyConfig()
    for key in yaml.safe_load((CONFIGS / 'strategy.yaml').read_text()):
        assert getattr(cfg, key) == getattr(default, key)
    assert cfg.require_complete_calendar and cfg.require_volume
    assert not cfg.allow_reduced_universe
    assert not cfg.allow_constant_liquid_yield_fallback
    assert research.test_start == '2022-01-01'
    assert research.test_end == '2026-12-11'


def test_explicit_exploratory_mode():
    cfg = load_research_config(CONFIGS, exploratory=True).strategy
    assert cfg.allow_reduced_universe and not cfg.require_complete_calendar
    assert cfg.strict_liquid_return_continuity


@pytest.mark.parametrize('filename,extra', [('strategy.yaml','\nunknown_key: 1\n'), ('backtest.yaml','\nmax_slots: 2\n'), ('universe.yaml','\nunknown: true\n')])
def test_invalid_config(tmp_path, filename, extra):
    shutil.copytree(CONFIGS, tmp_path / 'config')
    p = tmp_path / 'config' / filename
    p.write_text(p.read_text() + extra)
    with pytest.raises(ValueError):
        load_research_config(p.parent)


def test_configured_run(tmp_path):
    shutil.copytree(CONFIGS, tmp_path / 'config')
    p = tmp_path / 'config' / 'backtest.yaml'
    obj = yaml.safe_load(p.read_text()); obj['test_end'] = '2022-03-31'
    p.write_text(yaml.safe_dump(obj))
    d = build_synthetic_data(n_days=420)
    result = load_research_config(p.parent).run(d)
    assert result['equity_curve'].index[-1] == pd.Timestamp('2022-03-31')
    assert result['primary_final_value'] > 0
