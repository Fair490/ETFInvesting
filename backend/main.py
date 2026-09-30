"""
Backend REST API for ETF Momentum Scanner + Backtester.
Entrypoint for uvicorn:
    uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload --reload-dir backend
"""

import argparse
from datetime import datetime
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
import numpy as np
import pandas as pd
import uvicorn

from .backtest import BacktestEngine
from .config import StrategyConfig, load_config, resolve_path
from .data import CacheManager, align_universe, download_ticker
from .metrics import compute_full_metrics
from .portfolio import compute_target_weights, run_monthly_rebalance_selection
from .ranking import rank_universe_on_date
from .scanner import load_universe, run_scanner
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
def api_history(ticker: str) -> Dict[str, Any]:
    """Returns price history and indicators for a given ETF."""
    try:
        cfg = load_config("config/strategy_v1.yaml")
        cache_mgr = CacheManager()
        df = download_ticker(ticker, start=cfg.data.start_date, cache_mgr=cache_mgr)
        if df.empty:
            raise HTTPException(status_code=404, detail=f"No data for {ticker}")

        from .indicators import compute_all_indicators
        ind = compute_all_indicators(df)
        sub = ind.tail(252).copy().replace({np.nan: None})

        return {
            "ticker": ticker,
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

        engine = BacktestEngine(cfg, universe_df, aligned_dfs, bench_df)
        results = engine.run()

        bench_sub = bench_df.loc[results["equity_df"].index]["Close"]
        bench_equity = (bench_sub / bench_sub.iloc[0]) * cfg.backtest.initial_capital

        metrics = compute_full_metrics(
            equity_df=results["equity_df"],
            trades_df=results["trades_df"],
            benchmark_equity=bench_equity,
            starting_capital=cfg.backtest.initial_capital
        )

        eq_records = results["equity_df"].reset_index()
        eq_records["date"] = eq_records["date"].dt.strftime("%Y-%m-%d")
        eq_records["bench_equity"] = bench_equity.values
        eq_records = eq_records.replace({np.nan: None})

        trades_recs = results["trades_df"].copy()
        if not trades_recs.empty:
            trades_recs["entry_date"] = trades_recs["entry_date"].dt.strftime("%Y-%m-%d")
            trades_recs["exit_date"] = trades_recs["exit_date"].dt.strftime("%Y-%m-%d")
            trades_recs = trades_recs.replace({np.nan: None})

        clean_metrics = _clean_json_floats(metrics)
        clean_trades = _clean_json_floats(trades_recs.to_dict(orient="records") if not trades_recs.empty else [])
        clean_equity = _clean_json_floats(eq_records[["date", "equity", "cash", "positions_val", "bench_equity"]].to_dict(orient="records"))

        response_payload = {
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
