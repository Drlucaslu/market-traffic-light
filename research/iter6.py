"""第 6 轮：红灯 = 高位 + 过度乐观（按用户定义）。
高位：收盘创历史新高附近 / 20 日均线创历史新高 / 52 周新高；
乐观：VIX 低、价格比 150 日均线高很多；可选叠加基本面差。
看信号之后 3、6、12 个月的表现：是否明显差于平时、半年内大跌概率是否更高。"""
import itertools
import json
import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from research import iter4  # noqa: E402
from research import optimize as op  # noqa: E402


def main():
    f = op.build()
    op.build = lambda: f
    iter4.main()  # 给 f 加上 bad、dd126 等字段
    c = f["close"]
    n = len(c)
    ath = np.maximum.accumulate(c)
    ma20 = np.convolve(c, np.ones(20) / 20, mode="full")[:n]
    ma20[:19] = np.nan
    ma20_ath = np.fmax.accumulate(np.nan_to_num(ma20, nan=0))
    peaks = {
        "收盘在历史新高 1% 以内": c >= ath * 0.99,
        "收盘创历史新高（当天）": c >= ath,
        "20 日均线创历史新高": ma20 >= ma20_ath - 1e-9,
        "52 周新高 1% 以内": f["dd"] >= -0.01,
    }
    fw252 = np.full(n, np.nan)
    fw252[:n - 252] = c[252:] / c[:n - 252] - 1

    def stat(m, period):
        a, b = op.PERIODS.get(period, ("1990-01-01", "2099-01-01"))
        per = (f["date"] >= a) & (f["date"] <= b)
        sel = m & per
        s = sel & ~np.isnan(f["fwd63"])
        s126 = sel & ~np.isnan(f["fwd126"])
        s252 = sel & ~np.isnan(fw252)
        sd = sel & ~np.isnan(f["dd126"])
        eps, last = 0, -999
        for i in np.where(sel)[0]:
            if i - last > 21:
                eps += 1
            last = i
        if not s.sum():
            return {"share": round(float(sel.sum() / max(1, per.sum()) * 100), 1), "episodes": eps}
        return {"share": round(float(sel.sum() / max(1, per.sum()) * 100), 1), "episodes": eps,
                "fwd63": round(float(f["fwd63"][s].mean() * 100), 2),
                "hit63": round(float((f["fwd63"][s] > 0).mean() * 100)),
                "fwd126": round(float(f["fwd126"][s126].mean() * 100), 2) if s126.sum() else None,
                "fwd252": round(float(fw252[s252].mean() * 100), 2) if s252.sum() else None,
                "crash10": round(float((f["dd126"][sd] <= -0.10).mean() * 100)) if sd.sum() else None}

    base = {p: stat(np.ones(n, bool), p) for p in ("all", "train", "valid", "test")}
    print("对照", base)
    res = []
    for (pk, pm), vlo, gp, kb in itertools.product(peaks.items(), [None, 12, 13, 14, 15, 16],
                                                   [None, 5, 8, 10, 12], [None, 1, 2]):
        m = pm.copy()
        if vlo is not None:
            m &= f["vix"] <= vlo
        if gp is not None:
            m &= f["gap"] >= gp / 100
        if kb is not None:
            m &= f["bad"] >= kb
        r = {"params": {"peak": pk, "vix_le": vlo, "gap_ge": gp, "bad_ge": kb},
             **{p: stat(m, p) for p in ("all", "train", "valid", "test")}}
        res.append(r)
    ok = [r for r in res if r["train"].get("episodes", 0) >= 8 and r["valid"].get("episodes", 0) >= 4
          and r["train"].get("fwd63") is not None and r["valid"].get("fwd63") is not None
          and r["train"]["share"] >= 1.5]
    # 用“3 个月和 6 个月超额收益”在两段里的较差值排序（越负越好）
    def key(r):
        e = []
        for p in ("train", "valid"):
            e.append(max(r[p]["fwd63"] - base[p]["fwd63"], (r[p]["fwd126"] or 0) - base[p]["fwd126"]))
        return max(e)
    ok.sort(key=key)
    for r in ok[:25]:
        print(r["params"], [(p, r[p].get("share"), r[p].get("episodes"), r[p].get("fwd63"), r[p].get("hit63"),
                             r[p].get("fwd126"), r[p].get("fwd252"), r[p].get("crash10")) for p in ("train", "valid", "test")])
    # 用户直觉版本的原始表现
    print("--- 用户直觉版本 ---")
    for r in res:
        p = r["params"]
        if p["gap_ge"] is None and p["bad_ge"] is None and p["vix_le"] in (None, 13, 15):
            print(p, [(q, r[q].get("share"), r[q].get("fwd63"), r[q].get("hit63"), r[q].get("fwd126"),
                       r[q].get("crash10")) for q in ("all", "train", "valid", "test")])
    pathlib.Path(__file__).with_name("iter6.json").write_text(
        json.dumps({"base": base, "top": ok[:40], "all": [r for r in res if r["params"]["gap_ge"] is None
                                                            and r["params"]["bad_ge"] is None]},
                   ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
