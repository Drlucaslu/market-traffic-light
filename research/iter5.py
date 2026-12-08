"""第 5 轮：红灯 = 基本面差 + 趋势已经走坏？（检验“乐观+基本面差”之外的崩盘前兆）"""
import itertools
import json
import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from research import iter4  # noqa: E402
from research import optimize as op  # noqa: E402

captured = {}


def main():
    # 复用第 4 轮的数据构建：临时替换 stat 输出
    orig_build = op.build
    f = orig_build()
    op.build = lambda: f
    iter4.main()  # 计算并写出 iter4.json（同时让 f 带上 bad/dd126 等字段）
    n = len(f["date"])

    def stat(m, period):
        a, b = op.PERIODS.get(period, ("1990-01-01", "2099-01-01"))
        sel = m & (f["date"] >= a) & (f["date"] <= b)
        s = sel & ~np.isnan(f["fwd63"])
        sd = sel & ~np.isnan(f["dd126"])
        eps, last = 0, -999
        for i in np.where(sel)[0]:
            if i - last > 21:
                eps += 1
            last = i
        if not s.sum():
            return {"days": int(sel.sum()), "episodes": eps}
        return {"share": round(float(sel.sum() / max(1, ((f["date"] >= a) & (f["date"] <= b)).sum()) * 100), 1),
                "episodes": eps, "fwd63": round(float(f["fwd63"][s].mean() * 100), 2),
                "hit63": round(float((f["fwd63"][s] > 0).mean() * 100)),
                "crash10": round(float((f["dd126"][sd] <= -0.10).mean() * 100)) if sd.sum() else None,
                "crash15": round(float((f["dd126"][sd] <= -0.15).mean() * 100)) if sd.sum() else None}

    out = []
    for kb, trend, vlo in itertools.product([1, 2, 3], ["below_ma", "below_falling", "dd5", "none"], [None, 20, 25]):
        m = f["bad"] >= kb
        if trend == "below_ma":
            m = m & (f["gap"] < 0)
        elif trend == "below_falling":
            m = m & (f["gap"] < 0) & (f["slope"] < 0)
        elif trend == "dd5":
            m = m & (f["dd"] <= -0.05)
        if vlo is not None:
            m = m & (f["vix"] < vlo)
        out.append({"params": {"bad_ge": kb, "trend": trend, "vix_lt": vlo},
                    **{p: stat(m, p) for p in ("all", "train", "valid", "test")}})
    for r in sorted(out, key=lambda r: -min(r["train"].get("crash10") or 0, r["valid"].get("crash10") or 0))[:15]:
        print("红", r["params"], [(p, r[p].get("share"), r[p].get("episodes"), r[p].get("fwd63"), r[p].get("hit63"),
                                   r[p].get("crash10"), r[p].get("crash15")) for p in ("train", "valid", "test")])
    print("对照", {p: stat(np.ones(n, bool), p) for p in ("train", "valid", "test")})
    pathlib.Path(__file__).with_name("iter5.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
