"""第 3 轮：检验最终的三态规则（分训练/验证/最近两年三段）。
绿 = 恐慌且打折：VIX≥30 且距 52 周高点回撤≥10%
红 = 阴跌（回撤≥10% 但 VIX<30）或 过热（高出 150 日均线≥10% 且 VIX≤16）
黄 = 其他"""
import json
import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from research import optimize as op  # noqa: E402
from dashboard import fetch  # noqa: E402
import datetime as dt  # noqa: E402


def main():
    f = op.build()
    sahm = fetch.fetch_fred("SAHMREALTIME", "1985-01-01")
    av = {(dt.date.fromisoformat(d) + dt.timedelta(days=37)).isoformat(): v for d, v in sahm}
    f["sahm"] = op.ffill(list(f["date"]), av)
    bad = (f["sahm"] >= 0.5) | (f["baa_chg"] >= 0.5)
    green = (f["vix"] >= 30) & (f["dd"] <= -0.10)
    grind = (f["vix"] < 30) & (f["dd"] <= -0.10)
    hot = (f["gap"] >= 0.10) & (f["vix"] <= 16)
    yellow = ~green & ~grind & ~hot
    variants = {
        "绿：恐慌且打折": green,
        "红a：阴跌（打折不恐慌）": grind,
        "红a'：阴跌且在 150 日线下": grind & (f["gap"] < 0),
        "红c：阴跌且基本面恶化（萨姆≥0.5 或信用利差扩大≥0.5）": grind & bad,
        "阴跌但基本面没恶化": grind & ~bad,
        "绿且基本面恶化": green & bad,
        "绿且基本面没恶化": green & ~bad,
        "红d：过热且基本面恶化": hot & bad,
        "红b：过热": hot,
        "红（a 或 b）": grind | hot,
        "黄：其他": yellow,
        "全部": np.ones(len(green), bool),
    }
    out = {}
    for name, m in variants.items():
        out[name] = {p: {k: v for k, v in op.metrics(f, m, p).items() if k != "first_days"} for p in op.PERIODS}
        print(name, {p: (r["share"], r["episodes"], round(r["fwd63"] or 0, 2), round(r["hit63"] or 0),
                         round(r["fwd126"] or 0, 2), round(r["pain63"] or 0, 1)) for p, r in out[name].items()})
    pathlib.Path(__file__).with_name("iter3.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
