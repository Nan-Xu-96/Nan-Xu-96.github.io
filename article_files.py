"""Paths shared by the static builder and publisher for blog articles."""

import re
from pathlib import Path


def markdown_path(filename):
    if Path(filename).name != filename or not filename.endswith(".md"):
        raise ValueError(f"文章文件名无效：{filename}")
    return Path("articles") / filename


def legacy_paths(permalink):
    parts = permalink.removeprefix("/").removesuffix("/").split("/")
    if (not permalink.startswith("/") or any(p in {"", ".", ".."} for p in parts)
            or any(c in permalink for c in "?#\\")):
        raise ValueError(f"旧文章路径无效：{permalink}")
    if len(parts) != 1 and not (len(parts) == 4 and parts[0] == "posts"
            and re.fullmatch(r"\d{4}", parts[1]) and re.fullmatch(r"\d{2}", parts[2])):
        raise ValueError(f"无法识别的旧文章路径：{permalink}")
    route = Path(*parts)
    files = [route / "index.html"]
    if not permalink.endswith("/"):
        files.append(route.with_suffix(".html"))
    return [folder / name for folder in (Path("."), Path("docs")) for name in files]


def article_paths(post):
    slug = post["slug"]
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        raise ValueError(f"文章短名无效：{slug}")
    paths = [Path("docs/posts") / f"{slug}.html"]
    if post.get("file"):
        paths.append(markdown_path(post["file"]))
    if post.get("permalink"):
        paths.extend(legacy_paths(post["permalink"]))
    return paths
