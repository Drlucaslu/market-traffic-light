"""回测（Backtest）：用过去约两年的历史数据，逐个交易日重算红绿灯和行为建议。

为了尽量避免"偷看未来"（look-ahead bias），每个序列都按"发布滞后"处理：
比如 10 月的 CPI 要到 11 月中旬才公布，所以回测里 11 月中旬之前看不到它。
局限：
- FRED 上的大多数经济数据是修订后的最终值，当时公布的初值可能不同（萨姆规则用的是实时版本）。
- AAII 只有最近几个月的抓取记录，CNN 恐惧与贪婪指数没有历史，所以回测里情绪列主要靠 VIX 判断。
- ISM PMI 的手动录入不参与回测，企业采购灯用地区联储调查替代口径。
"""
from __future__ import annotations

import bisect
import datetime as dt

from . import score

# 每个序列从"数据所属日期"到"实际公布可用"的大致天数
LAGS = {
    "SAHMREALTIME": 37, "PAYEMS": 37, "CPIAUCSL": 45, "PCEPILFE": 60,
    "GACDFSA066MSFRBPHI": 20, "NOCDFSA066MSFRBPHI": 20, "GACDISA066MSFRBNY": 16,
    "IPG2211S": 47, "UMCSENT": 30, "MICH": 30,
    "IRLTLT01ITM156N": 45, "IRLTLT01DEM156N": 45, "IRLTLT01JPM156N": 45,
    "THREEFYTP10": 7, "ICSA": 5, "WALCL": 1, "WTREGEN": 1,
}

# “加政策与流动性灯”方案的权重（待用户确认）
ALT_WEIGHTS = {**score.WEIGHTS, "rates": 7, "inflation": 7, "trend": 12, "policy": 8}


def _index(series: dict, lags: dict):
    out = {}
    for k, s in series.items():
        lag = lags.get(k, 0)
        avail = [(dt.date.fromisoformat(d[:10]) + dt.timedelta(days=lag)).isoformat() for d, _ in s]
        out[k] = (avail, [tuple(x) for x in s])
    return out


def _cut(idx, day):
    return {k: s[:bisect.bisect_right(avail, day)] for k, (avail, s) in idx.items()}


def _score_from(colors: dict, weights: dict, auction_w, regions, event_on):
    num = den = 0.0
    for k, c in colors.items():
        if c is None or k not in weights:
            continue
        w = auction_w if k == "auction" else weights[k]
        num += w * c
        den += w
    for r in regions.values():
        if r["color"] == score.R:
            num += r["weight"] * 2
            den += r["weight"]
    if not den:
        return None
    return min(2.0, num / den + (score.EVENT_BUMP if event_on else 0))


def _overall(sc):
    return None if sc is None else (score.G if sc < 0.7 else score.Y if sc <= 1.3 else score.R)


def run(raw: dict, aaii_hist: list, days: int = 730, step: int = 1) -> dict:
    fidx = _index(raw.get("fred", {}), LAGS)
    yidx = _index(raw.get("yahoo", {}), {})
    sp = raw["fred"].get("SP500", [])
    start = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    dates = [d for d, _ in sp if d >= start][::step]
    auctions = raw.get("auctions") or []
    rows = []
    for d in dates:
        day = dt.date.fromisoformat(d)
        raw_d = {
            "fred": _cut(fidx, d),
            "yahoo": _cut(yidx, d),
            "auctions": [a for a in auctions
                         if str(a.get("auction_date") or a.get("record_date") or "")[:10] <= d],
            "cnn": None,
        }
        aaii_d = [a for a in aaii_hist if a["date"] <= d]
        res = score.compute(raw_d, {}, aaii_d, today=day)
        colors = {l["key"]: l["color"] for l in res["lamps"]}
        auction_w = next(l["weight"] for l in res["lamps"] if l["key"] == "auction")
        pol = res.get("policy", {}).get("color")
        alt_colors = {**colors, "policy": pol}
        alt_w = ALT_WEIGHTS["auction"] * (2 if auction_w == 12 else 1)
        alt = _score_from(alt_colors, ALT_WEIGHTS, alt_w, res["regions"], res["event_on"])
        col = res["sentiment"]["column"]
        rows.append({
            "date": d,
            "sp500": round(raw_d["fred"]["SP500"][-1][1], 2),
            "vix": raw_d["fred"]["VIXCLS"][-1][1] if raw_d["fred"].get("VIXCLS") else None,
            "score": res["risk_score"], "base": res["base_score"], "overall": res["overall"],
            "event_on": res["event_on"], "column": col,
            "temperature": res["sentiment"]["temperature"],
            "action": res["action"], "action_kind": res["action_kind"],
            "lamps": {**colors, "policy": pol},
            "regions": {k: r["color"] for k, r in res["regions"].items()},
            "alt_score": None if alt is None else round(alt, 3),
            "state": res["state"],
            "cond": res["cond_color"],
            "cond_state": res["cond_state"],
            "old_overall": res["risk_color"],
            "old_action": res["old_action"],
            "old_action_kind": res["old_action_kind"],
        })
    # 往后 3 个月（63 个交易日）标普 500 涨跌幅，用来检验信号
    closes = {d: v for d, v in sp}
    sp_dates = [d for d, _ in sp]
    pos = {d: i for i, d in enumerate(sp_dates)}
    for r in rows:
        i = pos.get(r["date"])
        for n, key in ((21, "fwd1m"), (63, "fwd3m")):
            j = None if i is None else i + n
            r[key] = (round((sp[j][1] / closes[r["date"]] - 1) * 100, 2)
                      if j is not None and j < len(sp) else None)

    def stats(key):
        out = {}
        for r in rows:
            k = r[key]
            if k is None:
                continue
            o = out.setdefault(str(k), {"days": 0, "fwd1m": [], "fwd3m": []})
            o["days"] += 1
            for f in ("fwd1m", "fwd3m"):
                if r[f] is not None:
                    o[f].append(r[f])
        for o in out.values():
            for f in ("fwd1m", "fwd3m"):
                v = o.pop(f)
                o[f + "_avg"] = round(sum(v) / len(v), 2) if v else None
                o[f + "_pos"] = round(sum(1 for x in v if x > 0) / len(v) * 100) if v else None
                o[f + "_n"] = len(v)
        return out

    return {
        "generated_at": dt.datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"),
        "rows": rows,
        "stats": {
            "overall": stats("overall"), "old_overall": stats("old_overall"), "cond": stats("cond"),
            "action_kind": stats("action_kind"), "old_action_kind": stats("old_action_kind"),
            "column": stats("column"),
        },
        "alt_weights": ALT_WEIGHTS,
    }
