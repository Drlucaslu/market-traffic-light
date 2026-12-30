"""打分：把原始数据变成 9 盏灯 + 海外/临时事件修正 + 总体风险分 + 行为建议。

阈值、权重全部来自第 1/2 步定稿的调研报告（9 灯版，权重阈值暂不改）。
颜色编码：绿 G=0，黄 Y=1，红 R=2，None=数据缺失。
每盏灯取组成指标里"最差"的颜色（报告中就业灯明确写了取最差者，其他灯沿用同一规则）。
"""
from __future__ import annotations

import datetime as dt
from statistics import mean

G, Y, R = 0, 1, 2
COLOR_NAME = {G: "绿", Y: "黄", R: "红", None: "缺"}

# 9 灯版权重（第 9 灯情绪是单独一条轴，不计入风险分）
WEIGHTS = {"jobs": 13, "inflation": 7, "pmi": 8, "demand": 5, "rates": 7,
           "auction": 6, "credit": 9, "trend": 12, "policy": 8}
# 2026-12-08 用户确认：新增“政策与流动性”灯，权重 8（长期利率 10→7、通胀 9→7、股市趋势 15→12）
REGION_WEIGHTS = {"china": 5, "europe": 4, "japan": 6}
EVENT_BUMP = 0.2

# 2027 年 FOMC（Federal Open Market Committee，联邦公开市场委员会）议息会议，
# 来源：美联储 2026-11-12 公告。10 月那次只讨论策略、不公布利率决定。
FOMC_DATES = [
    ("2026-12-08", "2026-12-09"), ("2027-01-26", "2027-01-27"),
    ("2027-03-16", "2027-03-17"), ("2027-04-27", "2027-04-28"),
    ("2027-06-08", "2027-06-09"), ("2027-07-27", "2027-07-28"),
    ("2027-09-14", "2027-09-15"), ("2027-10-26", "2027-10-27"),
    ("2027-11-16", "2027-11-17"),
]


# ---------- 小工具 ----------

def worst(colors):
    cs = [c for c in colors if c is not None]
    return max(cs) if cs else None


def last(s):
    return s[-1] if s else (None, None)


def ago(s, n):
    """倒数第 n+1 个观测值（n=0 即最新）。"""
    return s[-1 - n] if len(s) > n else None


def yoy_monthly(s):
    """月度序列的同比（%）。"""
    if len(s) < 13:
        return None
    return (s[-1][1] / s[-13][1] - 1) * 100


def sma(vals, n):
    return mean(vals[-n:]) if len(vals) >= n else None


def pct(a, b):
    return (a / b - 1) * 100 if a is not None and b else None


def fmt(v, nd=2, unit=""):
    return "—" if v is None else f"{v:,.{nd}f}{unit}"


def band(v, green_max=None, yellow_max=None, green_min=None, yellow_min=None):
    """通用阈值：越大越危险时用 green_max/yellow_max；越小越危险时用 green_min/yellow_min。"""
    if v is None:
        return None
    if green_max is not None:
        return G if v < green_max else (Y if v <= yellow_max else R)
    return G if v > green_min else (Y if v >= yellow_min else R)


def comp(name, value, date, color, rule, unit="", nd=2, display=None):
    return {"name": name, "value": value, "display": display or fmt(value, nd, unit),
            "date": date, "color": color, "rule": rule}


def series_tail(s, n=260, step=1):
    pts = s[-n:]
    return [[d, round(v, 4)] for d, v in pts[::step]]


def manual_recent(m, days=45):
    if not m or not m.get("date"):
        return None
    try:
        d = dt.date.fromisoformat(m["date"])
    except ValueError:
        return None
    return m if (dt.date.today() - d).days <= days else None


# ---------- 9 盏灯 ----------

def lamp_jobs(f):
    comps = []
    s = f.get("SAHMREALTIME", [])
    if s:
        d, v = last(s)
        comps.append(comp("萨姆规则（Sahm Rule）", v, d, band(v, 0.3, 0.5),
                          "绿 <0.3 / 黄 0.3–0.5 / 红 ≥0.5 个百分点", " 个百分点"))
    s = f.get("PAYEMS", [])
    if len(s) >= 4:
        diffs = [s[-i][1] - s[-i - 1][1] for i in (1, 2, 3)]
        v = mean(diffs)  # 千人
        c = G if v > 100 else (Y if v >= 0 else R)
        comps.append(comp("非农就业 3 个月平均月增（Nonfarm Payrolls，NFP）", v, s[-1][0], c,
                          "绿 >+10 万 / 黄 0–10 万 / 红 <0", display=f"{v / 10:+.1f} 万人/月"))
    s = f.get("ICSA", [])
    if len(s) >= 56:
        vals = [v for _, v in s]
        ma4 = [mean(vals[i - 3:i + 1]) for i in range(3, len(vals))]
        cur = ma4[-1]
        low52 = min(ma4[-52:])
        rise = (cur / low52 - 1) * 100
        c = band(cur, 250000, 300000)
        if rise > 20:
            c = R
        comps.append(comp("初请失业金 4 周平均（Initial Jobless Claims）", cur, s[-1][0], c,
                          "绿 <25 万 / 黄 25–30 万 / 红 >30 万，或比 52 周低点上升 >20%",
                          display=f"{cur / 10000:.1f} 万（比 52 周低点 {rise:+.0f}%）"))
    return comps, series_tail(s, 104) if s else []


def lamp_inflation(f):
    comps = []

    def infl_color(v):
        if v is None:
            return None
        if v > 3.5 or v < 1:
            return R
        if 1.5 <= v <= 2.5:
            return G
        return Y

    for sid, name in [("PCEPILFE", "核心 PCE 同比（Core Personal Consumption Expenditures）"),
                      ("CPIAUCSL", "CPI 同比（Consumer Price Index，消费者物价指数）")]:
        s = f.get(sid, [])
        v = yoy_monthly(s)
        if v is not None:
            comps.append(comp(name, v, s[-1][0], infl_color(v),
                              "绿 1.5%–2.5% / 黄 2.5%–3.5% 或 1%–1.5% / 红 >3.5% 或 <1%", "%"))
    s = f.get("CPIAUCSL", [])
    chart = [[s[i][0], round((s[i][1] / s[i - 12][1] - 1) * 100, 2)]
             for i in range(max(12, len(s) - 36), len(s))] if len(s) > 13 else []
    return comps, chart


def lamp_pmi(f, manual):
    comps = []
    ism = manual_recent(manual.get("ism_manufacturing"))
    srv = manual_recent(manual.get("ism_services"))
    if ism and ism.get("pmi") is not None:
        c = band(ism["pmi"], green_min=52, yellow_min=48)
        if ism.get("new_orders") is not None and ism["new_orders"] < 45:
            c = R
        extra = f"，新订单 {ism['new_orders']}" if ism.get("new_orders") is not None else ""
        comps.append(comp("ISM 制造业 PMI（Purchasing Managers' Index，采购经理人指数）",
                          ism["pmi"], ism["date"], c,
                          "绿 >52 / 黄 48–52 / 红 <48；新订单 <45 为红",
                          display=f"{ism['pmi']}{extra}（手动录入）"))
    if srv and srv.get("pmi") is not None:
        comps.append(comp("ISM 服务业 PMI", srv["pmi"], srv["date"],
                          band(srv["pmi"], green_min=52, yellow_min=48),
                          "绿 >52 / 黄 48–52 / 红 <48", display=f"{srv['pmi']}（手动录入）"))
    # 替代口径：地区联储制造业调查（扩散指数，0 为荣枯线）。ISM 不在 FRED，自动更新只能用它。
    ph = f.get("GACDFSA066MSFRBPHI", [])
    ny = f.get("GACDISA066MSFRBNY", [])
    if not comps and (ph or ny):
        parts = []
        for s in (ph, ny):
            if len(s) >= 3:
                parts.append(mean(v for _, v in s[-3:]))
        if parts:
            v = mean(parts)
            c = band(v, green_min=5, yellow_min=-5)
            no = f.get("NOCDFSA066MSFRBPHI", [])
            if no and no[-1][1] < -10:
                c = R
            d = max(s[-1][0] for s in (ph, ny) if s)
            comps.append(comp("地区联储制造业指数（费城 + 纽约，3 个月平均）", v, d, c,
                              "替代 ISM：绿 >+5 / 黄 −5 至 +5 / 红 <−5；费城新订单 <−10 为红",
                              display=f"{v:+.1f}（0 为荣枯线）"))
            if no:
                comps.append(comp("费城联储新订单指数", no[-1][1], no[-1][0],
                                  R if no[-1][1] < -10 else (Y if no[-1][1] < 0 else G),
                                  "<0 收缩，<−10 为红", nd=1))
    return comps, series_tail(ph, 36) if ph else []


def lamp_demand(f):
    comps = []
    s = f.get("IPG2211S", [])
    if len(s) >= 15:
        v = mean(s[-i][1] / s[-i - 12][1] - 1 for i in (1, 2, 3)) * 100
        c = G if v > 1 else (Y if v >= -2 else R)
        comps.append(comp("发电量同比（Electric Power Generation，3 个月平均）", v, s[-1][0], c,
                          "绿 >+1% / 黄 −2%–+1% / 红 <−2%", "%"))
    s = f.get("UMCSENT", [])
    if len(s) >= 12:
        cur = s[-1][1]
        avg = mean(v for _, v in s[-12:])
        gap = (cur / avg - 1) * 100
        c = G if gap >= 0 else (Y if gap >= -10 else R)
        mich = f.get("MICH", [])
        extra = ""
        if mich:
            extra = f"；1 年通胀预期 {mich[-1][1]:.1f}%"
            if mich[-1][1] > 4:
                c = R
        comps.append(comp("密歇根消费者信心（Consumer Sentiment）", cur, s[-1][0], c,
                          "绿 高于 12 个月均值 / 黄 低 0–10% / 红 低 >10%，或 1 年通胀预期 >4%",
                          display=f"{cur:.1f}（比 12 个月均值 {gap:+.1f}%{extra}）"))
    return comps, series_tail(f.get("IPG2211S", []), 36)


def lamp_rates(f):
    comps = []
    s = f.get("DGS10", [])
    if s:
        d, v = last(s)
        c = band(v, 4.5, 5.0)
        chg = v - s[-64][1] if len(s) > 64 else None
        if chg is not None and chg > 0.75:
            c = R
        comps.append(comp("10 年期美债收益率（10-Year Treasury Yield）", v, d, c,
                          "绿 <4.5% / 黄 4.5%–5.0% / 红 >5.0%，或 3 个月上升 >0.75 个百分点",
                          display=f"{v:.2f}%（3 个月 {chg:+.2f}）" if chg is not None else f"{v:.2f}%"))
    s = f.get("DGS30", [])
    if s:
        d, v = last(s)
        comps.append(comp("30 年期美债收益率", v, d, band(v, 4.8, 5.3),
                          "绿 <4.8% / 黄 4.8%–5.3% / 红 >5.3%", "%"))
    s = f.get("DFII10", [])
    if s:
        d, v = last(s)
        comps.append(comp("10 年期实际利率（TIPS，Treasury Inflation-Protected Securities）",
                          v, d, band(v, 1.5, 2.5), "绿 <1.5% / 黄 1.5%–2.5% / 红 >2.5%", "%"))
    s = f.get("THREEFYTP10", [])
    if s:
        d, v = last(s)
        c = band(v, 0.5, 1.0)
        chg = v - s[-64][1] if len(s) > 64 else None
        if chg is not None and chg > 0.4:
            c = R
        comps.append(comp("10 年期限溢价（Term Premium，Kim-Wright 模型）", v, d, c,
                          "绿 <0.5% / 黄 0.5%–1.0% / 红 >1.0%，或 3 个月上升 >0.4", "%"))
    return comps, series_tail(f.get("DGS10", []), 260, 2)


def _g(row, *keys):
    for k in keys:
        v = row.get(k)
        if v not in (None, "", "null"):
            return v
    return None


def _num(v):
    try:
        return float(str(v).replace(",", "").replace("%", ""))
    except (TypeError, ValueError):
        return None


def lamp_auction(f, auctions, today=None):
    """国债拍卖热度：10/20/30 年期（含增发 reopening），与同期限前 6 次平均比较。"""
    if not auctions:
        return [], [], 6
    rows = []
    for a in auctions:
        if str(_g(a, "inflation_index_security", "tips") or "").lower() in ("yes", "y", "true"):
            continue
        desc = f"{a.get('security_type', '')} {a.get('security_term', '')} {a.get('security_desc', '')}"
        if "TIPS" in desc or "FRN" in desc:
            continue
        if str(a.get("floating_rate", "")).lower() == "yes":
            continue
        btc = _num(_g(a, "bid_to_cover_ratio"))
        hy = _num(_g(a, "high_yield", "high_investment_rate"))
        if btc is None or hy is None:
            continue  # 尚未拍卖
        try:
            iss = dt.date.fromisoformat(_g(a, "issue_date"))
            mat = dt.date.fromisoformat(_g(a, "maturity_date"))
        except (TypeError, ValueError):
            continue
        yrs = (mat - iss).days / 365.25
        term = 10 if 9 <= yrs <= 10.6 else 20 if 19 <= yrs <= 20.6 else 30 if 29 <= yrs <= 30.6 else None
        if term is None:
            continue
        total = _num(_g(a, "total_accepted", "total_accepted_amt", "offering_amt"))
        ind = _num(_g(a, "indirect_bid_pct_accepted"))
        if ind is None:
            iv = _num(_g(a, "indirect_bidder_accepted"))
            ind = iv / total * 100 if iv is not None and total else None
        pd_ = _num(_g(a, "primary_dealer_pct_accepted"))
        if pd_ is None:
            pv = _num(_g(a, "primary_dealer_accepted"))
            pd_ = pv / total * 100 if pv is not None and total else None
        adate = _g(a, "auction_date", "record_date")
        if not adate:
            continue
        rows.append({"date": str(adate)[:10], "term": term, "btc": btc,
                     "yield": hy, "indirect": ind, "dealer": pd_,
                     "label": _g(a, "security_term")})
    rows.sort(key=lambda r: r["date"])
    fred_key = {10: "DGS10", 20: "DGS20", 30: "DGS30"}
    scored = []
    for term in (10, 20, 30):
        rs = [r for r in rows if r["term"] == term]
        for i in range(6, len(rs)):
            r, prev = rs[i], rs[i - 6:i]
            avg_btc = mean(p["btc"] for p in prev)
            ind_prev = [p["indirect"] for p in prev if p["indirect"] is not None]
            pd_prev = [p["dealer"] for p in prev if p["dealer"] is not None]
            # 尾差近似：中标利率 − 拍卖日收盘收益率（真正的预发行 WI 利率无免费来源）
            closes = [v for d, v in f.get(fred_key[term], []) if d <= r["date"]]
            tail = (r["yield"] - closes[-1]) * 100 if closes else None
            d_btc = r["btc"] - avg_btc
            d_ind = r["indirect"] - mean(ind_prev) if ind_prev and r["indirect"] is not None else None
            d_pd = r["dealer"] - mean(pd_prev) if pd_prev and r["dealer"] is not None else None
            if ((tail is not None and tail >= 2) or d_btc < -0.15
                    or (d_ind is not None and d_ind < -5) or (d_pd is not None and d_pd > 5)):
                c = R
            elif (tail is None or tail <= 0) and d_btc >= 0:
                c = G
            else:
                c = Y
            r.update({"tail": tail, "avg_btc": avg_btc, "d_btc": d_btc, "d_ind": d_ind,
                      "d_pd": d_pd, "color": c})
            scored.append(r)
    scored.sort(key=lambda r: r["date"])
    cutoff = ((today or dt.date.today()) - dt.timedelta(days=75)).isoformat()
    comps = []
    for term in (10, 20, 30):
        rs = [r for r in scored if r["term"] == term and r["date"] >= cutoff]
        if not rs:
            continue
        r = rs[-1]
        parts = [f"投标倍数 {r['btc']:.2f}（6 次平均 {r['avg_btc']:.2f}）"]
        if r["tail"] is not None:
            parts.append(f"尾差≈{r['tail']:+.1f} 基点")
        if r["indirect"] is not None:
            parts.append(f"间接投标 {r['indirect']:.1f}%"
                         + (f"（{r['d_ind']:+.1f}）" if r["d_ind"] is not None else ""))
        if r["dealer"] is not None:
            parts.append(f"一级交易商 {r['dealer']:.1f}%"
                         + (f"（{r['d_pd']:+.1f}）" if r["d_pd"] is not None else ""))
        comps.append(comp(f"{term} 年期拍卖（{r['label']}，中标 {r['yield']:.3f}%）", r["btc"],
                          r["date"], r["color"],
                          "绿 尾差≤0 且倍数不低于均值 / 黄 尾差 0–2 基点或倍数低 0–0.15 / "
                          "红 尾差≥2 基点、倍数低 >0.15、间接投标低 >5 或交易商高 >5 个百分点",
                          display="；".join(parts)))
    weight = 6
    recent = [r for r in scored if r["date"] >= cutoff]
    if len(recent) >= 2 and recent[-1]["color"] == R and recent[-2]["color"] == R:
        weight = 12  # 连续两场长期限拍卖红灯，权重加倍
    chart = [[r["date"], round(r["btc"], 2)] for r in scored if r["term"] == 10][-18:]
    return comps, chart, weight


def lamp_credit(f):
    comps = []
    s = f.get("BAMLH0A0HYM2", [])
    if s:
        d, v = last(s)
        c = band(v, 4.0, 5.5)
        chg = v - s[-22][1] if len(s) > 22 else None
        if chg is not None and chg > 1:
            c = R
        comps.append(comp("高收益债信用利差（High Yield OAS，Option-Adjusted Spread）", v, d, c,
                          "绿 <4% / 黄 4%–5.5% / 红 >5.5%，或 1 个月扩大 >1 个百分点",
                          display=f"{v:.2f}%（1 个月 {chg:+.2f}）" if chg is not None else f"{v:.2f}%"))
    s = f.get("T10Y3M", [])
    if s:
        d, v = last(s)
        recent_inv = any(x < 0 for _, x in s[-126:])
        if v < 0:
            c = R
        elif v <= 0.5 or recent_inv:
            c = Y
        else:
            c = G
        note = "（近半年曾倒挂后转正）" if recent_inv and v > 0 else ""
        comps.append(comp("收益率曲线 10 年减 3 个月（Yield Curve）", v, d, c,
                          "绿 >+0.5% 且平稳 / 黄 0–0.5% 或倒挂后转正 / 红 倒挂 <0",
                          display=f"{v:+.2f}%{note}"))
    return comps, series_tail(f.get("BAMLH0A0HYM2", []), 260, 2)


def trend_stats(f):
    s = f.get("SP500", [])
    if len(s) < 260:
        return None
    vals = [v for _, v in s]
    ma150 = [mean(vals[i - 149:i + 1]) for i in range(len(vals) - 300, len(vals))] \
        if len(vals) >= 450 else [mean(vals[i - 149:i + 1]) for i in range(149, len(vals))]
    p, m = vals[-1], ma150[-1]
    slope = (ma150[-1] / ma150[-21] - 1) * 100
    hi = max(vals[-252:])
    return {"date": s[-1][0], "price": p, "ma150": m, "ma200": sma(vals, 200),
            "gap": (p / m - 1) * 100, "slope": slope, "high": hi,
            "dd": (p / hi - 1) * 100, "ma_series": ma150}


def lamp_trend(f, y, ts):
    comps = []
    chart = []
    if ts:
        gap, slope = ts["gap"], ts["slope"]
        flat = abs(slope) < 0.5
        if abs(gap) <= 3 or flat:
            c = Y
        elif gap > 0 and slope > 0:
            c = G
        elif gap < 0 and slope < 0:
            c = R
        else:
            c = Y
        stage = ("第 2 阶段 上升" if gap > 0 and slope > 0.5 else
                 "第 4 阶段 下跌" if gap < 0 and slope < -0.5 else
                 "第 3 阶段 做顶（均线走平）" if flat and ts["dd"] < -3 else
                 "第 1 阶段 筑底 / 横盘（均线走平）" if flat else "过渡")
        comps.append(comp("标普 500 vs 150 日均线（150-Day Moving Average）", gap, ts["date"], c,
                          "绿 价格在均线上方且均线向上 / 黄 价格在均线 ±3% 内或均线走平 / 红 跌破且均线向下",
                          display=f"{ts['price']:,.0f}，均线 {ts['ma150']:,.0f}，偏离 {gap:+.1f}%，"
                                  f"均线 20 日 {slope:+.2f}%（{stage}）"))
        comps.append(comp("距 52 周高点回撤（Drawdown）", ts["dd"], ts["date"],
                          band(ts["dd"], green_min=-5, yellow_min=-10),
                          "绿 >−5% / 黄 −5% 至 −10% / 红 <−10%（<−20% 为熊市）", "%", 1))
        s = f.get("SP500", [])
        ma = ts["ma_series"]
        n = min(260, len(ma))
        chart = [[s[-n + i][0], round(s[-n + i][1], 1), round(ma[-n + i], 1)] for i in range(n)]
    rsp, spy = y.get("RSP", []), y.get("SPY", [])
    if len(rsp) > 70 and len(spy) > 70:
        sd = dict(spy)
        ratio = [(d, v / sd[d]) for d, v in rsp if d in sd]
        if len(ratio) > 64:
            chg = (ratio[-1][1] / ratio[-64][1] - 1) * 100
            if chg >= -1:
                c = G
            elif chg < -3 and ts and ts["gap"] < 0:
                c = R
            else:
                c = Y
            comps.append(comp("市场宽度：等权 RSP ÷ 市值加权 SPY（Market Breadth）", chg, ratio[-1][0], c,
                              "绿 3 个月走平或上升 / 黄 持续下降 / 红 快速下降（<−3%）且指数跌破均线",
                              display=f"3 个月 {chg:+.1f}%"))
    return comps, chart


def sentiment(f, y, cnn, aaii, ts):
    comps = []
    temps = []
    vix = f.get("VIXCLS", [])
    v = vix[-1][1] if vix else None
    if v is not None:
        lab = ("极度恐慌" if v > 40 else "恐慌" if v > 30 else "紧张" if v > 20
               else "正常" if v >= 13 else "过度乐观")
        comps.append(comp("VIX 恐慌指数（CBOE Volatility Index）", v, vix[-1][0], None,
                          "<13 过度乐观 / 13–20 正常 / 20–30 紧张 / >30 恐慌 / >40 极度恐慌",
                          display=f"{v:.2f}（{lab}）"))
        temps.append(max(0, min(100, (40 - v) / 28 * 100)))
    v3 = f.get("VXVCLS", [])
    if vix and v3:
        d3 = dict(v3)
        common = [d for d, _ in vix if d in d3]
        if common:
            dd = common[-1]
            r = dict(vix)[dd] / d3[dd]
            lab = "恐慌" if r > 1 else "紧张" if r >= 0.9 else "平静"
            comps.append(comp("VIX 期限结构（VIX ÷ VIX3M）", r, dd, None,
                              "<0.9 平静 / 0.9–1.0 紧张 / >1.0 恐慌（倒挂）", display=f"{r:.2f}（{lab}）"))
            temps.append(max(0, min(100, (1.1 - r) / 0.3 * 100)))
    spread = None
    if aaii:
        a = aaii[-1]
        spread = a["spread"]
        lab = "过度乐观" if spread > 30 else "过度悲观" if spread < -20 else "正常"
        comps.append(comp("AAII 散户情绪：看多减看空（American Association of Individual Investors）",
                          spread, a["date"], None, ">+30 过度乐观 / −20 至 +30 正常 / <−20 过度悲观",
                          display=f"{spread:+.1f}（看多 {a['bull']:.1f}%，看空 {a['bear']:.1f}%，{lab}）"))
        temps.append(max(0, min(100, (spread + 40) / 80 * 100)))
    if cnn and cnn.get("put_call"):
        pc = cnn["put_call"]
        pv = pc[-1][1]
        lab = "过度乐观" if pv < 0.5 else "过度悲观" if pv > 1.0 else "正常"
        comps.append(comp("看跌/看涨期权比率（Put/Call Ratio，CNN 口径 5 日平均）", pv, pc[-1][0], None,
                          "<0.5 过度乐观 / >1.0 过度悲观", display=f"{pv:.2f}（{lab}）"))
    if cnn and cnn.get("score") is not None:
        sc = cnn["score"]
        lab = ("极度恐惧" if sc < 25 else "恐惧" if sc < 45 else "中性" if sc <= 55
               else "贪婪" if sc <= 75 else "极度贪婪")
        d = (cnn.get("timestamp") or "")[:10] or None
        comps.append(comp("CNN 恐惧与贪婪指数（Fear & Greed Index）", sc, d, None,
                          "<25 极度恐惧 / 25–45 恐惧 / 45–55 中性 / 55–75 贪婪 / >75 极度贪婪",
                          display=f"{sc:.0f}（{lab}）"))
        temps.append(sc)
    move = y.get("^MOVE", [])
    if move:
        mv = move[-1][1]
        comps.append(comp("债市波动率 MOVE 指数（Merrill Lynch Option Volatility Estimate）", mv,
                          move[-1][0], None, "<100 正常 / 100–130 紧张 / >130 恐慌（只作参考）", nd=1))
    overheat = ts is not None and ts["gap"] > 12
    panic = (v is not None and v > 30) or (spread is not None and spread < -20)
    optimism = (v is not None and v < 13) or (spread is not None and spread > 30) or overheat
    col = "panic" if panic else "optimism" if optimism else "neutral"
    reasons = []
    if v is not None and v > 30:
        reasons.append(f"VIX {v:.1f} > 30")
    if spread is not None and spread < -20:
        reasons.append(f"AAII 差值 {spread:+.0f} < −20")
    if v is not None and v < 13:
        reasons.append(f"VIX {v:.1f} < 13")
    if spread is not None and spread > 30:
        reasons.append(f"AAII 差值 {spread:+.0f} > +30")
    if overheat:
        reasons.append(f"标普高出 150 日均线 {ts['gap']:.1f}% > 12%")
    composite = round(mean(temps)) if temps else None
    # 温度计优先用 CNN 官方恐惧与贪婪指数（直接取自 CNN），拿不到时才用自制综合分
    if cnn and cnn.get("score") is not None:
        temp, temp_src = round(cnn["score"]), "CNN 恐惧与贪婪指数（官方数据）"
    else:
        temp, temp_src = composite, "自制综合分（CNN 数据缺失时的替代）"
    return {"components": comps, "column": col, "reasons": reasons, "temperature": temp,
            "temp_source": temp_src, "composite": composite,
            "chart": series_tail(vix, 260, 2)}


# ---------- 海外与临时事件 ----------

def regions(f, manual):
    out = {}
    # 中国
    comps = []
    s = f.get("DEXCHUS", [])
    if len(s) > 22:
        chg = pct(s[-1][1], s[-22][1])
        comps.append(comp("人民币汇率 1 个月变化（USD/CNY 上升 = 人民币贬值）", chg, s[-1][0],
                          R if chg > 2 else Y if chg > 1 else G, "人民币 1 个月贬值 >2% 为红", "%"))
    nbs = manual.get("china_nbs_pmi") or []
    if nbs:
        vals = [x["value"] for x in nbs[-3:]]
        c = R if len(vals) == 3 and all(x < 49 for x in vals) else (Y if vals[-1] < 50 else G)
        comps.append(comp("国家统计局制造业 PMI（手动录入）", vals[-1], nbs[-1].get("month"), c,
                          "连续 3 个月 <49 为红", nd=1))
    out["china"] = {"name": "中国", "components": comps}
    # 欧洲
    comps = []
    it, de = f.get("IRLTLT01ITM156N", []), f.get("IRLTLT01DEM156N", [])
    if it and de:
        dd = dict(de)
        common = [d for d, _ in it if d in dd]
        if common:
            d = common[-1]
            sp = dict(it)[d] - dd[d]
            comps.append(comp("意大利减德国 10 年期国债利差（BTP-Bund Spread，月度）", sp, d,
                              R if sp > 2.5 else Y if sp > 1.5 else G, "绿 <1.5 / 黄 1.5–2.5 / 红 >2.5 个百分点",
                              " 个百分点"))
    ep = manual_recent(manual.get("euro_pmi"), 60)
    if ep:
        comps.append(comp("欧元区 HCOB 综合 PMI（手动录入）", ep["value"], ep["date"],
                          R if ep["value"] < 47 else Y if ep["value"] < 50 else G, "<47 为红", nd=1))
    out["europe"] = {"name": "欧洲", "components": comps}
    # 日本
    comps = []
    s = f.get("IRLTLT01JPM156N", [])
    if len(s) > 2:
        chg = s[-1][1] - s[-2][1]
        comps.append(comp("日本 10 年期国债收益率（JGB，月度）", s[-1][1], s[-1][0],
                          R if chg > 0.3 else Y if chg > 0.15 else G,
                          "1 个月上升 >0.3 个百分点为红", display=f"{s[-1][1]:.2f}%（1 个月 {chg:+.2f}）"))
    s = f.get("DEXJPUS", [])
    if len(s) > 22:
        chg = pct(s[-1][1], s[-22][1])  # 负数 = 日元升值
        comps.append(comp("美元兑日元 1 个月变化（USD/JPY 下跌 = 日元升值）", chg, s[-1][0],
                          R if chg < -5 else Y if chg < -3 else G,
                          "日元 1 个月升值 >5% 为红（套息交易平仓风险）", "%"))
    out["japan"] = {"name": "日本", "components": comps}
    for k, r in out.items():
        r["color"] = worst(c["color"] for c in r["components"])
        r["weight"] = REGION_WEIGHTS[k]
    return out


def events(f, today):
    items = []
    s = f.get("DCOILWTICO", [])
    if len(s) > 64:
        chg = pct(s[-1][1], s[-64][1])
        items.append({"name": "油价冲击：WTI 原油 3 个月涨幅（West Texas Intermediate）",
                      "display": f"{s[-1][1]:.1f} 美元，3 个月 {chg:+.1f}%", "on": chg > 30,
                      "rule": ">30% 触发", "date": s[-1][0]})
    s = f.get("USEPUINDXD", [])
    if len(s) > 400:
        vals = [v for _, v in s]
        ma30 = [mean(vals[i - 29:i + 1]) for i in range(29, len(vals))][-1260:]
        cur = ma30[-1]
        p90 = sorted(ma30)[int(len(ma30) * 0.9)]
        items.append({"name": "政策不确定性：EPU 指数 30 日平均（Economic Policy Uncertainty）",
                      "display": f"{cur:.0f}（5 年 90% 分位 {p90:.0f}）", "on": cur > p90,
                      "rule": "处于过去 5 年最高 10% 时触发", "date": s[-1][0]})
    reminders = []
    for d1, d2 in FOMC_DATES:
        days = (dt.date.fromisoformat(d2) - today).days
        if -1 <= days <= 10:
            reminders.append(f"美联储议息会议（FOMC）{d1} 至 {d2}，结果在 {d2} 公布（距今 {days} 天）")
    return items, reminders


# ---------- 政策与流动性（观察面板，不计入风险分） ----------

def _asof(s, d):
    vals = [v for dd, v in s if dd <= d]
    return vals[-1] if vals else None


def policy_liquidity(f):
    comps = []
    exp = None
    d2, ff = f.get("DGS2", []), f.get("DFF", [])
    if d2 and ff:
        gap = d2[-1][1] - _asof(ff, d2[-1][0])
        exp = "cut" if gap < -0.25 else "hike" if gap > 0.25 else "hold"
        lab = {"cut": "市场押注降息", "hike": "市场押注加息", "hold": "市场预期按兵不动"}[exp]
        comps.append(comp("降息/加息预期：2 年期美债收益率 − 联邦基金利率", gap, d2[-1][0], None,
                          "< −0.25 预期降息 / −0.25 至 +0.25 观望 / > +0.25 预期加息",
                          display=f"{gap:+.2f} 个百分点（2 年期 {d2[-1][1]:.2f}%，联邦基金 "
                                  f"{_asof(ff, d2[-1][0]):.2f}%，{lab}）"))
    w, t, r = f.get("WALCL", []), f.get("WTREGEN", []), f.get("RRPONTSYD", [])
    chart = []
    liq_chg = None
    if w and t and r:
        def net(d):
            a, b, c = _asof(w, d), _asof(t, d), _asof(r, d)
            # WALCL、WTREGEN 单位是百万美元，RRPONTSYD 是十亿美元；统一成十亿美元
            return None if None in (a, b, c) else a / 1000 - b / 1000 - c
        dates = [d for d, _ in w][-80:]
        chart = [[d, round(net(d) / 1000, 3)] for d in dates if net(d) is not None]  # 万亿美元
        if len(chart) > 13:
            cur, prev = chart[-1][1], chart[-14][1]
            liq_chg = (cur / prev - 1) * 100
            lab = "增加" if liq_chg > 1 else "减少" if liq_chg < -1 else "大致持平"
            comps.append(comp("净流动性（Net Liquidity）= 美联储总资产 − TGA − 逆回购", cur, chart[-1][0], None,
                              "13 周变化 > +1% 视为流动性增加，< −1% 视为减少",
                              display=f"{cur:.2f} 万亿美元，13 周 {liq_chg:+.1f}%（{lab}）"))
    sahm = f.get("SAHMREALTIME", [])
    hy = f.get("BAMLH0A0HYM2", [])
    recession = (sahm and sahm[-1][1] >= 0.5) or (hy and hy[-1][1] > 5.5)
    if exp == "cut":
        regime = ("救火式宽松：衰退信号已亮，降息不当作利好，先防守" if recession else
                  "预防式宽松：降息预期升温且无衰退信号，对股市估值偏利好")
    elif exp == "hike":
        regime = "紧缩：市场预期继续加息，估值承压"
    elif exp == "hold":
        regime = "观望：利率方向未明"
    else:
        regime = "数据不足"
    # 计分方案（待用户确认权重）：绿=预防式宽松且流动性不减；红=预期加息且流动性减少，或救火式宽松
    liq_down = liq_chg is not None and liq_chg < -1
    if exp is None:
        color = None
    elif exp == "cut" and recession:
        color = R
    elif exp == "cut" and not liq_down:
        color = G
    elif exp == "hike" and liq_down:
        color = R
    else:
        color = Y
    if liq_chg is not None:
        regime += "；流动性" + ("在增加" if liq_chg > 1 else "在减少" if liq_chg < -1 else "大致持平")
    return {"components": comps, "regime": regime, "chart": chart, "color": color}


# ---------- 合成 ----------

MATRIX = {
    (G, "panic"): ("积极补仓，分 3 批", "buy"),
    (G, "neutral"): ("按计划定投或持有", "hold"),
    (G, "optimism"): ("持有，不追高", "hold"),
    (Y, "panic"): ("小幅补仓（计划量的 1/3）", "buy"),
    (Y, "neutral"): ("持有，暂停加仓", "hold"),
    (Y, "optimism"): ("适度减仓，做再平衡", "sell"),
    (R, "panic"): ("分批逆向补仓：先投计划量的 1/4，满足任意两条“恐慌见顶”信号后再加 1/4", "buy"),
    (R, "neutral"): ("减仓到防守仓位", "sell"),
    (R, "optimism"): ("明显减仓", "sell"),
}


def panic_top_signals(f, aaii_hist, ts):
    sig = []
    vix = [v for _, v in f.get("VIXCLS", [])]
    if len(vix) > 60:
        ok = max(vix[-60:]) > 30 and all(x < 25 for x in vix[-3:])
        sig.append({"name": "VIX 冲过 30 后回落，连续 3 天收在 25 以下", "on": ok,
                    "detail": f"近 60 日最高 {max(vix[-60:]):.1f}，最近 3 天 {', '.join(f'{x:.1f}' for x in vix[-3:])}"})
    hy = [v for _, v in f.get("BAMLH0A0HYM2", [])]
    if len(hy) > 60:
        drop = max(hy[-60:]) - hy[-1]
        sig.append({"name": "高收益债利差从高点收窄 0.5 个百分点以上", "on": drop >= 0.5,
                    "detail": f"近 60 日高点 {max(hy[-60:]):.2f}%，现在 {hy[-1]:.2f}%，收窄 {drop:.2f}"})
    if aaii_hist:
        sp = [a["spread"] for a in aaii_hist[-9:]]
        ok = len(sp) >= 2 and min(sp[:-1]) < -20 and sp[-1] > 0
        sig.append({"name": "AAII 看多减看空从 −20 以下回升转正", "on": ok,
                    "detail": "最近几周：" + "、".join(f"{x:+.0f}" for x in sp[-6:])})
    if ts:
        ok = ts["gap"] > 0 or ts["slope"] >= 0
        sig.append({"name": "标普 500 重新站上 150 日均线，或均线停止下行", "on": ok,
                    "detail": f"偏离均线 {ts['gap']:+.1f}%，均线 20 日变化 {ts['slope']:+.2f}%"})
    return sig


# ---------- 总信号灯（2026-12-08 第三版，经 1990 年以来数据参数搜索确定，见 research/） ----------
# 基本面恶化信号（6 个，计数）：萨姆规则≥0.3、初请 4 周均值比 52 周低点高 20%、Baa 信用利差 3 个月扩大≥0.3、
#   收益率曲线倒挂（10 年减 3 个月<0）、CPI 同比>4%、10 年期利率 3 个月上升≥0.75。≥2 个算“基本面差”。
# 绿 = 恐慌且打折：VIX≥25 且回撤≥7%。其中 VIX≥30、回撤≥10% 且基本面不差 = 强绿。
# 红 = 高位 + 过度乐观（用户定义，2026-12-08 第四版）：标普 20 日均线创历史新高 且 VIX≤15。
#   2015 年以来之后 3 个月平均约 0%（平时 +3%），所以红灯 = 暂停加仓、不追高、超配部分再平衡，不是清仓。
# 黄 = 其他；其中“破位警示”（基本面差 + 跌破 150 日均线 + VIX<25）下跌风险最高，“过热”提示不追高。
GREEN_VIX, GREEN_DD = 25, -7
STRONG_VIX, STRONG_DD = 30, -10
RED_VIX = 25          # 破位警示：VIX 低于此值（还没恐慌）
EUPH_VIX = 15         # 红灯：VIX ≤ 15 算过度乐观
HOT_GAP, HOT_VIX = 10, 16
BAD_K = 2


def macro_flags(f):
    flags = []
    s = f.get("SAHMREALTIME", [])
    v = s[-1][1] if s else None
    flags.append(("萨姆规则 ≥ 0.3（失业率开始上升）", None if v is None else v >= 0.3,
                  "—" if v is None else f"{v:+.2f}"))
    s = f.get("ICSA", [])
    if len(s) >= 56:
        vals = [x for _, x in s]
        ma4 = [mean(vals[i - 3:i + 1]) for i in range(3, len(vals))]
        rise = (ma4[-1] / min(ma4[-52:]) - 1) * 100
        flags.append(("初请失业金 4 周均值比 52 周低点高 ≥ 20%", rise >= 20, f"{rise:+.0f}%"))
    else:
        flags.append(("初请失业金 4 周均值比 52 周低点高 ≥ 20%", None, "—"))
    s = f.get("BAA10Y", [])
    chg = s[-1][1] - s[-64][1] if len(s) > 64 else None
    flags.append(("Baa 公司债信用利差 3 个月扩大 ≥ 0.3", None if chg is None else chg >= 0.3,
                  "—" if chg is None else f"{chg:+.2f}"))
    s = f.get("T10Y3M", [])
    v = s[-1][1] if s else None
    flags.append(("收益率曲线倒挂（10 年减 3 个月 < 0）", None if v is None else v < 0,
                  "—" if v is None else f"{v:+.2f}"))
    v = yoy_monthly(f.get("CPIAUCSL", []))
    flags.append(("CPI 同比 > 4%", None if v is None else v > 4, "—" if v is None else f"{v:.1f}%"))
    s = f.get("DGS10", [])
    chg = s[-1][1] - s[-64][1] if len(s) > 64 else None
    flags.append(("10 年期利率 3 个月上升 ≥ 0.75", None if chg is None else chg >= 0.75,
                  "—" if chg is None else f"{chg:+.2f}"))
    return [{"name": n, "on": bool(o), "known": o is not None, "detail": d} for n, o, d in flags]


def market_state(f, ts):
    """两套灯（2026-12-08 第五版，按用户要求拆分）：
    买入信号灯（看情绪和价格位置）：绿 = 恐慌 + 打折；红 = 高位 + 过度乐观；黄 = 其他。
    市场状况灯（看基本面和趋势）：红 = 基本面差 + 跌破 150 日均线；绿 = 基本面不差 + 在均线上方且均线向上；黄 = 其他。
    操作建议 = 买入信号灯决定方向，市场状况灯决定力度。"""
    vix = f.get("VIXCLS", [])
    v = vix[-1][1] if vix else None
    dd = ts["dd"] if ts else None
    gap = ts["gap"] if ts else None
    slope = ts["slope"] if ts else None
    flags = macro_flags(f)
    nbad = sum(1 for x in flags if x["on"])
    bad = nbad >= BAD_K
    panic = v is not None and v >= GREEN_VIX
    strong = v is not None and v >= STRONG_VIX and dd is not None and dd <= STRONG_DD
    discount = dd is not None and dd <= GREEN_DD
    hot = gap is not None and v is not None and gap >= HOT_GAP and v <= HOT_VIX
    broken = gap is not None and gap < 0
    rising = gap is not None and gap > 0 and slope is not None and slope > 0
    sp = [x for _, x in f.get("SP500", [])]
    ma20 = [mean(sp[i - 19:i + 1]) for i in range(19, len(sp))] if len(sp) > 40 else []
    ma20_ath = bool(ma20) and ma20[-1] >= max(ma20) - 1e-9
    ma20_gap = (ma20[-1] / max(ma20) - 1) * 100 if ma20 else None
    euphoric = v is not None and v <= EUPH_VIX

    buy_checks = [
        {"name": f"恐慌：VIX ≥ {GREEN_VIX}（≥ {STRONG_VIX} 为强烈恐慌）", "on": panic,
         "detail": "—" if v is None else f"现在 {v:.1f}"},
        {"name": f"打折：标普距 52 周高点回撤 ≥ {-GREEN_DD}%（≥ {-STRONG_DD}% 为深度打折）", "on": discount,
         "detail": "—" if dd is None else f"现在 {dd:+.1f}%"},
        {"name": "高位：标普 20 日均线创历史新高", "on": ma20_ath,
         "detail": "—" if ma20_gap is None else ("正在创新高" if ma20_ath else f"距历史最高 {ma20_gap:+.1f}%")},
        {"name": f"过度乐观：VIX ≤ {EUPH_VIX}", "on": euphoric, "detail": "—" if v is None else f"现在 {v:.1f}"},
    ]
    cond_checks = [
        {"name": f"基本面差：6 个恶化信号中亮了 ≥ {BAD_K} 个", "on": bad,
         "detail": f"亮了 {nbad} 个" + (f"：{'、'.join(x['name'].split('（')[0] for x in flags if x['on'])}" if nbad else "")},
        {"name": "趋势破位：标普跌破 150 日均线", "on": broken,
         "detail": "—" if gap is None else f"偏离均线 {gap:+.1f}%"},
        {"name": "趋势向上：在 150 日均线上方且均线上升", "on": rising,
         "detail": "—" if slope is None else f"均线 20 日变化 {slope:+.2f}%"},
    ]
    res = {"buy_checks": buy_checks, "cond_checks": cond_checks, "checks": buy_checks + cond_checks,
           "bad": bad, "nbad": nbad, "macro_flags": flags}
    if v is None or dd is None:
        return {**res, "color": None, "state": "数据不足", "cond_color": None, "cond_state": "数据不足",
                "action": "数据不足", "kind": "hold"}

    # 买入信号灯
    if panic and discount:
        buy, buy_state = G, ("强绿：深度恐慌 + 深度打折" if strong else "绿灯：恐慌 + 打折")
    elif ma20_ath and euphoric:
        buy, buy_state = R, "红灯：高位 + 过度乐观"
    else:
        buy, buy_state = Y, ("黄灯：过热" if hot else "黄灯：打折但不恐慌" if discount else "黄灯：正常")
    # 市场状况灯
    if bad and broken:
        cond, cond_state = R, "红灯：基本面差 + 趋势破位"
    elif not bad and rising:
        cond, cond_state = G, "绿灯：基本面不差 + 趋势向上"
    else:
        cond, cond_state = Y, ("黄灯：基本面差但趋势未破" if bad else "黄灯：趋势走平或偏弱" if not rising else "黄灯")

    # 操作建议：买入灯定方向，状况灯定力度
    if buy == G:
        if cond == R or bad:
            action = "试探性补仓：先投计划量的 1/4，满足任意两条“恐慌见顶”信号后再加 1/4（基本面差，历史上之后可能还会再跌）"
        elif strong:
            action = "积极补仓，分 3 批，每批计划量的 1/3（历史上 3 个月后平均 +11%，9 成上涨）"
        else:
            action = "补仓计划量的 1/2，分 2 批（历史上 3 个月后平均 +6.5%，约 77% 上涨）"
        kind = "buy"
    elif buy == R:
        if cond == R or bad:
            action, kind = "暂停加仓；把超配部分减到目标仓位下限，留现金等下一次恐慌", "sell"
        else:
            action, kind = "暂停加仓、不追高；超出目标仓位的部分可以再平衡（不是清仓）", "sell"
    else:
        if cond == R and v < RED_VIX:
            action, kind = "暂停加仓；仓位偏重可降到目标下限，等 VIX ≥ 25 的恐慌出现再分批补（历史上这阶段下跌风险最高）", "wait"
        elif hot:
            action, kind = "持有，不追高；仓位超出目标时可再平衡", "hold"
        else:
            action, kind = "按计划定投或持有", "hold"
    return {**res, "color": buy, "state": buy_state, "cond_color": cond, "cond_state": cond_state,
            "action": action, "kind": kind}


# 第 7 轮回测（research/iter7.py，2009-06 至 2026-12）的结论，页面和邮件都要带上，避免误读
EXPOSURE_NOTE = ("只作参考，不影响两套灯。回测（2009 年起）：机构净多仓处在近 3 年最低 10% 之后，标普 500 "
                 "3 个月平均涨 2.4%、上涨概率 64%，不如平时的 3.2% 和 75%，所以“仓位低”单独看并不是反转信号。")


def exposure(cot, margin, today):
    """杠杆与敞口参考卡片：每周的机构期货仓位为主，每月的融资余额为辅。不计分、不影响任何灯。"""
    comps, chart, level = [], [], None

    def pctile(vals):  # 在最近 156 周（约 3 年）里的位置，0 最低、100 最高
        w = vals[-156:]
        return sum(v < w[-1] for v in w) / (len(w) - 1) * 100 if len(w) == 156 else None

    if cot and len(cot) > 4:
        d = cot[-1]["date"]
        stale = (today - dt.date.fromisoformat(d)).days > 21
        for key, name in (("asset_mgr", "标普期货净多仓 · 资产管理机构（Asset Manager）"),
                          ("lev_money", "标普期货净仓位 · 杠杆基金（Leveraged Funds，多为对冲基金）")):
            vals = [r[key] for r in cot]
            p = pctile(vals)
            lab = "" if p is None else ("很低" if p <= 10 else "偏低" if p <= 20 else
                                        "很高" if p >= 90 else "偏高" if p >= 80 else "中等")
            if key == "asset_mgr":
                level = lab or None
            pos = "" if p is None else f"，近 3 年第 {p:.0f} 百分位（{lab}）"
            rule = ("做多减做空的合约张数；百分位越低，说明做多的人越少" if key == "asset_mgr" else
                    "负数表示净做空；其中很多是套利对冲，不等于看空")
            comps.append(comp(name, vals[-1], d, None, rule + ("；数据超过 3 周没更新" if stale else ""),
                              display=f"{vals[-1] / 1e4:.1f} 万张，4 周 {(vals[-1] - vals[-5]) / 1e4:+.1f} 万{pos}"))
        chart = [[r["date"], round(r["asset_mgr"] / 1e4, 1)] for r in cot[-156:]]
    if margin and len(margin) > 12:
        m, v = margin[-1]
        comps.append(comp("融资余额（Margin Debt，向券商借钱买股票的总额）", v, m, None,
                          "每月更新，约滞后 3 周，次要参考",
                          display=f"{v / 1e6:.2f} 万亿美元，比上月 {pct(v, margin[-2][1]):+.1f}%，"
                                  f"比一年前 {pct(v, margin[-13][1]):+.1f}%"))
    return {"components": comps, "chart": chart, "level": level, "note": EXPOSURE_NOTE} if comps else None


def compute(raw: dict, manual: dict, aaii_hist: list, today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    f = {k: [tuple(x) for x in v] for k, v in raw.get("fred", {}).items()}
    y = {k: [tuple(x) for x in v] for k, v in raw.get("yahoo", {}).items()}
    ts = trend_stats(f)
    lamps = []

    def add(key, num, name, name_en, layer, comps_chart, weight=None, chart_kind="line", note=""):
        comps, chart = comps_chart[0], comps_chart[1]
        lamps.append({"key": key, "num": num, "name": name, "name_en": name_en, "layer": layer,
                      "weight": weight if weight is not None else WEIGHTS[key],
                      "color": worst(c["color"] for c in comps), "components": comps,
                      "chart": chart, "chart_kind": chart_kind, "note": note})

    add("jobs", 1, "就业", "Employment", "底层经济", lamp_jobs(f),
        note="图：初请失业金（周度）")
    add("inflation", 2, "通胀", "Inflation", "底层经济", lamp_inflation(f), note="图：CPI 同比 %")
    pmi = lamp_pmi(f, manual)
    add("pmi", 3, "企业采购", "Business Surveys / PMI", "底层经济", pmi,
        note="图：费城联储制造业指数。ISM PMI 没有免费接口，可在 manual_inputs.json 手动录入，录入后优先使用")
    add("demand", 4, "实体需求", "Real Demand", "底层经济", lamp_demand(f), note="图：电力生产指数")
    add("rates", 5, "长期利率", "Long-Term Rates", "债市", lamp_rates(f), note="图：10 年期美债收益率 %")
    ac, achart, aw = lamp_auction(f, raw.get("auctions"), today)
    add("auction", 6, "国债拍卖热度", "Treasury Auction Demand", "债市", (ac, achart), weight=aw,
        chart_kind="bar", note="图：10 年期拍卖投标倍数。尾差用拍卖日收盘收益率近似" +
                               ("；最近两场长期限拍卖连续红灯，权重加倍" if aw == 12 else ""))
    add("credit", 7, "信用与曲线", "Credit & Curve", "债市", lamp_credit(f), note="图：高收益债利差 %")
    add("trend", 8, "股市趋势", "Equity Trend", "股市", lamp_trend(f, y, ts),
        chart_kind="price_ma", note="图：标普 500 与 150 日均线")

    sent = sentiment(f, y, raw.get("cnn"), aaii_hist, ts)
    regs = regions(f, manual)
    policy = policy_liquidity(f)
    lamps.append({"key": "policy", "num": 9, "name": "政策与流动性", "name_en": "Policy & Liquidity",
                  "layer": "政策", "weight": WEIGHTS["policy"], "color": policy["color"],
                  "components": [{**c, "color": policy["color"] if i == 0 else None}
                                 for i, c in enumerate(policy["components"])],
                  "chart": policy["chart"], "chart_kind": "line",
                  "note": "绿：预期降息、无衰退信号且流动性不减（预防式宽松）／红：预期加息且流动性减少，"
                          "或衰退中的救火式降息／黄：其他。图：净流动性（万亿美元）"})
    ev, reminders = events(f, today)

    num = den = 0.0
    for l in lamps:
        if l["color"] is not None:
            num += l["weight"] * l["color"]
            den += l["weight"]
    for r in regs.values():
        if r["color"] == R:  # 海外只在出红灯时计入
            num += r["weight"] * 2
            den += r["weight"]
    base = num / den if den else None
    event_on = any(e["on"] for e in ev)
    score = None if base is None else min(2.0, base + (EVENT_BUMP if event_on else 0))
    overall = None if score is None else (G if score < 0.7 else Y if score <= 1.3 else R)
    old_action, old_kind = MATRIX.get((overall, sent["column"]), ("数据不足", "hold"))
    ms = market_state(f, ts)
    signals = panic_top_signals(f, aaii_hist, ts)
    n_sig = sum(1 for s in signals if s["on"])

    missing = [l["name"] for l in lamps if l["color"] is None]
    return {
        "generated_at": dt.datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"),
        "as_of": today.isoformat(),
        "lamps": lamps,
        "sentiment": sent,
        "regions": regs,
        "policy": policy,
        "exposure": exposure(raw.get("cot"), raw.get("margin"), today),
        "events": ev,
        "event_on": event_on,
        "reminders": reminders,
        "risk_score": None if score is None else round(score, 2),
        "base_score": None if base is None else round(base, 2),
        "risk_color": overall,
        "old_action": old_action,
        "old_action_kind": old_kind,
        "overall": ms["color"],
        "state": ms["state"],
        "state_checks": ms["checks"],
        "buy_checks": ms["buy_checks"],
        "cond_checks": ms["cond_checks"],
        "cond_color": ms["cond_color"],
        "cond_state": ms["cond_state"],
        "fund_bad": ms["bad"],
        "macro_flags": ms["macro_flags"],
        "nbad": ms["nbad"],
        "action": ms["action"],
        "action_kind": ms["kind"],
        "panic_signals": signals,
        "panic_signals_met": n_sig,
        "missing": missing,
        "coverage_weight": den,
        "errors": raw.get("errors", {}),
    }
