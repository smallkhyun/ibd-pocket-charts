"""Shared daily OHLCV Bar Store cache (keyed by trade date, period, auto_adjust).

Prevents redundant yfinance downloads (e.g., ^GSPC fetched 5x per pipeline run)
and supports incremental fetch strictly for missing symbols.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

DEFAULT_CACHE_DIR = Path(os.environ.get("IBD_BAR_STORE_DIR", "/tmp/ibd_bar_store"))


def _cache_date(date_key: str | None = None) -> str:
    return date_key or datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _safe_key(symbol: str, period: str, auto_adjust: bool) -> str:
    adj = "adj1" if auto_adjust else "adj0"
    sym = symbol.upper().replace("^", "IDX_").replace("/", "_")
    return f"{sym}__{period}__{adj}.json"


def cache_path(symbol: str, period: str = "15mo", auto_adjust: bool = False,
               date_key: str | None = None, cache_dir: Path | None = None) -> Path:
    root = cache_dir or DEFAULT_CACHE_DIR
    return root / _cache_date(date_key) / _safe_key(symbol, period, auto_adjust)


def load_series(symbol: str, period: str = "15mo", auto_adjust: bool = False,
                date_key: str | None = None, cache_dir: Path | None = None) -> dict[str, float] | None:
    p = cache_path(symbol, period, auto_adjust, date_key=date_key, cache_dir=cache_dir)
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def save_series(symbol: str, series: dict[str, float], period: str = "15mo",
                auto_adjust: bool = False, date_key: str | None = None,
                cache_dir: Path | None = None) -> Path:
    p = cache_path(symbol, period, auto_adjust, date_key=date_key, cache_dir=cache_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(series, ensure_ascii=False), encoding="utf-8")
    return p


def get_or_fetch_series(
    symbol: str,
    fetcher: Callable[[str], dict[str, float]],
    *,
    period: str = "15mo",
    auto_adjust: bool = False,
    date_key: str | None = None,
    cache_dir: Path | None = None,
) -> dict[str, float]:
    cached = load_series(symbol, period, auto_adjust, date_key=date_key, cache_dir=cache_dir)
    if cached is not None:
        return cached
    fresh = fetcher(symbol)
    if fresh:
        save_series(symbol, fresh, period, auto_adjust, date_key=date_key, cache_dir=cache_dir)
    return fresh


def fetch_yf_close_series(
    yf_module,
    symbol: str,
    *,
    period: str = "15mo",
    auto_adjust: bool = False,
    date_key: str | None = None,
    cache_dir: Path | None = None,
) -> dict[str, float]:
    """Fetch (or load from daily Bar Store) a symbol's YYYY-MM-DD -> Close dict."""
    def _dl(sym: str) -> dict[str, float]:
        df = yf_module.download(sym, period=period, interval="1d", auto_adjust=auto_adjust, progress=False)
        out: dict[str, float] = {}
        if df is not None and not df.empty:
            try:
                from scripts.yf_eod_patch import patch_yf_eod_close
            except ImportError:
                from yf_eod_patch import patch_yf_eod_close
            df = patch_yf_eod_close(df, [sym])
            c_col = df["Close"]
            if hasattr(c_col, "iloc") and getattr(c_col, "ndim", 1) > 1:
                c_col = c_col.iloc[:, 0]
            for dt, val in c_col.dropna().items():
                out[dt.strftime("%Y-%m-%d")] = float(val)
        # Index fallback (e.g. ^GSPC): if Yahoo 1d bar hasn't published today's row yet,
        # pull the 16:00 ET regular-session close via Yahoo spark 1h without overwriting settled days.
        if sym.startswith("^"):
            try:
                from zoneinfo import ZoneInfo
                today_et = datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")
                if not out or max(out.keys()) < today_et:
                    try:
                        from scripts.yf_eod_patch import fetch_spark_eod_closes
                    except ImportError:
                        from yf_eod_patch import fetch_spark_eod_closes
                    hit = fetch_spark_eod_closes([sym]).get(sym)
                    if hit:
                        et_date = str(hit[0])
                        px = float(hit[4] if len(hit) >= 5 else hit[1])
                        if et_date not in out and (not out or et_date > max(out.keys())) and px > 0:
                            out[et_date] = px
            except Exception:
                pass
        return out

    return get_or_fetch_series(
        symbol, _dl, period=period, auto_adjust=auto_adjust,
        date_key=date_key, cache_dir=cache_dir,
    )


def missing_symbols(
    symbols: list[str],
    *,
    period: str = "14mo",
    auto_adjust: bool = False,
    date_key: str | None = None,
    cache_dir: Path | None = None,
) -> list[str]:
    """Return only symbols not yet cached for this (date, period, auto_adjust) key."""
    out: list[str] = []
    seen: set[str] = set()
    for s in symbols:
        sym = s.upper().strip()
        if not sym or sym in seen:
            continue
        seen.add(sym)
        if not cache_path(sym, period, auto_adjust, date_key=date_key, cache_dir=cache_dir).exists():
            out.append(sym)
    return out


def _ohlcv_safe_key(symbol: str, period: str, auto_adjust: bool) -> str:
    adj = "adj1" if auto_adjust else "adj0"
    sym = symbol.upper().replace("^", "IDX_").replace("/", "_")
    return f"{sym}__ohlcv_{period}__{adj}.json"


def ohlcv_cache_path(
    symbol: str,
    period: str = "15mo",
    auto_adjust: bool = False,
    date_key: str | None = None,
    cache_dir: Path | None = None,
) -> Path:
    root = cache_dir or DEFAULT_CACHE_DIR
    return root / _cache_date(date_key) / _ohlcv_safe_key(symbol, period, auto_adjust)


def save_ohlcv_bars(
    symbol: str,
    bars: list[list],
    period: str = "15mo",
    auto_adjust: bool = False,
    date_key: str | None = None,
    cache_dir: Path | None = None,
) -> Path:
    """Persist [[date, open, high, low, close, volume], ...] for a ticker."""
    p = ohlcv_cache_path(symbol, period, auto_adjust, date_key=date_key, cache_dir=cache_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(bars, ensure_ascii=False), encoding="utf-8")
    return p


def load_ohlcv_bars(
    symbol: str,
    period: str = "15mo",
    auto_adjust: bool = False,
    *,
    fallback_periods: tuple[str, ...] = (),
    date_key: str | None = None,
    cache_dir: Path | None = None,
) -> list[list] | None:
    """Load cached OHLCV bars, optionally reusing a wider cached period (same auto_adjust)."""
    for per in (period, *fallback_periods):
        p = ohlcv_cache_path(symbol, per, auto_adjust, date_key=date_key, cache_dir=cache_dir)
        if not p.exists():
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, list) and data:
                return data
        except Exception:
            continue
    return None
