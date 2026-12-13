"""Load the frozen research configuration; fail on ambiguous settings."""
from dataclasses import dataclass, fields, replace
from pathlib import Path
from datetime import date
import yaml
from .config import StrategyConfig
from .constants import OFFENSIVE_ETFS, GOLD_ETF, CASH_ETF
from .backtest import run_backtest


@dataclass(frozen=True)
class ResearchConfig:
    strategy: StrategyConfig
    warmup_start: str
    test_start: str
    test_end: str

    def run(self, data, **kwargs):
        return run_backtest(data, self.strategy, test_start=self.test_start,
                            test_end=self.test_end, **kwargs)


def _mapping(path):
    with path.open(encoding='utf-8') as stream:
        obj = yaml.safe_load(stream)
    if not isinstance(obj, dict):
        raise ValueError(f'{path.name}: expected a mapping')
    return obj


def load_research_config(directory='configs', *, exploratory=False):
    """Load YAML settings. Exploratory mode explicitly relaxes calendar and universe checks."""
    root = Path(directory)
    strategy = _mapping(root / 'strategy.yaml')
    backtest = _mapping(root / 'backtest.yaml')
    universe = _mapping(root / 'universe.yaml')
    expected = dict(offensive=OFFENSIVE_ETFS, gold=GOLD_ETF, cash=CASH_ETF)
    if universe != expected:
        raise ValueError('Universe must match the frozen V6 ETF universe')
    dates = {k: str(backtest.pop(k)) for k in ('warmup_start', 'test_start', 'test_end')}
    warmup, start, end = (date.fromisoformat(dates[k]) for k in dates)
    if not warmup < start <= end:
        raise ValueError('Expected warmup_start < test_start <= test_end')
    overlap = strategy.keys() & backtest.keys()
    if overlap:
        raise ValueError(f'Duplicate configuration keys: {sorted(overlap)}')
    settings = {**strategy, **backtest}
    unknown = settings.keys() - {f.name for f in fields(StrategyConfig)}
    if unknown:
        raise ValueError(f'Unknown strategy settings: {sorted(unknown)}')
    defaults = StrategyConfig()
    for key, value in settings.items():
        default = getattr(defaults, key)
        if isinstance(default, bool) and type(value) is not bool:
            raise ValueError(f'{key} must be boolean')
        if isinstance(default, int) and not isinstance(default, bool) and type(value) is not int:
            raise ValueError(f'{key} must be integer')
        if isinstance(default, float) and type(value) not in (int, float):
            raise ValueError(f'{key} must be numeric')
    cfg = replace(defaults, **settings)
    if exploratory:
        cfg = replace(cfg, require_complete_calendar=False, allow_reduced_universe=True)
    elif cfg.allow_reduced_universe or not cfg.require_complete_calendar or not cfg.strict_liquid_return_continuity or cfg.allow_constant_liquid_yield_fallback:
        raise ValueError('Primary research requires full universe, complete calendar and observed continuous liquid returns')
    return ResearchConfig(cfg, **dates)
