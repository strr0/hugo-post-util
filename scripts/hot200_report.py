# -*- coding: utf-8 -*-
"""列出 java-hot-200 中与其他专题重复的题目，以及剩余题目的标题，便于设计分类规则。"""
import glob
import os
import re

from collections import defaultdict


def norm_title(text):
    t = re.sub(r"\s+", "", text)
    t = re.sub(r"[？?。.，,！!：:；;、（）()【】\[\]\"'`*#-]", "", t)
    return t.lower()


def title_of(path):
    return re.search(r'title: "(.*)"', open(path, encoding="utf-8").read()).group(1)


hot = sorted(glob.glob("content/posts/java-hot-200/q*.md"))
others = defaultdict(list)
for f in glob.glob("content/posts/*/q*.md"):
    if "java-hot-200" in f:
        continue
    others[norm_title(title_of(f))].append(f)

dup, rest = [], []
for f in hot:
    key = norm_title(title_of(f))
    if key in others:
        dup.append((f, title_of(f), others[key][0]))
    else:
        rest.append((f, title_of(f)))

lines = []
lines.append("重复 %d / 剩余 %d / 共 %d" % (len(dup), len(rest), len(hot)))
lines.append("")
lines.append("== 剩余题目 ==")
for f, t in rest:
    lines.append("  %-10s %s" % (os.path.basename(f)[:7], t))
lines.append("")
lines.append("== 重复题目（保留在哪个专题） ==")
for f, t, keep in dup:
    lines.append("  %-40s 保留: %s" % (t, os.path.basename(os.path.dirname(keep))))
open("scripts/hot200_report.txt", "w", encoding="utf-8").write("\n".join(lines))
print("written")
