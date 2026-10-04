"""
Pydantic configuration models for strategy_v1.yaml.
"""

from pathlib import Path
from typing import Dict, List, Literal, Optional, Union

import yaml
from pydantic import BaseModel, Field, model_validator


def resolve_path(path: Union[str, Path]) -> Path:
    """Resolves relative paths against cwd first, then against project root."""
    p = Path(path)
    if p.exists():
        return p
    # Try relative to repo root (one level up from backend directory)
    candidate = Path(__file__).resolve().parent.parent / path
    if candidate.exists():
        return candidate
    return p


class StrategyMeta(BaseModel):
    name: str = "etf_momentum_v1"


class DataConfig(BaseModel):
    start_date: str = "2015-01-01"
    benchmark: str = "^CRSLDX"
    cash_mode: Literal["flat_rate", "ticker"] = "flat_rate"
    cash_annual_rate: float = 0.06
    cash_ticker: str = "LIQUIDBEES.NS"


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
    skip_recent_days: int = 0
    volatility_adjust: bool = True
    vol_lookback_days: int = 126


class FilterSetting(BaseModel):
    enabled: bool = True
    lookback_days: Optional[int] = None
    max_distance: Optional[float] = None


class FiltersConfig(BaseModel):
    above_sma150: FilterSetting = Field(default_factory=lambda: FilterSetting(enabled=True))
    sma150_rising: FilterSetting = Field(default_factory=lambda: FilterSetting(enabled=True, lookback_days=20))
    above_sma200: FilterSetting = Field(default_factory=lambda: FilterSetting(enabled=True))
    near_52w_high: FilterSetting = Field(default_factory=lambda: FilterSetting(enabled=True, max_distance=0.20))
    positive_6m_return: FilterSetting = Field(default_factory=lambda: FilterSetting(enabled=True))


class RegimeConfig(BaseModel):
    enabled: bool = True
    index: str = "^CRSLDX"
    ma_days: int = 200
    applies_to: List[str] = Field(
        default_factory=lambda: ["equity_sectoral", "equity_broad", "us_equity", "intl_equity"]
    )


class WeightCapConfig(BaseModel):
    enabled: bool = False
    max_weight_pct: float = Field(default=25.0, gt=0.0, le=100.0)
    trim_to_pct: float = Field(default=16.0, gt=0.0, lt=100.0)
    check_frequency: Literal["daily"] = "daily"

    @model_validator(mode="after")
    def target_below_trigger(self) -> "WeightCapConfig":
        if self.trim_to_pct >= self.max_weight_pct:
            raise ValueError("trim_to_pct must be below max_weight_pct")
        return self


class PortfolioConfig(BaseModel):
    max_positions: int = 6
    entry_rank_limit: int = 6
    max_per_theme: int = 2
    max_per_asset_class: Dict[str, int] = Field(default_factory=lambda: {"commodity": 2, "us_equity": 2})
    sizing: Literal["equal_weight", "inverse_vol"] = "equal_weight"
    inverse_vol_cap: float = 0.25
    rebalance_offset_days: int = 0


class StopConfig(BaseModel):
    mode: Literal["atr", "percent", "none"] = "atr"
    atr_multiple: float = 3.0
    percent: float = 0.15


class WeeklyTrendBreakConfig(BaseModel):
    enabled: bool = True
    ma_days: int = 150


class RankExitConfig(BaseModel):
    enabled: bool = True
    exit_rank: int = Field(default=6, ge=1)
    exit_rank_override_enabled: bool = False
    exempt_themes: List[Literal["gold", "silver"]] = Field(default_factory=list)


class SupertrendExitConfig(BaseModel):
    enabled: bool = False
    atr_period: int = Field(default=14, ge=1)
    factor: float = Field(default=3.0, gt=0.0)


class ExitsConfig(BaseModel):
    rank_exit: RankExitConfig = Field(default_factory=RankExitConfig)
    weekly_trend_break: WeeklyTrendBreakConfig = Field(default_factory=WeeklyTrendBreakConfig)
    supertrend_exit: SupertrendExitConfig = Field(default_factory=SupertrendExitConfig)
    legacy_percent_stops: bool = True
    legacy_weekly_sma150_break: bool = True
    initial_stop: StopConfig = Field(default_factory=lambda: StopConfig(mode="atr", atr_multiple=3.0, percent=0.15))
    trailing_stop: StopConfig = Field(default_factory=lambda: StopConfig(mode="atr", atr_multiple=3.0, percent=0.20))
    stop_check_price: Literal["close", "low"] = "close"


class ExecutionConfig(BaseModel):
    signal_time: Literal["close"] = "close"
    fill_time: Literal["next_open"] = "next_open"
    cost_bps_per_side: float = 10.0
    slippage_bps: float = 5.0
    fractional_units: bool = False


class BacktestConfig(BaseModel):
    initial_capital: float = 1000000.0
    start: str = "2019-01-01"
    end: Optional[str] = None


class StrategyConfig(BaseModel):
    strategy: StrategyMeta = Field(default_factory=StrategyMeta)
    data: DataConfig = Field(default_factory=DataConfig)
    universe: UniverseConfig = Field(default_factory=UniverseConfig)
    ranking: RankingConfig = Field(default_factory=RankingConfig)
    filters: FiltersConfig = Field(default_factory=FiltersConfig)
    regime: RegimeConfig = Field(default_factory=RegimeConfig)
    portfolio: PortfolioConfig = Field(default_factory=PortfolioConfig)
    weight_cap: WeightCapConfig = Field(default_factory=WeightCapConfig)
    exits: ExitsConfig = Field(default_factory=ExitsConfig)
    execution: ExecutionConfig = Field(default_factory=ExecutionConfig)
    backtest: BacktestConfig = Field(default_factory=BacktestConfig)


def load_config(path: Union[str, Path] = "config/strategy_v1.yaml") -> StrategyConfig:
    p = resolve_path(path)
    if not p.exists():
        return StrategyConfig()
    with open(p, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    cfg = StrategyConfig.model_validate(raw)
    cfg.universe.file = str(resolve_path(cfg.universe.file))
    return cfg
