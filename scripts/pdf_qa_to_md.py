# -*- coding: utf-8 -*-
"""把 assets 下的面试鸭「速记通关版」PDF 提取为按分类归置的 Hugo Markdown 问答。

识别依据（PDF 字体样式 + 几何）：
- 问题标题：SourceHanSansCN-Bold，字号明显大于正文
- 正文：SourceHanSansCN-Regular
- 小标题：整行几乎全粗体，且与上一段有段间距；句中粗体强调保留为 `**行内粗体**`
- 代码：DejaVuSansMono，位于代码缩进位；按 x0 还原缩进
- 文档大标题（字号 >= 13）、页脚广告丢弃
段落合并按行距判定：同一自然段行距约一个行高，跨段间距更大。
粗体行只有在「与上一行同段（行距≈1 倍）且句子未收尾」时才并回正文，避免把小标题误接进正文。
题目超链接：PDF 里每个蓝色题目标题带一条 /question/<id> 的 URI 注解，按页面矩形与标题行重叠匹配，
写到题内正文首行 `[**标题**](url)`；广告位链接（站点首页等）不匹配标题行自然丢弃。
图片：版面中的整页宽插图（流程图/示意图，均为 FlateDecode RGB8）手动编码为 PNG 落到
static/img/<分类>/，按垂直位置插进正文，文件名按题目编号 qNNN-k.png。

注意：本脚本按 PDF 原文全量生成，重跑会把 java-hot-200 中已剔除的 145 道重复题写回来；
重跑后需依次再执行 scripts/hot200_dedupe_tag.py、scripts/hot200_mark_highfreq.py、
scripts/revert_tags.py（清掉去重脚本补的关键词标签，只留专题名 + Java高频）恢复现状。
front matter 的 categories/tags 用 YAML dash 列表，不含「面试题」伪标签，分类即专题名。
（scripts/refine_tags.py 是可选的关键词标签批量补充工具，不在默认链路里。）
"""
import logging
logging.disable(logging.WARNING)

import glob
import os
import re
import shutil
import struct
import sys
import unicodedata
import zlib
from collections import Counter
from datetime import datetime, timedelta, timezone

from pdfminer.high_level import extract_pages
from pdfminer.layout import LTChar, LTFigure, LTImage, LTTextContainer, LTTextLine
from pypdf import PdfReader

CST = timezone(timedelta(hours=8))
OUT_DIR = os.path.join("content", "posts")

# 文件名关键字 -> (slug, 分类名)
CATEGORIES = [
    ("Java 集合", ("java-collections", "Java集合")),
    ("Java 基础", ("java-basics", "Java基础")),
    ("Java 并发", ("java-concurrency", "Java并发")),
    ("Java 虚拟机", ("jvm", "JVM")),
    ("Java 热门面试题", ("java-hot-200", "Java高频")),
    ("MySQL", ("mysql", "MySQL")),
    ("Redis", ("redis", "Redis")),
    ("SpringBoot", ("spring-boot", "SpringBoot")),
    ("SpringCloud", ("spring-cloud", "SpringCloud")),
    ("Spring 面试题", ("spring", "Spring")),
    ("消息队列", ("mq", "消息队列")),
]

# PDF 里汉字被降级成康熙部首 / 兼容码位，逐字符还原，避免 NFKC 把全角标点一并转掉
FIX_RANGES = ((0x2E80, 0x2EFF), (0x2F00, 0x2FDF), (0xFB00, 0xFB4F))

# 这些部首码位 NFKC 后仍是部首（或繁体），而原文是简体，直接映射
RADICAL_MAP = {
    "\u2ed3": "\u957f",  # ⻓ 长
    "\u2ec5": "\u89c1",  # ⻅ 见
    "\u2eda": "\u9875",  # ⻚ 页
    "\u2ed4": "\u95e8",  # ⻔ 门
    "\u2ec9": "\u8d1d",  # ⻉ 贝
    "\u2edb": "\u98ce",  # ⻛ 风
    "\u2ecb": "\u8f66",  # ⻋ 车
    "\u2ee2": "\u9a6c",  # ⻢ 马
    "\u2eec": "\u9f50",  # ⻬ 齐
    "\u2ec6": "\u89d2",  # ⻆ 角
    "\u2ee3": "\u9aa8",  # ⻣ 骨
    "\u2edc": "\u98de",  # ⻜ 飞
    "\u2ee5": "\u9c7c",  # ⻥ 鱼
    "\u2ee4": "\u9b3c",  # ⻤ 鬼
    "\u2ea0": "\u6c11",  # ⺠ 民
    "\u2e9f": "\u6bcd",  # ⺟ 母
}

AD_PATTERNS = re.compile(
    r"(本资源来[自⾃]|推荐更多免费|编程导航学习|企业[⾼高]频面试题库|精选简历模板|"
    r"AI 资源导航|模拟面试：随时随地|开始刷题，面试遇原题|免费学编程资源)"
)

CJK_RE = re.compile(r"[\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]")

# 题目详情页链接（区别于页首广告位的站点首页链接）
QUESTION_URI_RE = re.compile(r"mianshiya\.com/bank/\d+/question/\d+")


def fix_glyphs(text):
    out = []
    for ch in text:
        if ch in RADICAL_MAP:
            out.append(RADICAL_MAP[ch])
            continue
        cp = ord(ch)
        if any(lo <= cp <= hi for lo, hi in FIX_RANGES):
            out.append(unicodedata.normalize("NFKC", ch))
        else:
            out.append(ch)
    return "".join(out)


def is_mono(ch):
    return "Mono" in (ch.fontname or "")


def is_bold(ch):
    return "Bold" in (ch.fontname or "")


def bold_stat(chars):
    """返回 (粗体字符占比, 开头连续非粗体字符数)，用于区分小标题与句中强调。"""
    n = len(chars)
    if not n:
        return 0.0, 0
    cov = sum(1 for c in chars if is_bold(c)) / n
    prefix = 0
    for c in chars:
        if is_bold(c):
            break
        prefix += 1
    return cov, prefix


def mono_width(chars):
    ws = sorted(c.x1 - c.x0 for c in chars if is_mono(c) and c.x1 > c.x0)
    return ws[len(ws) // 2] if ws else 4.8


def read_lines(path):
    """按版面顺序（自上而下）返回 (行字典列表, 页内自上而下的图片列表)。"""
    raw = []
    images = []
    for pi, page in enumerate(extract_pages(path)):
        for el in sorted([e for e in page if isinstance(e, LTTextContainer)], key=lambda b: -b.y1):
            for line in el:
                if not isinstance(line, LTTextLine):
                    continue
                chars = [c for c in line if isinstance(c, LTChar)]
                if not chars:
                    continue
                text = line.get_text().rstrip("\n")
                if not text.strip():
                    continue
                fonts = Counter(c.fontname or "" for c in chars)
                sizes = Counter(round(c.size, 1) for c in chars)
                first_glyph = next((c.x0 for c in chars if c.get_text().strip() != ""), line.x0)
                cov, prefix = bold_stat(chars)
                raw.append({
                    "page": pi,
                    "top": line.y1,
                    "bottom": line.y0,
                    "x0": line.x0,
                    "x1": line.x1,
                    "x_glyph": first_glyph,
                    "text": text,
                    "font": fonts.most_common(1)[0][0],
                    "size": sizes.most_common(1)[0][0],
                    "mono_ratio": sum(1 for c in chars if is_mono(c)) / len(chars),
                    "bold_cov": cov,
                    "bold_prefix": prefix,
                    "chars": chars,
                    "line": line,
                })
        acc = []
        _walk_images(page, acc)
        acc.sort(key=lambda e: -e.bbox[3])
        images.extend((pi, e) for e in acc)
    return raw, images


def _walk_images(el, acc):
    for e in el:
        if isinstance(e, LTFigure):
            _walk_images(e, acc)
        elif isinstance(e, LTImage):
            acc.append(e)


def read_links(path):
    """逐页收集题目 URI 注解：{页号: [(rect, uri)]}，rect 与 pdfminer 同为 y 向上坐标。"""
    r = PdfReader(path)
    per_page = {}
    for pi, page in enumerate(r.pages):
        items = []
        for a in (page.get("/Annots") or []):
            o = a.get_object()
            act = o.get("/A")
            if act is None or act.get("/S") != "/URI":
                continue
            uri = act.get("/URI")
            if not isinstance(uri, str) or not QUESTION_URI_RE.search(uri):
                continue
            rect = o.get("/Rect")
            if rect is None or len(rect) != 4:
                continue
            items.append(([float(x) for x in rect], uri))
        if items:
            per_page[pi] = items
    return per_page


def attach_links(rows, links):
    """给标题行匹配题目链接：取与行矩形重叠面积最大的注解；折行标题在 build_blocks 里继承。"""
    for r in rows:
        if r["kind"] != "title":
            continue
        best, best_ov = None, 0.0
        for rect, uri in links.get(r["page"], []):
            oy = min(rect[3], r["top"]) - max(rect[1], r["bottom"])
            if oy <= 0:
                continue
            ox = min(rect[2], r["x1"]) - max(rect[0], r["x0"])
            if ox > 0 and oy * ox > best_ov:
                best, best_ov = uri, oy * ox
        if best:
            r["link"] = best


def png_encode(w, h, rgb_bytes):
    """RGB8 裸数据 -> PNG（逐行 filter 0），不依赖 Pillow。"""
    rows = b"".join(
        b"\x00" + rgb_bytes[y * w * 3:(y + 1) * w * 3] for y in range(h)
    )

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + \
            struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 6))
            + chunk(b"IEND", b""))


def write_images(images, img_dir):
    """把 LTImage 解码存为 PNG，返回（待插入伪行列表, token->文件路径）。非 RGB8 的丢弃并告警。"""
    img_rows, img_map = [], {}
    seq_by_page = Counter()
    for pi, e in images:
        st = e.stream
        w, h = int(st.attrs["Width"]), int(st.attrs["Height"])
        try:
            data = st.get_data()
        except Exception:
            data = None
        if not data or len(data) != w * h * 3:
            print("[WARN] 跳过非 RGB8 图片 page=%d %dx%d" % (pi, w, h))
            continue
        seq = seq_by_page[pi]
        seq_by_page[pi] += 1
        key = (pi, seq)
        tmp = os.path.join(img_dir, "p%d_%d.png" % key)
        with open(tmp, "wb") as f:
            f.write(png_encode(w, h, data))
        img_map[key] = tmp
        img_rows.append({"page": pi, "top": e.bbox[3], "bottom": e.bbox[1],
                         "kind": "image", "text": "{IMG:%d:%d}" % key})
    return img_rows, img_map


def merge_images(rows, img_rows):
    """把图片伪行插到同页第一条完全位于其下方的文本行之前。"""
    for im in sorted(img_rows, key=lambda x: (x["page"], -x["top"])):
        pos = len(rows)
        for i, r in enumerate(rows):
            if r["page"] > im["page"] or (r["page"] == im["page"] and r["top"] < im["bottom"]):
                pos = i
                break
        rows.insert(pos, im)


def classify(rows):
    """结合全文统计判定每行角色，返回 (正文号, 代码左边界, 行距)。"""
    body_sizes = Counter(r["size"] for r in rows
                         if "Bold" not in r["font"] and r["mono_ratio"] < 0.5)
    body_size = body_sizes.most_common(1)[0][0] if body_sizes else 8.2

    body_x = Counter(round(r["x0"]) for r in rows
                     if "Bold" not in r["font"] and r["mono_ratio"] < 0.3
                     and abs(r["size"] - body_size) < 1.5)
    lefts = [x for x, n in body_x.items() if n >= 3]
    body_left = min(lefts) if lefts else 56.0
    code_cands = [r["x0"] for r in rows if r["mono_ratio"] >= 0.6]
    if code_cands:
        # 取代码行最常见左边距，避免个别行因首字符宽度偶差导致整块缩进偏 1 格
        code_left = Counter(round(x) for x in code_cands).most_common(1)[0][0]
    else:
        code_left = body_left + 8
    if code_left < body_left + 3:
        code_left = body_left + 6

    # 行距：正文相邻行的 top 差中位数，用于段落切分
    pitch = est_pitch(rows, body_size)

    for r in rows:
        r["text"] = fix_glyphs(r["text"])
        mw = mono_width(r["chars"])
        r["mono_w"] = mw or 4.8
        if r["size"] >= 13 or AD_PATTERNS.search(r["text"].strip()):
            r["kind"] = "drop"
        elif "Bold" in r["font"] and r["size"] >= body_size + 0.8:
            r["kind"] = "title"
        elif (r["bold_cov"] >= 0.5 and r["bold_prefix"] <= 3 and r["mono_ratio"] < 0.5):
            # 几乎整行加粗、开头没有正文（"1）"这类序号除外）才算小标题；
            # 否则是句中带粗体强调的句子，按正文聚段以免被切断
            r["kind"] = "subhead"
        elif r["x0"] >= code_left - 1.2 and r["mono_ratio"] >= 0.25:
            r["kind"] = "code"
            spaces = len(r["text"]) - len(r["text"].lstrip())
            geo = max(0, round((r["x_glyph"] - code_left) / r["mono_w"]))
            r["indent"] = max(spaces, geo)
        else:
            r["kind"] = "body"
        r["pitch"] = pitch
    return body_size, code_left, pitch


def est_pitch(rows, body_size):
    """正文相邻行 top 差的中位数，即一个行高。"""
    diffs = []
    prev = None
    for r in rows:
        if abs(r["size"] - body_size) < 1.5 and r["mono_ratio"] < 0.3:
            if prev and prev["page"] == r["page"]:
                d = round(prev["top"] - r["top"], 1)
                if 4 < d < 40:
                    diffs.append(d)
            prev = r
    if not diffs:
        return body_size * 1.65
    diffs.sort()
    return diffs[len(diffs) // 2]


def tidy_cjk_space(text):
    """清理 PDF 换行带来的标点旁多余空格。"""
    text = re.sub(r"([^\S\n]){2,}", " ", text)
    text = re.sub(r"([\u3001\u3002\uff0c\uff1a\uff1b\uff1b\uff01\uff1f\u3001、，。：；！？])\s+", r"\1", text)
    text = re.sub(r"\s+([\u3002\uff0c\uff1a\uff1b\uff01\uff1f、，。：；！？）\u3001])", r"\1", text)
    text = re.sub(r"\s+`", "`", text)
    text = re.sub(r"`\s+(?=[\u3000-\u303f\u4e00-\u9fff\uff00-\uffef])", "`", text)
    # 粗体标记内侧不留空格（否则 markdown 不渲染），中文与粗体之间不补空格
    text = re.sub(r"([\u3000-\u303f\u4e00-\u9fff\uff00-\uffef])\s+(\*\*)", r"\1\2", text)
    text = re.sub(r"(\*\*)\s+(?=[\u3000-\u303f\u4e00-\u9fff\uff00-\uffef])", r"\1", text)
    return text.strip()


def styled_text(r):
    """把一行按字符态包成 `code` / **bold**（LTAnno 补进去的空格沿用前一个字符的态）。"""
    seq = []
    seen = False
    for obj in r["line"]:
        if isinstance(obj, LTChar):
            mono, bold = is_mono(obj), is_bold(obj)
            seen = True
        else:
            t = obj.get_text()
            if t == "\n" or not seen:
                continue
            mono, bold = seq[-1][1:] if seq else (False, False)
        if mono:
            bold = False            # 代码片段内不加粗，避免 **`x`** 嵌套
        seq.append((obj.get_text(), mono, bold))

    pieces = []
    prev = None
    for t, mono, bold in seq:
        state = "code" if mono else ("bold" if bold else None)
        if state != prev:
            if prev == "code":
                pieces.append("`")
            elif prev == "bold":
                pieces.append("**")
            if state == "code":
                pieces.append("`")
            elif state == "bold":
                pieces.append("**")
            prev = state
        pieces.append(t)
    if prev == "code":
        pieces.append("`")
    elif prev == "bold":
        pieces.append("**")
    text = fix_glyphs("".join(pieces))
    text = re.sub(r"`\s*`", "", text)                  # 相邻两段行内代码合并
    text = re.sub(r"\*\*\s*\*\*", "", text)            # 相邻两段粗体合并
    return tidy_cjk_space(text)


def md_edge(text, head):
    """取行的首个/末尾可见字符，跳过 markdown 标记，用于拼接时判定是否补空格。"""
    t = text.lstrip(" `*") if head else text.rstrip(" `*")
    return t[-1] if t else ""


def join_lines(a, b):
    """中英文换行拼接：CJK 相邻直接连，否则补空格。"""
    if not a:
        return b
    if not b:
        return a
    if CJK_RE.search(md_edge(a, False)) and CJK_RE.search(md_edge(b, True)):
        return a + b
    return a + " " + b


LIST_RE = re.compile(r"^\s*\d{1,2}\s*[）)、.]\s*\D")
SENT_TAIL_RE = re.compile(r"[。？！?!：:;；…）)】》”’\"]$")
NUM_HEAD_RE = re.compile(r"^\s*\d{1,2}\s*[）)、.]\s*\D")


def ends_sentence(text):
    """句子是否已收尾（去掉尾部的 markdown 标记再看）。未收尾的行可能是被拆开的句子。"""
    t = re.sub(r"[*`\s]+$", "", text)
    return bool(SENT_TAIL_RE.search(t))


def page_span(rows):
    """返回页高估计，用于跨页衔接判定。"""
    return max(r["top"] for r in rows) if rows else 842.0


def is_continuation(prev, r, pitch, page_top):
    """行是否接上一行（含跨页衔接）。"""
    if prev is None:
        return False
    gap = prev["top"] - r["top"]
    if prev["page"] == r["page"]:
        return 0 < gap <= pitch * 1.45
    # 上一页最后一行 + 下一页第一行，视为跳页断行
    return prev["top"] < pitch * 8 and r["top"] > page_top - pitch * 8


def build_blocks(rows):
    """把行序列聚合成 (kind, [文本]) 块。"""
    blocks = []
    cur = None  # [kind, [lines]]
    page_top = page_span(rows)
    pitch = rows[0]["pitch"] if rows else 13.5

    def close():
        nonlocal cur
        if cur:
            blocks.append(tuple(cur))
        cur = None

    prev = None
    for r in rows:
        kind = r["kind"]
        if kind == "drop":
            close()
            prev = None
            continue
        if kind == "image":
            close()
            blocks.append(("image", [r["text"]], None))
            prev = None
            continue
        if kind == "title":
            # 长标题会折行：上一标题未以句末标点收尾则视为同一标题
            if cur is not None and cur[0] == "title" and not re.search(r"[？?。.！!：:]$", cur[1][-1]):
                cur[1].append(fix_inline_space(r["text"].strip()))
                if cur[2] is None:
                    cur[2] = r.get("link")
                prev = r
                continue
            close()
            cur = ["title", [fix_inline_space(r["text"].strip())], r.get("link")]
            prev = r
            continue
        if kind == "subhead":
            txt = styled_text(r)
            # 上一行止于同段且句子未收尾：这粗体其实是句末强调，并回正文段
            if (cur is not None and cur[0] == "body" and prev is not None
                    and is_continuation(prev, r, pitch, page_top)
                    and not ends_sentence(cur[1][-1])):
                cur[1].append(txt)
                prev = r
                continue
            close()
            cur = ["subhead", [txt], None]
            prev = r
            continue

        text = (" " * r.get("indent", 0) + r["text"].strip()) if kind == "code" else styled_text(r)
        # 反方向：小标题行尾是被拆开的句子，下一行正文接回去（带序号的小标题除外）
        if (kind == "body" and cur is not None and cur[0] == "subhead" and prev is not None
                and is_continuation(prev, r, pitch, page_top)
                and not ends_sentence(cur[1][-1]) and not NUM_HEAD_RE.match(cur[1][-1])
                and not LIST_RE.match(text)):
            cur[0] = "body"
            cur[1].append(text)
            prev = r
            continue
        new_para = (
            kind == "body" and cur is not None and cur[0] == "body" and LIST_RE.match(text)
        )
        if not (cur is not None and cur[0] == kind and not new_para
                and is_continuation(prev, r, pitch, page_top)):
            close()
            cur = [kind, [], None]
        cur[1].append(text)
        prev = r
    close()
    return blocks


def fix_inline_space(text):
    return tidy_cjk_space(re.sub(r"\s+", " ", text))


def render(blocks):
    """块序列 -> 问答列表 [(标题, [正文段], 题目链接)]。"""
    questions = []
    cur_title = None
    cur_body = []
    cur_link = None

    def flush():
        nonlocal cur_title, cur_body, cur_link
        if cur_title:
            questions.append((fix_inline_space(cur_title), list(cur_body), cur_link))
        cur_title, cur_body, cur_link = None, [], None

    for kind, lines, link in blocks:
        if kind == "title":
            flush()
            cur_title = " ".join(l for l in lines if l)
            cur_link = link
            continue
        if cur_title is None:
            continue  # 首个问题之前的简介/广告丢弃
        if kind == "code":
            cur_body.append("```java\n" + "\n".join(lines) + "\n```")
        elif kind == "image":
            cur_body.append("![](%s)" % lines[0])
        elif kind == "subhead":
            t = lines[0]
            cur_body.append(t if "**" in t else "**%s**" % t)
        else:
            text = ""
            for ln in lines:
                text = join_lines(text, ln)
            if text:
                cur_body.append(text)
    flush()
    return questions


def yaml_quote(text):
    return '"%s"' % text.replace("\\", "\\\\").replace('"', '\\"')


def ascii_slug(title, idx):
    """用标题里的英文术语拼文件名，避免中文 URL；无英文词则只用编号。"""
    toks = re.findall(r"[A-Za-z][A-Za-z0-9+#\-.]*", title)
    parts = []
    total = 0
    for t in toks:
        t = t.strip("-.").lower().replace(".", "")
        t = re.sub(r"[^a-z0-9+-]", "", t)
        if len(t) < 2:
            continue
        if total + len(t) > 40:
            break
        parts.append(t)
        total += len(t) + 1
    s = "-".join(parts[:5])
    name = "q%03d-%s" % (idx, s) if s else "q%03d" % idx
    return name.rstrip("-+")


def process(path, slug, cname, cat_dt):
    rows, img_els = read_lines(path)
    classify(rows)
    attach_links(rows, read_links(path))

    img_dir = os.path.join("static", "img", slug)
    url_base = "/img/%s" % slug
    if os.path.isdir(img_dir):
        shutil.rmtree(img_dir)
    os.makedirs(img_dir, exist_ok=True)
    img_rows, img_map = write_images(img_els, img_dir)
    merge_images(rows, img_rows)
    questions = render(build_blocks(rows))

    out_dir = os.path.join(OUT_DIR, slug)
    os.makedirs(out_dir, exist_ok=True)

    # 旧版「一个分类一篇长文」的产物，与本题目录下的 _index.md 冲突，清掉
    legacy = os.path.join(out_dir, "index.md")
    if os.path.isfile(legacy):
        os.remove(legacy)
    # 重跑时先清空旧的题目文件，避免命名规则变化留下重复
    for stale in glob.glob(os.path.join(out_dir, "q[0-9][0-9][0-9]*.md")):
        os.remove(stale)

    # 分类页（section）
    with open(os.path.join(out_dir, "_index.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write("---\n")
        f.write("title: %s\n" % yaml_quote("%s面试题速记" % cname))
        f.write("date: %s\n" % cat_dt.isoformat())
        f.write("categories:\n  - %s\n" % yaml_quote(cname))
        f.write("tags:\n  - %s\n" % yaml_quote(cname))
        f.write("---\n\n")
        f.write("整理自面试鸭「%s面试题速记通关版」，共 %d 个问题。\n" % (cname, len(questions)))

    n_img = 0
    n_link = 0
    for i, (title, body, link) in enumerate(questions, 1):
        q_dt = cat_dt - timedelta(minutes=i)
        fname = ascii_slug(title, i) + ".md"
        # 把 {IMG:page:seq} 占位符换成按题号命名的正式图片引用
        k = 0
        resolved = []
        for b in body:
            m = re.fullmatch(r"!\[\]\(\{IMG:(\d+):(\d+)\}\)", b)
            if m:
                key = (int(m.group(1)), int(m.group(2)))
                k += 1
                final_name = "q%03d-%d.png" % (i, k)
                if os.path.isfile(img_map.get(key, "")):
                    os.replace(img_map[key], os.path.join(img_dir, final_name))
                    n_img += 1
                resolved.append("![](%s/%s)" % (url_base, final_name))
            else:
                resolved.append(b)
        with open(os.path.join(out_dir, fname), "w", encoding="utf-8", newline="\n") as f:
            f.write("---\n")
            f.write("title: %s\n" % yaml_quote(title))
            f.write("date: %s\n" % q_dt.isoformat())
            f.write("categories:\n  - %s\n" % yaml_quote(cname))
            f.write("tags:\n  - %s\n" % yaml_quote(cname))
            f.write("---\n\n")
            if link:
                n_link += 1
                f.write("[**%s**](%s)\n\n" % (title, link))
            for b in [x for x in resolved if x]:
                f.write(b + "\n\n")

    # 首题之前/未被引用的临时图片清掉
    for tmp in img_map.values():
        if os.path.isfile(tmp):
            os.remove(tmp)

    with open(os.path.join("scripts", "titles_%s.txt" % slug), "w", encoding="utf-8") as tf:
        tf.write("\n".join(t for t, _, _ in questions))
    return len(questions), out_dir, n_link, n_img


def main():
    only = sys.argv[1] if len(sys.argv) > 1 else None
    # 日期排在已有文章（最新 2026-10-20）之前，不干扰原有首页列表顺序
    base = datetime(2026, 10, 19, 23, 0, tzinfo=CST)
    pdfs = sorted(glob.glob(os.path.join("resources", "*.pdf")))
    for seq, pdf in enumerate(pdfs):
        name = os.path.basename(pdf)
        match = next(((s, c) for k, (s, c) in CATEGORIES if k in name), None)
        if not match:
            print("[SKIP] 未匹配分类: %s" % name)
            continue
        slug, cname = match
        if only and only != slug:
            continue
        n, out_dir, n_link, n_img = process(pdf, slug, cname, base - timedelta(days=seq))
        print("[OK] %s -> %s（%d 题，链接 %d，图片 %d）" % (name, out_dir, n, n_link, n_img))
