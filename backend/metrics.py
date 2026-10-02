"""Portfolio performance, benchmark comparison, capture, and trade statistics."""

from typing import Any, Dict, Optional

import numpy as np
import pandas as pd


def compute_cagr(equity: pd.Series) -> float:
    if len(equity) < 2:
        return 0.0
    start_value, end_value = float(equity.iloc[0]), float(equity.iloc[-1])
    if start_value <= 0 or end_value <= 0:
        return 0.0
    days = (equity.index[-1] - equity.index[0]).days
    if days <= 0:
        return 0.0
    return float((end_value / start_value) ** (365.25 / days) - 1.0)


def compute_drawdown_metrics(equity: pd.Series) -> Dict[str, Any]:
    if equity.empty:
        return {"max_drawdown": 0.0, "avg_drawdown": 0.0, "max_duration_days": 0}
    drawdown = equity / equity.cummax() - 1.0
    underwater = drawdown < 0
    duration = 0
    maximum_duration = 0
    for is_underwater in underwater:
        duration = duration + 1 if is_underwater else 0
        maximum_duration = max(maximum_duration, duration)
    return {
        "max_drawdown": float(drawdown.min()),
        "avg_drawdown": float(drawdown[underwater].mean()) if underwater.any() else 0.0,
        "max_duration_days": maximum_duration,
    }


def _clean_returns(series: pd.Series) -> pd.Series:
    returns = pd.to_numeric(series, errors="coerce")
    return returns.replace([np.inf, -np.inf], np.nan).dropna()


def compute_risk_ratios(
    equity: pd.Series,
    rf_annual: float = 0.0,
    risk_free_returns: Optional[pd.Series] = None,
) -> Dict[str, float]:
    if len(equity) < 2:
        return {"volatility": 0.0, "sharpe": 0.0, "sortino": 0.0}
    returns = pd.to_numeric(equity, errors="coerce").pct_change(fill_method=None).dropna()
    if returns.empty or returns.std(ddof=1) == 0:
        return {"volatility": 0.0, "sharpe": 0.0, "sortino": 0.0}
    if risk_free_returns is None:
        rf = pd.Series(rf_annual / 252.0, index=returns.index, dtype=float)
    else:
        rf = pd.to_numeric(risk_free_returns, errors="coerce").reindex(returns.index).fillna(rf_annual / 252.0)
    excess = returns - rf
    daily_std = float(returns.std(ddof=1))
    volatility = daily_std * np.sqrt(252.0)
    sharpe = float(excess.mean() / daily_std * np.sqrt(252.0))
    downside = excess[excess < 0]
    if not downside.empty:
        downside_deviation = float(np.sqrt(np.mean(np.square(downside))) * np.sqrt(252.0))
        sortino = float(excess.mean() * 252.0 / downside_deviation) if downside_deviation > 0 else sharpe
    else:
        sortino = sharpe
    return {"volatility": float(volatility), "sharpe": sharpe, "sortino": sortino}


def compute_trade_metrics(trades_df: pd.DataFrame, starting_capital: float) -> Dict[str, Any]:
    if trades_df.empty:
        return {
            "n_trades": 0, "total_trades": 0, "profit_factor": 0.0, "hit_rate": 0.0,
            "avg_win": 0.0, "avg_loss": 0.0, "payoff_ratio": 0.0, "expectancy": 0.0,
            "avg_holding_days": 0.0, "exit_reasons": {}, "total_costs": 0.0,
            "costs_pct_capital": 0.0, "turnover": 0.0,
        }
    returns = pd.to_numeric(trades_df["net_return"], errors="coerce").fillna(0.0)
    wins, losses = returns[returns > 0], returns[returns <= 0]
    cost_values = trades_df["total_costs"] if "total_costs" in trades_df else pd.Series(0.0, index=trades_df.index)
    total_costs = float(pd.to_numeric(cost_values, errors="coerce").fillna(0.0).sum())
    gross_win = float(wins.sum())
    gross_loss = abs(float(losses.sum()))
    holding_values = trades_df["holding_days"] if "holding_days" in trades_df else pd.Series(0.0, index=trades_df.index)
    total_value = 0.0
    if "units" in trades_df and "entry_price" in trades_df:
        total_value = float((pd.to_numeric(trades_df["units"], errors="coerce") * pd.to_numeric(trades_df["entry_price"], errors="coerce")).fillna(0.0).sum())
    return {
        "n_trades": int(len(trades_df)),
        "total_trades": int(len(trades_df)),
        "profit_factor": float(gross_win / gross_loss) if gross_loss else (10.0 if gross_win else 0.0),
        "hit_rate": float(len(wins) / len(trades_df)),
        "avg_win": float(wins.mean()) if not wins.empty else 0.0,
        "avg_loss": float(losses.mean()) if not losses.empty else 0.0,
        "payoff_ratio": abs(float(wins.mean() / losses.mean())) if not wins.empty and not losses.empty and losses.mean() else 0.0,
        "expectancy": float(returns.mean()),
        "avg_holding_days": float(pd.to_numeric(holding_values, errors="coerce").mean()),
        "exit_reasons": trades_df["exit_reason"].value_counts().to_dict() if "exit_reason" in trades_df else {},
        "total_costs": total_costs,
        "costs_pct_capital": total_costs / starting_capital * 100.0 if starting_capital > 0 else 0.0,
        "turnover": total_value / starting_capital if starting_capital > 0 else 0.0,
    }


def compute_calendar_metrics(equity: pd.Series) -> Dict[str, Any]:
    if len(equity) < 2:
        return {"worst_month": 0.0, "worst_rolling_12m": 0.0, "best_year": 0.0, "worst_year": 0.0, "yearly_returns": {}}
    monthly = equity.resample("ME").last().pct_change().dropna()
    rolling = equity.pct_change(252).dropna()
    yearly = equity.resample("YE").last().pct_change().dropna()
    yearly_returns = {str(date.year): float(value) for date, value in yearly.items()}
    return {
        "worst_month": float(monthly.min()) if not monthly.empty else 0.0,
        "worst_rolling_12m": float(rolling.min()) if not rolling.empty else 0.0,
        "best_year": float(yearly.max()) if not yearly.empty else 0.0,
        "worst_year": float(yearly.min()) if not yearly.empty else 0.0,
        "yearly_returns": yearly_returns,
    }


def _capture_ratio(strategy_returns: pd.Series, benchmark_returns: pd.Series, direction: str) -> float:
    mask = benchmark_returns > 0 if direction == "up" else benchmark_returns < 0
    strategy_subset = strategy_returns[mask]
    benchmark_subset = benchmark_returns[mask]
    if len(strategy_subset) == 0:
        return 0.0
    years = len(strategy_subset) / 252.0
    strategy_growth = float(np.prod(1.0 + strategy_subset))
    benchmark_growth = float(np.prod(1.0 + benchmark_subset))
    if years <= 0 or benchmark_growth <= 0:
        return 0.0
    strategy_annual = strategy_growth ** (1.0 / years) - 1.0
    benchmark_annual = benchmark_growth ** (1.0 / years) - 1.0
    if abs(benchmark_annual) < 1e-12:
        return 0.0
    return float(strategy_annual / benchmark_annual)


def _relative_metrics(
    strategy_equity: pd.Series,
    benchmark_equity: pd.Series,
    risk_free_returns: Optional[pd.Series],
) -> Dict[str, float]:
    frame = pd.concat(
        [strategy_equity.rename("strategy"), benchmark_equity.rename("benchmark")], axis=1
    ).dropna()
    if len(frame) < 2:
        return {"alpha": 0.0, "beta": 0.0, "up_capture": 0.0, "down_capture": 0.0}
    strategy_returns = frame["strategy"].pct_change(fill_method=None).dropna()
    benchmark_returns = frame["benchmark"].pct_change(fill_method=None).dropna()
    common = strategy_returns.index.intersection(benchmark_returns.index)
    strategy_returns = strategy_returns.loc[common]
    benchmark_returns = benchmark_returns.loc[common]
    rf = (
        pd.to_numeric(risk_free_returns, errors="coerce").reindex(common).fillna(0.0)
        if risk_free_returns is not None else pd.Series(0.0, index=common)
    )
    bench_excess = benchmark_returns - rf
    strategy_excess = strategy_returns - rf
    variance = float(bench_excess.var(ddof=1)) if len(bench_excess) > 1 else 0.0
    beta = float(strategy_excess.cov(bench_excess) / variance) if variance > 0 else 0.0
    alpha = float((strategy_excess.mean() - beta * bench_excess.mean()) * 252.0)
    return {
        "alpha": alpha,
        "beta": beta,
        "up_capture": _capture_ratio(strategy_returns, benchmark_returns, "up"),
        "down_capture": _capture_ratio(strategy_returns, benchmark_returns, "down"),
    }


def compute_full_metrics(
    equity_df: pd.DataFrame,
    trades_df: pd.DataFrame,
    benchmark_equity: Optional[pd.Series] = None,
    starting_capital: float = 1_000_000.0,
    rf_annual: float = 0.0,
    risk_free_returns: Optional[pd.Series] = None,
    benchmark_return_type: str = "price_index",
) -> Dict[str, Any]:
    equity = pd.to_numeric(equity_df["equity"], errors="coerce").dropna()
    total_return = float(equity.iloc[-1] / starting_capital - 1.0) if len(equity) and starting_capital > 0 else 0.0
    if len(equity) > 1 and starting_capital > 0:
        elapsed_days = (equity.index[-1] - equity.index[0]).days
        cagr = float((equity.iloc[-1] / starting_capital) ** (365.25 / elapsed_days) - 1.0) if elapsed_days > 0 else 0.0
    else:
        cagr = 0.0
    drawdown = compute_drawdown_metrics(equity)
    risk = compute_risk_ratios(equity, rf_annual=rf_annual, risk_free_returns=risk_free_returns)
    calmar = abs(cagr / drawdown["max_drawdown"]) if drawdown["max_drawdown"] < 0 else 0.0
    trade_metrics = compute_trade_metrics(trades_df, starting_capital)
    calendar_metrics = compute_calendar_metrics(equity)
    avg_exposure = float((equity_df["positions_val"] / equity_df["equity"]).mean()) if "positions_val" in equity_df else 0.0
    time_in_cash = float((equity_df["n_positions"] == 0).mean()) if "n_positions" in equity_df else 0.0
    days = (equity.index[-1] - equity.index[0]).days if len(equity) > 1 else 0
    annual_turnover = trade_metrics["turnover"] / max(days / 365.25, 0.1)

    benchmark_metrics: Dict[str, Any] = {}
    if benchmark_equity is not None:
        aligned_benchmark = pd.to_numeric(benchmark_equity, errors="coerce").reindex(equity.index).dropna()
        aligned_strategy = equity.reindex(aligned_benchmark.index)
        if len(aligned_benchmark) > 1:
            benchmark_cagr = compute_cagr(aligned_benchmark)
            benchmark_dd = compute_drawdown_metrics(aligned_benchmark)
            benchmark_risk = compute_risk_ratios(aligned_benchmark, rf_annual=rf_annual, risk_free_returns=risk_free_returns)
            relative = _relative_metrics(aligned_strategy, aligned_benchmark, risk_free_returns)
            benchmark_metrics = {
                "total_return": float(aligned_benchmark.iloc[-1] / aligned_benchmark.iloc[0] - 1.0),
                "cagr": benchmark_cagr,
                "max_drawdown": benchmark_dd["max_drawdown"],
                "calmar": abs(benchmark_cagr / benchmark_dd["max_drawdown"]) if benchmark_dd["max_drawdown"] < 0 else 0.0,
                "volatility": benchmark_risk["volatility"],
                "sharpe": benchmark_risk["sharpe"],
                "yearly_returns": compute_calendar_metrics(aligned_benchmark)["yearly_returns"],
                "return_type": benchmark_return_type,
                **relative,
            }

    return {
        "total_return": total_return,
        "cagr": cagr,
        "max_drawdown": drawdown["max_drawdown"],
        "avg_drawdown": drawdown["avg_drawdown"],
        "longest_drawdown_days": drawdown["max_duration_days"],
        "volatility": risk["volatility"],
        "sharpe": risk["sharpe"],
        "sortino": risk["sortino"],
        "calmar": calmar,
        "avg_exposure": avg_exposure,
        "time_in_cash": time_in_cash,
        "annual_turnover": annual_turnover,
        "turnover": trade_metrics["turnover"],
        "trade_metrics": trade_metrics,
        "calendar_metrics": calendar_metrics,
        "yearly_returns": calendar_metrics["yearly_returns"],
        "benchmark_metrics": benchmark_metrics,
    }
