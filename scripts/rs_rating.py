#!/usr/bin/env python3
"""
Fred6725 RS Rating Engine (exact port of TradingView Pine v6 f_get_rs_rating / f_attributePercentile).

Computes:
  rs_stock = 0.4 * (C / C[n63]) + 0.2 * (C / C[n126]) + 0.2 * (C / C[n189]) + 0.2 * (C / C[n252])
  rs_ref   = 0.4 * (SPX / SPX[n63]) + 0.2 * (SPX / SPX[n126]) + 0.2 * (SPX / SPX[n189]) + 0.2 * (SPX / SPX[n252])
  totalRsScore = (rs_stock / rs_ref) * 100

Then maps totalRsScore against the 7 full-market percentile anchors
[p99, p90, p70, p50, p30, p10, p2] using Fred6725's piecewise linear interpolation.
"""
from __future__ import annotations

from typing import Sequence


def calc_weighted_perf(closes: Sequence[float]) -> float | None:
    """Compute Fred6725 4-quarter weighted performance ratio (e.g. 1.05 = +5%)."""
    n = len(closes)
    if n < 2:
        return None
    last = float(closes[-1])
    if last <= 0:
        return None
    last_idx = n - 1

    def _p(lag: int) -> float:
        idx = max(0, last_idx - lag)
        base = float(closes[idx])
        return (last / base) if base > 0 else 1.0

    return 0.4 * _p(63) + 0.2 * _p(126) + 0.2 * _p(189) + 0.2 * _p(252)


def calc_total_rs_score(closes: Sequence[float], spx_closes: Sequence[float]) -> float | None:
    rs_stock = calc_weighted_perf(closes)
    rs_ref = calc_weighted_perf(spx_closes)
    if rs_stock is None or rs_ref is None or rs_ref <= 0:
        return None
    return (rs_stock / rs_ref) * 100.0


def build_anchors_from_scores(scores: Sequence[float]) -> list[float]:
    """Compute the 7 Fred6725 percentile anchors [p99, p90, p70, p50, p30, p10, p2]."""
    valid = sorted(float(x) for x in scores if x is not None and x > 0)
    if len(valid) < 20:
        return []
    n = len(valid)

    def _pct(p: float) -> float:
        pos = (p / 100.0) * (n - 1)
        lo = int(pos)
        hi = min(n - 1, lo + 1)
        frac = pos - lo
        return round(valid[lo] + (valid[hi] - valid[lo]) * frac, 4)

    return [_pct(99), _pct(90), _pct(70), _pct(50), _pct(30), _pct(10), _pct(2)]


def f_attribute_percentile(
    total_rs_score: float,
    taller_perf: float,
    smaller_perf: float,
    range_up: float,
    range_dn: float,
    weight: float = 0.0,
) -> float:
    """Exact port of Fred6725 Pine v6 f_attributePercentile."""
    if taller_perf - 1.0 <= smaller_perf or range_dn <= 0 or range_up <= 0:
        return float(range_dn)
    s = total_rs_score + (total_rs_score - smaller_perf) * weight
    if s > taller_perf - 1.0:
        s = taller_perf - 1.0
    k1 = smaller_perf / range_dn
    k2 = (taller_perf - 1.0) / range_up
    k3 = (k1 - k2) / (taller_perf - 1.0 - smaller_perf)
    denom = k1 - k3 * (total_rs_score - smaller_perf)
    if denom == 0:
        return float(range_dn)
    rating = s / denom
    if rating > range_up:
        rating = range_up
    if rating < range_dn:
        rating = range_dn
    return rating


# Fallback TradingView SEED_FRED6725_RS_RATING:RSRATING anchors (p99, p90, p70, p50, p30, p10, p2)
TV_SEED_ANCHORS: list[float] = [204.23, 125.84, 102.40, 94.12, 75.66, 37.17, 11.38]
FRED_RSRATING_CSV_URL = "https://raw.githubusercontent.com/Fred6725/rs-log/main/output/RSRATING.csv"


def fetch_live_tv_seed_anchors(timeout: int = 12) -> tuple[list[float], str]:
    """Fetch the exact 7 daily TradingView SEED_FRED6725_RS_RATING anchors from Fred6725/rs-log."""
    import urllib.request
    try:
        req = urllib.request.Request(FRED_RSRATING_CSV_URL, headers={"User-Agent": "ibd-pocket-charts"})
        text = urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", errors="ignore")
        vals: list[float] = []
        for line in text.splitlines():
            parts = line.strip().split(",")
            if len(parts) < 5:
                continue
            try:
                v = float(parts[4])
            except Exception:
                continue
            if v > 0 and v not in vals:
                vals.append(round(v, 4))
        if len(vals) >= 7:
            return sorted(vals, reverse=True)[:7], "fred6725_rs_log_live"
    except Exception:
        pass
    return list(TV_SEED_ANCHORS), "tv_seed_fallback"


def compute_rs_rating(total_rs_score: float, anchors: Sequence[float] | None = None) -> float | None:
    """Map totalRsScore to 1.0–99.0 RS Rating (1 decimal) using 7 full-market anchors."""
    use_anc = anchors if (anchors and len(anchors) >= 7) else TV_SEED_ANCHORS
    if not use_anc or len(use_anc) < 7 or total_rs_score is None:
        return None
    first, scnd, thrd, frth, ffth, sxth, svth = (float(x) for x in use_anc[:7])
    if total_rs_score >= first:
        return 99.0
    if total_rs_score <= svth:
        return 1.0
    if scnd <= total_rs_score < first:
        return round(f_attribute_percentile(total_rs_score, first, scnd, 98.0, 90.0, 0.33), 1)
    if thrd <= total_rs_score < scnd:
        return round(f_attribute_percentile(total_rs_score, scnd, thrd, 89.0, 70.0, 2.1), 1)
    if frth <= total_rs_score < thrd:
        return round(f_attribute_percentile(total_rs_score, thrd, frth, 69.0, 50.0, 0.0), 1)
    if ffth <= total_rs_score < frth:
        return round(f_attribute_percentile(total_rs_score, frth, ffth, 49.0, 30.0, 0.0), 1)
    if sxth <= total_rs_score < ffth:
        return round(f_attribute_percentile(total_rs_score, ffth, sxth, 29.0, 10.0, 0.0), 1)
    if svth <= total_rs_score < sxth:
        return round(f_attribute_percentile(total_rs_score, sxth, svth, 9.0, 2.0, 0.0), 1)
    return 1.0
