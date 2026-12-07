#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
热点观察 · 采集与筛选（第 1 层：跑量，不做判断）
用法: python collect.py --hours 24 [--date 2026-12-06]
产物: data/YYYY-MM-DD.json    reports/YYYY-MM-DD-raw.md
纯标准库，无第三方依赖。
"""
import argparse
import gzip
import html
import json
import re
import ssl
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from email.utils import parsedate_to_datetime
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")
MEDIA_TAIL_RE = re.compile(r"\s*[-–—|]\s*[^-–—|]{1,24}$")
PUNCT_RE = re.compile(r"[\s\u3000,，。、；;：:！!？?\"'“”‘’()（）\[\]【】<>《》\-—_/\\|·…~`*#]+")
TZ = timezone(timedelta(hours=8))


def now_cn():
    return datetime.now(TZ)


def load_json(p):
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


def _decode(raw, headers):
    enc = (headers.get("Content-Encoding") or "").lower()
    if "gzip" in enc:
        try:
            raw = gzip.decompress(raw)
        except Exception:
            pass
    if raw[:2] == b"\x1f\x8b":
        try:
            raw = gzip.decompress(raw)
        except Exception:
            pass
    m = re.search(rb'encoding=["\']([\w\-]+)["\']', raw[:400])
    for cand in ([m.group(1).decode("ascii", "ignore")] if m else []) + ["utf-8", "gb18030"]:
        try:
            return raw.decode(cand)
        except Exception:
            continue
    return raw.decode("utf-8", errors="replace")


def fetch(url, timeout=25):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "application/rss+xml, application/xml, application/json, text/xml, */*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    })
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
        return _decode(r.read(), r.headers)


def clean(text, limit=320):
    if not text:
        return ""
    t = TAG_RE.sub(" ", str(text))
    t = html.unescape(t).replace("\u00a0", " ")
    return WS_RE.sub(" ", t).strip()[:limit]


def to_dt(s):
    if not s:
        return None
    s = str(s).strip()
    try:
        dt = parsedate_to_datetime(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(TZ)
    except Exception:
        pass
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc).astimezone(TZ)
        except Exception:
            continue
    return None


# ---------- 解析器 ----------

def parse_rss(txt):
    out = []
    body = re.sub(r"^\s*<\?xml[^>]*\?>", "", txt, count=1)
    try:
        root = ET.fromstring(body)
    except Exception:
        return out
    for it in root.iter("item"):
        title = clean(it.findtext("title"), 200)
        link = (it.findtext("link") or it.findtext("guid") or "").strip()
        desc = clean(it.findtext("description"))
        pub = to_dt(it.findtext("pubDate") or it.findtext("{http://purl.org/dc/elements/1.1/}date"))
        if title:
            out.append({"title": title, "url": link, "summary": desc, "published": pub})
    if out:
        return out
    ns = "{http://www.w3.org/2005/Atom}"
    for it in root.iter(ns + "entry"):
        title = clean(it.findtext(ns + "title"), 200)
        link = ""
        for ln in it.findall(ns + "link"):
            if ln.get("rel") in (None, "alternate"):
                link = ln.get("href") or ""
                break
        desc = clean(it.findtext(ns + "summary") or it.findtext(ns + "content"))
        pub = to_dt(it.findtext(ns + "updated") or it.findtext(ns + "published"))
        if title:
            out.append({"title": title, "url": link, "summary": desc, "published": pub})
    return out


def parse_hn(txt):
    out = []
    try:
        data = json.loads(txt)
    except Exception:
        return out
    for h in data.get("hits", []):
        title = clean(h.get("title"), 200)
        if not title:
            continue
        out.append({
            "title": title,
            "url": h.get("url") or f"https://news.ycombinator.com/item?id={h.get('objectID')}",
            "summary": f"HN {h.get('points', 0)} points / {h.get('num_comments', 0)} comments",
            "published": to_dt(h.get("created_at")),
        })
    return out


def parse_baidu_hot(txt):
    out = []
    try:
        data = json.loads(txt)
        cards = data["data"]["cards"]
    except Exception:
        return out
    seen = set()
    for card in cards:
        for block in card.get("content", []):
            if isinstance(block, dict) and isinstance(block.get("content"), list):
                for w in block["content"]:
                    word = clean(w.get("word"), 120)
                    if word and word not in seen:
                        seen.add(word)
                        out.append({"title": word, "url": w.get("url") or "",
                                    "summary": f"百度热搜 第{w.get('index', '?')}位", "published": None})
            elif isinstance(block, dict) and block.get("word"):
                word = clean(block.get("word"), 120)
                if word not in seen:
                    seen.add(word)
                    out.append({"title": word, "url": block.get("url") or "",
                                "summary": f"百度热搜 第{block.get('index', '?')}位", "published": None})
    return out


def parse_toutiao_hot(txt):
    out = []
    try:
        data = json.loads(txt).get("data", [])
    except Exception:
        return out
    for i, h in enumerate(data, 1):
        title = clean(h.get("Title"), 160)
        if title:
            out.append({"title": title, "url": h.get("Url") or "",
                        "summary": f"头条热榜 第{i}位", "published": None})
    return out


def parse_sina_roll(txt):
    out = []
    try:
        data = json.loads(txt)["result"]["data"]
    except Exception:
        return out
    for h in data:
        title = clean(h.get("title"), 200)
        if not title:
            continue
        ts = h.get("ctime") or h.get("intime")
        pub = None
        if ts:
            try:
                pub = datetime.fromtimestamp(int(ts), TZ)
            except Exception:
                pub = None
        out.append({"title": title, "url": h.get("url") or "",
                    "summary": clean(h.get("intro") or h.get("summary")), "published": pub})
    return out


PARSERS = {"rss": parse_rss, "hn": parse_hn, "baidu_hot": parse_baidu_hot,
           "toutiao_hot": parse_toutiao_hot, "sina_roll": parse_sina_roll}
LIVE_TYPES = {"baidu_hot", "toutiao_hot"}


# ---------- 判重与打分 ----------

def norm(title):
    t = MEDIA_TAIL_RE.sub("", title)
    return PUNCT_RE.sub("", t).lower()


def similar(a, b):
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    if short and short in long_ and len(short) / len(long_) >= 0.6:
        return 0.95
    return SequenceMatcher(None, a, b).ratio()


def classify(title, summary, hint, sections):
    # 源的栏目归属优先：每个源在 sources.json 里已写明 section_hint，先信它
    if hint and hint in sections:
        return hint
    text = (title + " " + summary).lower()
    best, best_score = None, 0.0
    for name, cfg in sections.items():
        hits = sum(1 for k in cfg["keywords"] if k.lower() in text)
        sc = hits * cfg.get("weight", 1.0)
        if sc > best_score:
            best, best_score = name, sc
    if best:
        return best
    for name in sections:
        if hint and (hint in name or name in hint):
            return name
    return "其他"


def matched_keywords(text, sections, money):
    low = text.lower()
    out = []
    for cfg in sections.values():
        for k in cfg["keywords"]:
            if k.lower() in low and k not in out:
                out.append(k)
    return out, [m for m in money if m in low]


def strong_hits(text, strong):
    low = text.lower()
    return [s for s in strong if s.lower() in low]


def recency_bonus(dt, now):
    if not dt:
        return 3  # 实时热榜，视为最新
    h = (now - dt).total_seconds() / 3600
    if h <= 6:
        return 3
    if h <= 12:
        return 2
    if h <= 24:
        return 1
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=int, default=24)
    ap.add_argument("--date", default=None)
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    sources = load_json(ROOT / "config" / "sources.json")["sources"]
    kw = load_json(ROOT / "config" / "keywords.json")
    sections = kw["sections"]
    money = [k.lower() for k in kw["money_signal"]["keywords"]]
    money_bonus = kw["money_signal"].get("bonus", 3)
    strong = kw.get("strong_signals", [])
    exclude = [k.lower() for k in kw.get("exclude", [])]
    min_score = kw.get("min_score", 3)
    per_section = kw.get("max_items_per_section", 6)

    now = now_cn()
    cutoff = now - timedelta(hours=args.hours)

    health, pool = [], []
    for s in sources:
        typ = s.get("type", "rss")
        try:
            txt = fetch(s["url"])
            items = PARSERS.get(typ, parse_rss)(txt)
            kept = 0
            for it in items:
                if typ not in LIVE_TYPES and it["published"] and it["published"] < cutoff:
                    continue
                it["source"] = s["name"]
                it["weight"] = s.get("weight", 1)
                it["hint"] = s.get("section_hint", "")
                it["gate"] = s.get("gate", "")
                pool.append(it)
                kept += 1
            health.append({"source": s["name"], "ok": True, "fetched": len(items), "kept": kept})
        except Exception as e:
            health.append({"source": s["name"], "ok": False, "fetched": 0, "kept": 0,
                           "error": f"{type(e).__name__}: {e}"[:140]})

    # 合并判重
    clusters = []
    for it in pool:
        key = norm(it["title"])
        if not key:
            continue
        hit = next((c for c in clusters if similar(key, c["key"]) >= 0.86), None)
        if hit:
            if it["source"] not in hit["sources"]:
                hit["sources"].append(it["source"])
            if len(it["summary"]) > len(hit["summary"]):
                hit["summary"] = it["summary"]
        else:
            clusters.append({"key": key, "title": it["title"], "url": it["url"],
                             "summary": it["summary"], "published": it["published"],
                             "sources": [it["source"]], "weight": it["weight"],
                             "hint": it["hint"], "gate": it.get("gate", "")})

    # 打分与筛选
    results = []
    for c in clusters:
        text = c["title"] + " " + c["summary"]
        low = text.lower()
        if any(x in low for x in exclude):
            continue
        kws, money_hits = matched_keywords(text, sections, money)
        strongs = strong_hits(text, strong)
        if not strongs and len(kws) < 2 and c.get("gate") != "source":
            continue  # 既无强商业信号、也无两个以上关键词，且非行业垂直源，不入选
        score = c["weight"] + 3 * len(strongs) + 1 * len(kws)
        score += recency_bonus(c["published"], now)
        score += max(0, len(c["sources"]) - 1) * 2
        if money_hits:
            score += money_bonus
        if score < min_score:
            continue
        results.append({
            "title": c["title"],
            "url": c["url"],
            "summary": c["summary"][:220],
            "sources": c["sources"],
            "published": c["published"].strftime("%Y-%m-%d %H:%M") if c["published"] else "",
            "section": classify(c["title"], c["summary"], c["hint"], sections),
            "keywords": kws[:8],
            "strong_signals": strongs[:6],
            "money_signals": money_hits[:4],
            "score": round(score, 1),
            "analysis": {"选题建议": "", "热点分析": "", "实施方法": ""},
        })

    results.sort(key=lambda x: -x["score"])
    grouped = {}
    for r in results:
        grouped.setdefault(r["section"], []).append(r)
    for sec in list(grouped):
        grouped[sec] = grouped[sec][:per_section]
    picked = sum(len(v) for v in grouped.values())

    day = args.date or now.strftime("%Y-%m-%d")
    (ROOT / "data").mkdir(exist_ok=True)
    (ROOT / "reports").mkdir(exist_ok=True)

    payload = {
        "date": day,
        "generated_at": now.strftime("%Y-%m-%d %H:%M"),
        "window_hours": args.hours,
        "stats": {"raw": len(pool), "deduped": len(clusters),
                  "scored_in": len(results), "picked": picked},
        "sections": grouped,
        "source_health": health,
    }
    (ROOT / "data" / f"{day}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    order = ["AI工具与产品", "内容变现", "跨境出海", "一人公司", "其他"]
    lines = [f"# 热点观察 · {day}", "",
             f"采集 {now.strftime('%Y-%m-%d %H:%M')}（UTC+8），窗口 {args.hours}h｜"
             f"原始 {len(pool)} → 判重 {len(clusters)} → 过线 {len(results)} → 入报 {picked}", ""]
    for sec in order:
        if sec not in grouped:
            continue
        lines += [f"## {sec}", ""]
        for i, r in enumerate(grouped[sec], 1):
            lines += [f"### {i}. {r['title']}",
                      f"- 来源 {'、'.join(r['sources'])}｜{r['published'] or '实时'}｜评分 {r['score']}",
                      f"- 关键词 {'、'.join(r['keywords'][:6]) or '—'}"
                      + (f"｜强信号 {'、'.join(r['strong_signals'])}" if r["strong_signals"] else "")
                      + (f"｜变现 {'、'.join(r['money_signals'])}" if r["money_signals"] else ""),
                      f"- 链接 {r['url']}",
                      f"- 摘要 {r['summary'] or '（源未提供）'}",
                      "- 选题建议：", "- 热点分析：", "- 实施方法：", ""]
    lines += ["## 源健康", "", "| 源 | 状态 | 抓取 | 保留 |", "|---|---|---|---|"]
    for h in health:
        if h["ok"]:
            lines.append(f"| {h['source']} | 正常 | {h['fetched']} | {h['kept']} |")
        else:
            lines.append(f"| {h['source']} | 失败 | 0 | 0 |")
    if any(not h["ok"] for h in health):
        lines += ["", "失败原因："]
        for h in health:
            if not h["ok"]:
                lines.append(f"- {h['source']}：{h.get('error', '')}")
    (ROOT / "reports" / f"{day}-raw.md").write_text("\n".join(lines), encoding="utf-8")

    if not args.quiet:
        print(f"原始 {len(pool)} → 判重 {len(clusters)} → 过线 {len(results)} → 入报 {picked}")
        for h in health:
            print(("  OK   " if h["ok"] else "  FAIL ") + h["source"]
                  + (f" 抓{h['fetched']}/留{h['kept']}" if h["ok"] else f" {h.get('error','')}"))
        print(f"产物 data/{day}.json  reports/{day}-raw.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
