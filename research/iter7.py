"""第 7 轮：机构期货仓位很低（没什么人做多）之后，标普 500 是否更容易反转上涨？

事先定好的主要检验：资产管理机构的标普期货净多仓处于过去 3 年最低的 10%。
其余（20%、杠杆基金、融资余额、偏高的一端、叠加现有绿灯）只作对照。
避免偷看未来：持仓是周二数据、周五公布，这里等 7 天后才算“知道”；融资余额等到次月 28 日。
"""
import bisect
import json
import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import datetime as dt  # noqa: E402

from dashboard import fetch  # noqa: E402
from research import optimize as op  # noqa: E402


def pctile(vals, n):
    """每个点在过去 n 个点（含自己）里的百分位，0 最低、100 最高。"""
    out = [None] * len(vals)
    for i in range(n - 1, len(vals)):
        w = vals[i - n + 1:i + 1]
        out[i] = sum(v < vals[i] for v in w) / (n - 1) * 100
    return out


def align(dates, known, vals):
    out = np.full(len(dates), np.nan)
    for i, d in enumerate(dates):
        k = bisect.bisect_right(known, d) - 1
        if k >= 0 and vals[k] is not None:
            out[i] = vals[k]
    return out


def main():
    f = op.build()
    dates, c = f["date"], f["close"]
    n = len(c)
    cot = fetch.fetch_cot()
    mg = fetch.fetch_margin()
    print("CFTC", len(cot), cot[-1], "FINRA", len(mg), mg[-1])
    kd = [(dt.date.fromisoformat(r["date"]) + dt.timedelta(days=7)).isoformat() for r in cot]
    am = align(dates, kd, pctile([r["asset_mgr"] for r in cot], 156))
    lv = align(dates, kd, pctile([r["lev_money"] for r in cot], 156))
    km, yoy = [], []
    for i in range(12, len(mg)):
        y, m = map(int, mg[i][0].split("-"))
        km.append(f"{y + (m == 12)}-{m % 12 + 1:02d}-28")
        yoy.append((mg[i][1] / mg[i - 12][1] - 1) * 100)
    my = align(dates, km, yoy)
    green = (f["vix"] >= 25) & (f["dd"] <= -0.07)

    def stat(m, a="2009-06-01", b="2099-01-01"):
        per = (dates >= a) & (dates <= b)
        s = m & per
        r = {"share": round(float(s.sum() / per.sum() * 100), 1)}
        idx, eps = np.where(s)[0], []
        for i in idx:  # 相隔超过 63 个交易日才算新的一次，避免把同一次重复计算
            if not eps or i - eps[-1] > 63:
                eps.append(i)
        r["episodes"] = len(eps)
        for h in (21, 63, 126):
            fw = np.full(n, np.nan)
            fw[:n - h] = c[h:] / c[:n - h] - 1
            v = fw[s]
            v = v[~np.isnan(v)]
            r[f"fwd{h}"] = round(float(v.mean() * 100), 2) if len(v) else None
            r[f"hit{h}"] = round(float((v > 0).mean() * 100)) if len(v) else None
            ev = np.array([fw[i] for i in eps if not np.isnan(fw[i])])
            r[f"ep_fwd{h}"] = round(float(ev.mean() * 100), 2) if len(ev) else None
        r["starts"] = [str(dates[i]) for i in eps]
        return r

    has = ~np.isnan(am)
    sig = {
        "对照：所有交易日": has,
        "【主要检验】资管净多仓 ≤10 百分位": am <= 10,
        "资管净多仓 ≤20 百分位": am <= 20,
        "资管净多仓 ≥80 百分位": am >= 80,
        "资管净多仓 ≥90 百分位": am >= 90,
        "杠杆基金净仓 ≤10 百分位（最空）": lv <= 10,
        "杠杆基金净仓 ≥90 百分位": lv >= 90,
        "两者都 ≤20 百分位": (am <= 20) & (lv <= 20),
        "现有绿灯（VIX≥25 且回撤≥7%）": green & has,
        "现有绿灯 + 资管 ≤20 百分位": green & (am <= 20),
        "现有绿灯 + 资管 >20 百分位": green & (am > 20),
        "资管 ≤20 百分位，但没有绿灯": ~green & (am <= 20),
        "融资余额同比 <-10%": (my < -10) & has,
        "融资余额同比 >30%": (my > 30) & has,
    }
    res = {}
    for k, m in sig.items():
        res[k] = {"all": stat(m), "first": stat(m, b="2017-12-31"), "second": stat(m, a="2018-01-01")}
        print(k)
        for p, r in res[k].items():
            print("   ", p, {x: y for x, y in r.items() if x != "starts"})
    print("主要检验各次起点", res["【主要检验】资管净多仓 ≤10 百分位"]["all"]["starts"])
    pathlib.Path(__file__).with_name("iter7.json").write_text(
        json.dumps({"range": [str(dates[has][0]), str(dates[-1])], "signals": res}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
