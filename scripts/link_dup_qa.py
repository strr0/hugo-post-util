# -*- coding: utf-8 -*-
"""校验面试题链接：1) 是否每题都有超链接；2) 重复题目的链接是否一致。

重复判定沿用 hot200_dedupe_tag 的规范化标题口径（去空白/标点、小写）。
链接比对分两层：完整 URL；以及只取 /question/<id> 的题目 ID
（同一题在不同 PDF 的 bank 前缀可能不同，ID 相同即视为同一原文链接）。
"""
import glob
import io
import os
import re
from collections import defaultdict

CAT_TAXONOMY = re.compile(r"[？?。.！!：:；;、，,（）()【】\[\]\"'`*#\-]")
LINK_RE = re.compile(r"\]\((https://www\.mianshiya\.com/bank/(\d+)/question/(\d+))\)")

out = io.StringIO()
files = sorted(glob.glob(os.path.join("content", "posts", "*", "q*.md")))

no_link = []
by_title = defaultdict(list)  # 规范标题 -> [(文件, url, qid)]
for f in files:
    txt = open(f, encoding="utf-8").read()
    title = re.search(r'title: "(.*)"', txt).group(1)
    norm = CAT_TAXONOMY.sub("", re.sub(r"\s+", "", title)).lower()
    m = LINK_RE.search(txt)
    if not m:
        no_link.append((f, title))
    else:
        by_title[norm].append((f, m.group(1), m.group(3)))

print("== 1) 链接覆盖率 ==", file=out)
print("题目文件总数: %d" % len(files), file=out)
print("有链接: %d" % sum(len(v) for v in by_title.values()), file=out)
print("无链接: %d" % len(no_link), file=out)
for f, t in no_link:
    print("  [NO-LINK] %s  %s" % (f, t), file=out)

dup_cnt = 0
conflict_full = 0
conflict_qid = 0
print("\n== 2) 重复题目链接一致性 ==", file=out)
for norm, occ in sorted(by_title.items()):
    if len(occ) < 2:
        continue
    dup_cnt += 1
    urls = {u for _, u, _ in occ}
    qids = {q for _, _, q in occ}
    if len(urls) > 1:
        conflict_full += 1
        if len(qids) == 1:
            print("  [仅bank前缀不同] %s（%d 处，qid=%s）" % (occ[0][0].split(os.sep)[-1], len(occ), qids.pop()), file=out)
        else:
            conflict_qid += 1
            print("  [题目ID不同!] %s" % occ[0][1][:60], file=out)
            for f, u, q in occ:
                print("      %s\n        %s" % (f, u), file=out)

print("\n重复标题数: %d" % dup_cnt, file=out)
print("完整URL不一致数: %d（其中仅bank前缀不同属正常）" % conflict_full, file=out)
print("question ID 不一致数: %d" % conflict_qid, file=out)

with open(os.path.join("scripts", "link_dup_qa.out"), "w", encoding="utf-8") as f:
    f.write(out.getvalue())
print("done")
