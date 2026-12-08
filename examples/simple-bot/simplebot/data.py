"""Market data loading: CSV files, Yahoo Finance or Alpaca.

Every loader returns the same shape: a DataFrame indexed by a sorted
DatetimeIndex named ``date`` with float columns open, high, low, close, volume.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

log = logging.getLogger(__name__)

OHLCV = ["open", "high", "low", "close", "volume"]


def normalize(df: pd.DataFrame) -> pd.DataFrame:
    """Lower-case columns, datetime index, sorted, de-duplicated, OHLCV only."""
    out = df.copy()
    if isinstance(out.columns, pd.MultiIndex):  # yfinance multi-ticker format
        out.columns = out.columns.get_level_values(0)
    out.columns = [str(c).strip().lower().replace(" ", "_") for c in out.columns]
    if "adj_close" in out.columns and "close" not in out.columns:
        out = out.rename(columns={"adj_close": "close"})
    for col in ("date", "datetime", "timestamp", "time"):
        if col in out.columns:
            out = out.set_index(col)
            break
    out.index = pd.to_datetime(out.index, utc=True).tz_convert(None)
    out.index.name = "date"
    missing = [c for c in OHLCV if c not in out.columns]
    if missing:
        raise ValueError(f"Data is missing columns: {missing}")
    out = out[OHLCV].astype(float)
    out = out[~out.index.duplicated(keep="last")].sort_index()
    return out.dropna(subset=["close"])


def load_csv(path: str | Path) -> pd.DataFrame:
    return normalize(pd.read_csv(path))


def fetch_yahoo(symbol: str, start: str, end: str | None = None, interval: str = "1d") -> pd.DataFrame:
    import yfinance as yf

    df = yf.download(
        symbol, start=start, end=end, interval=interval, auto_adjust=True, progress=False
    )
    if df is None or df.empty:
        raise ValueError(f"No Yahoo data for {symbol}")
    return normalize(df)


_ALPACA_TIMEFRAMES = {"1d": "Day", "1h": "Hour", "1m": "Minute"}


def fetch_alpaca(
    symbol: str,
    start: str,
    end: str | None = None,
    interval: str = "1d",
    api_key: str = "",
    secret_key: str = "",
) -> pd.DataFrame:
    from alpaca.data.historical import StockHistoricalDataClient
    from alpaca.data.requests import StockBarsRequest
    from alpaca.data.timeframe import TimeFrame

    tf = getattr(TimeFrame, _ALPACA_TIMEFRAMES.get(interval, "Day"))
    client = StockHistoricalDataClient(api_key, secret_key)
    request = StockBarsRequest(
        symbol_or_symbols=symbol,
        timeframe=tf,
        start=pd.Timestamp(start).to_pydatetime(),
        end=pd.Timestamp(end).to_pydatetime() if end else None,
    )
    bars = client.get_stock_bars(request).df
    if bars.empty:
        raise ValueError(f"No Alpaca data for {symbol}")
    if isinstance(bars.index, pd.MultiIndex):
        bars = bars.xs(symbol, level="symbol")
    return normalize(bars.reset_index())


def get_data(
    symbol: str,
    source: str = "yahoo",
    start: str = "2022-01-01",
    end: str | None = None,
    interval: str = "1d",
    csv_dir: str | Path | None = None,
    api_key: str = "",
    secret_key: str = "",
) -> pd.DataFrame:
    """Load bars for one symbol from ``source`` ('csv', 'yahoo' or 'alpaca')."""
    source = source.lower()
    if source == "csv":
        if not csv_dir:
            raise ValueError("--csv-dir is required when --data-source csv")
        df = load_csv(Path(csv_dir) / f"{symbol}.csv")
    elif source == "yahoo":
        df = fetch_yahoo(symbol, start, end, interval)
    elif source == "alpaca":
        df = fetch_alpaca(symbol, start, end, interval, api_key, secret_key)
    else:
        raise ValueError(f"Unknown data source: {source}")

    df = df.loc[pd.Timestamp(start) :]
    if end:
        df = df.loc[: pd.Timestamp(end)]
    log.info("Loaded %d bars for %s from %s", len(df), symbol, source)
    return df


def recent_start(days: int = 400) -> str:
    """Start date far enough back to warm up long indicators for live signals."""
    return (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
