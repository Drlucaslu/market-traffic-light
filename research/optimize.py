"""参数搜索：寻找“补仓好时机”（绿灯）和“需要警惕”（红灯）的市场信号规则。

数据：标普 500（1988 起）、VIX（1990 起）、VIX3M（2006 起）来自雅虎财经；
10 年期美债收益率 DGS10、穆迪 Baa 公司债利差 BAA10Y 来自 FRED（需 FRED_API_KEY）。
分段：1990–2014 训练（找参数），2015–2024-11 验证，2024-12 至今最终检验（不参与挑选）。
"""
import datetime as dt
import itertools
import json
import os
import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from dashboard import fetch  # noqa: E402

OUT = pathlib.Path(__file__).parent
PERIODS = {"train": ("1990-01-01", "2014-12-31"), "valid": ("2015-01-01", "2024-11-30"),
           "test": ("2024-12-01", "2099-01-01")}


def load():
    def y(sym):
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}"
        j = fetch._get(url, params={"period1": "567993600", "period2": str(int(dt.datetime.now().timestamp())),
                                    "interval": "1d"}).json()
        res = j["chart"]["result"][0]
        out = {}
        for t, c in zip(res["timestamp"], res["indicators"]["quote"][0]["close"]):
            if c is not None:
                out[dt.datetime.utcfromtimestamp(t).strftime("%Y-%m-%d")] = float(c)
        return out
    spx, vix, vix3m = y("^GSPC"), y("^VIX"), y("^VIX3M")
    fred = {}
    for sid in ("DGS10", "BAA10Y"):
        try:
            fred[sid] = dict(fetch.fetch_fred(sid, "1988-01-01"))
        except Exception as e:  # noqa: BLE001
            print("FRED 失败", sid, e)
            fred[sid] = {}
    return spx, vix, vix3m, fred


def ffill(dates, d):
    out, last = [], np.nan
    for x in dates:
        if x in d:
            last = d[x]
        out.append(last)
    return np.array(out, dtype=float)


def rolling(a, n, fn):
    out = np.full(len(a), np.nan)
    for i in range(n - 1, len(a)):
        out[i] = fn(a[i - n + 1:i + 1])
    return out


def build():
    spx, vix, vix3m, fred = load()
    dates = sorted(spx)
    c = np.array([spx[d] for d in dates])
    f = {"date": np.array(dates), "close": c}
    hi252 = rolling(c, 252, np.max)
    ma150 = np.convolve(c, np.ones(150) / 150, mode="full")[:len(c)]
    ma150[:149] = np.nan
    f["dd"] = c / hi252 - 1
    f["gap"] = c / ma150 - 1
    f["slope"] = ma150 / np.roll(ma150, 20) - 1
    v = ffill(dates, vix)
    f["vix"] = v
    f["vix_max10"] = rolling(v, 10, np.max)
    f["term"] = v / ffill(dates, vix3m)
    y10 = ffill(dates, fred["DGS10"])
    baa = ffill(dates, fred["BAA10Y"])
    f["y10_chg"] = y10 - np.roll(y10, 63)
    f["baa_chg"] = baa - np.roll(baa, 63)
    n = len(c)
    for h in (21, 63, 126):
        fw = np.full(n, np.nan)
        fw[:n - h] = c[h:] / c[:n - h] - 1
        f[f"fwd{h}"] = fw
    mn = np.full(n, np.nan)
    for i in range(n - 63):
        mn[i] = c[i + 1:i + 64].min() / c[i] - 1
    f["pain63"] = mn
    f["low5"] = rolling(c, 5, np.min)
    return f


def metrics(f, mask, period):
    a, b = PERIODS[period]
    sel = (f["date"] >= a) & (f["date"] <= b)
    base = sel & ~np.isnan(f["fwd63"])
    sig = mask & base
    idx = np.where(mask & sel)[0]
    eps = 0
    last = -999
    first_days = []
    for i in idx:
        if i - last > 21:
            eps += 1
            first_days.append(i)
        last = i
    def m(arr, s):
        x = arr[s]
        x = x[~np.isnan(x)]
        return float(x.mean() * 100) if len(x) else None
    out = {"days": int((mask & sel).sum()), "share": round(float((mask & sel).sum() / max(1, sel.sum()) * 100), 1),
           "episodes": eps,
           "fwd63": m(f["fwd63"], sig), "fwd126": m(f["fwd126"], sig & ~np.isnan(f["fwd126"])),
           "base63": m(f["fwd63"], base), "base126": m(f["fwd126"], base & ~np.isnan(f["fwd126"])),
           "hit63": float((f["fwd63"][sig] > 0).mean() * 100) if sig.sum() else None,
           "pain63": m(f["pain63"], sig)}
    if out["fwd63"] is not None:
        out["ex63"] = out["fwd63"] - out["base63"]
        out["ex126"] = (out["fwd126"] - out["base126"]) if out["fwd126"] is not None else None
    fd = [i for i in first_days if not np.isnan(f["fwd63"][i])]
    out["episode_fwd63"] = float(np.mean(f["fwd63"][fd]) * 100) if fd else None
    out["episode_hit63"] = float(np.mean(f["fwd63"][fd] > 0) * 100) if fd else None
    out["first_days"] = [str(f["date"][i]) for i in first_days][-12:]
    return out


def green_rules(f):
    for dd, vx, gap, conf in itertools.product(
            [None, -0.05, -0.08, -0.10, -0.12, -0.15, -0.20], [None, 20, 25, 30, 35, 40],
            [None, 0, -0.03, -0.05, -0.08], [None, "vix_off_peak", "bounce"]):
        if dd is None and vx is None:
            continue
        m = np.ones(len(f["close"]), bool)
        if dd is not None:
            m &= f["dd"] <= dd
        if vx is not None:
            m &= f["vix"] >= vx
        if gap is not None:
            m &= f["gap"] <= gap
        if conf == "vix_off_peak":  # 恐慌开始消退：VIX 比 10 日最高回落 15% 以上
            m &= f["vix"] <= 0.85 * f["vix_max10"]
        elif conf == "bounce":  # 价格从 5 日低点反弹 2% 以上
            m &= f["close"] >= 1.02 * f["low5"]
        yield {"dd": dd, "vix": vx, "gap": gap, "confirm": conf}, m


def red_rules(f):
    for gap, vlo, ddh, mac in itertools.product(
            [None, 0.06, 0.08, 0.10, 0.12, 0.15], [None, 12, 13, 14, 16], [None, -0.02],
            [None, "y10_up_0.5", "y10_up_0.75", "baa_up_0.3", "slope_down"]):
        if gap is None and vlo is None and mac is None:
            continue
        m = np.ones(len(f["close"]), bool)
        if gap is not None:
            m &= f["gap"] >= gap
        if vlo is not None:
            m &= f["vix"] <= vlo
        if ddh is not None:
            m &= f["dd"] >= ddh
        if mac == "y10_up_0.5":
            m &= f["y10_chg"] >= 0.5
        elif mac == "y10_up_0.75":
            m &= f["y10_chg"] >= 0.75
        elif mac == "baa_up_0.3":
            m &= f["baa_chg"] >= 0.3
        elif mac == "slope_down":
            m &= (f["slope"] < 0) & (f["gap"] < 0)
        yield {"gap": gap, "vix_lo": vlo, "near_high": ddh, "macro": mac}, m


def main():
    f = build()
    print("数据：", f["date"][0], "至", f["date"][-1], len(f["date"]), "天")
    res = {"green": [], "red": []}
    for kind, gen in (("green", green_rules), ("red", red_rules)):
        for params, m in gen(f):
            r = {"params": params, **{p: metrics(f, m, p) for p in PERIODS}}
            res[kind].append(r)
    # 绿灯：训练和验证两段都要有足够次数；按两段超额收益的较小值排序（求稳）
    g = [r for r in res["green"] if r["train"]["episodes"] >= 6 and r["valid"]["episodes"] >= 4
         and r["train"]["share"] >= 1.5 and r["train"].get("ex63") is not None and r["valid"].get("ex63") is not None]
    g.sort(key=lambda r: -min(r["train"]["ex63"], r["valid"]["ex63"]))
    rd = [r for r in res["red"] if r["train"]["episodes"] >= 6 and r["valid"]["episodes"] >= 4
          and r["train"]["share"] >= 1.5 and r["train"].get("ex63") is not None and r["valid"].get("ex63") is not None]
    rd.sort(key=lambda r: max(r["train"]["ex63"], r["valid"]["ex63"]))
    base = {p: metrics(f, np.ones(len(f["close"]), bool), p) for p in PERIODS}
    (OUT / "results.json").write_text(json.dumps(
        {"base": base, "green_top": g[:40], "red_top": rd[:40], "n_green": len(res["green"]),
         "n_red": len(res["red"]), "data_range": [str(f["date"][0]), str(f["date"][-1])]},
        ensure_ascii=False, indent=1))
    for r in g[:15]:
        print("G", r["params"], {p: (r[p]["episodes"], r[p]["share"], round(r[p].get("ex63") or 0, 2),
                                     round(r[p].get("hit63") or 0)) for p in PERIODS})
    for r in rd[:15]:
        print("R", r["params"], {p: (r[p]["episodes"], r[p]["share"], round(r[p].get("ex63") or 0, 2),
                                     round(r[p].get("hit63") or 0)) for p in PERIODS})


if __name__ == "__main__":
    main()
