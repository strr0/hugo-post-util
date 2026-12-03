import json
import re
import shutil
import tomllib
from pathlib import Path

import yaml
from markdown_it import MarkdownIt

SOURCE_ROOT = Path("./")
PROJECT_ROOT = Path("./")
CONTENT_ROOT = SOURCE_ROOT / "content" / "posts"
OUTPUT_ROOT = PROJECT_ROOT / "mock"
LEGACY_API_ROOT = PROJECT_ROOT / "public" / "api"
IMAGE_OUTPUT_ROOT = PROJECT_ROOT / "public" / "img"

markdown = MarkdownIt("commonmark", {"html": True, "linkify": True, "typographer": False})


def slugify(value: str) -> str:
    # JS 的 NFKC 规范化在 Python 中对应 unicodedata.normalize
    import unicodedata
    value = unicodedata.normalize("NFKC", value).strip().lower()
    return re.sub(r"\s+", "-", value)


def walk(directory: Path) -> list[Path]:
    files = sorted(directory.rglob("*.md"), key=lambda p: str(p))  # zh-CN locale 排序可用 locale.strxfrm
    return files


def as_string_array(value) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def html_to_text(html: str) -> str:
    html = re.sub(r"<(script|style)\b[^>]*>[\s\S]*?</\1>", " ", html, flags=re.I)
    html = re.sub(r"<[^>]+>", " ", html)
    html = (html.replace("&nbsp;", " ")
                .replace("&lt;", "<")
                .replace("&gt;", ">")
                .replace("&amp;", "&")
                .replace("&quot;", '"')
                .replace("&#39;", "'"))
    return re.sub(r"\s+", " ", html).strip()


def write_json(file_name: str, data) -> None:
    (OUTPUT_ROOT / file_name).write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


# ---- 读取 hugo.toml ----
config = tomllib.loads((SOURCE_ROOT / "hugo.toml").read_text(encoding="utf-8"))
params = config.get("params", {})
site = {
    "title": config.get("title"),
    "subtitle": params.get("sidebar", {}).get("subtitle", ""),
    "description": params.get("description", ""),
    "githubUrl": next(
        (item.get("url", "") for item in config.get("menus", {}).get("social", [])
         if item.get("name") == "GitHub"),
        "",
    ),
}

# ---- 解析文章 ----
categories: dict[str, dict] = {}
tags: dict[str, dict] = {}
articles: list[dict] = []
article_keys: set[str] = set()
referenced_images: set[str] = set()


def taxonomy_item(store: dict, name: str) -> dict:
    slug = slugify(name)
    existing = store.get(slug)
    if existing and existing["name"] != name:
        raise ValueError(f"分类或标签别名冲突：{existing['name']} / {name}")
    item = existing or {"name": name, "slug": slug}
    store[slug] = item
    return item


FRONT_MATTER_RE = re.compile(r"^---\s*\n([\s\S]*?)\n---\s*\n?")


def split_front_matter(source: str) -> tuple[dict, str]:
    m = FRONT_MATTER_RE.match(source)
    if not m:
        return {}, source
    data = yaml.safe_load(m.group(1)) or {}
    return data, source[m.end():]


from datetime import datetime, timezone


def to_iso(value) -> str:
    """把 date 转成 JS toISOString 等价的 UTC ISO 字符串。"""
    if isinstance(value, datetime):
        dt = value
    else:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


for file in walk(CONTENT_ROOT):
    source = file.read_text(encoding="utf-8")
    data, content = split_front_matter(source)
    slug = file.stem

    category_names = as_string_array(data.get("categories"))
    tag_names = as_string_array(data.get("tags"))

    if not data.get("title"):
        raise ValueError(f"文章缺少标题：{file}")
    if not category_names:
        raise ValueError(f"文章缺少分类：{file}")
    try:
        date = to_iso(data.get("date"))
    except Exception:
        raise ValueError(f"文章日期无效：{file}")

    article_categories = [taxonomy_item(categories, n) for n in category_names]
    article_tags = [taxonomy_item(tags, n) for n in tag_names]

    key = f"{article_categories[0]['slug']}/{slug}"
    if key in article_keys:
        raise ValueError(f"文章路径重复：{key}")
    article_keys.add(key)

    content_html = markdown.render(content)
    content_html = re.sub(r'(src=["\'])/img/', r"\1/bank/img/", content_html)
    for match in re.finditer(r"""<img\b[^>]*\bsrc=["']([^"']+)["']""", content_html, flags=re.I):
        image_url = match.group(1)
        if not image_url.startswith("/bank/img/"):
            continue
        image_path = re.split(r"[?#]", image_url)[0].removeprefix("/bank/")
        referenced_images.add(image_path)

    search_text = html_to_text(content_html)
    reading_time = max(1, -(-len(re.sub(r"\s", "", search_text)) // 400))  # ceil(a/b)

    articles.append({
        "title": str(data["title"]),
        "slug": slug,
        "categorySlug": article_categories[0]["slug"],
        "categorySlugs": [item["slug"] for item in article_categories],
        "tagSlugs": [item["slug"] for item in article_tags],
        "date": date,
        "readingTime": reading_time,
        "contentHtml": content_html,
    })

def _date_key(iso: str) -> str:
    return iso  # ISO 字符串本身可直接字典序比较

articles.sort(key=lambda a: (_date_key(a["date"]), a["title"]))  # 见下方说明


articles.sort(key=lambda a: (a["date"], a["title"]), reverse=False)
# 等价于 JS: b.date.localeCompare(a.date) || a.title.localeCompare(...)
# JS 版本是日期降序、标题升序，与单纯 reverse 不同，所以拆两步：
articles.sort(key=lambda a: a["title"])                 # 标题升序
articles.sort(key=lambda a: a["date"], reverse=True)    # 日期降序（稳定排序保持标题次序）

article_rows = []
article_categories_rows = []
article_tags_rows = []
for index, article in enumerate(articles):
    article_id = index + 1
    row = {k: v for k, v in article.items() if k not in ("categorySlugs", "tagSlugs")}
    article_rows.append({"id": article_id, **row})
    for sort_order, category_slug in enumerate(article["categorySlugs"]):
        article_categories_rows.append({
            "articleId": article_id, "categorySlug": category_slug, "sortOrder": sort_order,
        })
    for sort_order, tag_slug in enumerate(article["tagSlugs"]):
        article_tags_rows.append({
            "articleId": article_id, "tagSlug": tag_slug, "sortOrder": sort_order,
        })

# ---- 清理与复制静态资源 ----
shutil.rmtree(LEGACY_API_ROOT, ignore_errors=True)
shutil.rmtree(IMAGE_OUTPUT_ROOT, ignore_errors=True)
OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
for entry in OUTPUT_ROOT.glob("*.json"):
    entry.unlink()
shutil.copytree(SOURCE_ROOT / "static" / "img", IMAGE_OUTPUT_ROOT)

for image_path in referenced_images:
    if not (PROJECT_ROOT / "public" / image_path).exists():
        raise ValueError(f"正文图片不存在：{image_path}")


def main():
    # ---- 写出 JSON ----
    write_json("site.json", site)
    write_json("categories.json", sorted(categories.values(), key=lambda x: x["name"]))
    write_json("tags.json", sorted(tags.values(), key=lambda x: x["name"]))
    write_json("articles.json", article_rows)
    write_json("article_categories.json", article_categories_rows)
    write_json("article_tags.json", article_tags_rows)

    print(f"已迁移 {len(articles)} 篇文章、{len(categories)} 个分类、{len(tags)} 个标签")
    print(f"数据已按业务对象拆分到 mock，正文引用图片 {len(referenced_images)} 张，静态图片已复制到 public/img")
