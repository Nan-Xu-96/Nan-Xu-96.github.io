"""Discover blog posts directly from Markdown and optional YAML front matter."""

from datetime import date, datetime
from pathlib import Path
import re
import subprocess
import unicodedata
from zoneinfo import ZoneInfo

import yaml

from article_markdown import MARKDOWN


DATE_PREFIX = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:[-_ ]|$)")


def split_front_matter(source):
    lines = source.removeprefix("\ufeff").splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return {}, source.removeprefix("\ufeff")
    for index, line in enumerate(lines[1:], 1):
        if line.strip() == "---":
            metadata = yaml.safe_load("".join(lines[1:index])) or {}
            if not isinstance(metadata, dict):
                raise ValueError("Markdown 文件头必须是 YAML 字段列表")
            return metadata, "".join(lines[index + 1:])
    raise ValueError("Markdown 文件头缺少结束的 ---")


def inline_text(token):
    pieces = []
    for child in token.children or []:
        if child.type in {"text", "code_inline", "math_inline"}:
            pieces.append(child.content)
        elif child.type in {"softbreak", "hardbreak"}:
            pieces.append(" ")
        elif child.type == "image":
            pieces.append(inline_text(child))
    return "".join(pieces).strip()


def markdown_text(body):
    title = ""
    summary = ""
    tokens = MARKDOWN.parse(body)
    for index, token in enumerate(tokens[:-1]):
        following = tokens[index + 1]
        if following.type != "inline":
            continue
        if token.type == "heading_open" and token.tag == "h1" and not title:
            title = inline_text(following)
        if token.type == "paragraph_open" and not summary:
            summary = inline_text(following)
    return title, summary[:160] + ("…" if len(summary) > 160 else "")


def article_date(metadata, source, root):
    value = metadata.get("date")
    if value is not None:
        if isinstance(value, datetime):
            return value.date().isoformat()
        if isinstance(value, date):
            return value.isoformat()
        return date.fromisoformat(str(value)).isoformat()
    match = DATE_PREFIX.match(source.stem)
    if match:
        return date.fromisoformat(match.group(1)).isoformat()
    result = subprocess.run(
        ["git", "-C", str(root), "log", "--follow", "--diff-filter=A", "--format=%cs", "--", source.relative_to(root).as_posix()],
        capture_output=True, text=True, check=False,
    )
    dates = result.stdout.strip().splitlines()
    if result.returncode == 0 and dates:
        return date.fromisoformat(dates[-1]).isoformat()
    # Uncommitted files use their modification date for local preview only.
    return datetime.fromtimestamp(source.stat().st_mtime, ZoneInfo("Asia/Shanghai")).date().isoformat()


def text_field(metadata, field, default):
    value = metadata.get(field)
    if value is None or value == "":
        return default
    if not isinstance(value, str):
        raise ValueError(f"{field} 必须是文本")
    return value.strip() or default


def load_posts(root):
    root = Path(root).resolve()
    folder = root / "articles"
    if not folder.is_dir():
        raise ValueError("缺少 articles/ 文章目录")
    posts = []
    slugs = {}
    for source in sorted(folder.rglob("*"), reverse=True):
        if not source.is_file() or source.suffix.lower() != ".md":
            continue
        relative = source.relative_to(folder)
        if any(part.startswith(".") for part in relative.parts):
            continue
        try:
            if source.is_symlink():
                raise ValueError("文章不能是符号链接")
            metadata, body = split_front_matter(source.read_text(encoding="utf-8-sig"))
            draft = metadata.get("draft", False)
            if not isinstance(draft, bool):
                raise ValueError("draft 必须是 true 或 false")
            if draft:
                continue
            heading, excerpt = markdown_text(body)
            filename_title = DATE_PREFIX.sub("", source.stem).strip("-_ ") or source.stem
            title = text_field(metadata, "title", heading or filename_title)
            default_slug = re.sub(r"[^\w-]+", "-", unicodedata.normalize("NFKC", filename_title).casefold()).strip("-")
            slug = unicodedata.normalize("NFKC", text_field(metadata, "slug", default_slug)).casefold()
            if not slug or not re.fullmatch(r"[\w-]+", slug):
                raise ValueError("slug 只能包含文字、数字、下划线和连接号")
            if slug in slugs:
                raise ValueError(f"slug 与 {slugs[slug]} 重复：{slug}")
            slugs[slug] = relative.as_posix()
            category = metadata.get("category", metadata.get("categories", metadata.get("tags", "未分类")))
            if isinstance(category, list):
                category = category[0] if category else "未分类"
            if not isinstance(category, str):
                raise ValueError("category 必须是文本，categories/tags 可以是文本列表")
            posts.append({
                "file": relative.as_posix(), "slug": slug, "title": title,
                "category": category.strip() or "未分类", "date": article_date(metadata, source, root),
                "summary": text_field(metadata, "summary", excerpt), "body": body,
            })
        except (ValueError, yaml.YAMLError) as error:
            raise ValueError(f"{relative.as_posix()}：{error}") from error
    return sorted(posts, key=lambda post: post["date"], reverse=True)
