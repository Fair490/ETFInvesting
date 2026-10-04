"""
Backend REST API for ETF Momentum Scanner + Backtester.
Entrypoint for uvicorn:
    uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload --reload-dir backend
"""

import argparse
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

import numpy as np
import pandas as pd
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel, Field, model_validator

from .backtest import BacktestEngine
from .config import load_config, resolve_path
from .data import CacheManager, align_universe, download_regime_benchmarks, download_ticker
from .logs import delete_backtest_run, get_backtest_run, list_backtest_runs, save_backtest_run
from .metrics import compute_full_metrics
from .scanner import run_scanner
from .sweep import run_all_sweeps

app = FastAPI(
    title="ETF Momentum Scanner & Backtester Backend API",
    version="1.0.0",
    description="REST API for Indian ETF Momentum Trading System"
)

# Enable CORS for local dev servers (Vite at 5173, etc.) and Arena preview
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class CustomBacktestPayload(BaseModel):
    name: Optional[str] = "Custom Strategy"
    w1: float = 0.10
    w3: float = 0.40
    w6: float = 0.30
    w12: float = 0.20
    skip_recent_days: int = 0
    volatility_adjust: bool = True
    initial_stop_pct: float = 0.15
    trailing_stop_pct: float = 0.20
    exit_rank: int = 6
    exit_rank_override_enabled: Optional[bool] = None
    exempt_themes: List[Literal["gold", "silver"]] = Field(default_factory=list)
    supertrend_exit_enabled: bool = False
    supertrend_atr_period: int = Field(default=14, ge=1)
    supertrend_factor: float = Field(default=3.0, gt=0.0)
    legacy_percent_stops: bool = True
    legacy_weekly_sma150_break: bool = True
    weight_cap_enabled: bool = False
    weight_cap_max_weight_pct: float = Field(default=25.0, gt=0.0, le=100.0)
    weight_cap_trim_to_pct: float = Field(default=16.0, gt=0.0, lt=100.0)
    weight_cap_check_frequency: Literal["daily"] = "daily"
    start_date: Optional[str] = None

    @model_validator(mode="after")
    def validate_weight_cap(self) -> "CustomBacktestPayload":
        if self.weight_cap_trim_to_pct >= self.weight_cap_max_weight_pct:
            raise ValueError("weight_cap_trim_to_pct must be below weight_cap_max_weight_pct")
        return self


@app.get("/favicon.ico")
def favicon():
    return Response(status_code=204)


@app.get("/api/health")
def api_health() -> Dict[str, Any]:
    """Health check endpoint to verify backend status."""
    return {
        "status": "healthy",
        "service": "etf-momentum-backend",
        "timestamp": datetime.utcnow().isoformat() + "Z"
    }


@app.get("/api/scan")
def api_scan() -> Dict[str, Any]:
    """Runs scanner on latest data and returns rankings, regime, and action sheet."""
    try:
        cfg_path = str(resolve_path("config/strategy_v1.yaml"))
        res = run_scanner(config_path=cfg_path)
        ranked_df = res["ranked_df"].copy()

        # Replace NaN with None for valid JSON serialization
        ranked_df = ranked_df.replace({np.nan: None})
        records = ranked_df.to_dict(orient="records")

        # Qualified and Elite counts
        qualified_count = sum(1 for r in records if r.get("qualified") and r.get("eligible"))
        ranked_count = sum(1 for r in records if r.get("rank") is not None)

        return {
            "date": str(res["date"].date()),
            "regime_ok": bool(res["regime_ok"]),
            "regime_by_ticker": res.get("regime_by_ticker", {}),
            "total_universe": len(records),
            "ranked_count": ranked_count,
            "qualified_count": qualified_count,
            "rankings": records,
            "buy_candidates": [c.get("ticker") for c in res.get("buy_candidates", [])],
            "sell_orders": res.get("sell_orders", [])
        }
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/history/{ticker}")
def api_history(ticker: str, timeframe: str = "daily") -> Dict[str, Any]:
    """Returns price history and indicators for a given ETF with timeframe options: daily, weekly, monthly, yearly."""
    try:
        cfg = load_config("config/strategy_v1.yaml")
        cache_mgr = CacheManager()
        df = download_ticker(ticker, start=cfg.data.start_date, cache_mgr=cache_mgr)
        if df.empty:
            raise HTTPException(status_code=404, detail=f"No data for {ticker}")

        from .indicators import compute_all_indicators
        ind = compute_all_indicators(df)

        tf = timeframe.lower().strip()
        if tf in ("weekly", "1w", "w"):
            sub = ind.resample("W-FRI").last().dropna(subset=["Close"]).tail(156).copy().replace({np.nan: None})
        elif tf in ("monthly", "1m", "m"):
            freq = "ME" if hasattr(pd, "Period") else "M"
            try:
                sub = ind.resample(freq).last().dropna(subset=["Close"]).tail(60).copy().replace({np.nan: None})
            except Exception:
                sub = ind.resample("M").last().dropna(subset=["Close"]).tail(60).copy().replace({np.nan: None})
        elif tf in ("yearly", "1y", "y"):
            freq = "YE" if hasattr(pd, "Period") else "Y"
            try:
                sub = ind.resample(freq).last().dropna(subset=["Close"]).copy().replace({np.nan: None})
            except Exception:
                sub = ind.resample("Y").last().dropna(subset=["Close"]).copy().replace({np.nan: None})
        else:
            tf = "daily"
            sub = ind.tail(252).copy().replace({np.nan: None})

        return {
            "ticker": ticker,
            "timeframe": tf,
            "dates": [d.strftime("%Y-%m-%d") for d in sub.index],
            "close": sub["Close"].tolist(),
            "sma_150": sub["sma_150"].tolist(),
            "sma_200": sub["sma_200"].tolist(),
            "high_52w": sub["high_52w"].tolist(),
            "atr_14": sub["ATR14"].tolist()
        }
    except HTTPException:
        raise
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


_CACHED_BACKTEST: Optional[Dict[str, Any]] = None
_CACHED_SWEEPS: Optional[Dict[str, Any]] = None


def _clean_json_floats(obj: Any) -> Any:
    """Recursively converts NaN and Infinity floats to None for valid JSON serialization."""
    if isinstance(obj, float):
        if np.isnan(obj) or np.isinf(obj):
            return None
        return obj
    elif isinstance(obj, dict):
        return {k: _clean_json_floats(v) for k, v in obj.items()}
    elif isinstance(obj, (list, tuple)):
        return [_clean_json_floats(v) for v in obj]
    return obj


@app.get("/api/backtest")
def api_backtest(force: bool = False) -> Dict[str, Any]:
    """Runs a backtest simulation and returns equity curve, trades, and summary metrics."""
    global _CACHED_BACKTEST
    if _CACHED_BACKTEST is not None and not force:
        return _CACHED_BACKTEST

    try:
        cfg = load_config("config/strategy_v1.yaml")
        universe_df = pd.read_csv(cfg.universe.file)
        cache_mgr = CacheManager()

        bench_df = download_ticker(cfg.data.benchmark, start=cfg.data.start_date, cache_mgr=cache_mgr)
        etf_dfs = {t: download_ticker(t, start=cfg.data.start_date, cache_mgr=cache_mgr) for t in universe_df["ticker"]}
        aligned_dfs = align_universe(etf_dfs, bench_df, max_ffill=3)
        regime_dfs = download_regime_benchmarks(
            universe_df,
            cfg.regime,
            start=cfg.data.start_date,
            cache_mgr=cache_mgr,
            existing_frames={cfg.data.benchmark: bench_df},
        )

        engine = BacktestEngine(cfg, universe_df, aligned_dfs, bench_df, regime_dfs=regime_dfs)
        results = engine.run()

        bench_sub = bench_df.loc[results["equity_df"].index]["Close"]
        bench_equity = (bench_sub / bench_sub.iloc[0]) * cfg.backtest.initial_capital

        metrics = compute_full_metrics(
            equity_df=results["equity_df"],
            trades_df=results["trades_df"],
            benchmark_equity=bench_equity,
            starting_capital=cfg.backtest.initial_capital,
            positions_df=results["positions_df"],
        )

        eq_records = results["equity_df"].reset_index()
        eq_records["date"] = eq_records["date"].dt.strftime("%Y-%m-%d")
        eq_records["bench_equity"] = bench_equity.values
        eq_records = eq_records.replace({np.nan: None})

        trades_recs = results["trades_df"].copy()
        if not trades_recs.empty:
            trades_recs["entry_date"] = trades_recs["entry_date"].dt.strftime("%Y-%m-%d")
            if "signal_date" in trades_recs.columns:
                trades_recs["signal_date"] = trades_recs["signal_date"].dt.strftime("%Y-%m-%d")
            trades_recs["exit_date"] = trades_recs["exit_date"].dt.strftime("%Y-%m-%d")
            trades_recs = trades_recs.replace({np.nan: None})

        clean_metrics = _clean_json_floats(metrics)
        clean_trades = _clean_json_floats(trades_recs.to_dict(orient="records") if not trades_recs.empty else [])
        clean_equity = _clean_json_floats(eq_records[["date", "equity", "cash", "positions_val", "bench_equity"]].to_dict(orient="records"))

        # Save baseline to logs
        baseline_id = "baseline_v1_run"
        w_dict = {
            "m1": cfg.ranking.weights.m1 if hasattr(cfg.ranking.weights, "m1") else cfg.ranking.weights["m1"],
            "m3": cfg.ranking.weights.m3 if hasattr(cfg.ranking.weights, "m3") else cfg.ranking.weights["m3"],
            "m6": cfg.ranking.weights.m6 if hasattr(cfg.ranking.weights, "m6") else cfg.ranking.weights["m6"],
            "m12": cfg.ranking.weights.m12 if hasattr(cfg.ranking.weights, "m12") else cfg.ranking.weights["m12"],
        }
        if not get_backtest_run(baseline_id):
            save_backtest_run(
                name="Baseline Strategy (Build Spec v1)",
                parameters={
                    "weights": w_dict,
                    "skip_recent_days": cfg.ranking.skip_recent_days,
                    "volatility_adjust": cfg.ranking.volatility_adjust,
                    "initial_stop": f"{int(cfg.exits.initial_stop.percent * 100)}% Hard Stop",
                    "trailing_stop": f"{int(cfg.exits.trailing_stop.percent * 100)}% Trailing Stop",
                    "exit_rank": cfg.exits.rank_exit.exit_rank,
                    "exit_rank_override_enabled": cfg.exits.rank_exit.exit_rank_override_enabled,
                    "exempt_themes": cfg.exits.rank_exit.exempt_themes,
                    "supertrend_exit": {
                        "enabled": cfg.exits.supertrend_exit.enabled,
                        "atr_period": cfg.exits.supertrend_exit.atr_period,
                        "factor": cfg.exits.supertrend_exit.factor,
                    },
                    "legacy_percent_stops": cfg.exits.legacy_percent_stops,
                    "legacy_weekly_sma150_break": cfg.exits.legacy_weekly_sma150_break,
                    "weight_cap": {
                        "enabled": cfg.weight_cap.enabled,
                        "max_weight_pct": cfg.weight_cap.max_weight_pct,
                        "trim_to_pct": cfg.weight_cap.trim_to_pct,
                        "check_frequency": cfg.weight_cap.check_frequency,
                    },
                    "start_date": cfg.backtest.start
                },
                metrics=clean_metrics,
                equity_curve=clean_equity,
                trades=clean_trades,
                run_id=baseline_id
            )

        response_payload = {
            "run_id": baseline_id,
            "metrics": clean_metrics,
            "equity_curve": clean_equity,
            "trades": clean_trades
        }
        _CACHED_BACKTEST = response_payload
        return response_payload
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/backtest/custom")
def api_custom_backtest(payload: CustomBacktestPayload) -> Dict[str, Any]:
    """Runs a backtest simulation with custom user-defined weightages and exit parameters, saving to logs."""
    try:
        from .config import RankingWeights, WeightCapConfig
        cfg = load_config("config/strategy_v1.yaml")
        cfg.ranking.weights = RankingWeights(
            m1=float(payload.w1),
            m3=float(payload.w3),
            m6=float(payload.w6),
            m12=float(payload.w12)
        )
        cfg.ranking.skip_recent_days = int(payload.skip_recent_days)
        cfg.ranking.volatility_adjust = bool(payload.volatility_adjust)
        cfg.weight_cap = WeightCapConfig(
            enabled=bool(payload.weight_cap_enabled),
            max_weight_pct=float(payload.weight_cap_max_weight_pct),
            trim_to_pct=float(payload.weight_cap_trim_to_pct),
            check_frequency=payload.weight_cap_check_frequency,
        )
        cfg.exits.initial_stop.mode = "percent"
        cfg.exits.initial_stop.percent = float(payload.initial_stop_pct)
        cfg.exits.trailing_stop.mode = "percent"
        cfg.exits.trailing_stop.percent = float(payload.trailing_stop_pct)
        cfg.exits.rank_exit.exit_rank = int(payload.exit_rank)
        cfg.exits.rank_exit.exit_rank_override_enabled = (
            bool(payload.exit_rank_override_enabled)
            if payload.exit_rank_override_enabled is not None
            else int(payload.exit_rank) != 6
        )
        cfg.exits.rank_exit.exempt_themes = list(payload.exempt_themes)
        cfg.exits.supertrend_exit.enabled = bool(payload.supertrend_exit_enabled)
        cfg.exits.supertrend_exit.atr_period = int(payload.supertrend_atr_period)
        cfg.exits.supertrend_exit.factor = float(payload.supertrend_factor)
        cfg.exits.legacy_percent_stops = bool(payload.legacy_percent_stops)
        cfg.exits.legacy_weekly_sma150_break = bool(payload.legacy_weekly_sma150_break)
        cfg.exits.weekly_trend_break.enabled = bool(payload.legacy_weekly_sma150_break)
        if payload.start_date:
            cfg.backtest.start = payload.start_date

        universe_df = pd.read_csv(cfg.universe.file)
        cache_mgr = CacheManager()

        bench_df = download_ticker(cfg.data.benchmark, start=cfg.data.start_date, cache_mgr=cache_mgr)
        etf_dfs = {t: download_ticker(t, start=cfg.data.start_date, cache_mgr=cache_mgr) for t in universe_df["ticker"]}
        aligned_dfs = align_universe(etf_dfs, bench_df, max_ffill=3)
        regime_dfs = download_regime_benchmarks(
            universe_df,
            cfg.regime,
            start=cfg.data.start_date,
            cache_mgr=cache_mgr,
            existing_frames={cfg.data.benchmark: bench_df},
        )

        engine = BacktestEngine(cfg, universe_df, aligned_dfs, bench_df, regime_dfs=regime_dfs)
        results = engine.run()

        bench_sub = bench_df.loc[results["equity_df"].index]["Close"]
        bench_equity = (bench_sub / bench_sub.iloc[0]) * cfg.backtest.initial_capital

        metrics = compute_full_metrics(
            equity_df=results["equity_df"],
            trades_df=results["trades_df"],
            benchmark_equity=bench_equity,
            starting_capital=cfg.backtest.initial_capital,
            positions_df=results["positions_df"],
        )

        eq_records = results["equity_df"].reset_index()
        eq_records["date"] = eq_records["date"].dt.strftime("%Y-%m-%d")
        eq_records["bench_equity"] = bench_equity.values
        eq_records = eq_records.replace({np.nan: None})

        trades_recs = results["trades_df"].copy()
        if not trades_recs.empty:
            trades_recs["entry_date"] = trades_recs["entry_date"].dt.strftime("%Y-%m-%d")
            if "signal_date" in trades_recs.columns:
                trades_recs["signal_date"] = trades_recs["signal_date"].dt.strftime("%Y-%m-%d")
            trades_recs["exit_date"] = trades_recs["exit_date"].dt.strftime("%Y-%m-%d")
            trades_recs = trades_recs.replace({np.nan: None})

        clean_metrics = _clean_json_floats(metrics)
        clean_trades = _clean_json_floats(trades_recs.to_dict(orient="records") if not trades_recs.empty else [])
        clean_equity = _clean_json_floats(eq_records[["date", "equity", "cash", "positions_val", "bench_equity"]].to_dict(orient="records"))

        run_name = payload.name.strip() if payload.name and payload.name.strip() else f"Weights ({payload.w1*100:.0f}/{payload.w3*100:.0f}/{payload.w6*100:.0f}/{payload.w12*100:.0f})"

        run_id = save_backtest_run(
            name=run_name,
            parameters={
                "weights": cfg.ranking.weights,
                "skip_recent_days": cfg.ranking.skip_recent_days,
                "volatility_adjust": cfg.ranking.volatility_adjust,
                "initial_stop": f"{int(cfg.exits.initial_stop.percent * 100)}% Hard Stop",
                "trailing_stop": f"{int(cfg.exits.trailing_stop.percent * 100)}% Trailing Stop",
                "exit_rank": cfg.exits.rank_exit.exit_rank,
                "exit_rank_override_enabled": cfg.exits.rank_exit.exit_rank_override_enabled,
                "exempt_themes": cfg.exits.rank_exit.exempt_themes,
                "supertrend_exit": {
                    "enabled": cfg.exits.supertrend_exit.enabled,
                    "atr_period": cfg.exits.supertrend_exit.atr_period,
                    "factor": cfg.exits.supertrend_exit.factor,
                },
                "legacy_percent_stops": cfg.exits.legacy_percent_stops,
                "legacy_weekly_sma150_break": cfg.exits.legacy_weekly_sma150_break,
                "weight_cap": {
                    "enabled": cfg.weight_cap.enabled,
                    "max_weight_pct": cfg.weight_cap.max_weight_pct,
                    "trim_to_pct": cfg.weight_cap.trim_to_pct,
                    "check_frequency": cfg.weight_cap.check_frequency,
                },
                "start_date": cfg.backtest.start
            },
            metrics=clean_metrics,
            equity_curve=clean_equity,
            trades=clean_trades
        )

        return {
            "run_id": run_id,
            "name": run_name,
            "metrics": clean_metrics,
            "equity_curve": clean_equity,
            "trades": clean_trades
        }
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/logs")
def api_list_logs() -> Dict[str, Any]:
    """Returns a list of all saved backtest run logs."""
    try:
        runs = list_backtest_runs()
        return {"runs": runs, "total": len(runs)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/logs/{run_id}")
def api_get_log(run_id: str) -> Dict[str, Any]:
    """Returns complete backtest run data (metrics, equity curve, trades) for a given run_id."""
    data = get_backtest_run(run_id)
    if not data:
        raise HTTPException(status_code=404, detail=f"Log not found: {run_id}")
    return data


@app.delete("/api/logs/{run_id}")
def api_delete_log(run_id: str) -> Dict[str, Any]:
    """Deletes a backtest run log (or all if run_id == 'all')."""
    success = delete_backtest_run(run_id)
    if not success and run_id != "all":
        raise HTTPException(status_code=404, detail=f"Log not found or could not be deleted: {run_id}")
    return {"status": "success", "deleted": run_id}


@app.get("/api/sweeps")
def api_sweeps(force: bool = False) -> Dict[str, Any]:
    """Runs parameter sweeps and returns comparison results."""
    global _CACHED_SWEEPS
    if _CACHED_SWEEPS is not None and not force:
        return _CACHED_SWEEPS

    try:
        df_sweeps = run_all_sweeps()
        df_clean = df_sweeps.replace({np.nan: None})
        clean_results = _clean_json_floats(df_clean.to_dict(orient="records"))
        payload = {"results": clean_results}
        _CACHED_SWEEPS = payload
        return payload
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


# Mount built frontend if available, else serve informative API root
dist_path = resolve_path("frontend/dist")
if dist_path.exists() and (dist_path / "index.html").exists():
    from fastapi.staticfiles import StaticFiles
    app.mount("/", StaticFiles(directory=str(dist_path), html=True), name="frontend")
else:
    @app.get("/")
    def root():
        return {
            "service": "ETF Momentum Trading System - Backend API",
            "status": "online",
            "version": "1.0.0",
            "docs": "/docs",
            "frontend": "http://localhost:5173",
            "endpoints": {
                "health": "/api/health",
                "scan": "/api/scan",
                "history": "/api/history/{ticker}",
                "backtest": "/api/backtest",
                "sweeps": "/api/sweeps"
            }
        }


def main():
    parser = argparse.ArgumentParser(description="Launch ETF Momentum Backend API")
    parser.add_argument("--host", default="127.0.0.1", help="Host address to bind")
    parser.add_argument("--port", type=int, default=8000, help="Port to listen on")
    parser.add_argument("--reload", action="store_true", help="Enable reload")
    args = parser.parse_args()

    print(f"Starting ETF Momentum Backend API at http://{args.host}:{args.port}")
    uvicorn.run("backend.main:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()
