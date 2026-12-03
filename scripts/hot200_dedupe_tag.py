# -*- coding: utf-8 -*-
"""java-hot-200 与其他专题去重，并给留下的题目补上分类与标签。

- 重复判定：标题去空白/标点后小写比对，重复的删除 java-hot-200 副本（保留专题原文）。
- 分类：按标题+正文首段关键词推断主题分类，沿用已有专题名（Redis/MySQL/JVM 等），
  新主题用 计算机网络/操作系统/设计模式/MyBatis/Netty/场景设计/性能排查/分布式。
- 标签：Java高频 + 分类 + 从标题抽取的关键词（categories/tags 用 YAML dash 列表，不含「面试题」）。
脚本可重复执行：删除幂等，front matter 整段重写。
"""
import glob
import os
import re
import shutil
import sys

DRY = "--dry" in sys.argv[1:]

HOT_DIR = os.path.join("content", "posts", "java-hot-200")
ROOT = os.path.join("content", "posts")
BACKUP_DIR = os.path.join("scripts", "hot200_removed")
CAT_TAXONOMY = re.compile(r"[？?。.！!：:；;、，,（）()【】\[\]\"'`*#\-]")

# 分类按优先级匹配：具体技术名优先，保证「线上 Redis 机器爆了」归 Redis而非性能排查
TOPIC_RULES = [
    ("Netty", [r"Netty", r"零拷贝", r"空轮询", r"Reactor"]),
    ("MyBatis", [r"MyBatis", r"Hibernate", r"持久层", r"\$\{"] ),
    ("设计模式", [r"设计模式", r"工厂模式", r"观察者模式", r"模板方法", r"策略模式",
              r"责任链", r"单例模式", r"代理模式", r"抽象工厂"]),
    ("Redis", [r"Redis", r"缓存穿透", r"缓存击穿", r"缓存机制"]),
    ("MySQL", [r"MySQL", r"InnoDB", r"select \*"]),
    ("JVM", [r"JVM", r"OOM", r"垃圾回收"]),
    ("计算机网络", [r"TCP", r"UDP", r"HTTPS?", r"OSI", r"Cookie", r"Session", r"Token",
              r"粘包", r"拆包", r"滑动窗口", r"TIME_WAIT", r"Epoll", r"Poll",
              r"I/O 模型", r"输入网址", r"网络角度"]),
    ("操作系统", [r"物理地址", r"逻辑地址", r"虚拟内存", r"线程和进程", r"用户态", r"内核态"]),
    ("分布式", [r"分布式锁", r"限流", r"幂等", r"CAP", r"一致性", r"Raft"]),
    ("场景设计", [r"如何设计", r"让你设计", r"秒杀", r"短链", r"点赞系统", r"RPC 框架",
              r"分布式 ID", r"发号器"]),
    ("性能排查", [r"线上", r"排查", r"飙高", r"如何优化", r"怎么分析", r"内存溢出", r"内存占用"]),
]

# 第二维度：题目性质（排查/设计类）即使已归到具体技术，也补个标签
NATURE_RULES = [
    ("性能排查", [r"线上", r"排查", r"飙高", r"如何优化", r"怎么分析", r"内存溢出", r"内存占用"]),
    ("场景设计", [r"如何设计", r"让你设计", r"秒杀", r"短链", r"点赞系统", r"RPC", r"发号器"]),
]

# 标签关键词：命中即作为 tag（最多 3 个）
KEYWORD_RULES = [
    "TCP", "UDP", "三次握手", "四次挥手", "TIME_WAIT", "滑动窗口", "粘包", "HTTP", "HTTPS",
    "OSI", "Cookie", "Session", "Token", "Epoll", "I/O 模型", "Netty", "零拷贝", "Reactor",
    "空轮询", "MyBatis", "Hibernate", "设计模式", "单例模式", "工厂模式", "观察者模式",
    "模板方法", "策略模式", "责任链", "代理模式", "抽象工厂", "秒杀", "短链", "点赞系统",
    "RPC", "分布式 ID", "分布式锁", "限流", "CPU 飙高", "内存溢出", "OOM", "JVM", "Redis",
    "MySQL", "线程", "进程", "物理地址", "逻辑地址", "缓存", "插件",
]


def norm_title(text):
    return CAT_TAXONOMY.sub("", re.sub(r"\s+", "", text)).lower()


def read(path):
    return open(path, encoding="utf-8").read()


def split_fm(raw):
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", raw, re.S)
    return m.group(1), m.group(2)


def title_of(fm):
    return re.search(r'title: "(.*)"', fm).group(1)


def match_topic(hay):
    for topic, pats in TOPIC_RULES:
        for p in pats:
            if re.search(p, hay, re.I):
                return topic
    return None


def infer_topic(fm, body):
    """优先按标题定分类，标题无命中再看正文首段，避免正文里的旁支技术名抢分类。"""
    title = title_of(fm)
    return match_topic(title) or match_topic(body[:400]) or "Java高频"


def match_tags(fm, topic):
    """标签关键词从标题取；题目性质（排查/设计）作为额外标签。不再使用「面试题」伪标签。"""
    title = title_of(fm)
    tags = ["Java高频", topic]
    for name, pats in NATURE_RULES:
        if name == topic or len(tags) >= 5:
            continue
        if any(re.search(p, title, re.I) for p in pats):
            tags.append(name)
    for kw in KEYWORD_RULES:
        if len(tags) >= 5 or kw in tags:
            continue
        if re.search(re.escape(kw), title, re.I):
            tags.append(kw)
    return tags


def yaml_quote(text):
    return '"%s"' % text.replace("\\", "\\\\").replace('"', '\\"')


def other_topics():
    """其他专题的规范化标题集合。"""
    seen = set()
    for f in glob.glob(os.path.join(ROOT, "*", "q*.md")):
        if os.path.basename(os.path.dirname(f)) == "java-hot-200":
            continue
        seen.add(norm_title(title_of(split_fm(read(f))[0])))
    return seen


def main():
    keep_titles = other_topics()
    os.makedirs(BACKUP_DIR, exist_ok=True)
    files = sorted(glob.glob(os.path.join(HOT_DIR, "q*.md")))
    removed, tagged = [], []
    for f in files:
        raw = read(f)
        fm, body = split_fm(raw)
        title = title_of(fm)
        if norm_title(title) in keep_titles:
            # 剔除前先备份，需要时可直接从备份或重生 PDF 提取找回
            if not DRY:
                os.makedirs(BACKUP_DIR, exist_ok=True)
                shutil.copy2(f, os.path.join(BACKUP_DIR, os.path.basename(f)))
                os.remove(f)
            removed.append(title)
            continue
        topic = infer_topic(fm, body)
        tags = match_tags(fm, topic)
        title_line = re.search(r"^title: .*$", fm, re.M).group(0)
        date_line = re.search(r"^date: .*$", fm, re.M).group(0)
        new_fm = "\n".join([
            title_line,
            date_line,
            "categories:\n  - %s" % yaml_quote(topic),
            "tags:\n" + "\n".join("  - %s" % yaml_quote(x) for x in tags),
        ])
        if not DRY:
            open(f, "w", encoding="utf-8", newline="\n").write("---\n%s\n---\n%s" % (new_fm, body.lstrip("\n")))
        tagged.append((os.path.basename(f), title, topic, tags))

    idx = os.path.join(HOT_DIR, "_index.md")
    fm, body = split_fm(read(idx))
    body = "整理自面试鸭「Java高频面试题速记通关版」，已剔除与其他专题重复的 %d 题，剩余 %d 个问题。\n" % (
        len(removed), len(tagged))
    if not DRY:
        open(idx, "w", encoding="utf-8", newline="\n").write("---\n%s\n---\n\n%s" % (fm, body))

    lines = ["%s：剔除 %d 题，保留并补分类 %d 题" % ("DRY-RUN" if DRY else "已执行", len(removed), len(tagged)),
             "", "== 保留 =="]
    for fname, title, topic, tags in tagged:
        lines.append("  [%s] %s" % (topic, title))
        lines.append("      tags: %s" % ", ".join(tags))
    lines.append("")
    lines.append("== 剔除 ==")
    lines += ["  " + t for t in removed]
    open("scripts/hot200_dedupe_report.txt", "w", encoding="utf-8").write("\n".join(lines))
    print("removed=%d kept=%d" % (len(removed), len(tagged)))


if __name__ == "__main__":
    main()
