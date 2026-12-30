"""每日邮件：读取 data/latest.json，生成中文 HTML 摘要，通过 Gmail 发送。

需要的 GitHub Secrets（仓库 Settings → Secrets and variables → Actions）：
  GMAIL_USER          发件 Gmail 地址
  GMAIL_APP_PASSWORD  Gmail 应用专用密码（App Password，16 位）
  MAIL_TO             可选，收件地址；不填就发给 GMAIL_USER
用法：python -m dashboard.email_report [--dry-run]
"""
from __future__ import annotations

import html
import json
import os
import pathlib
import smtplib
import sys
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

ROOT = pathlib.Path(__file__).resolve().parents[1]
SITE_URL = "https://drlucaslu.github.io/market-traffic-light/"
CN = {0: "绿", 1: "黄", 2: "红", None: "缺"}
FG = {0: "#0aac23", 1: "#fbb315", 2: "#dc3c3d", None: "#b8b8b8"}
BG = {0: "#e9f7ec", 1: "#fff6e0", 2: "#fdeceb", None: "#f0f0f0"}


def pill(c, text=None):
    t = text or f"{CN[c]}灯"
    return (f'<span style="display:inline-block;padding:2px 10px;border-radius:999px;background:{BG[c]};'
            f'font-weight:600;font-size:13px"><span style="color:{FG[c]}">●</span> {html.escape(t)}</span>')


def build(d: dict) -> tuple[str, str]:
    e = html.escape
    ov = d.get("overall")
    subject = (f"【市场红绿灯】买入{CN[ov]}灯 · 状况{CN[d.get('cond_color')]}灯 · "
               f"{d.get('action', '')[:20]}")
    checks = "".join(
        f'<tr><td style="padding:4px 8px 4px 0;color:{"#006c10" if c["on"] else "#888"}">{"✓" if c["on"] else "○"}</td>'
        f'<td style="padding:4px 0">{e(c["name"])}<br><span style="color:#888;font-size:12px">{e(c["detail"])}</span></td></tr>'
        for c in d.get("state_checks", []))
    lamps = "".join(
        f'<tr style="border-top:1px solid #eee"><td style="padding:6px 6px 6px 0;white-space:nowrap">{l["num"]}. {e(l["name"])}</td>'
        f'<td style="padding:6px">{pill(l["color"], CN[l["color"]])}</td>'
        f'<td style="padding:6px;font-size:12.5px;color:#444">'
        + "<br>".join(f'{e(c["name"].split("（")[0])}：{e(c["display"])}' for c in l["components"][:3])
        + "</td></tr>" for l in d.get("lamps", []))
    sent = d.get("sentiment", {})
    sent_rows = "<br>".join(e(c["name"].split("（")[0] + "：" + c["display"]) for c in sent.get("components", []))
    xp = d.get("exposure") or {}
    xp_rows = "<br>".join(f'{e(c["name"].split("（")[0])}：{e(c["display"])}'
                          f'<span style="color:#888">（数据日期 {e(c["date"])}）</span>' for c in xp.get("components", []))
    rem = "".join(f"<li>{e(r)}</li>" for r in d.get("reminders", []))
    ev = [x for x in d.get("events", []) if x.get("on")]
    errs = d.get("errors") or {}
    body = f"""<div style="font-family:-apple-system,'PingFang SC','Microsoft YaHei',sans-serif;max-width:640px;margin:auto;color:#1a1a1a;font-size:14.5px;line-height:1.6">
<h2 style="margin:0 0 4px">市场健康红绿灯 · 每日摘要</h2>
<div style="color:#888;font-size:12.5px">数据更新：{e(d.get('generated_at', ''))} · 只供参考，不构成投资建议</div>
<div style="margin:14px 0;padding:14px;border-radius:10px;background:{BG[ov]}">
  <div style="font-size:13px;color:#555">① 买入信号灯（看情绪）</div>
  <div style="font-size:20px;font-weight:700;margin:4px 0"><span style="color:{FG[ov]}">●</span> {e(d.get('state', ''))}</div>
  <div style="font-size:13px;color:#555;margin-top:6px">② 市场状况灯（看基本面和趋势）</div>
  <div style="font-size:17px;font-weight:700;margin:4px 0"><span style="color:{FG[d.get('cond_color')]}">●</span> {e(d.get('cond_state', ''))}</div>
  <div style="font-size:16px;font-weight:600">建议：{e(d.get('action', ''))}</div>
</div>
<table style="border-collapse:collapse;font-size:13.5px">{checks}</table>
<p style="margin:14px 0 4px"><b>情绪温度计（Sentiment Thermometer）：</b>{sent.get('temperature', '—')}（0 恐慌 – 100 贪婪）</p>
<div style="font-size:12.5px;color:#444">{sent_rows}</div>
{f'<p style="margin:14px 0 4px"><b>杠杆与敞口（Leverage &amp; Exposure）：</b></p><div style="font-size:12.5px;color:#444">{xp_rows}</div><div style="font-size:12px;color:#888;margin-top:4px">{e(xp["note"])}</div>' if xp_rows else ''}
<p style="margin:14px 0 4px"><b>基本面背景分（Risk Score）：</b>{d.get('risk_score', '—')} {pill(d.get('risk_color'))}
<span style="color:#888;font-size:12px">只作参考，不直接决定操作{'；含临时事件 +0.2' if d.get('event_on') else ''}</span></p>
<table style="border-collapse:collapse;width:100%;font-size:13.5px">{lamps}</table>
{f'<p style="margin:14px 0 4px"><b>提醒：</b></p><ul style="margin:0;padding-left:20px">{rem}</ul>' if rem else ''}
{('<p style="color:#b26a00"><b>临时事件开关已触发：</b>' + e('；'.join(x['name'].split('：')[0] + ' ' + x['display'] for x in ev)) + '</p>') if ev else ''}
<p style="margin:18px 0"><a href="{SITE_URL}" style="background:#1a1a1a;color:#fff;padding:8px 14px;border-radius:8px;text-decoration:none">打开完整仪表盘</a>
&nbsp; <a href="{SITE_URL}backtest.html" style="color:#2a6fdb">过去两年回测</a></p>
{f'<p style="color:#888;font-size:12px">本次有 {len(errs)} 个数据源抓取失败：{e("、".join(errs))}</p>' if errs else ''}
<p style="color:#888;font-size:12px">缩写：VIX = CBOE Volatility Index 芝加哥期权交易所波动率指数；PMI = Purchasing Managers' Index 采购经理人指数；
CPI / PCE = 消费者物价指数 / 个人消费支出物价指数；CFTC（持仓数据来源）= Commodity Futures Trading Commission 美国商品期货交易委员会；
萨姆规则（Sahm Rule）= 失业率 3 个月均值比过去 12 个月低点高出多少。</p>
</div>"""
    return subject, body


def main():
    d = json.loads((ROOT / "data" / "latest.json").read_text(encoding="utf-8"))
    subject, body = build(d)
    if "--dry-run" in sys.argv:
        pathlib.Path("/tmp/email_preview.html").write_text(body, encoding="utf-8")
        print(subject)
        return
    user = os.environ.get("GMAIL_USER", "").strip()
    pwd = os.environ.get("GMAIL_APP_PASSWORD", "").replace(" ", "").strip()
    to = os.environ.get("MAIL_TO", "").strip() or user
    if not user or not pwd:
        print("没有设置 GMAIL_USER / GMAIL_APP_PASSWORD，跳过发信")
        return
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = user
    msg["To"] = to
    msg.attach(MIMEText(body, "html", "utf-8"))
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as s:
        s.login(user, pwd)
        s.sendmail(user, [x.strip() for x in to.split(",")], msg.as_string())
    print("邮件已发送")


if __name__ == "__main__":
    main()
