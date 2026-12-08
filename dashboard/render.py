"""把打分结果嵌入 HTML 模板，生成一个不依赖外部文件的单页网页。"""
import json
import pathlib

TEMPLATE = pathlib.Path(__file__).with_name("template.html")


def render(result: dict) -> str:
    data = json.dumps(result, ensure_ascii=False, default=str).replace("</", "<\\/")
    return TEMPLATE.read_text(encoding="utf-8").replace("/*__DATA__*/null", data)


def render_backtest(bt: dict) -> str:
    data = json.dumps(bt, ensure_ascii=False, default=str).replace("</", "<\\/")
    tpl = TEMPLATE.with_name("backtest_template.html").read_text(encoding="utf-8")
    return tpl.replace("/*__DATA__*/null", data)
