# -*- coding: utf-8 -*-
"""用面试鸭官方标签替换题库文章的 tags（数据源 scripts/official_tags.json）。

规则：
- 每篇按其正文里的题目链接 qid 查官方 tagList，整体替换 front matter 的 tags；
- 「Java高频」不是官方标签，不保留（它已移入 categories，重跑后由
  move_highfreq_to_categories.py 重新迁移）；
- categories 不动；输出保持 YAML dash 列表格式；幂等可重跑。
"""
import glob
import io
import json
import os
import re

ROOT = os.path.join("content", "posts")
KEEP = []  # 官方口径不保留任何旧标签；Java高频已归入 categories
LINK = re.compile(r"https://www\.mianshiya\.com/bank/\d+/question/(\d+)")

mapping = json.load(open(os.path.join("scripts", "official_tags.json"), encoding="utf-8"))


def parse_tags(fm):
    m = re.search(r"^tags: \[(.*)\]$", fm, re.M)
    if m:
        return [t.strip().strip('"').strip("'") for t in m.group(1).split(",") if t.strip()]
    m = re.search(r"^tags:\n((?:[ \t]*- .*\n?)*)", fm, re.M)
    if m:
        return [ln.strip()[1:].strip().strip('"').strip("'")
                for ln in m.group(1).splitlines() if ln.strip()]
    return []


def strip_tags(fm):
    fm = re.sub(r"^tags: \[.*\](\n|$)", "", fm, flags=re.M)
    fm = re.sub(r"^tags:\n(?:[ \t]*- .*\n?)+", "", fm, flags=re.M)
    return fm


out = io.StringIO()
n_ok = n_skip = 0
for path in sorted(glob.glob(os.path.join(ROOT, "*", "*.md"))):
    base = os.path.basename(path)
    if base.startswith("_"):
        continue
    raw = open(path, encoding="utf-8").read()
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", raw, re.S)
    if not m:
        print("NO FM: %s" % path, file=out)
        n_skip += 1
        continue
    fm, body = m.group(1), m.group(2)
    q = LINK.search(raw)
    if not q:
        print("NO LINK: %s" % path, file=out)
        n_skip += 1
        continue
    official = mapping.get(q.group(1))
    if not official:
        print("NO MAPPING: %s qid=%s" % (path, q.group(1)), file=out)
        n_skip += 1
        continue
    old = parse_tags(fm)
    tags = [t for t in KEEP if t in old] + [t for t in official if t not in KEEP]
    fm = strip_tags(fm).rstrip("\n") + "\ntags:\n" + "\n".join('  - "%s"' % t for t in tags)
    open(path, "w", encoding="utf-8", newline="\n").write("---\n%s\n---\n%s" % (fm, body))
    n_ok += 1

print("ok=%d skip=%d" % (n_ok, n_skip), file=out)
open("scripts/apply_tags.out", "w", encoding="utf-8").write(out.getvalue())
print("done ok=%d skip=%d" % (n_ok, n_skip))
