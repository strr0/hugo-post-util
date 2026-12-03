# -*- coding: utf-8 -*-
"""把「Java高频」从 tags 移到 categories（它不是面试鸭官方标签，是本项目精选口径）。

- 含 Java高频 标签的题：tags 删掉它，categories 追加它（已在则只删 tags）；
- _index.md 不动（各目录索引本来就是本目录专题名，java-hot-200 已挂 Java高频，
  分类 term 页由 Hugo 按文章 front matter 枚举，不受 _index 影响）；
- YAML dash 格式不变，幂等可重跑。
"""
import glob
import os
import re

ROOT = os.path.join("content", "posts")
NAME = "Java高频"


def parse_list(fm, key):
    m = re.search(r"^%s: \[(.*)\]$" % key, fm, re.M)
    if m:
        return [t.strip().strip('"').strip("'") for t in m.group(1).split(",") if t.strip()]
    m = re.search(r"^%s:\n((?:[ \t]*- .*\n?)+)" % key, fm, re.M)
    if m:
        return [ln.strip()[1:].strip().strip('"').strip("'")
                for ln in m.group(1).splitlines() if ln.strip()]
    return []


def dash_block(key, items):
    return "\n".join(["%s:" % key] + ['  - "%s"' % it for it in items])


def strip_key(fm, key):
    fm = re.sub(r"^%s: \[.*\](\n|$)" % key, "", fm, flags=re.M)
    fm = re.sub(r"^%s:\n(?:[ \t]*- .*\n?)+" % key, "", fm, flags=re.M)
    return fm


n_tag = n_cat = 0
for path in sorted(glob.glob(os.path.join(ROOT, "*", "*.md"))):
    if os.path.basename(path).startswith("_"):
        continue
    raw = open(path, encoding="utf-8").read()
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", raw, re.S)
    if not m:
        continue
    fm, body = m.group(1), m.group(2)
    cats = parse_list(fm, "categories")
    tags = parse_list(fm, "tags")
    if NAME not in tags and NAME not in cats:
        continue
    if NAME in tags:
        tags = [t for t in tags if t != NAME]
        n_tag += 1
    if NAME not in cats:
        cats = cats + [NAME]
        n_cat += 1
    fm = strip_key(fm, "categories")
    fm = strip_key(fm, "tags")
    fm = fm.rstrip("\n") + "\n" + dash_block("categories", cats) + "\n" + dash_block("tags", tags)
    open(path, "w", encoding="utf-8", newline="\n").write("---\n%s\n---\n%s" % (fm, body))

print("tag-removed=%d cat-added=%d" % (n_tag, n_cat))
