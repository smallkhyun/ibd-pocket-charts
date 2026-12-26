#!/usr/bin/env python3
"""
Build data/momo_rank.json and docs/data/momo_rank.json from private GROUP MOMO sheet copy.
Zero hardcoded Drive IDs, zero IDs/URLs printed to logs.

Features:
  - Reads 'Momo Leaders' tab (Ticker, Group, 120d, 60d, 30d, 20d, 10d, 5d).
  - Computes 6-lamp status (lt = 120d/60d/30d, st = 20d/10d/5d, rank = lt + st).
  - Classifies momentum direction (滿貫 / 共振 / ↑轉強 / ↘降溫 / ↓退潮) to spot rotation.
  - Maps every group/ETF to bilingual Traditional Chinese + English labels.
  - Deduplicates same-group ETFs that share the EXACT SAME lamp count (merges alt tickers).

Gracefully exits 0 when secrets are unset.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

REPO = Path(__file__).resolve().parent.parent
OUT_PATHS = [REPO / "data/momo_rank.json", REPO / "docs/data/momo_rank.json"]
WINDOWS = ("120d", "60d", "30d", "20d", "10d", "5d")

# (normalized_group_key, Traditional Chinese name, English name)
GROUP_META: dict[str, tuple[str, str, str]] = {
    "cybersecurity": ("cybersecurity", "資安防禦", "Cybersecurity"),
    "digital infrastructure & data centers": ("datacenter", "數位基建與資料中心", "Digital Infrastructure & Data Centers"),
    "telecommunications services": ("telecom", "電信服務", "Telecom Services"),
    "telecom": ("telecom", "電信服務", "Telecom"),
    "photonics": ("photonics", "矽光子與光通訊", "Photonics"),
    "ai & tech active": ("ai_tech", "AI 與科技主動", "AI & Tech Active"),
    "semiconductors (equal weight)": ("semi", "半導體", "Semiconductors"),
    "broad semiconductor": ("semi", "半導體", "Semiconductors"),
    "semiconductor giants": ("semi", "半導體", "Semiconductors"),
    "meme stocks": ("meme", "迷因動能股", "Meme Stocks"),
    "space economy": ("space", "太空經濟", "Space Economy"),
    "volatility optimization & futures strategy": ("volatility", "波動率策略", "Volatility Strategy"),
    "short vix futures (volatility)": ("short_vix", "做空 VIX 波動率", "Short VIX Futures"),
    "biotech megacap": ("biotech", "生技醫療", "Biotech"),
    "dynamic biotech": ("biotech", "生技醫療", "Biotech"),
    "biotech (equal weight)": ("biotech", "生技醫療", "Biotech"),
    "communication services": ("comm_services", "通訊服務", "Communication Services"),
    "ai hpc datacenter / crypto mining": ("hpc_crypto", "AI 算力 / 加密挖礦", "AI HPC / Crypto Mining"),
    "cloud tech": ("cloud", "雲端科技", "Cloud Tech"),
    "e-sports": ("esports", "電競遊戲", "E-Sports"),
    "water purification & infrastructure": ("water", "水資源基建", "Water Infrastructure"),
    "software (equal weight)": ("software", "軟體應用", "Software"),
    "med-tech & surgical equipment": ("medtech", "醫材與手術設備", "Med-Tech & Devices"),
    "health devices": ("medtech", "醫材與手術設備", "Med-Tech & Devices"),
    "healthcare facilities & services": ("healthcare_svc", "醫療設施與服務", "Healthcare Facilities & Services"),
    "pharmaceuticals (equal weight)": ("pharma", "製藥產業", "Pharmaceuticals"),
    "aerospace & defense": ("defense", "航太與國防", "Aerospace & Defense"),
    "global defense tech": ("defense", "航太與國防", "Global Defense Tech"),
    "aerospace & defense (equal weight)": ("defense", "航太與國防", "Aerospace & Defense"),
    "real estate": ("reit", "房地產信託", "Real Estate"),
    "ark genomics": ("genomics", "基因醫療", "Genomics"),
    "quantum / ai": ("quantum_ai", "量子運算 / AI", "Quantum / AI"),
    "pre-ipo & private unicorn equity": ("unicorn", "未上市獨角獸", "Pre-IPO / Unicorns"),
    "ark internet & next-gen tech": ("internet_tech", "網路與次世代科技", "Internet & Next-Gen Tech"),
    "social media": ("social_media", "社群媒體", "Social Media"),
    "ark innovation": ("ark_innov", "創新科技", "ARK Innovation"),
    "us internet giants": ("us_internet", "網路巨頭", "US Internet Giants"),
    "xrp spot": ("xrp", "瑞波現貨", "XRP Spot"),
    "solana spot": ("solana", "索拉納幣", "Solana Spot"),
    "bitcoin spot": ("btc", "比特現貨", "Bitcoin Spot"),
    "ether spot": ("eth", "以太現貨", "Ether Spot"),
    "crypto index (top 10 cryptocurrencies)": ("crypto_idx", "加密指數", "Crypto Index"),
    "ark fintech": ("fintech", "金融科技", "ARK Fintech"),
    "metals & mining": ("metals_mining", "金屬礦業", "Metals & Mining"),
    "oil & gas equipment & services": ("oil_gas_svc", "油氣服務", "Oil & Gas Equipment & Services"),
    "timber & lumber": ("timber", "林業木材", "Timber & Lumber"),
    "robotics & automation": ("robotics", "機器自動", "Robotics & Automation"),
    "platinum": ("platinum", "鉑金貴金", "Platinum"),
    "china large-caps": ("china_lc", "中國大型", "China Large-Caps"),
    "blockchain": ("blockchain", "區塊鏈業", "Blockchain"),
    "leisure & travel": ("leisure_travel", "休閒旅遊", "Leisure & Travel"),
    "global gaming & casinos": ("gaming_casino", "全球博弈", "Global Gaming & Casinos"),
    "global shipping": ("shipping", "全球航運", "Global Shipping"),
}


def _resolve_group(group_raw: str) -> tuple[str, str, str]:
    key = (group_raw or "").strip().lower()
    if key in GROUP_META:
        return GROUP_META[key]
    # Substring fallback for newly added ETFs
    for k, val in GROUP_META.items():
        if k in key or key in k:
            return val
    return (key or "other", group_raw or "其他族群", group_raw or "Other")


def _classify_trend(rank: int, lt: int, st: int) -> str:
    if rank >= 6:
        return "滿貫"
    if rank == 5:
        return "共振"
    if rank == 0:
        return "熄燈"
    if st > lt:
        return "↑轉強"
    if lt > 0 and st == 0:
        return "↓退潮"
    if lt > st:
        return "↘降溫"
    return "持平"


def _is_lit(cell: object) -> bool:
    s = str(cell or "").strip()
    return s not in ("", "0", "FALSE", "false", "-", "—")


def _process_rows(rows: list[list[str]]) -> list[dict]:
    if len(rows) < 2:
        return []
    headers = [str(h).strip() for h in rows[0]]
    idx = {h: i for i, h in enumerate(headers)}
    raw_items: list[dict] = []
    for r in rows[1:]:
        tk = str(r[idx["Ticker"]] if "Ticker" in idx and idx["Ticker"] < len(r) else "").upper().strip()
        grp_raw = str(r[idx["Group"]] if "Group" in idx and idx["Group"] < len(r) else "").strip()
        if not tk or not grp_raw:
            continue
        lamps = [
            _is_lit(r[idx[w]] if w in idx and idx[w] < len(r) else "")
            for w in WINDOWS
        ]
        lt = sum(1 for x in lamps[:3] if x)
        st = sum(1 for x in lamps[3:] if x)
        rank = lt + st
        group_key, name_zh, name_en = _resolve_group(grp_raw)
        trend = _classify_trend(rank, lt, st)
        # Recent-window score breaks ties when deduplicating same-group same-lamp ETFs
        rec_score = sum((1 << i) for i, on in enumerate(lamps) if on)
        raw_items.append({
            "ticker": tk,
            "alt_tickers": [],
            "group_key": group_key,
            "name_zh": name_zh,
            "name_en": name_en,
            "raw_group": grp_raw,
            "lamps": lamps,
            "lt": lt,
            "st": st,
            "rank": rank,
            "trend": trend,
            "label": f"{rank}燈 {trend}({lt}+{st})",
            "_rec_score": rec_score,
        })

    # Deduplicate: same group_key AND same rank -> keep single representative, merge alt_tickers
    dedup: dict[tuple[str, int], dict] = {}
    for item in sorted(raw_items, key=lambda x: (x["rank"], x["st"], x["_rec_score"]), reverse=True):
        dkey = (item["group_key"], item["rank"])
        if dkey in dedup:
            if item["ticker"] != dedup[dkey]["ticker"] and item["ticker"] not in dedup[dkey]["alt_tickers"]:
                dedup[dkey]["alt_tickers"].append(item["ticker"])
        else:
            dedup[dkey] = item

    out = list(dedup.values())
    for x in out:
        x.pop("_rec_score", None)
    # Sort: highest rank first, then strongest short-term (轉強優先)
    out.sort(key=lambda x: (x["rank"], x["st"], 1 if x["trend"] == "↑轉強" else 0, x["ticker"]), reverse=True)
    return out


def _fetch_from_private_sheet() -> tuple[list[list[str]], str] | tuple[None, str]:
    raw_sa = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    raw_cfg = os.environ.get("GOOGLE_DRIVE_CONFIG_JSON", "").strip()
    if not raw_sa or not raw_cfg:
        return None, "missing_secrets"
    try:
        cfg = json.loads(raw_cfg)
        sheet_id = str(cfg.get("group_momo_sheet_id") or "").strip()
        if not sheet_id:
            return None, "missing_group_momo_sheet_id"
        import gspread
        from google.oauth2.service_account import Credentials
        creds = Credentials.from_service_account_info(
            json.loads(raw_sa),
            scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"],
        )
        gc = gspread.authorize(creds)
        sh = gc.open_by_key(sheet_id)
        ws = sh.worksheet("Momo Leaders")
        return ws.get_all_values(), "ok"
    except Exception:
        return None, "read_failed"


def _resolve_as_of_date() -> str:
    for rel, key in (("data/market_breadth.json", "as_of"), ("data/snapshot.json", "as_of_date")):
        p = REPO / rel
        if p.exists():
            try:
                val = str(json.loads(p.read_text(encoding="utf-8")).get(key) or "").strip()
                if len(val) == 10:
                    return val
            except Exception:
                pass
    return datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")


def main() -> None:
    rows, status = _fetch_from_private_sheet()
    if rows is None:
        print(f"MOMO RANK skipped cleanly (reason={status}).")
        return
    items = _process_rows(rows)
    if not items:
        print("MOMO RANK WARN: empty rows returned; keeping existing JSON.")
        return
    as_of = _resolve_as_of_date()
    # Track day-over-day lamp delta (▲+1 / ▼-1) by comparing against previous day's snapshot
    prev_ranks: dict[str, int] = {}
    if OUT_PATHS[0].exists():
        try:
            old = json.loads(OUT_PATHS[0].read_text(encoding="utf-8"))
            if old.get("as_of_date") and old.get("as_of_date") != as_of:
                for x in (old.get("items") or []):
                    rk = int(x.get("rank", 0))
                    if x.get("ticker"):
                        prev_ranks[str(x["ticker"])] = rk
                    for alt_tk in (x.get("alt_tickers") or []):
                        if alt_tk:
                            prev_ranks[str(alt_tk)] = rk
            elif isinstance(old.get("prev_ranks"), dict):
                prev_ranks = {str(k): int(v) for k, v in old["prev_ranks"].items()}
        except Exception:
            prev_ranks = {}

    for x in items:
        tk = x["ticker"]
        if tk in prev_ranks:
            x["prev_rank"] = prev_ranks[tk]
            x["delta"] = int(x["rank"]) - int(prev_ranks[tk])
        else:
            x["prev_rank"] = None
            x["delta"] = 0

    payload = json.dumps({
        "as_of_date": as_of,
        "updated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "windows": list(WINDOWS),
        "raw_count": max(0, len(rows) - 1),
        "dedup_count": len(items),
        "prev_ranks": prev_ranks,
        "summary": {
            "strong_4plus": sum(1 for x in items if x["rank"] >= 4),
            "rising": sum(1 for x in items if x["trend"] == "↑轉強"),
            "fading": sum(1 for x in items if x["trend"] == "↓退潮"),
            "delta_up": sum(1 for x in items if (x.get("delta") or 0) > 0),
            "delta_dn": sum(1 for x in items if (x.get("delta") or 0) < 0),
        },
        "items": items,
    }, ensure_ascii=False, indent=2)
    for p in OUT_PATHS:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(payload, encoding="utf-8")
    print(f"MOMO RANK OK | raw={max(0, len(rows)-1)} | dedup={len(items)} | 4+={sum(1 for x in items if x['rank']>=4)} | rising={sum(1 for x in items if x['trend']=='↑轉強')} | fading={sum(1 for x in items if x['trend']=='↓退潮')}")


if __name__ == "__main__":
    main()
