"""Pydantic configuration for the NSE ETF Momentum Rotation strategy."""

from pathlib import Path
from typing import List, Literal, Optional, Union

import yaml
from pydantic import BaseModel, Field


def resolve_path(path: Union[str, Path]) -> Path:
    """Resolve a path against the current directory, then the repository root."""
    candidate = Path(path)
    if candidate.exists():
        return candidate
    repo_candidate = Path(__file__).resolve().parent.parent / candidate
    return repo_candidate if repo_candidate.exists() else candidate


class StrategyMeta(BaseModel):
    name: str = "nse_etf_momentum_rotation"
    version: str = "1.0"


class DataConfig(BaseModel):
    start_date: str = "2015-01-01"
    benchmark: str = "^CRSLDX"
    benchmark_return_type: Literal["total_return", "price_index"] = "price_index"
    cash_symbol: str = "LIQUIDBEES.NS"


class UniverseConfig(BaseModel):
    file: str = "config/universe.csv"
    min_history_days: int = 252
    min_adtv_inr: float = 10_000_000.0
    one_etf_per_index: bool = True
    max_size: int = 50
    liquidity_recheck: Literal["monthly"] = "monthly"


class LookbacksDays(BaseModel):
    m1: int = 21
    m3: int = 63
    m6: int = 126
    m12: int = 252


class RankingWeights(BaseModel):
    m1: float = 0.10
    m3: float = 0.40
    m6: float = 0.40
    m12: float = 0.10


class RankingConfig(BaseModel):
    lookbacks_days: LookbacksDays = Field(default_factory=LookbacksDays)
    weights: RankingWeights = Field(default_factory=RankingWeights)
    volatility_adjust: bool = True
    vol_lookback_days: int = 126
    cross_sectional_zscore: bool = True


class FilterSetting(BaseModel):
    enabled: bool = True
    max_distance: Optional[float] = None


class FiltersConfig(BaseModel):
    weekly_close_above_sma30w: FilterSetting = Field(default_factory=FilterSetting)
    sma30w_rising: FilterSetting = Field(default_factory=FilterSetting)
    near_52w_high: FilterSetting = Field(default_factory=lambda: FilterSetting(max_distance=0.20))


class RegimeConfig(BaseModel):
    enabled: bool = True
    index: str = "^CRSLDX"
    ma_days: int = 200
    confirm_closes: int = 2
    applies_to_entries_only: bool = True
    regime_off_forces_exit: bool = False


class RankExitConfig(BaseModel):
    enabled: bool = True
    exit_if_rank_worse_than: int = 10


class SupertrendConfig(BaseModel):
    enabled: bool = True
    atr_period: int = 14
    multiplier: float = 3.0
    basis: Literal["close"] = "close"


class ExitsConfig(BaseModel):
    rank_exit: RankExitConfig = Field(default_factory=RankExitConfig)
    supertrend: SupertrendConfig = Field(default_factory=SupertrendConfig)
    weekly_close_below_sma30w: bool = True


class PortfolioConfig(BaseModel):
    max_positions: int = 5
    select_top_n: int = 5
    risk_per_trade_pct: float = 0.02
    max_weight_per_etf_pct: float = 0.30
    default_bucket_max_pct: float = 0.50
    precious_metals_max_pct: float = 0.40
    correlated_index_pairs: List[List[str]] = Field(default_factory=lambda: [
        ["NIFTY50", "NIFTYNEXT50"],
        ["GOLD", "SILVER"],
    ])
    settlement_buffer_pct: float = 0.025
    trim_trigger_weight_pct: float = 0.30
    trim_to_weight_pct: float = 0.25


class ExecutionConfig(BaseModel):
    signal_time: Literal["close"] = "close"
    fill_time: Literal["next_open"] = "next_open"
    # iNAV limit fills are not available in the current historical data; use the
    # documented next-open approximation with adverse slippage.
    limit_near_inav_proxy: bool = True
    slippage_pct_per_side: float = 0.002
    fractional_units: bool = False


class BacktestConfig(BaseModel):
    initial_capital: float = 1_000_000.0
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
    """Load strategy configuration; the legacy filename remains for compatibility."""
    config_path = resolve_path(path)
    if not config_path.exists():
        return StrategyConfig()
    with config_path.open("r", encoding="utf-8") as stream:
        raw = yaml.safe_load(stream) or {}
    config = StrategyConfig.model_validate(raw)
    config.universe.file = str(resolve_path(config.universe.file))
    return config
