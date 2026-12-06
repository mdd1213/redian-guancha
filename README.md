# 热点观察

每天自动采集、筛选、分析全网商业热点（科技 / 互联网 / AI / 跨境电商），输出每条热点的**选题建议 / 热点分析 / 实施方法**。

## 两层结构

1. **采集与筛选（本仓库脚本）**：`scripts/collect.py` 抓 19 个已实测可用的源，判重、关键词打分、按四栏归类，产出 `data/YYYY-MM-DD.json` 与 `reports/YYYY-MM-DD-raw.md`。只做客观筛选，不做判断。
2. **分析与成稿（豆包「热点观察」每日任务）**：读取当天 JSON，为每条热点补写三段，输出日报并推送到豆包（手机同步可见）。

## 源清单

国内：36氪、界面新闻、钛媒体、创业邦、量子位、雷锋网、爱范儿、IT之家、极客公园、少数派、百度热搜、头条热榜、新浪财经滚动

海外：TechCrunch、TechCrunch-AI、The Verge、ArsTechnica、ProductHunt、HackerNews

筛选口径见 `config/keywords.json`：强信号命中≥1 或普通关键词命中≥2 才入选，再按分数过线。

## 本地运行

```
python scripts/collect.py --hours 24
```

纯标准库，Python 3.9+，无需安装依赖。

## 自动运行

`.github/workflows/daily.yml` 每天 UTC 23:00（北京时间 07:00）跑一次，结果自动提交。首次使用需在 Actions 页面手动点一次 Enable workflow。

## 说明

仓库只存公开新闻标题与链接，不含任何凭据、账号或客户数据。
