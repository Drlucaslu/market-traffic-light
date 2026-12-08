"""第 4 轮：情绪 × 基本面 四象限。
问题 1：情绪乐观 + 基本面差，是否更容易大跌？
问题 2：情绪恐慌 + 基本面不差，是否是更好的买点？能否放宽绿灯条件、多给几次机会？
基本面用 1990 年以来都有数据、且按公布滞后处理的 6 个“恶化信号”计数：
  萨姆规则≥0.3、初请失业金 4 周均值比 52 周低点高 20%、Baa 信用利差 3 个月扩大≥0.3、
  收益率曲线倒挂（10 年减 3 个月<0）、CPI 同比>4%、10 年期利率 3 个月上升≥0.75。
结果指标：之后 3/6 个月涨跌、上涨概率、6 个月内出现 ≥10% / ≥15% 下跌的概率（“崩盘概率”）。"""
import datetime as dt
import itertools
import json
import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from dashboard import fetch  # noqa: E402
from research import optimize as op  # noqa: E402


def lagged(sid, lag, start="1985-01-01"):
    s = fetch.fetch_fred(sid, start)
    return {(dt.date.fromisoformat(d) + dt.timedelta(days=lag)).isoformat(): v for d, v in s}, s


def main():
    f = op.build()
    dates = list(f["date"])
    n = len(dates)
    c = f["close"]
    sahm, _ = lagged("SAHMREALTIME", 37)
    f["sahm"] = op.ffill(dates, sahm)
    _, icsa = lagged("ICSA", 5, "1984-01-01")
    vals = np.array([v for _, v in icsa])
    ma4 = np.convolve(vals, np.ones(4) / 4, mode="full")[:len(vals)]
    low52 = np.array([ma4[max(0, i - 51):i + 1].min() for i in range(len(ma4))])
    rise = {(dt.date.fromisoformat(d) + dt.timedelta(days=5)).isoformat(): ma4[i] / low52[i] - 1
            for i, (d, _) in enumerate(icsa) if i >= 55}
    f["claims_rise"] = op.ffill(dates, rise)
    _, cpi = lagged("CPIAUCSL", 45, "1984-01-01")
    yoy = {(dt.date.fromisoformat(cpi[i][0]) + dt.timedelta(days=45)).isoformat(): (cpi[i][1] / cpi[i - 12][1] - 1) * 100
           for i in range(12, len(cpi))}
    f["cpi_yoy"] = op.ffill(dates, yoy)
    curve, _ = lagged("T10Y3M", 0)
    f["curve"] = op.ffill(dates, curve)
    flags = {
        "萨姆≥0.3": f["sahm"] >= 0.3,
        "初请比低点高20%": f["claims_rise"] >= 0.2,
        "信用利差3月扩大≥0.3": f["baa_chg"] >= 0.3,
        "曲线倒挂": f["curve"] < 0,
        "CPI>4%": f["cpi_yoy"] > 4,
        "10年利率3月升≥0.75": f["y10_chg"] >= 0.75,
    }
    bad = sum(v.astype(int) for v in flags.values())
    f["bad"] = bad
    # 未来 126 天内最大跌幅
    mx = np.full(n, np.nan)
    for i in range(n - 126):
        mx[i] = c[i + 1:i + 127].min() / c[i] - 1
    f["dd126"] = mx
    out = {"flag_share": {k: round(float(v[f["date"] >= "1990-01-01"].mean() * 100), 1) for k, v in flags.items()}}
    print("各恶化信号出现比例%", out["flag_share"])
    print("恶化信号个数分布", {k: int((bad[f["date"] >= "1990-01-01"] == k).sum()) for k in range(7)})

    def stat(m, period="all"):
        a, b = op.PERIODS.get(period, ("1990-01-01", "2099-01-01"))
        sel = m & (f["date"] >= a) & (f["date"] <= b)
        s63 = sel & ~np.isnan(f["fwd63"])
        s126 = sel & ~np.isnan(f["fwd126"])
        sd = sel & ~np.isnan(f["dd126"])
        eps, last = 0, -999
        for i in np.where(sel)[0]:
            if i - last > 21:
                eps += 1
            last = i
        if not s63.sum():
            return {"days": int(sel.sum()), "episodes": eps}
        return {"days": int(sel.sum()), "episodes": eps,
                "share": round(float(sel.sum() / max(1, ((f["date"] >= a) & (f["date"] <= b)).sum()) * 100), 1),
                "fwd63": round(float(f["fwd63"][s63].mean() * 100), 2),
                "hit63": round(float((f["fwd63"][s63] > 0).mean() * 100)),
                "fwd126": round(float(f["fwd126"][s126].mean() * 100), 2) if s126.sum() else None,
                "crash10": round(float((f["dd126"][sd] <= -0.10).mean() * 100)) if sd.sum() else None,
                "crash15": round(float((f["dd126"][sd] <= -0.15).mean() * 100)) if sd.sum() else None}

    allm = np.ones(n, bool)
    out["base"] = {p: stat(allm, p) for p in ("all", "train", "valid", "test")}
    print("对照", out["base"])
    # 四象限网格
    grid = []
    for panic_v, greed_v, greed_gap, kbad in itertools.product([25, 30], [13, 14, 15], [None, 8, 10], [1, 2, 3]):
        panic = f["vix"] >= panic_v
        greed = f["vix"] <= greed_v
        if greed_gap is not None:
            greed = greed | (f["gap"] >= greed_gap)
        macro_bad = bad >= kbad
        q = {"恐慌+基本面好": panic & ~macro_bad, "恐慌+基本面差": panic & macro_bad,
             "乐观+基本面好": greed & ~macro_bad, "乐观+基本面差": greed & macro_bad,
             "中性+基本面好": ~panic & ~greed & ~macro_bad, "中性+基本面差": ~panic & ~greed & macro_bad}
        row = {"params": {"panic_vix": panic_v, "greed_vix": greed_v, "greed_gap": greed_gap, "bad_k": kbad},
               "q": {k: {p: stat(m, p) for p in ("all", "train", "valid", "test")} for k, m in q.items()}}
        grid.append(row)
    out["grid"] = grid
    # 打印关键组合
    for row in grid:
        p = row["params"]
        if p["panic_vix"] == 30 and p["greed_gap"] in (None, 10) and p["greed_vix"] in (13, 14):
            print(p)
            for k, v in row["q"].items():
                a = v["all"]
                print("   ", k, a.get("share"), a.get("episodes"), a.get("fwd63"), a.get("hit63"), a.get("fwd126"),
                      "崩10%:", a.get("crash10"), "崩15%:", a.get("crash15"),
                      "| 训练/验证/近两年 3月:", v["train"].get("fwd63"), v["valid"].get("fwd63"), v["test"].get("fwd63"))
    # 放宽绿灯：回撤 × VIX × 基本面好
    wide = []
    for vx, ddv, kb in itertools.product([20, 22, 25, 28, 30], [-0.05, -0.07, -0.08, -0.10], [1, 2, 3, 7]):
        m = (f["vix"] >= vx) & (f["dd"] <= ddv) & (bad < kb)
        wide.append({"params": {"vix": vx, "dd": ddv, "bad_lt": kb},
                     **{p: stat(m, p) for p in ("all", "train", "valid", "test")}})
    out["wide_green"] = wide
    for w in sorted(wide, key=lambda w: -(min(w["train"].get("fwd63") or -9, w["valid"].get("fwd63") or -9))):
        if w["train"].get("episodes", 0) >= 10:
            print("绿", w["params"], [(p, w[p].get("share"), w[p].get("episodes"), w[p].get("fwd63"), w[p].get("hit63"),
                                       w[p].get("crash10")) for p in ("train", "valid", "test")])
    # 红灯候选：乐观/高位 + 基本面差
    reds = []
    for gv, gg, ddh, kb in itertools.product([None, 13, 15, 17], [None, 5, 8, 10], [None, -0.03], [2, 3, 4]):
        if gv is None and gg is None and ddh is None:
            continue
        m = bad >= kb
        if gv is not None:
            m = m & (f["vix"] <= gv)
        if gg is not None:
            m = m & (f["gap"] >= gg / 100)
        if ddh is not None:
            m = m & (f["dd"] >= ddh)
        reds.append({"params": {"vix_le": gv, "gap_ge": gg, "near_high": ddh, "bad_ge": kb},
                     **{p: stat(m, p) for p in ("all", "train", "valid", "test")}})
    out["red"] = reds
    for r in sorted(reds, key=lambda r: -(min(r["train"].get("crash10") or 0, r["valid"].get("crash10") or 0))):
        if r["train"].get("episodes", 0) >= 6 and r["valid"].get("episodes", 0) >= 3:
            print("红", r["params"], [(p, r[p].get("share"), r[p].get("episodes"), r[p].get("fwd63"), r[p].get("hit63"),
                                       r[p].get("crash10"), r[p].get("crash15")) for p in ("train", "valid", "test")])
    pathlib.Path(__file__).with_name("iter4.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
