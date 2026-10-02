"""FastAPI service for the NSE ETF Momentum Rotation dashboard."""

from datetime import datetime
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .backtest import BacktestEngine, _load_data
from .config import RankingWeights, StrategyConfig, load_config, resolve_path
from .data import CacheManager, download_ticker
from .logs import delete_backtest_run, get_backtest_run, list_backtest_runs, save_backtest_run
from .metrics import compute_full_metrics
from .scanner import run_scanner
from .sweep import run_all_sweeps

app = FastAPI(
    title="NSE ETF Momentum Rotation API",
    version="1.0.0",
    description="Weekly-entry NSE ETF rotation scanner and daily-exit backtester",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class CustomBacktestPayload(BaseModel):
    name: Optional[str] = "Custom Rotation"
    w1: float = 0.10
    w3: float = 0.40
    w6: float = 0.40
    w12: float = 0.10
    exit_rank: int = Field(default=10, ge=1, le=50)
    start_date: Optional[str] = None


@app.get("/favicon.ico")
def favicon() -> Response:
    return Response(status_code=204)


@app.get("/api/health")
def api_health() -> Dict[str, Any]:
    return {
        "status": "healthy",
        "service": "nse-etf-momentum-rotation",
        "strategy_version": "1.0",
        "timestamp": datetime.utcnow().isoformat() + "Z",
    }


def _clean_json(obj: Any) -> Any:
    """Convert numpy/pandas values and non-finite numbers to JSON-safe primitives."""
    if isinstance(obj, dict):
        return {str(key): _clean_json(value) for key, value in obj.items()}
    if isinstance(obj, (list, tuple, np.ndarray)):
        return [_clean_json(value) for value in list(obj)]
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating, float)):
        value = float(obj)
        return value if np.isfinite(value) else None
    if isinstance(obj, (np.bool_, bool)):
        return bool(obj)
    if obj is pd.NA or obj is pd.NaT:
        return None
    if isinstance(obj, (pd.Timestamp, datetime)):
        return obj.isoformat()
    return obj


def _records(frame: pd.DataFrame) -> List[Dict[str, Any]]:
    if frame.empty:
        return []
    safe = frame.astype(object).where(pd.notna(frame), None)
    return _clean_json(safe.to_dict(orient="records"))


def _run_backtest(cfg: StrategyConfig) -> Dict[str, Any]:
    cache = CacheManager()
    universe, aligned, regimes, benchmark = _load_data(cfg, cache)
    engine = BacktestEngine(cfg, universe, aligned, benchmark, regime_dfs=regimes)
    results = engine.run()
    equity = results["equity_df"].copy()
    benchmark_equity = equity["bench_equity"]
    liquid_close = pd.to_numeric(equity.get("liquidbees_close", pd.Series(index=equity.index, dtype=float)), errors="coerce")
    risk_free_returns = liquid_close.pct_change(fill_method=None)
    metrics = compute_full_metrics(
        equity_df=equity,
        trades_df=results["trades_df"],
        benchmark_equity=benchmark_equity,
        starting_capital=cfg.backtest.initial_capital,
        rf_annual=0.0,
        risk_free_returns=risk_free_returns,
        benchmark_return_type=cfg.data.benchmark_return_type,
    )
    metrics["total_execution_costs"] = float(results.get("total_costs", 0.0))
    records = equity.reset_index()
    if "date" not in records.columns:
        records.rename(columns={records.columns[0]: "date"}, inplace=True)
    records["date"] = pd.to_datetime(records["date"]).dt.strftime("%Y-%m-%d")
    trade_records = results["trades_df"].copy()
    if not trade_records.empty:
        for column in ("entry_date", "exit_date"):
            trade_records[column] = pd.to_datetime(trade_records[column]).dt.strftime("%Y-%m-%d")
    return {
        "results": results,
        "metrics": _clean_json(metrics),
        "equity_curve": _records(records),
        "trades": _records(trade_records),
    }


@app.get("/api/scan")
def api_scan() -> Dict[str, Any]:
    """Run the live scanner and return weekly ranks, mapped regimes, and actions."""
    try:
        result = run_scanner(config_path=str(resolve_path("config/strategy_v1.yaml")))
        return _clean_json({
            "date": result["date"].strftime("%Y-%m-%d"),
            "signal_date": result["signal_date"].strftime("%Y-%m-%d"),
            "regime_ok": result["regime_ok"],
            "regime_by_ticker": result["regime_by_ticker"],
            "cash_symbol": result["cash_symbol"],
            "benchmark_return_type": result["benchmark_return_type"],
            "liquidity_selection_date": result["liquidity_selection_date"].strftime("%Y-%m-%d"),
            "selected_universe": result["selected_universe"],
            "total_universe": len(result["ranked_df"]),
            "ranked_count": int(result["ranked_df"]["rank"].notna().sum()),
            "qualified_count": int((result["ranked_df"]["eligible"] & result["ranked_df"]["qualified"] & result["ranked_df"]["regime_ok"]).sum()),
            "rankings": _records(result["ranked_df"]),
            "buy_candidates": [item["ticker"] for item in result["buy_candidates"]],
            "sell_orders": result["sell_orders"],
        })
    except Exception as error:
        raise HTTPException(status_code=500, detail=str(error)) from error


@app.get("/api/history/{ticker}")
def api_history(ticker: str, timeframe: str = "daily") -> Dict[str, Any]:
    """Return daily/weekly/monthly price and trend overlays for an ETF chart."""
    try:
        from .indicators import compute_all_indicators

        cfg = load_config("config/strategy_v1.yaml")
        frame = download_ticker(ticker, start=cfg.data.start_date, cache_mgr=CacheManager())
        if frame.empty:
            raise HTTPException(status_code=404, detail=f"No data for {ticker}")
        indicators = compute_all_indicators(
            frame,
            lookbacks=cfg.ranking.lookbacks_days.model_dump(),
            vol_lookback=cfg.ranking.vol_lookback_days,
            atr_window=cfg.exits.supertrend.atr_period,
            atr_mode="wilder",
            supertrend_multiplier=cfg.exits.supertrend.multiplier,
        )
        tf = timeframe.lower().strip()
        if tf in {"weekly", "1w", "w"}:
            sub = indicators.resample("W-FRI").last().dropna(subset=["Close"]).tail(156)
            tf = "weekly"
        elif tf in {"monthly", "1m", "m"}:
            sub = indicators.resample("ME").last().dropna(subset=["Close"]).tail(60)
            tf = "monthly"
        elif tf in {"yearly", "1y", "y"}:
            sub = indicators.resample("YE").last().dropna(subset=["Close"])
            tf = "yearly"
        else:
            sub = indicators.tail(504)
            tf = "daily"
        safe = sub.astype(object).where(pd.notna(sub), None)
        return _clean_json({
            "ticker": ticker,
            "timeframe": tf,
            "dates": [date.strftime("%Y-%m-%d") for date in sub.index],
            "close": safe["Close"].tolist(),
            "sma_30w": safe["sma_30w"].tolist(),
            "supertrend": safe["supertrend"].tolist(),
            "sma_50": safe["sma_50"].tolist(),
            "sma_200": safe["sma_200"].tolist(),
            "high_52w": safe["high_52w"].tolist(),
            "atr_14": safe["ATR14"].tolist(),
        })
    except HTTPException:
        raise
    except Exception as error:
        raise HTTPException(status_code=500, detail=str(error)) from error


_CACHED_BACKTEST: Optional[Dict[str, Any]] = None
_CACHED_SWEEPS: Optional[Dict[str, Any]] = None


def _parameters(cfg: StrategyConfig) -> Dict[str, Any]:
    return {
        "strategy": cfg.strategy.name,
        "strategy_version": cfg.strategy.version,
        "weights": cfg.ranking.weights.model_dump(),
        "score_method": "cross-sectional z-score of returns / 126-session annualized volatility",
        "risk_per_trade_pct": cfg.portfolio.risk_per_trade_pct,
        "max_weight_per_etf_pct": cfg.portfolio.max_weight_per_etf_pct,
        "exit_rank": cfg.exits.rank_exit.exit_if_rank_worse_than,
        "supertrend": f"ATR{cfg.exits.supertrend.atr_period} x {cfg.exits.supertrend.multiplier:g}",
        "weekly_trend_exit": "weekly close below SMA30W",
        "cash_symbol": cfg.data.cash_symbol,
        "settlement_buffer_pct": cfg.portfolio.settlement_buffer_pct,
        "benchmark_return_type": cfg.data.benchmark_return_type,
        "start_date": cfg.backtest.start,
    }


@app.get("/api/backtest")
def api_backtest(force: bool = False) -> Dict[str, Any]:
    """Run/load the baseline rotation backtest and benchmark comparison."""
    global _CACHED_BACKTEST
    if _CACHED_BACKTEST is not None and not force:
        return _CACHED_BACKTEST
    try:
        cfg = load_config("config/strategy_v1.yaml")
        output = _run_backtest(cfg)
        run_id = "baseline_rotation_run"
        save_backtest_run(
            name="NSE ETF Momentum Rotation 1.0",
            parameters=_parameters(cfg),
            metrics=output["metrics"],
            equity_curve=output["equity_curve"],
            trades=output["trades"],
            run_id=run_id,
        )
        _CACHED_BACKTEST = {
            "run_id": run_id,
            "strategy_version": cfg.strategy.version,
            "benchmark_return_type": cfg.data.benchmark_return_type,
            "metrics": output["metrics"],
            "equity_curve": output["equity_curve"],
            "trades": output["trades"],
        }
        return _CACHED_BACKTEST
    except Exception as error:
        raise HTTPException(status_code=500, detail=str(error)) from error


@app.post("/api/backtest/custom")
def api_custom_backtest(payload: CustomBacktestPayload) -> Dict[str, Any]:
    """Run a custom-weight/rank-exit variant without changing the fixed v1.0 mechanics."""
    try:
        cfg = load_config("config/strategy_v1.yaml")
        cfg.ranking.weights = RankingWeights(m1=payload.w1, m3=payload.w3, m6=payload.w6, m12=payload.w12)
        cfg.exits.rank_exit.exit_if_rank_worse_than = int(payload.exit_rank)
        if payload.start_date:
            cfg.backtest.start = payload.start_date
        output = _run_backtest(cfg)
        name = payload.name.strip() if payload.name and payload.name.strip() else "Custom Rotation"
        run_id = save_backtest_run(
            name=name,
            parameters=_parameters(cfg),
            metrics=output["metrics"],
            equity_curve=output["equity_curve"],
            trades=output["trades"],
        )
        return {
            "run_id": run_id,
            "strategy_version": cfg.strategy.version,
            "benchmark_return_type": cfg.data.benchmark_return_type,
            "name": name,
            "metrics": output["metrics"],
            "equity_curve": output["equity_curve"],
            "trades": output["trades"],
        }
    except Exception as error:
        raise HTTPException(status_code=500, detail=str(error)) from error


@app.get("/api/logs")
def api_list_logs() -> Dict[str, Any]:
    try:
        runs = list_backtest_runs()
        return {"runs": runs, "total": len(runs)}
    except Exception as error:
        raise HTTPException(status_code=500, detail=str(error)) from error


@app.get("/api/logs/{run_id}")
def api_get_log(run_id: str) -> Dict[str, Any]:
    data = get_backtest_run(run_id)
    if not data:
        raise HTTPException(status_code=404, detail=f"Log not found: {run_id}")
    return data


@app.delete("/api/logs/{run_id}")
def api_delete_log(run_id: str) -> Dict[str, Any]:
    deleted = delete_backtest_run(run_id)
    if run_id == "baseline_rotation_run":
        global _CACHED_BACKTEST
        _CACHED_BACKTEST = None
    return {"deleted": deleted, "run_id": run_id}


@app.delete("/api/logs")
def api_delete_all_logs() -> Dict[str, Any]:
    deleted = delete_backtest_run("all")
    global _CACHED_BACKTEST
    _CACHED_BACKTEST = None
    return {"deleted": deleted}


@app.get("/api/sweeps")
def api_sweeps(force: bool = False) -> Dict[str, Any]:
    """Return robustness experiments under the current rotation rules."""
    global _CACHED_SWEEPS
    if _CACHED_SWEEPS is not None and not force:
        return _CACHED_SWEEPS
    try:
        df = run_all_sweeps()
        result = _clean_json(df.to_dict(orient="records"))
        _CACHED_SWEEPS = {"results": result, "total": len(result)}
        return _CACHED_SWEEPS
    except Exception as error:
        raise HTTPException(status_code=500, detail=str(error)) from error


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="NSE ETF Momentum Rotation API server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    uvicorn.run(app, host=args.host, port=args.port, reload=False)
