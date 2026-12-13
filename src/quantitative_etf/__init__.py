"""Quantitative ETF research engine."""
from .config import StrategyConfig
from .strategy import AdaptiveETFMomentumStrategyV6
from .backtest import run_backtest
from .ablation import run_ablation_study
from .evaluation import assert_accounting_reconciliation
from .utils import DataValidationError

__version__ = "0.2.0"
