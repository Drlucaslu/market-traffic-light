"""每日运行入口：抓数据 → 打分 → 存历史 → 生成网页 site/index.html。

用法：
  python run.py            # 正式运行（需要能访问 FRED 等网站）
  python run.py --mock     # 用模拟数据测试页面（不联网）
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib

from dashboard import score, render

ROOT = pathlib.Path(__file__).parent
DATA = ROOT / "data"
SITE = ROOT / "site"


def load_json(p, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def merge_aaii(hist, new):
    by = {a["date"]: a for a in hist}
    for a in new or []:
        by[a["date"]] = a
    return sorted(by.values(), key=lambda a: a["date"])[-60:]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--no-backtest", action="store_true")
    args = ap.parse_args()
    DATA.mkdir(exist_ok=True)
    SITE.mkdir(exist_ok=True)

    if args.mock:
        from dashboard import mock
        raw = mock.make_raw()
    else:
        from dashboard import fetch
        raw = fetch.fetch_all()

    manual = load_json(ROOT / "manual_inputs.json", {})
    aaii_hist = load_json(DATA / "aaii_history.json", [])
    aaii_hist = merge_aaii(aaii_hist, raw.get("aaii"))
    manual_aaii = [m for m in (manual.get("aaii") or []) if m.get("bull") is not None]
    for m in manual_aaii:
        m.setdefault("neutral", None)
        m["spread"] = round(m["bull"] - m["bear"], 1)
    aaii_hist = merge_aaii(aaii_hist, manual_aaii)

    result = score.compute(raw, manual, aaii_hist)

    hist_path = DATA / ("history_mock.json" if args.mock else "history.json")
    history = load_json(hist_path, [])
    entry = {"date": result["as_of"], "risk_score": result["risk_score"],
             "overall": result["overall"], "column": result["sentiment"]["column"],
             "temperature": result["sentiment"]["temperature"],
             "lamps": {l["key"]: l["color"] for l in result["lamps"]}}
    history = [h for h in history if h["date"] != entry["date"]] + [entry]
    history.sort(key=lambda h: h["date"])
    result["history"] = history[-400:]

    if not args.mock:
        (DATA / "aaii_history.json").write_text(json.dumps(aaii_hist, ensure_ascii=False, indent=1))
        hist_path.write_text(json.dumps(history, ensure_ascii=False, indent=1))
        (DATA / "latest.json").write_text(json.dumps(
            {k: v for k, v in result.items() if k != "history"}, ensure_ascii=False, indent=1))

    html = render.render(result)
    (SITE / "index.html").write_text(html, encoding="utf-8")

    if not args.no_backtest:
        import time
        from dashboard import backtest
        t0 = time.time()
        bt = backtest.run(raw, aaii_hist)
        bt["research"] = {k: load_json(ROOT / "research" / f"{k}.json", None) for k in ("iter2", "iter3", "iter4", "iter5", "iter6")}
        if bt["research"].get("iter4"):
            r4 = bt["research"]["iter4"]
            r4["grid"] = [g for g in r4.get("grid", []) if g["params"] == {"panic_vix": 30, "greed_vix": 13, "greed_gap": 10, "bad_k": 2}]
            r4.pop("red", None)
        if bt["research"].get("iter6"):
            bt["research"]["iter6"].pop("top", None)
        print(f"回测完成：{len(bt['rows'])} 个交易日，用时 {time.time() - t0:.0f}s")
        if not args.mock:
            (DATA / "backtest.json").write_text(json.dumps(bt, ensure_ascii=False))
        (SITE / "backtest.html").write_text(render.render_backtest(bt), encoding="utf-8")
    print(f"风险分 {result['risk_score']}，总灯 {score.COLOR_NAME[result['overall']]}，"
          f"情绪 {result['sentiment']['column']}，建议：{result['action']}")
    if result["errors"]:
        print("抓取失败：", json.dumps(result["errors"], ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
