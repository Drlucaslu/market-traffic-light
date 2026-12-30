"""模拟数据，只用于离线测试页面排版。数值是随机游走，不代表真实市场。"""
import datetime as dt
import math
import random


def _daily(start_val, n, vol, drift=0.0, seed=1, lo=None):
    random.seed(seed)
    d = dt.date.today() - dt.timedelta(days=int(n * 1.45))
    out, v = [], start_val
    while len(out) < n:
        d += dt.timedelta(days=1)
        if d.weekday() >= 5:
            continue
        v = v + drift + random.gauss(0, vol)
        if lo is not None:
            v = max(lo, v)
        out.append((d.isoformat(), round(v, 4)))
    return out


def _monthly(start_val, n, vol, drift=0.0, seed=2):
    random.seed(seed)
    out, v = [], start_val
    today = dt.date.today().replace(day=1)
    for i in range(n, 0, -1):
        m = (today.month - 1 - i) % 12 + 1
        yr = today.year + (today.month - 1 - i) // 12
        v = v * (1 + drift) + random.gauss(0, vol)
        out.append((dt.date(yr, m, 1).isoformat(), round(v, 3)))
    return out


def _weekly(start_val, n, vol, seed=3, floor=0):
    random.seed(seed)
    d = dt.date.today() - dt.timedelta(weeks=n)
    out, v = [], start_val
    for _ in range(n):
        d += dt.timedelta(weeks=1)
        v = max(floor, v + random.gauss(0, vol))
        out.append((d.isoformat(), round(v)))
    return out


def make_raw():
    sp = _daily(5200, 1400, 35, 1.6, seed=7)
    f = {
        "SAHMREALTIME": _monthly(0.1, 60, 0.05, seed=11),
        "PAYEMS": _monthly(155000, 60, 60, 0.0008, seed=12),
        "ICSA": _weekly(225000, 300, 6000, floor=180000),
        "CPIAUCSL": _monthly(300, 72, 0.3, 0.0028, seed=13),
        "PCEPILFE": _monthly(120, 72, 0.08, 0.0024, seed=14),
        "GACDFSA066MSFRBPHI": _monthly(5, 60, 6, seed=15),
        "NOCDFSA066MSFRBPHI": _monthly(3, 60, 6, seed=16),
        "GACDISA066MSFRBNY": _monthly(0, 60, 6, seed=17),
        "IPG2211S": _monthly(100, 60, 1.2, 0.0008, seed=18),
        "UMCSENT": _monthly(60, 60, 3, seed=19),
        "MICH": _monthly(3.2, 60, 0.2, seed=20),
        "DGS10": _daily(4.2, 1400, 0.04, 0.0006, seed=21),
        "DGS20": _daily(4.6, 1400, 0.04, 0.0006, seed=21),
        "DGS30": _daily(4.6, 1400, 0.04, 0.0006, seed=21),
        "DFII10": _daily(1.8, 1400, 0.03, 0.0002, seed=22),
        "THREEFYTP10": _daily(0.4, 1400, 0.02, 0.0003, seed=23),
        "BAMLH0A0HYM2": _daily(3.5, 1400, 0.05, 0, seed=24, lo=2.5),
        "T10Y3M": _daily(-0.5, 1400, 0.03, 0.0012, seed=25),
        "SP500": sp,
        "VIXCLS": _daily(18, 1400, 1.2, 0, seed=26, lo=11),
        "VXVCLS": _daily(20, 1400, 0.8, 0, seed=26, lo=13),
        "DEXCHUS": _daily(7.1, 1400, 0.01, seed=27),
        "DEXJPUS": _daily(150, 1400, 0.6, seed=28),
        "IRLTLT01ITM156N": _monthly(3.8, 60, 0.1, seed=29),
        "IRLTLT01DEM156N": _monthly(2.5, 60, 0.08, seed=30),
        "IRLTLT01JPM156N": _monthly(1.0, 60, 0.08, 0.02, seed=31),
        "DGS2": _daily(4.0, 1400, 0.03, seed=50),
        "DFF": _daily(4.3, 1400, 0.0, seed=51),
        "WALCL": _weekly(6.8e6, 300, 2e4, seed=52),
        "WTREGEN": _weekly(8e5, 300, 3e4, seed=53),
        "RRPONTSYD": _daily(200, 1400, 5, seed=54, lo=0),
        "DCOILWTICO": _daily(75, 1400, 1.2, 0, seed=32, lo=40),
        "USEPUINDXD": _daily(150, 1400, 20, 0, seed=33, lo=30),
    }
    auctions = []
    random.seed(40)
    for term, n in ((10, 24), (20, 12), (30, 12)):
        d = dt.date.today() - dt.timedelta(days=30 * n)
        for i in range(n):
            d += dt.timedelta(days=30)
            auctions.append({
                "auction_date": d.isoformat(), "issue_date": d.isoformat(),
                "maturity_date": (d + dt.timedelta(days=int(365.25 * term))).isoformat(),
                "security_term": f"{term}-Year", "security_type": "Note" if term == 10 else "Bond",
                "bid_to_cover_ratio": str(round(2.5 + random.gauss(0, 0.1), 2)),
                "high_yield": str(round(f["DGS10"][-1][1] + random.gauss(0, 0.02), 3)),
                "indirect_bidder_accepted": str(round(42e9 * (0.68 + random.gauss(0, 0.03)))),
                "primary_dealer_accepted": str(round(42e9 * (0.12 + random.gauss(0, 0.02)))),
                "total_accepted": "42000000000",
            })
    aaii = [{"date": (dt.date.today() - dt.timedelta(weeks=i)).isoformat(),
             "bull": 40 - i, "neutral": 30, "bear": 30 + i, "spread": 10 - 2 * i} for i in range(8, -1, -1)]
    return {"fred": f, "auctions": auctions, "aaii": aaii,
            "cnn": {"score": 48, "rating": "neutral", "timestamp": dt.date.today().isoformat(),
                    "put_call": [(dt.date.today().isoformat(), 0.82)]},
            "yahoo": {"RSP": _daily(160, 400, 1, 0.02, seed=41), "SPY": _daily(520, 400, 3, 0.1, seed=41),
                      "^MOVE": _daily(95, 400, 3, seed=42)},
            "cot": [{"date": (dt.date.today() - dt.timedelta(weeks=i)).isoformat(),
                     "asset_mgr": round(900000 + 80000 * math.sin(i / 9)),
                     "lev_money": round(-350000 + 90000 * math.cos(i / 7))} for i in range(200, 0, -1)],
            "margin": [(f"{2025 + i // 12}-{i % 12 + 1:02d}", 1.2e6 + 15000 * i) for i in range(23)],
            "errors": {"示例": "这是模拟数据"}}
