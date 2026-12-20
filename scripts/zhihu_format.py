"""Markdown -> Zhihu's documented article HTML (not the blog's MathML HTML)."""

import hashlib
from html import escape
from html.parser import HTMLParser
import ipaddress
from pathlib import Path
import re
import shutil
from urllib.parse import quote, unquote, urlsplit

from markdown_it import MarkdownIt
from mdit_py_plugins.dollarmath import dollarmath_plugin


LANGUAGES = {"", "python", "python3", "cpp", "c", "csharp", "java", "js", "ts", "bash", "json", "html", "css", "sql", "go", "rust", "rb", "php", "swift", "kotlin", "splus", "tex", "text", "yaml", "docker", "make", "xml", "matlab"}
ALIASES = {"py": "python", "javascript": "js", "typescript": "ts", "c++": "cpp", "c#": "csharp", "ruby": "rb", "r": "splus", "latex": "tex", "shell": "bash", "sh": "bash", "txt": "text"}


def safe_url(value, image=False):
    value = value.strip()
    parsed = urlsplit(value)
    if (parsed.scheme not in ({"https", "http"} if image else {"https", "http", "mailto"})
            or parsed.username or parsed.password
            or any(ord(c) < 32 for c in value)):
        raise ValueError("链接必须使用安全的公网 HTTP(S) 地址（文字链接也支持 mailto）")
    if parsed.scheme != "mailto" and not parsed.hostname:
        raise ValueError("链接缺少域名")
    if image:
        host = parsed.hostname.lower()
        if host == "localhost" or host.endswith((".localhost", ".local")):
            raise ValueError("图片不能引用本地网络")
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
        if address is not None and not address.is_global:
            raise ValueError("图片不能引用本地网络")
    return value


class TextOnly(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        if tag == "img":
            self.parts.append(dict(attrs).get("alt", ""))


def plain_text(html):
    parser = TextOnly()
    parser.feed(html)
    return "".join(parser.parts)


def media_attributes(response, caption):
    """Consume the official SDK UploadResponse object; never invent media URLs."""
    if not response.is_success or not response.media_url:
        raise ValueError("知乎图片上传未成功")
    original = safe_url(response.media_url.primary, image=True)
    urls = [original]
    watermark = ""
    if response.extra and response.extra.watermark_image_url:
        watermark = safe_url(response.extra.watermark_image_url.primary, image=True)
        if watermark:
            urls.append(watermark)
    for url in urls:
        host = urlsplit(url).hostname
        if not (host == "zhimg.com" or host.endswith(".zhimg.com")):
            raise ValueError("图片上传未返回知乎媒体域名")
    attrs = {"src": watermark or original, "data-caption": caption,
             "data-size": "normal", "data-original-src": original,
             "data-watermark-src": watermark}
    meta = response.media_meta
    if meta and meta.width and meta.height:
        attrs.update({"data-rawwidth": str(meta.width), "data-rawheight": str(meta.height),
                      "data-size": "normal" if meta.width >= 343 else "small"})
    return attrs


class Converter:
    def __init__(self, root, post, posts, output, uploader=None):
        self.root, self.post = Path(root).resolve(), post
        self.source = self.root / "articles" / post["file"]
        self.links = {(self.root / "articles" / p["file"]).resolve(): p["slug"] for p in posts}
        self.output, self.uploader = Path(output), uploader
        self.warnings, self.pending, self.images = [], [], {}
        self.md = MarkdownIt("gfm-like", {"html": True}).use(dollarmath_plugin)
        # Make unsafe links visible to validation rather than silently treating them as text.
        self.md.validateLink = lambda url: True
        for name in ("math_inline", "math_inline_double", "math_block", "math_block_label"):
            self.md.renderer.rules[name] = self.math
        self.md.renderer.rules["image"] = self.image
        self.md.renderer.rules["fence"] = self.fence
        self.md.renderer.rules["code_block"] = self.fence
        self.md.renderer.rules["html_inline"] = self.raw_html
        self.md.renderer.rules["html_block"] = self.raw_html
        self.md.renderer.rules["link_open"] = self.link
        self.md.renderer.rules["paragraph_open"] = self.paragraph
        self.md.renderer.rules["paragraph_close"] = self.paragraph
        self.md.renderer.rules["table_close"] = lambda tokens, idx, options, env: "</tbody></table>\n"

    def paragraph(self, tokens, idx, options, env):
        token = tokens[idx]
        if token.hidden:
            return ""
        if token.meta.get("quoted"):
            return "" if token.nesting == 1 else "<br>\n"
        return "<p>" if token.nesting == 1 else "</p>\n"

    def math(self, tokens, idx, options, env):
        token = tokens[idx]
        tex = token.content  # Deliberately preserve whitespace inside delimiters.
        block = "2" if token.type.startswith("math_block") or token.type == "math_inline_double" else "1"
        prefix = "https:" if env.get("preview") else ""
        return f'<img eeimg="{block}" src="{prefix}//www.zhihu.com/equation?tex={quote(tex, safe="")}" alt="{escape(tex, quote=True)}" />'

    def raw_html(self, tokens, idx, options, env):
        if re.fullmatch(r"</?(?:mark|u)\s*>", tokens[idx].content, re.IGNORECASE):
            self.warnings.append("高亮/下划线保留文字，知乎中显示为普通文本")
            return ""
        raise ValueError("知乎同步暂不接受原始 HTML，请改用 Markdown（代码块内的 HTML 示例可保留）")

    def fence(self, tokens, idx, options, env):
        token = tokens[idx]
        language = token.info.split()[0].lower() if token.info.strip() else ""
        language = ALIASES.get(language, language)
        if language not in LANGUAGES:
            self.warnings.append("不支持的代码语言已作为无语言代码块保留：" + language)
            language = ""
        return f'<pre lang="{language}">{escape(token.content)}</pre>\n'

    def local_path(self, value):
        parsed = urlsplit(value)
        if parsed.scheme or parsed.netloc or parsed.query or "\\" in value:
            raise ValueError("本地附件请使用 articles/ 内的相对路径")
        path = (self.source.parent / unquote(parsed.path)).resolve()
        if not path.is_relative_to(self.root / "articles") or not path.is_file():
            raise ValueError("附件缺失或超出 articles/：" + value)
        return path

    def link(self, tokens, idx, options, env):
        token = tokens[idx]
        href = token.attrGet("href") or ""
        parsed = urlsplit(href)
        if href.startswith("#"):
            href = self.blog_url() + href
        elif not parsed.scheme and not parsed.netloc:
            path = self.local_path(href)
            if path.suffix.lower() == ".md":
                if path not in self.links:
                    raise ValueError("链接的文章尚未发布到博客")
                href = self.blog_url(self.links[path])
            else:
                href = "https://nan-xu-96.github.io/media/" + quote(path.relative_to(self.root / "articles").as_posix())
            if parsed.fragment:
                href += "#" + parsed.fragment
        href = safe_url(href)
        return '<a href="' + escape(href, quote=True) + '">'

    def blog_url(self, slug=None):
        return "https://nan-xu-96.github.io/posts/" + quote(slug or self.post["slug"]) + ".html"

    def image(self, tokens, idx, options, env):
        token = tokens[idx]
        source = token.attrGet("src") or ""
        caption = token.content
        if len(caption) > 140:
            raise ValueError("图片说明超过知乎的 140 字限制，请自行修改")
        if source not in self.images:
            if urlsplit(source).scheme or source.startswith("//"):
                original = safe_url(source, image=True)
                kwargs = {"url": original}
                preview = original
            else:
                path = self.local_path(source)
                if path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".heic", ".heif"}:
                    raise ValueError("图片格式不支持，请使用 PNG/JPEG/WebP 等栅格图片")
                name = hashlib.sha256(path.read_bytes()).hexdigest()[:20] + path.suffix.lower()
                (self.output / "media").mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, self.output / "media" / name)
                preview = "media/" + name
                kwargs = {"file_path": str(path)}
            attrs = None
            if self.uploader is not None:
                try:
                    attrs = media_attributes(self.uploader.upload_image(scene_name="article", **kwargs), caption)
                except Exception:
                    raise ValueError("知乎图片上传失败，请核对媒体授权及原图；未发送文章发布请求") from None
            else:
                self.pending.append(source)
            self.images[source] = (attrs, preview)
        attrs, preview = self.images[source]
        if env.get("preview") or attrs is None:
            return f'<img src="{escape(preview, quote=True)}" alt="{escape(caption, quote=True)}" />'
        attrs = dict(attrs, **{"data-caption": caption})
        return "<img " + " ".join(f'{key}="{escape(value, quote=True)}"' for key, value in attrs.items()) + " />"

    def render(self, body):
        if "![[" in body or re.search(r"\[\^[^\]]+\]", body):
            raise ValueError("请先将 Obsidian 嵌入/脚注改成标准 Markdown 图片或普通引用链接")
        tokens = self.md.parse(body)
        # Deterministic structural adaptation; never alter prose.
        cell, quote_depth = False, 0
        for token in tokens:
            if token.type == "blockquote_open":
                quote_depth += 1
            if token.type == "blockquote_close":
                quote_depth -= 1
            if token.type in {"paragraph_open", "paragraph_close"} and quote_depth:
                token.meta["quoted"] = True
            if token.type in {"heading_open", "heading_close"}:
                level = int(token.tag[1:])
                token.tag = "h2" if level == 1 else "h3"
                if level > 2:
                    self.warnings.append("三级及以下标题保留文字，显示为二级标题")
            if token.type == "table_open":
                token.attrs = {"data-draft-node": "block", "data-draft-type": "table", "data-size": "normal", "data-row-style": "normal"}
            if token.type == "thead_open":
                token.tag = "tbody"
            if token.type in {"thead_close", "tbody_open", "tbody_close"}:
                token.hidden = True
            if token.type in {"th_open", "td_open"}:
                token.attrs = {}
                cell = True
            if token.type in {"th_close", "td_close"}:
                cell = False
            if token.type == "inline" and cell:
                # Rendering first still validates every link/HTML/image.
                rendered = self.md.renderer.renderInline(token.children or [], self.md.options, {})
                text = plain_text(rendered)
                token.children = []
                token.content = text
                from markdown_it.token import Token
                child = Token("text", "", 0)
                child.content = text
                token.children.append(child)
                self.warnings.append("表格单元格保留纯文字")
            for child in token.children or []:
                if child.type in {"strong_open", "strong_close"}:
                    child.tag = "b"
                elif child.type in {"em_open", "em_close"}:
                    child.tag = "i"
                elif child.type in {"s_open", "s_close"}:
                    child.hidden = True
                    self.warnings.append("删除线保留文字")
        html = self.md.renderer.render(tokens, self.md.options, {})
        preview = self.md.renderer.render(tokens, self.md.options, {"preview": True})
        length = len(plain_text(html).strip())
        if not 9 <= length <= 100000:
            raise ValueError(f"知乎正文需 9～100000 字，当前 {length} 字；请自行修改，不会自动截断")
        if not self.post["title"].strip() or len(self.post["title"]) > 100 or any(c in self.post["title"] for c in "\r\n"):
            raise ValueError("知乎标题需非空、100 字以内且不换行")
        return html, preview
