"""
Persistence and management of backtest run logs in output/backtests/
"""

import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import resolve_path

LOGS_DIR = resolve_path("output/backtests")


def init_logs_dir() -> Path:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    return LOGS_DIR


def _json_default(obj: Any) -> Any:
    if hasattr(obj, "__dict__"):
        return obj.__dict__
    if hasattr(obj, "to_dict"):
        return obj.to_dict()
    return str(obj)


def save_backtest_run(
    name: str,
    parameters: Dict[str, Any],
    metrics: Dict[str, Any],
    equity_curve: List[Dict[str, Any]],
    trades: Optional[List[Dict[str, Any]]] = None,
    run_id: Optional[str] = None
) -> str:
    """Saves a backtest run to output/backtests/<timestamp>_<run_id>.json."""
    init_logs_dir()
    now = datetime.now()
    if not run_id:
        run_id = f"run_{now.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"

    record = {
        "run_id": run_id,
        "name": name,
        "timestamp": now.strftime("%Y-%m-%d %H:%M:%S"),
        "parameters": parameters,
        "metrics": metrics,
        "trades_count": len(trades) if trades else 0,
        "exit_event_count": metrics.get("exit_event_count", len(trades) if trades else 0),
        "round_trip_trades": metrics.get("round_trip_trades", metrics.get("trade_metrics", {}).get("round_trip_trades", len(trades) if trades else 0)),
        "equity_curve": equity_curve,
        "trades": trades or []
    }

    file_path = LOGS_DIR / f"{run_id}.json"
    with open(file_path, "w", encoding="utf-8") as f:
        json.dump(record, f, indent=2, default=_json_default)

    return run_id


def list_backtest_runs() -> List[Dict[str, Any]]:
    """Returns a list of all saved runs with summary metadata and metrics (excluding full curve for efficiency)."""
    init_logs_dir()
    runs = []
    for f in sorted(LOGS_DIR.glob("*.json"), reverse=True):
        try:
            with open(f, "r", encoding="utf-8") as fp:
                data = json.load(fp)
                runs.append({
                    "run_id": data.get("run_id", f.stem),
                    "name": data.get("name", "Unnamed Run"),
                    "timestamp": data.get("timestamp", ""),
                    "parameters": data.get("parameters", {}),
                    "metrics": data.get("metrics", {}),
                    "trades_count": data.get("trades_count", len(data.get("trades", []))),
                    "exit_event_count": data.get("exit_event_count", len(data.get("trades", []))),
                    "round_trip_trades": data.get("round_trip_trades", data.get("metrics", {}).get("round_trip_trades", data.get("trades_count", len(data.get("trades", []))))),
                    "data_points": len(data.get("equity_curve", []))
                })
        except Exception:
            continue

    # Sort newest first
    runs.sort(key=lambda r: r.get("timestamp", ""), reverse=True)
    return runs


def get_backtest_run(run_id: str) -> Optional[Dict[str, Any]]:
    """Loads complete backtest run data including equity curve and trades."""
    init_logs_dir()
    file_path = LOGS_DIR / f"{run_id}.json"
    if not file_path.exists():
        return None
    try:
        with open(file_path, "r", encoding="utf-8") as fp:
            return json.load(fp)
    except Exception:
        return None


def delete_backtest_run(run_id: str) -> bool:
    """Deletes a backtest log file, or all if run_id == 'all'."""
    init_logs_dir()
    if run_id == "all":
        for f in LOGS_DIR.glob("*.json"):
            try:
                f.unlink()
            except Exception:
                pass
        return True

    file_path = LOGS_DIR / f"{run_id}.json"
    if file_path.exists():
        try:
            file_path.unlink()
            return True
        except Exception:
            return False
    return False
