"""第 2 轮：在绿灯规则（VIX≥30 且回撤≥10%）触发的日子里，按宏观状态分组，
看看基本面（衰退信号、信用利差扩大）能否区分“好的恐慌”和“还没到底的恐慌”，用来决定补仓力度。"""
import datetime as dt
import json
import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from dashboard import fetch  # noqa: E402
from research import optimize as op  # noqa: E402


def main():
    f = op.build()
    dates = list(f["date"])
    sahm = fetch.fetch_fred("SAHMREALTIME", "1985-01-01")
    # 月度数据约 37 天后才公布
    sahm_av = {(dt.date.fromisoformat(d) + dt.timedelta(days=37)).isoformat(): v for d, v in sahm}
    f["sahm"] = op.ffill(dates, sahm_av)
    green = (f["vix"] >= 30) & (f["dd"] <= -0.10)
    valid = ~np.isnan(f["fwd63"])
    out = {}
    groups = {
        "全部绿灯日": green,
        "萨姆规则 <0.3（无衰退迹象）": green & (f["sahm"] < 0.3),
        "萨姆规则 0.3–0.5": green & (f["sahm"] >= 0.3) & (f["sahm"] < 0.5),
        "萨姆规则 ≥0.5（衰退已开始）": green & (f["sahm"] >= 0.5),
        "信用利差 3 个月扩大 <0.5": green & (f["baa_chg"] < 0.5),
        "信用利差 3 个月扩大 ≥0.5": green & (f["baa_chg"] >= 0.5),
        "10 年期利率 3 个月上升 ≥0.5": green & (f["y10_chg"] >= 0.5),
        "10 年期利率 3 个月下降": green & (f["y10_chg"] < 0),
        "VIX≥30 但回撤 <10%（只恐慌不打折）": (f["vix"] >= 30) & (f["dd"] > -0.10),
        "回撤≥10% 但 VIX<30（打折不恐慌）": (f["vix"] < 30) & (f["dd"] <= -0.10),
        "所有交易日（对照）": np.ones(len(dates), bool),
    }
    for name, m in groups.items():
        s = m & valid & (f["date"] >= "1990-01-01")
        s126 = s & ~np.isnan(f["fwd126"])
        eps, last = [], -999
        for i in np.where(m & (f["date"] >= "1990-01-01"))[0]:
            if i - last > 21:
                eps.append(str(f["date"][i]))
            last = i
        out[name] = {"days": int(s.sum()), "episodes": len(eps),
                     "fwd63": round(float(f["fwd63"][s].mean() * 100), 2) if s.sum() else None,
                     "hit63": round(float((f["fwd63"][s] > 0).mean() * 100)) if s.sum() else None,
                     "fwd126": round(float(f["fwd126"][s126].mean() * 100), 2) if s126.sum() else None,
                     "hit126": round(float((f["fwd126"][s126] > 0).mean() * 100)) if s126.sum() else None,
                     "pain63": round(float(np.nanmean(f["pain63"][s]) * 100), 2) if s.sum() else None,
                     "episodes_list": eps[-15:]}
        print(name, {k: v for k, v in out[name].items() if k != "episodes_list"})
    pathlib.Path(__file__).with_name("iter2.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
