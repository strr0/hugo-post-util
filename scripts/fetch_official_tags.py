# -*- coding: utf-8 -*-
"""抓取面试鸭官方题目标签，建立 questionId -> tagList 映射。

数据源：每个题单页 HTML 内嵌了所在库的完整题目列表（每题带 tagList），
按 md 里出现过的 bankId 各抓一页即可覆盖全部题（跨库重复题也能命中）。
产物：scripts/official_tags.json  {questionId: [tag, ...]}
"""
import glob
import io
import json
import os
import re
import time
import urllib.request

ROOT = os.path.join("content", "posts")
LINK = re.compile(r"https://www\.mianshiya\.com/bank/(\d+)/question/(\d+)")
HDRS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml",
        "Referer": "https://www.mianshiya.com/"}
# 页面内嵌的转义 JSON：\"id\":\"<qid>\",...\"tagList\":[\"Java\",\"Java 基础\"]
PAIR = re.compile(r'\\"id\\":\\"(\d{15,25})\\".{0,600}?\\"tagList\\":\[(.*?)\]', re.S)

# 1) 收集 md 里的 bankId 全集与并集 qid
banks = {}
qids = set()
for p in glob.glob(os.path.join(ROOT, "*", "*.md")):
    if os.path.basename(p).startswith("_"):
        continue
    for b, q in LINK.findall(open(p, encoding="utf-8").read()):
        banks[b] = banks.get(b, 0) + 1
        qids.add(q)
out = io.StringIO()
print("md qid total=%d, banks=%d" % (len(qids), len(banks)), file=out)
for b, c in sorted(banks.items(), key=lambda x: -x[1]):
    print("  bank %s refs=%d" % (b, c), file=out)

# 2) 每个 bank 抓一页，提取 id->tagList
mapping = {}
titles = {}
TITLE = re.compile(r'\\"id\\":\\"(\d{15,25})\\",\\"questionNum\\".*?\\"title\\":\\"(.*?)\\"', re.S)
for b in sorted(banks):
    q = next(qq for pp in glob.glob(os.path.join(ROOT, "*", "*.md"))
             for bb, qq in LINK.findall(open(pp, encoding="utf-8").read()) if bb == b)
    url = "https://www.mianshiya.com/bank/%s/question/%s" % (b, q)
    try:
        html = urllib.request.urlopen(urllib.request.Request(url, headers=HDRS), timeout=60).read().decode("utf-8", "replace")
    except Exception as e:
        print("FETCH FAIL bank=%s %s" % (b, e), file=out)
        continue
    n0 = len(mapping)
    for m in PAIR.finditer(html):
        qid, raw = m.group(1), m.group(2)
        tags = [x.strip().strip('\\"').strip('"').strip() for x in raw.split(",")]
        tags = [t for t in tags if t]
        if qid not in mapping and tags:
            mapping[qid] = tags
    for m in TITLE.finditer(html):
        titles.setdefault(m.group(1), m.group(2).replace('\\"', '"'))
    print("bank %s -> cum questions=%d (page bytes=%d)" % (b, len(mapping), len(html)), file=out)
    time.sleep(0.5)

# 3) 覆盖度报告
missing = sorted(qids - set(mapping))
print("mapped=%d / needed=%d, missing=%d" % (len(qids & set(mapping)), len(qids), len(missing)), file=out)
for qq in missing[:20]:
    print("  MISS %s title=%s" % (qq, titles.get(qq, "?")[:50]), file=out)
json.dump(mapping, open(os.path.join("scripts", "official_tags.json"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=0)
open("scripts/fetch_tags.out", "w", encoding="utf-8").write(out.getvalue())
print("done mapped=%d missing=%d" % (len(mapping), len(missing)))
