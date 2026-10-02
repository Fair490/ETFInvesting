"""Universe schema normalization and per-row benchmark resolution."""

from typing import Any, Optional

import pandas as pd

BENCHMARK_SYMBOLS = {
    "nifty500": "^CRSLDX",
    "nifty 500": "^CRSLDX",
    "^crsldx": "^CRSLDX",
    "nasdaq100": "^NDX",
    "nasdaq 100": "^NDX",
    "^ndx": "^NDX",
    "hangseng": "^HSI",
    "hang seng": "^HSI",
    "hang_seng": "^HSI",
    "^hsi": "^HSI",
    "s&p500": "^GSPC",
    "s&p 500": "^GSPC",
    "^gspc": "^GSPC",
}


def _is_missing(value: Any) -> bool:
    if value is None:
        return True
    try:
        return bool(pd.isna(value)) or str(value).strip() == ""
    except (TypeError, ValueError):
        return str(value).strip() == ""


def _row_value(row: Any, key: str, default: Any = None) -> Any:
    return row.get(key, default) if isinstance(row, pd.Series) else getattr(row, key, default)


def normalize_universe_df(universe_df: pd.DataFrame) -> pd.DataFrame:
    """Accept the new symbol/index/bucket schema and legacy ticker/theme rows."""
    result = universe_df.copy()
    if "ticker" not in result and "symbol" in result:
        result["ticker"] = result["symbol"]
    if "symbol" not in result and "ticker" in result:
        result["symbol"] = result["ticker"]
    if "ticker" not in result:
        raise ValueError("Universe must contain a symbol or ticker column")

    if "theme" not in result and "bucket" in result:
        result["theme"] = result["bucket"]
    if "bucket" not in result and "theme" in result:
        result["bucket"] = result["theme"]
    if "theme" not in result and "bucket" not in result:
        result["theme"] = "general"
        result["bucket"] = "general"
    if "asset_class" not in result:
        result["asset_class"] = "equity_sectoral"
    if "name" not in result:
        result["name"] = result["ticker"]
    if "enabled" not in result:
        result["enabled"] = 1
    if "index" not in result:
        result["index"] = result["ticker"]

    result["ticker"] = result["ticker"].astype(str)
    result["symbol"] = result["ticker"]
    result["name"] = result["name"].fillna(result["ticker"]).astype(str)
    result["asset_class"] = result["asset_class"].fillna("equity_sectoral").astype(str)
    result["theme"] = result["theme"].fillna("general").astype(str)
    result["bucket"] = result["bucket"].fillna(result["theme"]).astype(str)
    result["index"] = result["index"].fillna(result["ticker"]).astype(str)
    result["enabled"] = result["enabled"].fillna(0).astype(int)

    if "regime_benchmark" not in result:
        result["regime_benchmark"] = None
    for idx, row in result.iterrows():
        if _is_missing(row.get("regime_benchmark")):
            asset_class = str(row.get("asset_class", "")).strip().lower()
            theme = str(row.get("theme", "")).strip().lower()
            if asset_class in {"commodity", "debt", "debt_cash", "cash"}:
                inferred = "none"
            elif "nasdaq" in theme or "nasdaq" in str(row.get("index", "")).lower():
                inferred = "nasdaq100"
            elif asset_class in {"intl_equity", "international"}:
                inferred = "own_index"
            else:
                inferred = "nifty500"
            result.at[idx, "regime_benchmark"] = inferred
        else:
            result.at[idx, "regime_benchmark"] = str(row["regime_benchmark"]).strip()

    return result


def resolve_regime_symbol(row: Any) -> Optional[str]:
    """Resolve a universe row's regime benchmark; ``none`` means exempt."""
    raw = _row_value(row, "regime_benchmark", None)
    if _is_missing(raw):
        raw = "nifty500"
    value = str(raw).strip()
    if value.lower() in {"none", "exempt", "null", "false", "off"}:
        return None

    if value.lower() in {"own_index", "own index", "own-index"}:
        value = str(_row_value(row, "index", "")).strip()
    symbol = BENCHMARK_SYMBOLS.get(value.lower())
    if symbol:
        return symbol
    # A provider symbol can be supplied directly in the CSV.
    if value.startswith("^") or value.endswith(".NS") or value.endswith(".BO"):
        return value
    explicit = _row_value(row, "regime_symbol", None)
    if not _is_missing(explicit):
        return str(explicit).strip()
    return None


def is_cash_row(row: Any, cash_symbol: str = "LIQUIDBEES.NS") -> bool:
    """True for the designated cash ETF or an explicitly cash-classified row."""
    ticker = str(_row_value(row, "ticker", _row_value(row, "symbol", ""))).strip().upper()
    cash_key = str(cash_symbol).strip().upper()
    asset_class = str(_row_value(row, "asset_class", "")).strip().lower()
    bucket = str(_row_value(row, "bucket", _row_value(row, "theme", ""))).strip().lower()
    return ticker in {cash_key, cash_key.removesuffix(".NS"), "LIQUIDBEES", "LIQUIDBEES.NS"} or asset_class in {"cash", "debt_cash"} and bucket == "cash"
