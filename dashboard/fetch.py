"""数据抓取：从免费公开数据源拉取原始数据。

每个数据源单独 try/except，一个源失败不影响其他源；失败信息记录在 errors 里，
网页上会显示"数据缺失"。不需要任何 API 密钥。
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import os
import re
import time

import requests

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
      "Accept-Language": "en-US,en;q=0.9"}
TIMEOUT = (10, 40)  # (连接超时, 读取超时) 秒

# FRED（Federal Reserve Economic Data，圣路易斯联储经济数据库）序列代码
FRED_SERIES = {
    # 第 1 灯 就业
    "SAHMREALTIME": "萨姆规则（实时）",
    "PAYEMS": "非农就业人数",
    "ICSA": "初请失业金人数",
    # 第 2 灯 通胀
    "CPIAUCSL": "CPI",
    "PCEPILFE": "核心 PCE",
    # 第 3 灯 企业采购（ISM 不在 FRED，用地区联储制造业调查替代）
    "GACDFSA066MSFRBPHI": "费城联储制造业指数",
    "NOCDFSA066MSFRBPHI": "费城联储新订单",
    "GACDISA066MSFRBNY": "纽约联储帝国制造业指数",
    # 第 4 灯 实体需求
    "IPG2211S": "电力生产指数",
    "UMCSENT": "密歇根消费者信心",
    "MICH": "密歇根 1 年通胀预期",
    # 第 5 灯 长期利率
    "DGS10": "10 年期美债收益率",
    "DGS30": "30 年期美债收益率",
    "DGS20": "20 年期美债收益率",
    "DFII10": "10 年期实际利率",
    "THREEFYTP10": "10 年期限溢价",
    # 第 7 灯 信用与曲线
    "BAMLH0A0HYM2": "高收益债利差",
    "BAA10Y": "穆迪 Baa 公司债利差",
    "T10Y3M": "10 年减 3 个月利差",
    # 第 8 灯 股市趋势
    "SP500": "标普 500",
    # 第 9 灯 情绪
    "VIXCLS": "VIX",
    "VXVCLS": "VIX3M",
    # 海外
    "DEXCHUS": "美元兑人民币",
    "DEXJPUS": "美元兑日元",
    "IRLTLT01ITM156N": "意大利 10 年期国债",
    "IRLTLT01DEM156N": "德国 10 年期国债",
    "IRLTLT01JPM156N": "日本 10 年期国债",
    # 政策与流动性（观察面板，不计分）
    "DGS2": "2 年期美债收益率",
    "DFF": "联邦基金有效利率",
    "WALCL": "美联储总资产",
    "WTREGEN": "财政部 TGA 账户余额",
    "RRPONTSYD": "隔夜逆回购余额",
    # 临时事件
    "DCOILWTICO": "WTI 原油",
    "USEPUINDXD": "经济政策不确定性指数",
}


def _get(url, attempts=2, **kw):
    last = None
    kw.setdefault("headers", UA)
    for attempt in range(attempts):
        t0 = time.time()
        try:
            r = requests.get(url, timeout=TIMEOUT, **kw)
            r.raise_for_status()
            return r
        except Exception as e:  # noqa: BLE001
            last = e
            print(f"  失败 {url[:90]} 用时 {time.time() - t0:.0f}s：{str(e)[:120]}", flush=True)
            time.sleep(3)
    raise last


def fetch_fred(series_id: str, start: str) -> list[tuple[str, float]]:
    """FRED 数据。有 FRED_API_KEY（免费注册）时用官方 API；否则试公开 CSV 地址
    （GitHub 服务器的 IP 常被这个地址拒绝）。返回 [(日期, 数值)]，去掉空值。"""
    key = os.environ.get("FRED_API_KEY", "").strip()
    out = []
    if key:
        j = _get("https://api.stlouisfed.org/fred/series/observations",
                 params={"series_id": series_id, "api_key": key, "file_type": "json",
                         "observation_start": start}).json()
        for o in j.get("observations", []):
            try:
                out.append((o["date"], float(o["value"])))
            except (KeyError, ValueError):
                continue  # "." 表示当天无数据
    else:
        url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}&cosd={start}"
        text = _get(url, attempts=1).text
        for row in list(csv.reader(io.StringIO(text)))[1:]:
            try:
                out.append((row[0], float(row[1])))
            except (IndexError, ValueError):
                continue
    if not out:
        raise ValueError(f"{series_id} 没有数据")
    return out


def _td_auctions() -> list[dict]:
    """TreasuryDirect 拍卖结果接口（更新最及时），转换成统一字段名。"""
    out = []
    for typ in ("Note", "Bond"):
        rows = _get("https://www.treasurydirect.gov/TA_WS/securities/auctioned",
                    params={"format": "json", "type": typ, "pagesize": "250"}).json()
        if rows and typ == "Note":
            print("  示例：", {k: rows[0].get(k) for k in ("competitiveAuctionCloseDate", "type",
                  "securityTerm", "highYield", "bidToCoverRatio", "indirectBiddersCompetitiveParAwarded")},
                  flush=True)
        for r0 in rows:
            def num(k):
                try:
                    return float(r0.get(k) or 0)
                except ValueError:
                    return 0.0
            ind = num("indirectBiddersCompetitiveParAwarded")
            pdl = num("primaryDealersCompetitiveParAwarded")
            dirc = num("directBiddersCompetitiveParAwarded")
            comp_total = ind + pdl + dirc
            out.append({
                "auction_date": (r0.get("auctionDate") or r0.get("competitiveAuctionCloseDate")
                                 or "")[:10],
                "issue_date": (r0.get("issueDate") or "")[:10],
                "maturity_date": (r0.get("maturityDate") or "")[:10],
                "security_term": r0.get("securityTerm"),
                "security_type": r0.get("type") or r0.get("securityType") or typ,
                "bid_to_cover_ratio": r0.get("bidToCoverRatio"),
                "high_yield": r0.get("highYield"),
                # 按竞争性投标中标额计算各类投标人占比（市场惯例）
                "indirect_bidder_accepted": ind if comp_total else None,
                "primary_dealer_accepted": pdl if comp_total else None,
                "total_accepted": comp_total or None,
                "inflation_index_security": "Yes" if "TIPS" in str(r0.get("type", "")) else "No",
                "floating_rate": r0.get("floatingRate"),
                "source": "TreasuryDirect",
            })
    if not any(r["auction_date"] and r["bid_to_cover_ratio"] for r in out):
        raise ValueError("TreasuryDirect 没有可用数据")
    return out


def _fiscaldata_auctions() -> list[dict]:
    url = ("https://api.fiscaldata.treasury.gov/services/api/fiscal_service/"
           "v1/accounting/od/auctions_query")
    params = {"filter": "security_type:in:(Note,Bond)", "sort": "-auction_date",
              "page[size]": "250"}
    return _get(url, params=params).json()["data"]


def fetch_auctions() -> list[dict]:
    """美国财政部国债拍卖结果。先用 TreasuryDirect，失败再用 Fiscal Data（后者更新较慢）。"""
    try:
        return _td_auctions()
    except Exception as e:  # noqa: BLE001
        print(f"  TreasuryDirect 失败，改用 Fiscal Data：{str(e)[:100]}", flush=True)
        return _fiscaldata_auctions()


def fetch_yahoo(symbol: str, rng: str = "2y") -> list[tuple[str, float]]:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
    j = _get(url, params={"range": rng, "interval": "1d"}).json()
    res = j["chart"]["result"][0]
    ts = res["timestamp"]
    closes = res["indicators"]["quote"][0]["close"]
    out = []
    for t, c in zip(ts, closes):
        if c is None:
            continue
        d = dt.datetime.utcfromtimestamp(t).strftime("%Y-%m-%d")
        out.append((d, float(c)))
    return out


def fetch_cnn_fear_greed() -> dict:
    url = "https://production.dataviz.cnn.io/index/fearandgreed/graphdata"
    r = requests.get(url, timeout=TIMEOUT, headers={
        **UA, "Referer": "https://edition.cnn.com/", "Origin": "https://edition.cnn.com",
        "Accept": "application/json"})
    r.raise_for_status()
    j = r.json()
    fg = j["fear_and_greed"]
    out = {"score": float(fg["score"]), "rating": fg.get("rating"),
           "timestamp": fg.get("timestamp")}
    pc = j.get("put_call_options", {}).get("data") or []
    if pc:
        out["put_call"] = [(dt.datetime.utcfromtimestamp(p["x"] / 1000).strftime("%Y-%m-%d"),
                            float(p["y"])) for p in pc[-60:]]
    return out


def fetch_aaii() -> list[dict]:
    """AAII（American Association of Individual Investors，美国个人投资者协会）
    每周情绪调查，抓取官网公开表格。网站常有反爬，失败时使用 manual_inputs.json。"""
    url = "https://www.aaii.com/sentimentsurvey/sent_results"
    html = _get(url).text
    rows = re.findall(
        r"<tr[^>]*>\s*<td[^>]*>\s*([A-Za-z]+ \d{1,2})\s*</td>\s*"
        r"<td[^>]*>\s*([\d.]+)%\s*</td>\s*<td[^>]*>\s*([\d.]+)%\s*</td>\s*"
        r"<td[^>]*>\s*([\d.]+)%\s*</td>", html)
    if not rows:
        raise ValueError("AAII 页面格式变化或被拦截")
    out = []
    today = dt.date.today()
    for label, bull, neu, bear in rows[:12]:
        d = None
        for fmt_ in ("%B %d %Y", "%b %d %Y"):
            try:
                d = dt.datetime.strptime(f"{label} {today.year}", fmt_).date()
                break
            except ValueError:
                continue
        if d is None:
            continue
        if d > today + dt.timedelta(days=1):
            d = d.replace(year=today.year - 1)
        out.append({"date": d.isoformat(), "bull": float(bull), "neutral": float(neu),
                    "bear": float(bear), "spread": round(float(bull) - float(bear), 1)})
    return out


def fetch_cot(since: str = "2006-06-01") -> list[dict]:
    """CFTC（Commodity Futures Trading Commission，美国商品期货交易委员会）
    每周持仓报告里的 E-mini 标普 500 期货。周二的持仓，通常周五下午公布。
    用净张数（做多减做空），不用占未平仓合约的比例：季度换月时未平仓会突然变大，比例会失真。"""
    cols = ("asset_mgr_positions_long", "asset_mgr_positions_short",
            "lev_money_positions_long", "lev_money_positions_short")
    j = _get("https://publicreporting.cftc.gov/resource/gpe5-46if.json", params={
        "$select": "report_date_as_yyyy_mm_dd," + ",".join(cols),
        "$where": f"cftc_contract_market_code='13874A' and report_date_as_yyyy_mm_dd>='{since}'",
        "$order": "report_date_as_yyyy_mm_dd", "$limit": "5000"}).json()
    out = []
    for r in j:
        if any(r.get(c) is None for c in cols):
            continue
        al, as_, ll, ls = (int(float(r[c])) for c in cols)
        out.append({"date": r["report_date_as_yyyy_mm_dd"][:10], "asset_mgr": al - as_, "lev_money": ll - ls})
    if not out:
        raise ValueError("CFTC 没有返回数据")
    return out


def fetch_margin() -> list[tuple[str, float]]:
    """FINRA（Financial Industry Regulatory Authority，美国金融业监管局）融资余额，
    单位百万美元，每月末数据，次月第三周左右公布。返回 [("2026-11", 1360714.0), ...]，由旧到新。"""
    import openpyxl
    r = _get("https://www.finra.org/sites/default/files/2021-03/margin-statistics.xlsx",
             headers={"User-Agent": "market-traffic-light/1.0"})  # 冒充浏览器反而会被拒绝，如实标明程序名
    ws = openpyxl.load_workbook(io.BytesIO(r.content), read_only=True).active
    out = [(str(row[0]), float(row[1])) for row in ws.iter_rows(values_only=True)
           if row and re.fullmatch(r"\d{4}-\d{2}", str(row[0])) and row[1] is not None]
    if not out:
        raise ValueError("FINRA 表格格式变化")
    return sorted(out)


def fetch_all() -> dict:
    start10 = (dt.date.today() - dt.timedelta(days=365 * 8)).isoformat()
    raw = {"fred": {}, "errors": {}, "fetched_at": dt.datetime.utcnow().isoformat() + "Z"}
    # 每日行情优先用雅虎财经（GitHub 服务器可以访问），FRED 作后备
    yahoo_as_fred = {"SP500": "^GSPC", "VIXCLS": "^VIX", "VXVCLS": "^VIX3M"}
    for sid, sym in yahoo_as_fred.items():
        try:
            raw["fred"][sid] = fetch_yahoo(sym, "10y")
            print(f"Yahoo {sym} -> {sid}: {len(raw['fred'][sid])} 条", flush=True)
        except Exception as e:  # noqa: BLE001
            raw["errors"][f"yahoo:{sym}"] = str(e)[:200]
    consecutive_fail = 0
    for sid in FRED_SERIES:
        if sid in raw["fred"]:
            continue
        if consecutive_fail >= 3:
            raw["errors"][f"FRED:{sid}"] = "FRED 连续失败，跳过（需要设置 FRED_API_KEY）"
            continue
        t0 = time.time()
        try:
            raw["fred"][sid] = fetch_fred(sid, start10)
            print(f"FRED {sid}: {len(raw['fred'][sid])} 条，{time.time() - t0:.1f}s", flush=True)
            consecutive_fail = 0
        except Exception as e:  # noqa: BLE001
            raw["errors"][f"FRED:{sid}"] = str(e)[:200]
            consecutive_fail += 1
    for key, fn in [
        ("auctions", fetch_auctions),
        ("cnn", fetch_cnn_fear_greed),
        ("aaii", fetch_aaii),
        ("cot", fetch_cot),
        ("margin", fetch_margin),
    ]:
        try:
            raw[key] = fn()
            print(f"{key}: OK" + (f"，{len(raw[key])} 条" if isinstance(raw[key], list) else ""), flush=True)
        except Exception as e:  # noqa: BLE001
            raw["errors"][key] = str(e)[:200]
    raw["yahoo"] = {}
    for sym in ["RSP", "SPY", "^MOVE"]:
        try:
            raw["yahoo"][sym] = fetch_yahoo(sym, "5y")
        except Exception as e:  # noqa: BLE001
            raw["errors"][f"yahoo:{sym}"] = str(e)[:200]
    # FRED 拿不到时，10 年/30 年收益率用雅虎财经 ^TNX/^TYX 顶上
    for sid, sym in (("DGS10", "^TNX"), ("DGS30", "^TYX")):
        if sid not in raw["fred"]:
            try:
                ys = fetch_yahoo(sym, "2y")
                if ys and ys[-1][1] > 20:  # 旧口径是收益率×10
                    ys = [(d, v / 10) for d, v in ys]
                raw["fred"][sid] = ys
                raw["errors"][f"FRED:{sid}"] += "（已用雅虎财经 " + sym + " 代替）"
            except Exception as e:  # noqa: BLE001
                raw["errors"][f"yahoo:{sym}"] = str(e)[:200]
    return raw


if __name__ == "__main__":
    print(json.dumps(fetch_all(), ensure_ascii=False)[:2000])
