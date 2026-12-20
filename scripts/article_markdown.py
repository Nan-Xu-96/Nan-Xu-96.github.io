"""Build the HTML body of a Markdown article. All typesetting runs locally."""

from html import escape
import re
from urllib.parse import quote, unquote, urlsplit, urlunsplit
from xml.etree import ElementTree as ET

from latex2mathml.converter import convert
from markdown_it import MarkdownIt
from mdit_py_plugins.dollarmath import dollarmath_plugin
from mdit_py_plugins.front_matter import front_matter_plugin
from mdit_py_plugins.tasklists import tasklists_plugin


OLD_ARCHIVE = "https://khalil-nan.github.io/year-archive/"
INLINE_TAGS = re.compile(r"</?(?:mark|u)>")
WINDOWS_PATH = re.compile(r"^(?:[a-z]:[/\\]|\\\\)", re.IGNORECASE)
MEDIA_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".pdf", ".mp3", ".mp4", ".ogg"}


def article_tag(state, silent):
    """Allow the two formatting tags used in the notes, including across soft breaks."""
    match = INLINE_TAGS.match(state.src, state.pos, state.posMax)
    if not match:
        return False
    if not silent:
        token = state.push("html_inline", "", 0)
        token.content = match.group()
    state.pos = match.end()
    return True


def equation_boundary(state, start, end, silent):
    """The original notes place display equations directly between lines of prose."""
    if not silent or state.sCount[start] - state.blkIndent >= 4:
        return False
    line = state.src[state.bMarks[start] + state.tShift[start]:state.eMarks[start]].rstrip()
    return line == "$$" or (line.startswith("$$") and line.endswith("$$") and len(line) > 4)


def render_math(tex, options):
    display = "block" if options["display_mode"] else "inline"
    # Keep the original TeX alongside its native presentation MathML for assistive tools.
    math = ET.fromstring(convert(tex, xmlns="", display=display))
    math.set("xmlns", "http://www.w3.org/1998/Math/MathML")
    semantics = ET.Element("semantics")
    semantics.extend(math)
    math[:] = [semantics]
    ET.SubElement(semantics, "annotation", {"encoding": "application/x-tex"}).text = tex
    return ET.tostring(math, encoding="unicode")


def article_image(renderer, tokens, index, options, env):
    image = tokens[index]
    src = unquote(image.attrGet("src") or "")
    if WINDOWS_PATH.match(src):
        alt = renderer.renderInlineAsText(image.children or [], options, env)
        label = f' title="{escape(alt, quote=True)}"' if alt else ""
        return f'<small class="missing-image"{label}>原图未随文章上传</small>'
    image.attrSet("src", local_url(image.attrGet("src") or "", env))
    return renderer.image(tokens, index, options, env)


def article_link(renderer, tokens, index, options, env):
    token = tokens[index]
    if token.attrGet("href") == OLD_ARCHIVE:
        token.attrSet("href", "../archive.html")
    else:
        token.attrSet("href", local_url(token.attrGet("href") or "", env))
    return renderer.renderToken(tokens, index, options, env)


def local_url(url, env):
    """Resolve ordinary Markdown links and attachments relative to their note."""
    if not env or "source" not in env:
        return url
    parts = urlsplit(url)
    if parts.scheme or parts.netloc or not parts.path or parts.path.startswith("/"):
        return url
    target = (env["source"].parent / unquote(parts.path)).resolve()
    if target in env["post_urls"]:
        path = env["post_urls"][target]
    elif target.is_relative_to(env["article_root"].resolve()) and target.is_file() and target.suffix.lower() in MEDIA_SUFFIXES:
        path = "../media/" + quote(target.relative_to(env["article_root"].resolve()).as_posix(), safe="/")
    else:
        return url
    return urlunsplit(("", "", path, parts.query, parts.fragment))


MARKDOWN = (
    MarkdownIt("gfm-like", {"html": False})
    .use(front_matter_plugin)
    .use(tasklists_plugin)
    .use(dollarmath_plugin, allow_labels=False, renderer=render_math)
)
MARKDOWN.inline.ruler.before("text", "article_tag", article_tag)
MARKDOWN.block.ruler.before("paragraph", "equation_boundary", equation_boundary, {"alt": ["paragraph"]})
MARKDOWN.add_render_rule("image", article_image)
MARKDOWN.add_render_rule("link_open", article_link)


def render_article(markdown_source: str, env=None) -> str:
    return MARKDOWN.render(markdown_source.removeprefix("\ufeff"), env or {})
