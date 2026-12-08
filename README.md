# 市场健康红绿灯（9 灯版）

每天自动从免费公开数据源拉取数据，给美国经济、债市和股市打红黄绿灯，并按“逆向矩阵”给出补仓 / 持有 / 减仓的参考建议。只供个人参考，不构成投资建议。

## 怎么运作
- GitHub Actions（GitHub 的免费自动运行服务）每天 UTC 14:23 和 22:47 各跑一次 `run.py`。
- `dashboard/fetch.py` 抓数据：FRED（Federal Reserve Economic Data，圣路易斯联储经济数据库）、美国财政部 Fiscal Data 拍卖结果、AAII 情绪调查、CNN 恐惧与贪婪指数、雅虎财经。不需要 API 密钥。
- `dashboard/score.py` 打分：阈值与权重来自调研报告（第 2 步定稿）。
- 生成的网页发布在 GitHub Pages，历史记录存在 `data/`。

## 手动录入（可选）
ISM PMI、中国国家统计局 PMI、欧元区 PMI 没有免费接口。在 `manual_inputs.json` 填入后提交，仪表盘会自动重新生成并优先使用这些数字。

## 本地测试
```
pip install -r requirements.txt
python run.py --mock   # 用模拟数据检查页面
python run.py          # 真实数据
```
