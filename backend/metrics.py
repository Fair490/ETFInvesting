"""
Performance metrics calculation: CAGR, drawdown, Sharpe, Sortino, Calmar, trade statistics,
turnover, exposure, and calendar breakdowns.
"""

from typing import Any, Dict, Optional

import numpy as np
import pandas as pd


def compute_cagr(equity: pd.Series) -> float:
    if len(equity) < 2:
        return 0.0
    start_val = float(equity.iloc[0])
    end_val = float(equity.iloc[-1])
    if start_val <= 0 or end_val <= 0:
        return 0.0

    days = (equity.index[-1] - equity.index[0]).days
    if days <= 0:
        return 0.0
    years = days / 365.25
    return (end_val / start_val) ** (1.0 / years) - 1.0


def compute_drawdown_metrics(equity: pd.Series) -> Dict[str, Any]:
    if equity.empty:
        return {"max_drawdown": 0.0, "avg_drawdown": 0.0, "max_duration_days": 0}

    cum_max = equity.cummax()
    dd = (equity - cum_max) / cum_max
    max_dd = float(dd.min())
    avg_dd = float(dd[dd < 0].mean()) if (dd < 0).any() else 0.0

    # Max duration in days
    is_underwater = dd < 0
    duration = 0
    max_duration = 0
    for val in is_underwater:
        if val:
            duration += 1
            if duration > max_duration:
                max_duration = duration
        else:
            duration = 0

    return {
        "max_drawdown": max_dd,
        "avg_drawdown": avg_dd,
        "max_duration_days": max_duration
    }


def compute_risk_ratios(
    equity: pd.Series,
    rf_annual: float = 0.05
) -> Dict[str, float]:
    if len(equity) < 2:
        return {"volatility": 0.0, "sharpe": 0.0, "sortino": 0.0}

    rets = equity.pct_change().dropna()
    if rets.empty or rets.std() == 0:
        return {"volatility": 0.0, "sharpe": 0.0, "sortino": 0.0}

    ann_vol = float(rets.std(ddof=1) * np.sqrt(252))
    rf_daily = rf_annual / 252.0
    excess_rets = rets - rf_daily

    sharpe = float((excess_rets.mean() / rets.std(ddof=1)) * np.sqrt(252))

    downside = excess_rets[excess_rets < 0]
    if len(downside) > 0 and downside.std() > 0:
        downside_std = float(np.sqrt(np.mean(downside ** 2)) * np.sqrt(252))
        sortino = float(excess_rets.mean() * 252 / downside_std)
    else:
        sortino = sharpe

    return {
        "volatility": ann_vol,
        "sharpe": sharpe,
        "sortino": sortino
    }


def compute_trade_metrics(trades_df: pd.DataFrame, starting_capital: float) -> Dict[str, Any]:
    if trades_df.empty:
        return {
            "n_trades": 0,
            "hit_rate": 0.0,
            "avg_win": 0.0,
            "avg_loss": 0.0,
            "payoff_ratio": 0.0,
            "expectancy": 0.0,
            "avg_holding_days": 0.0,
            "exit_reasons": {},
            "total_costs": 0.0,
            "costs_pct_capital": 0.0
        }

    n_trades = len(trades_df)
    net_rets = trades_df["net_return"]
    wins = net_rets[net_rets > 0]
    losses = net_rets[net_rets <= 0]

    hit_rate = len(wins) / n_trades if n_trades > 0 else 0.0
    avg_win = float(wins.mean()) if len(wins) > 0 else 0.0
    avg_loss = float(losses.mean()) if len(losses) > 0 else 0.0
    payoff_ratio = abs(avg_win / avg_loss) if avg_loss != 0 else 0.0
    expectancy = (hit_rate * avg_win) + ((1.0 - hit_rate) * avg_loss)
    avg_holding = float(trades_df["holding_days"].mean())

    gross_win = float(wins.sum()) if len(wins) > 0 else 0.0
    gross_loss = abs(float(losses.sum())) if len(losses) > 0 else 0.0
    profit_factor = float(gross_win / gross_loss) if gross_loss > 0 else (10.0 if gross_win > 0 else 0.0)

    exit_reasons = trades_df["exit_reason"].value_counts().to_dict()
    total_costs = float(trades_df["total_costs"].sum())
    costs_pct = (total_costs / starting_capital) * 100.0 if starting_capital > 0 else 0.0

    return {
        "n_trades": n_trades,
        "total_trades": n_trades,
        "profit_factor": profit_factor,
        "hit_rate": hit_rate,
        "avg_win": avg_win,
        "avg_loss": avg_loss,
        "payoff_ratio": payoff_ratio,
        "expectancy": expectancy,
        "avg_holding_days": avg_holding,
        "exit_reasons": exit_reasons,
        "total_costs": total_costs,
        "costs_pct_capital": costs_pct
    }


def compute_calendar_metrics(equity: pd.Series) -> Dict[str, Any]:
    if len(equity) < 2:
        return {
            "worst_month": 0.0,
            "worst_rolling_12m": 0.0,
            "best_year": 0.0,
            "worst_year": 0.0,
            "yearly_returns": {}
        }

    # Monthly returns
    monthly = equity.resample("ME").last().pct_change().dropna()
    worst_month = float(monthly.min()) if not monthly.empty else 0.0

    # Rolling 12M
    daily_rets = equity.pct_change()
    rolling_12m = (1.0 + daily_rets).rolling(252).apply(np.prod, raw=True) - 1.0
    worst_12m = float(rolling_12m.min()) if not rolling_12m.dropna().empty else 0.0

    # Yearly returns
    yearly = equity.resample("YE").last().pct_change().dropna()
    yearly_dict = {str(dt.year): float(val) for dt, val in yearly.items()}
    best_year = float(yearly.max()) if not yearly.empty else 0.0
    worst_year = float(yearly.min()) if not yearly.empty else 0.0

    return {
        "worst_month": worst_month,
        "worst_rolling_12m": worst_12m,
        "best_year": best_year,
        "worst_year": worst_year,
        "yearly_returns": yearly_dict
    }


def compute_full_metrics(
    equity_df: pd.DataFrame,
    trades_df: pd.DataFrame,
    benchmark_equity: Optional[pd.Series] = None,
    starting_capital: float = 1000000.0,
    rf_annual: float = 0.05
) -> Dict[str, Any]:
    """
    Computes complete performance report across all categories.
    """
    eq = equity_df["equity"]
    tot_ret = float(eq.iloc[-1] / eq.iloc[0] - 1.0) if len(eq) > 0 else 0.0
    cagr = compute_cagr(eq)
    dd_metrics = compute_drawdown_metrics(eq)
    risk_ratios = compute_risk_ratios(eq, rf_annual=rf_annual)
    calmar = abs(cagr / dd_metrics["max_drawdown"]) if dd_metrics["max_drawdown"] < 0 else 0.0

    trade_stats = compute_trade_metrics(trades_df, starting_capital=starting_capital)
    cal_stats = compute_calendar_metrics(eq)

    # Exposure & time in cash
    avg_exposure = float((equity_df["positions_val"] / equity_df["equity"]).mean()) if "positions_val" in equity_df else 0.0
    time_in_cash = float((equity_df["n_positions"] == 0).mean()) if "n_positions" in equity_df else 0.0

    # Annualized turnover
    days = (eq.index[-1] - eq.index[0]).days if len(eq) > 1 else 365
    years = max(0.1, days / 365.25)
    annual_turnover = (trade_stats["n_trades"] / years) if years > 0 else 0.0

    # Benchmark metrics if provided
    bench_metrics = {}
    if benchmark_equity is not None and len(benchmark_equity) > 1:
        b_cagr = compute_cagr(benchmark_equity)
        b_dd = compute_drawdown_metrics(benchmark_equity)
        b_risk = compute_risk_ratios(benchmark_equity, rf_annual=rf_annual)
        bench_metrics = {
            "total_return": float(benchmark_equity.iloc[-1] / benchmark_equity.iloc[0] - 1.0),
            "cagr": b_cagr,
            "max_drawdown": b_dd["max_drawdown"],
            "volatility": b_risk["volatility"],
            "sharpe": b_risk["sharpe"]
        }

    return {
        "total_return": tot_ret,
        "cagr": cagr,
        "max_drawdown": dd_metrics["max_drawdown"],
        "avg_drawdown": dd_metrics["avg_drawdown"],
        "longest_drawdown_days": dd_metrics["max_duration_days"],
        "volatility": risk_ratios["volatility"],
        "sharpe": risk_ratios["sharpe"],
        "sortino": risk_ratios["sortino"],
        "calmar": calmar,
        "avg_exposure": avg_exposure,
        "time_in_cash": time_in_cash,
        "annual_turnover": annual_turnover,
        "trade_metrics": trade_stats,
        "calendar_metrics": cal_stats,
        "benchmark_metrics": bench_metrics
    }
