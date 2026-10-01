"""
Data layer: download, incremental cache, validation, and alignment.
"""

import logging
from pathlib import Path
import threading
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import duckdb
import pandas as pd
import yfinance as yf

from .config import resolve_path

logger = logging.getLogger("etf_momentum.data")

_YFINANCE_AVAILABLE: Optional[bool] = None
_DB_LOCK = threading.Lock()
_MEM_CACHE: Dict[str, pd.DataFrame] = {}


class CacheManager:
    """Manages local caching in DuckDB with in-memory caching and thread locking."""

    def __init__(self, db_path: str = "data/cache.duckdb"):
        self.db_path = resolve_path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _init_db(self) -> None:
        with _DB_LOCK:
            try:
                with duckdb.connect(str(self.db_path)) as con:
                    con.execute("""
                        CREATE TABLE IF NOT EXISTS metadata (
                            ticker VARCHAR PRIMARY KEY,
                            last_updated TIMESTAMP,
                            row_count INTEGER,
                            min_date DATE,
                            max_date DATE,
                            status VARCHAR
                        )
                    """)
                    con.execute("""
                        CREATE TABLE IF NOT EXISTS ohlcv (
                            ticker VARCHAR,
                            date DATE,
                            open DOUBLE,
                            high DOUBLE,
                            low DOUBLE,
                            close DOUBLE,
                            volume DOUBLE,
                            PRIMARY KEY (ticker, date)
                        )
                    """)
            except Exception as e:
                logger.warning(f"DuckDB init warning: {e}")

    def get_latest_date(self, ticker: str) -> Optional[datetime.date]:
        if ticker in _MEM_CACHE and not _MEM_CACHE[ticker].empty:
            return _MEM_CACHE[ticker].index.max().date()

        with _DB_LOCK:
            try:
                with duckdb.connect(str(self.db_path)) as con:
                    res = con.execute("SELECT max_date FROM metadata WHERE ticker = ?", [ticker]).fetchone()
                    if res and res[0]:
                        return pd.to_datetime(res[0]).date()
            except Exception as e:
                logger.warning(f"Error querying latest date for {ticker}: {e}")
        return None

    def load_ticker(self, ticker: str) -> pd.DataFrame:
        if ticker in _MEM_CACHE and not _MEM_CACHE[ticker].empty:
            return _MEM_CACHE[ticker].copy()

        with _DB_LOCK:
            try:
                with duckdb.connect(str(self.db_path)) as con:
                    df = con.execute("""
                        SELECT date, open, high, low, close, volume
                        FROM ohlcv
                        WHERE ticker = ?
                        ORDER BY date ASC
                    """, [ticker]).fetchdf()
            except Exception as e:
                logger.warning(f"Error loading ticker {ticker} from DuckDB: {e}")
                df = pd.DataFrame()

        if df.empty:
            return pd.DataFrame(columns=["Open", "High", "Low", "Close", "Volume"])

        df["date"] = pd.to_datetime(df["date"]).dt.tz_localize(None)
        df.set_index("date", inplace=True)
        df.rename(columns={"open": "Open", "high": "High", "low": "Low", "close": "Close", "volume": "Volume"}, inplace=True)
        _MEM_CACHE[ticker] = df.copy()
        return df

    def save_ticker(self, ticker: str, df: pd.DataFrame, status: str = "ok") -> None:
        if df.empty:
            return

        clean = df.copy()
        if not isinstance(clean.index, pd.DatetimeIndex):
            clean.index = pd.to_datetime(clean.index)
        clean.index = clean.index.tz_localize(None)

        _MEM_CACHE[ticker] = clean.copy()

        records = []
        for dt, row in clean.iterrows():
            d = dt.date() if hasattr(dt, "date") else pd.to_datetime(dt).date()
            o = float(row.get("Open", row.get("Close", 0.0)))
            h = float(row.get("High", row.get("Close", 0.0)))
            lo = float(row.get("Low", row.get("Close", 0.0)))
            c = float(row.get("Close", 0.0))
            v = float(row.get("Volume", 0.0))
            records.append((ticker, d, o, h, lo, c, v))

        recs_df = pd.DataFrame(records, columns=["ticker", "date", "open", "high", "low", "close", "volume"])

        with _DB_LOCK:
            try:
                with duckdb.connect(str(self.db_path)) as con:
                    con.register("new_records", recs_df)
                    con.execute("""
                        INSERT OR REPLACE INTO ohlcv (ticker, date, open, high, low, close, volume)
                        SELECT ticker, date, open, high, low, close, volume FROM new_records
                    """)

                    min_d = recs_df["date"].min()
                    max_d = recs_df["date"].max()
                    total_count = con.execute("SELECT COUNT(*) FROM ohlcv WHERE ticker = ?", [ticker]).fetchone()[0]

                    con.execute("""
                        INSERT OR REPLACE INTO metadata (ticker, last_updated, row_count, min_date, max_date, status)
                        VALUES (?, CURRENT_TIMESTAMP, ?, ?, ?, ?)
                    """, [ticker, total_count, min_d, max_d, status])
            except Exception as e:
                logger.warning(f"Error saving ticker {ticker} to DuckDB: {e}")


def _load_fallback(ticker: str) -> pd.DataFrame:
    """Loads fallback data from data/fallback if yfinance network call fails."""
    fb_bench = resolve_path("data/fallback/nifty500.csv")
    fb_etf = resolve_path("data/fallback/etf_prices.csv")

    clean_symbol = ticker.replace(".NS", "")

    if ticker in ["^CRSLDX", "^NSEI"] and fb_bench.exists():
        df = pd.read_csv(fb_bench)
        df["date"] = pd.to_datetime(df["date"]).dt.tz_localize(None)
        df.set_index("date", inplace=True)
        c = df["close"].astype(float)
        v = df["volume"].astype(float) if "volume" in df.columns else 1000000.0
        return pd.DataFrame({
            "Open": c.shift(1).fillna(c),
            "High": c * 1.002,
            "Low": c * 0.998,
            "Close": c,
            "Volume": v
        })

    if fb_etf.exists():
        df = pd.read_csv(fb_etf)
        sub = df[df["symbol"] == clean_symbol].copy()
        if not sub.empty:
            sub["date"] = pd.to_datetime(sub["date"]).dt.tz_localize(None)
            sub.set_index("date", inplace=True)
            c = sub["close"].astype(float)
            v = sub["volume"].astype(float) if "volume" in sub.columns else 100000.0
            return pd.DataFrame({
                "Open": c.shift(1).fillna(c),
                "High": c * 1.002,
                "Low": c * 0.998,
                "Close": c,
                "Volume": v
            })

    return pd.DataFrame(columns=["Open", "High", "Low", "Close", "Volume"])


def download_ticker(
    ticker: str,
    start: str = "2015-01-01",
    cache_mgr: Optional[CacheManager] = None,
    max_retries: int = 3,
    auto_adjust: bool = True,
    offline: bool = False
) -> pd.DataFrame:
    """
    Downloads OHLCV data using yfinance with backoff retry and incremental cache.
    Falls back gracefully if network is unreachable or offline=True.
    """
    global _YFINANCE_AVAILABLE

    if cache_mgr is None:
        cache_mgr = CacheManager()

    cached = cache_mgr.load_ticker(ticker)

    if offline or _YFINANCE_AVAILABLE is False:
        if not cached.empty:
            return cached
        fb = _load_fallback(ticker)
        if not fb.empty:
            cache_mgr.save_ticker(ticker, fb, status="fallback")
            return fb
        return pd.DataFrame(columns=["Open", "High", "Low", "Close", "Volume"])

    last_date = cache_mgr.get_latest_date(ticker)
    fetch_start = start
    if last_date:
        fetch_start = (pd.to_datetime(last_date) + pd.Timedelta(days=1)).strftime("%Y-%m-%d")

    # If already up-to-date within today
    today = datetime.now().date()
    if last_date and last_date >= today:
        return cached

    df_fetched = None
    for attempt in range(1, max_retries + 1):
        try:
            raw = yf.download(ticker, start=fetch_start, auto_adjust=auto_adjust, progress=False)
            if raw is not None and not raw.empty:
                if isinstance(raw.columns, pd.MultiIndex):
                    raw.columns = raw.columns.get_level_values(0)
                df_fetched = raw[["Open", "High", "Low", "Close", "Volume"]].copy()
                df_fetched.index = pd.to_datetime(df_fetched.index).tz_localize(None)
                _YFINANCE_AVAILABLE = True
                break
        except Exception as e:
            err_str = str(e).lower()
            if "ssl" in err_str or "connection" in err_str or "abort" in err_str:
                _YFINANCE_AVAILABLE = False
                logger.warning(f"Network error connecting to Yahoo Finance ({e}). Operating with local cache.")
                break
            logger.warning(f"Download attempt {attempt} failed for {ticker}: {e}")
            if attempt < max_retries:
                time.sleep(1)

    if df_fetched is None or df_fetched.empty:
        if not cached.empty:
            return cached
        fb = _load_fallback(ticker)
        if not fb.empty:
            cache_mgr.save_ticker(ticker, fb, status="fallback")
            return fb
        return pd.DataFrame(columns=["Open", "High", "Low", "Close", "Volume"])

    if not cached.empty:
        combined = pd.concat([cached, df_fetched])
        combined = combined[~combined.index.duplicated(keep="last")].sort_index()
    else:
        combined = df_fetched.sort_index()

    cache_mgr.save_ticker(ticker, combined, status="ok")
    return combined


def validate_series(
    ticker: str,
    df: pd.DataFrame,
    min_history_days: int = 260
) -> Tuple[Dict[str, Any], List[str]]:
    """
    Validates a price series and returns quality summary plus warnings.
    Checks:
    - fewer than 260 rows -> marked insufficient_history
    - gaps longer than 5 trading days
    - zero or NaN prices, zero-volume streaks (5+ days)
    - single-day moves above 25% (unadjusted split / bad tick)
    """
    warnings: List[str] = []
    summary: Dict[str, Any] = {
        "ticker": ticker,
        "row_count": len(df),
        "min_date": None,
        "max_date": None,
        "insufficient_history": False,
        "large_gaps": 0,
        "zero_nan_prices": 0,
        "zero_volume_streaks": 0,
        "large_moves_gt_25pct": 0,
    }

    if df.empty:
        warnings.append(f"{ticker}: completely empty series")
        summary["insufficient_history"] = True
        return summary, warnings

    summary["min_date"] = str(df.index.min().date())
    summary["max_date"] = str(df.index.max().date())

    if len(df) < min_history_days:
        summary["insufficient_history"] = True
        warnings.append(f"{ticker}: insufficient history ({len(df)} rows < {min_history_days})")

    # Check gaps
    dt_diff = pd.Series(df.index).diff().dt.days
    large_gaps = int((dt_diff > 7).sum())  # > 5 trading days ≈ > 7 calendar days
    if large_gaps > 0:
        summary["large_gaps"] = large_gaps
        warnings.append(f"{ticker}: {large_gaps} gap(s) longer than 5 trading days")

    # Zero or NaN prices
    c = df["Close"]
    zero_nan = int((c.isna() | (c <= 0)).sum())
    if zero_nan > 0:
        summary["zero_nan_prices"] = zero_nan
        warnings.append(f"{ticker}: {zero_nan} zero or NaN close prices")

    # Zero volume streaks (5+ consecutive days)
    vol = df["Volume"].fillna(0)
    is_zero_vol = (vol <= 0).astype(int)
    streaks = is_zero_vol.groupby((is_zero_vol != is_zero_vol.shift()).cumsum()).cumsum()
    zero_streaks = int((streaks >= 5).sum())
    if zero_streaks > 0:
        summary["zero_volume_streaks"] = zero_streaks
        warnings.append(f"{ticker}: zero-volume streaks detected")

    # Single-day moves > 25%
    returns = c.pct_change().abs()
    large_moves = int((returns > 0.25).sum())
    if large_moves > 0:
        summary["large_moves_gt_25pct"] = large_moves
        warnings.append(f"{ticker}: {large_moves} single-day move(s) > 25% (check split/tick)")

    return summary, warnings


def align_universe(
    dfs: Dict[str, pd.DataFrame],
    benchmark_series: pd.DataFrame,
    max_ffill: int = 3
) -> Dict[str, pd.DataFrame]:
    """
    Aligns all tickers on benchmark trading calendar.
    Forward fills prices at most `max_ffill` (default 3) days.
    Does NOT forward fill across long gaps.
    """
    bench_index = benchmark_series.index.sort_values().drop_duplicates()
    aligned: Dict[str, pd.DataFrame] = {}

    for ticker, df in dfs.items():
        if df.empty:
            aligned[ticker] = df
            continue

        reindexed = df.reindex(bench_index)
        # Preserve which benchmark sessions have an actual ETF close before
        # forward-filling for price alignment; synthetic fills do not add history.
        observed_close = df["Close"].notna().reindex(bench_index, fill_value=False)
        reindexed["valid_close"] = observed_close.astype(bool)
        # Forward fill at most max_ffill days
        reindexed["Close"] = reindexed["Close"].ffill(limit=max_ffill)
        reindexed["Open"] = reindexed["Open"].ffill(limit=max_ffill).fillna(reindexed["Close"])
        reindexed["High"] = reindexed["High"].ffill(limit=max_ffill).fillna(reindexed["Close"])
        reindexed["Low"] = reindexed["Low"].ffill(limit=max_ffill).fillna(reindexed["Close"])
        reindexed["Volume"] = reindexed["Volume"].fillna(0.0)

        aligned[ticker] = reindexed

    return aligned


def compute_adtv(df: pd.DataFrame, window: int = 63) -> pd.Series:
    """Average daily traded value over a full ``window`` of sessions."""
    val = df["Close"] * df["Volume"]
    return val.rolling(window, min_periods=window).mean()


def download_regime_benchmarks(
    universe_df: pd.DataFrame,
    regime_cfg: Any,
    calendar_symbol: str,
    calendar_df: pd.DataFrame,
    start: str,
    cache_mgr: Optional[CacheManager] = None,
    max_ffill: int = 3
) -> Dict[str, pd.DataFrame]:
    """Load each benchmark needed by enabled in-scope ETFs and align to Nifty sessions."""
    if not regime_cfg.enabled:
        return {}

    from .filters import regime_benchmark_symbol

    symbols = {calendar_symbol}
    # Keep the configured primary regime index available for the scanner summary.
    if regime_cfg.index:
        symbols.add(regime_cfg.index)
    for _, row in universe_df.iterrows():
        enabled_value = row.get("enabled", 1)
        if pd.isna(enabled_value) or int(enabled_value) != 1:
            continue
        symbol = regime_benchmark_symbol(
            row.get("asset_class", "equity_sectoral"),
            row.get("theme", "general"),
            regime_cfg
        )
        if symbol:
            symbols.add(symbol)

    raw_frames: Dict[str, pd.DataFrame] = {}
    for symbol in sorted(symbols):
        if symbol == calendar_symbol:
            frame = calendar_df
        else:
            frame = download_ticker(symbol, start=start, cache_mgr=cache_mgr)
        if frame is not None and not frame.empty:
            raw_frames[symbol] = frame

    return align_universe(raw_frames, calendar_df, max_ffill=max_ffill)
