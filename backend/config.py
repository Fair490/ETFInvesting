"""
Pydantic configuration models for the ETF Momentum Strategy Trade Rules v2.

The YAML retains its historical ``strategy_v1.yaml`` path for compatibility;
its defaults now describe v2.
"""

from pathlib import Path
from typing import Dict, List, Literal, Optional, Union

import yaml
from pydantic import BaseModel, Field


def resolve_path(path: Union[str, Path]) -> Path:
    """Resolves relative paths against cwd first, then against project root."""
    p = Path(path)
    if p.exists():
        return p
    candidate = Path(__file__).resolve().parent.parent / path
    if candidate.exists():
        return candidate
    return p


class StrategyMeta(BaseModel):
    name: str = "etf_momentum_v2"


class DataConfig(BaseModel):
    start_date: str = "2015-01-01"
    benchmark: str = "^CRSLDX"
    cash_mode: Literal["flat_rate"] = "flat_rate"
    cash_annual_rate: float = 0.05


class UniverseConfig(BaseModel):
    file: str = "config/universe.csv"
    min_history_days: int = 260
    min_adtv_inr: float = 10000000.0  # Rs 1 crore


class LookbacksDays(BaseModel):
    m1: int = 21
    m3: int = 63
    m6: int = 126
    m12: int = 252


class RankingWeights(BaseModel):
    m1: float = 0.10
    m3: float = 0.40
    m6: float = 0.30
    m12: float = 0.20


class RankingConfig(BaseModel):
    lookbacks_days: LookbacksDays = Field(default_factory=LookbacksDays)
    weights: RankingWeights = Field(default_factory=RankingWeights)
    skip_recent_days: Literal[0, 5] = 0
    volatility_adjust: bool = False
    vol_lookback_days: int = 126


class FilterSetting(BaseModel):
    enabled: bool = True
    lookback_days: Optional[int] = None
    max_distance: Optional[float] = None


class FiltersConfig(BaseModel):
    above_sma50: FilterSetting = Field(default_factory=lambda: FilterSetting(enabled=True))
    sma50_above_sma200: FilterSetting = Field(default_factory=lambda: FilterSetting(enabled=True))
    near_52w_high: FilterSetting = Field(default_factory=lambda: FilterSetting(enabled=True, max_distance=0.25))
    positive_6m_return: FilterSetting = Field(default_factory=lambda: FilterSetting(enabled=True))


class RegimeConfig(BaseModel):
    enabled: bool = True
    # Primary trading-calendar benchmark and fallback for the sector universe.
    index: str = "^CRSLDX"
    ma_days: int = 200
    applies_to: List[str] = Field(default_factory=lambda: ["equity_sectoral", "us_equity", "intl_equity"])
    benchmarks_by_asset_class: Dict[str, str] = Field(default_factory=lambda: {
        "equity_sectoral": "^CRSLDX",
        "us_equity": "^GSPC",
        "intl_equity": "^GSPC",
    })
    benchmarks_by_theme: Dict[str, str] = Field(default_factory=lambda: {
        "nasdaq": "^IXIC",
        "hang_seng": "^HSI",
    })
    fallback_index: str = "^GSPC"


class PortfolioConfig(BaseModel):
    max_positions: int = 6
    # The selector applies this to the first six qualified candidates in rank order.
    entry_rank_limit: int = 6
    max_per_theme: int = 2
    max_per_asset_class: Dict[str, int] = Field(default_factory=lambda: {"commodity": 2, "us_equity": 2})
    sizing: Literal["equal_weight", "inverse_vol"] = "equal_weight"
    inverse_vol_cap: float = 0.25
    rebalance_offset_days: int = 0


class StopConfig(BaseModel):
    mode: Literal["atr", "percent", "sma", "none"] = "percent"
    atr_multiple: float = 3.0
    percent: float = 0.10
    ma_days: int = 50


class WeeklyTrendBreakConfig(BaseModel):
    """Legacy configuration retained for reading old custom configs; v2 does not use it."""
    enabled: bool = False
    ma_days: int = 150


class RankExitConfig(BaseModel):
    enabled: bool = True
    exit_rank: int = 6


class ExitsConfig(BaseModel):
    rank_exit: RankExitConfig = Field(default_factory=RankExitConfig)
    weekly_trend_break: WeeklyTrendBreakConfig = Field(default_factory=WeeklyTrendBreakConfig)
    initial_stop: StopConfig = Field(default_factory=lambda: StopConfig(mode="percent", percent=0.10))
    trailing_stop: StopConfig = Field(default_factory=lambda: StopConfig(mode="sma", ma_days=50))
    stop_check_price: Literal["close"] = "close"


class ExecutionConfig(BaseModel):
    signal_time: Literal["close"] = "close"
    fill_time: Literal["next_open"] = "next_open"
    cost_bps_per_side: float = 10.0
    slippage_bps: float = 5.0
    fractional_units: bool = False


class BacktestConfig(BaseModel):
    initial_capital: float = 1000000.0
    start: str = "2021-01-01"
    end: Optional[str] = None


class StrategyConfig(BaseModel):
    strategy: StrategyMeta = Field(default_factory=StrategyMeta)
    data: DataConfig = Field(default_factory=DataConfig)
    universe: UniverseConfig = Field(default_factory=UniverseConfig)
    ranking: RankingConfig = Field(default_factory=RankingConfig)
    filters: FiltersConfig = Field(default_factory=FiltersConfig)
    regime: RegimeConfig = Field(default_factory=RegimeConfig)
    portfolio: PortfolioConfig = Field(default_factory=PortfolioConfig)
    exits: ExitsConfig = Field(default_factory=ExitsConfig)
    execution: ExecutionConfig = Field(default_factory=ExecutionConfig)
    backtest: BacktestConfig = Field(default_factory=BacktestConfig)


def load_config(path: Union[str, Path] = "config/strategy_v1.yaml") -> StrategyConfig:
    """Load the strategy config, keeping the v1 filename as a compatibility path."""
    p = resolve_path(path)
    if not p.exists():
        return StrategyConfig()
    with open(p, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    cfg = StrategyConfig.model_validate(raw)
    cfg.universe.file = str(resolve_path(cfg.universe.file))
    return cfg
