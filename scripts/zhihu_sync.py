#!/usr/bin/env python3
"""Prepare reviewable snapshots, then publish one confirmed snapshot exactly once."""

import argparse
import base64
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
import fcntl
import hashlib
import hmac
from html import escape
import json
import logging
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit
import uuid

from article_files import load_posts, split_front_matter
from zhihu_format import Converter
from zhihu_state import GitHubStateStore, LocalStateStore


ROOT = Path(__file__).resolve().parents[1]
COMMENTS = {"任何人都可以评论": "all", "不允许评论": "nobody", "我关注的人能评论": "followee",
            "仅显示我筛选后的评论": "censor", "关注我的人能评论": "follower"}
STATEMENTS = {"没有声明": None, "包含剧透": "spoiler", "包含医疗建议": "medical_advice",
              "虚构创作": "fictional_creation", "包含理财内容": "contain_finance",
              "包含 AI 辅助创作，作者对内容负责": "ai_creation"}


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


def selection(root, post):
    source = Path(root) / "articles" / post["file"]
    raw = source.read_text(encoding="utf-8-sig")
    metadata, _ = split_front_matter(raw)
    value = metadata.get("zhihu", False)
    if isinstance(value, bool):
        enabled, identity = value, post["slug"]
    elif isinstance(value, dict) and set(value) <= {"enabled", "id"}:
        enabled, identity = value.get("enabled", True), value.get("id", post["slug"])
    else:
        raise ValueError(post["file"] + "：zhihu 需为 true/false 或 enabled/id 字段")
    if type(enabled) is not bool or not isinstance(identity, str) or not re.fullmatch(r"[\w-]{1,150}", identity):
        raise ValueError(post["file"] + "：无效的知乎启用状态或固定 id")
    return enabled, identity, hashlib.sha256(raw.encode()).hexdigest()


def source_commit(root):
    return subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()


def prepare(root, output, slug=None, uploader=None):
    posts = load_posts(root)
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    selected = []
    identities = set()
    for post in posts:
        enabled, identity, source_hash = selection(root, post)
        if enabled:
            if identity in identities:
                raise ValueError("知乎固定 id 重复：" + identity)
            identities.add(identity)
        if (slug is not None and post["slug"] != slug) or (slug is None and not enabled):
            continue
        folder = output / post["slug"]
        if folder.exists():
            raise ValueError("预览目录已存在；请使用新的输出目录，避免混入旧预览")
        folder.mkdir()
        # Validate length, links, syntax and all local files BEFORE any media upload.
        converter = Converter(root, post, posts, folder)
        html, preview = converter.render(post["body"])
        if uploader is not None and converter.pending:
            converter = Converter(root, post, posts, folder, uploader)
            html, preview = converter.render(post["body"])
        ready = not converter.pending
        bundle = {"schema": 1, "source_commit": source_commit(root), "source_file": post["file"],
                  "source_hash": source_hash, "slug": post["slug"], "id": identity,
                  "enabled": enabled, "ready": ready, "title": post["title"],
                  "html": html if ready else "", "warnings": sorted(set(converter.warnings)),
                  "pending_media": converter.pending}
        bundle["preview_hash"] = digest(bundle)
        (folder / "bundle.json").write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        notice = "可确认发布" if ready and enabled else "仅供预览，尚未启用同步" if ready else "图片尚未上传到知乎，不能发布；请运行带图片上传的准备流程"
        warnings = "".join("<li>" + escape(w) + "</li>" for w in bundle["warnings"])
        document = ('<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
                    '<meta name="viewport" content="width=device-width,initial-scale=1">'
                    '<meta http-equiv="Content-Security-Policy" content="default-src &#39;none&#39;; img-src &#39;self&#39; file: https: http: data:; style-src &#39;unsafe-inline&#39;">'
                    '<title>知乎发布预览</title><style>body{max-width:760px;margin:40px auto;padding:0 20px;line-height:1.8;font-family:system-ui}img{max-width:100%}pre{overflow:auto;background:#f5f5f5;padding:12px}table{border-collapse:collapse}td,th{border:1px solid #bbb;padding:8px}.notice{background:#fff3cc;padding:16px;overflow-wrap:anywhere}</style>'
                    '<div class="notice">' + escape(notice) + '<br>文章：' + escape(post["slug"])
                    + '<br>预览哈希：<code>' + bundle["preview_hash"] + '</code><ul>' + warnings
                    + '</ul>这是本地格式预览，知乎最终排版可能不同。</div><h1>'
                    + escape(post["title"]) + '</h1><article>' + preview + '</article></html>')
        (folder / "preview.html").write_text(document, encoding="utf-8")
        selected.append({"slug": post["slug"], "hash": bundle["preview_hash"], "ready": ready, "enabled": enabled})
    if slug and not selected:
        raise ValueError("未找到可公开文章：" + slug)
    lines = ["# 知乎待同步预览", "", "下载本次运行的 zhihu-previews 附件，打开各文章的 preview.html。", "",
             "发布前请核对正文、警告和图片；再运行 Publish to Zhihu，填写本次 Run ID、文章 slug 和完整预览哈希。", ""]
    for item in selected:
        lines += [f'- `{item["slug"]}`：{"可发布" if item["ready"] and item["enabled"] else "暂不可发布"}', f'  预览哈希：`{item["hash"]}`']
    if not selected:
        lines.append("没有设置 zhihu: true 的文章；未调用知乎接口。")
    summary = "\n".join(lines) + "\n"
    (output / "README.md").write_text(summary, encoding="utf-8")
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as stream:
            stream.write(summary)
    return selected


def credentials(environ=None, path=None):
    environ = os.environ if environ is None else environ
    names = ("ZHIHU_OPENAPI_APP_KEY", "ZHIHU_OPENAPI_APP_SECRET")
    env_pair = tuple(environ.get(name, "") for name in names)
    path = Path(path) if path is not None else Path.home() / ".zhihu/openapi-credentials.json"
    file_pair = ("", "")
    if path.exists():
        if path.stat().st_mode & 0o077:
            raise ValueError("知乎凭证文件需限制为仅本人读写（chmod 600）")
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
            file_pair = tuple(document.get(name, "") for name in names)
        except Exception:
            raise ValueError("知乎凭证文件格式无效") from None
    for pair in (env_pair, file_pair):
        if any(pair) and (not all(pair) or any(not isinstance(v, str) or v != v.strip() or any(ord(c) < 32 for c in v) for v in pair)):
            raise ValueError("知乎凭证不完整或格式无效；不要混用不同来源的凭证")
    if all(env_pair) and all(file_pair) and env_pair != file_pair:
        raise ValueError("环境变量与本地知乎凭证冲突，请保留一套")
    pair = env_pair if all(env_pair) else file_pair
    if not all(pair):
        raise ValueError("尚未配置 ZHIHU_OPENAPI_APP_KEY / ZHIHU_OPENAPI_APP_SECRET；未发布")
    return pair


def load_bundle(path, expected_hash):
    bundle = json.loads(Path(path).read_text(encoding="utf-8"))
    actual = bundle.pop("preview_hash", None)
    if not isinstance(expected_hash, str) or not re.fullmatch(r"[a-f0-9]{64}", expected_hash) or digest(bundle) != actual or actual != expected_hash:
        raise ValueError("预览哈希不匹配，请重新查看并确认对应预览")
    if bundle.get("schema") != 1 or bundle.get("enabled") is not True or bundle.get("ready") is not True or not bundle.get("html"):
        raise ValueError("文章未启用同步，或预览尚未准备完毕")
    bundle["preview_hash"] = actual
    return bundle


def publish_request(bundle, comments, statement, toc, topics):
    if comments not in COMMENTS or statement not in STATEMENTS or type(toc) is not bool:
        raise ValueError("无效的发布配置，请从中文选项中选择")
    content = {"title": bundle["title"], "html": bundle["html"],
               "comment_permission": COMMENTS[comments], "table_of_contents_enabled": toc}
    if STATEMENTS[statement]:
        content["creation_statement"] = STATEMENTS[statement]
    tokens = []
    for link in topics.split():
        parsed = urlsplit(link)
        match = re.fullmatch(r"/topic/(\d+)(?:/[\w-]+)?/?", parsed.path)
        if parsed.scheme != "https" or parsed.netloc != "www.zhihu.com" or not match:
            raise ValueError("话题请填写知乎链接，例如 https://www.zhihu.com/topic/19555547/hot")
        if match[1] not in tokens:
            tokens.append(match[1])
    if len(tokens) > 3:
        raise ValueError("知乎文章最多关联 3 个话题")
    if tokens:
        content["topics"] = [{"topic_id": "", "topic_token": token, "topic_name": ""} for token in tokens]
    return {"type": "article", "confirmed": True, "confirm_note": "confirmed by user after local preview", "content": content}


class PublishError(RuntimeError):
    def __init__(self, message, ambiguous=True):
        super().__init__(message)
        self.ambiguous = ambiguous


def article_url(url, token=None):
    if not isinstance(url, str) or not re.fullmatch(r"https://zhuanlan\.zhihu\.com/p/\d+", url):
        raise ValueError("知乎文章链接格式无效")
    if token is not None and url.rsplit("/", 1)[1] != str(token):
        raise ValueError("知乎返回的文章 ID 与链接不一致")
    return url


def curl_publish(request, key, secret, log_id):
    """Single documented POST. Auth stays in curl stdin, never argv or files."""
    timestamp = str(int(time.time()))
    message = f"app_key:{key}|ts:{timestamp}|logid:{log_id}|extra_info:"
    signature = base64.b64encode(hmac.new(secret.encode(), message.encode(), hashlib.sha256).digest()).decode()
    headers = ["Content-Type: application/json", "X-App-Key: " + key,
               "X-Timestamp: " + timestamp, "X-Log-Id: " + log_id, "X-Extra-Info;", "X-Sign: " + signature]
    def quoted(value):
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    with tempfile.TemporaryDirectory(prefix="zhihu-request-") as directory:
        request_file = Path(directory) / "request.json"
        response_file = Path(directory) / "response.json"
        request_file.write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
        request_file.chmod(0o600)
        config = "\n".join("header = " + quoted(header) for header in headers) + "\n"
        config += "data-binary = " + quoted("@" + str(request_file)) + "\n"
        try:
            result = subprocess.run([
                "curl", "--disable", "--config", "-", "--silent", "--show-error",
                "--proto", "=https", "--connect-timeout", "15", "--max-time", "90",
                "--request", "POST", "--output", str(response_file), "--write-out", "%{http_code}",
                "https://openapi.zhihu.com/openapi/publish",
            ], input=config, text=True, capture_output=True, timeout=100, check=False)
        except (OSError, subprocess.TimeoutExpired):
            raise PublishError("发布连接失败或超时；结果未知，请先检查知乎账号，禁止直接重试") from None
        if result.returncode:
            raise PublishError("curl 未正常完成；结果未知，请先检查知乎账号，禁止直接重试")
        try:
            status = int(result.stdout)
            response = json.loads(response_file.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            raise PublishError("发布响应不是有效 JSON；结果未知，请检查知乎账号") from None
        return parse_response(status, response)


def parse_response(http_status, response):
    code = response.get("status") if isinstance(response, dict) else None
    if not 200 <= http_status < 300 or type(code) not in (int, float) or code != 0:
        # Server messages can contain arbitrary content; do not log them or secrets.
        numeric = str(code) if type(code) in (int, float) else "invalid"
        definitive = http_status in {400, 401, 403, 422, 429} or (200 <= http_status < 300 and type(code) in (int, float) and code != 0)
        raise PublishError(f"知乎未确认发布成功：HTTP {http_status}, status={numeric}", ambiguous=not definitive)
    try:
        data = response["data"]
        if data["type"] != "article" or not re.fullmatch(r"\d+", str(data["content_token"])):
            raise ValueError()
        url = article_url(data["url"], data["content_token"])
    except (KeyError, TypeError, ValueError):
        raise PublishError("知乎成功响应缺少有效文章 ID/链接；请核对账号后登记结果") from None
    return {"content_token": str(data["content_token"]), "url": url}


def publish(bundle, account, creds, store, request, transport=curl_publish, retry_rejected=False):
    key, secret = creds
    if account != key:
        raise ValueError("确认的知乎账号与凭证 App Key 不一致；未发布")
    identity = account + ":" + bundle["id"]
    state = store.read()
    previous = state["articles"].get(identity)
    content_hash = digest({"title": bundle["title"], "html": bundle["html"]})
    for saved_id, saved in state["articles"].items():
        if saved_id != identity and saved_id.startswith(account + ":") and saved.get("source_file") == bundle["source_file"]:
            raise ValueError("此源文件已有不同的知乎固定 id；请沿用首次发布的 id，避免重复发布")
    if previous:
        if previous["status"] == "published":
            if previous["content_hash"] == content_hash:
                return {"status": "skipped", "url": previous["url"]}
            raise ValueError("此文章已同步，正文已变化；官方暂无更新接口，请在知乎手动修改，程序不会重复新建")
        if previous["status"] != "rejected" or not retry_rejected:
            raise ValueError("此文章有未解决的发布尝试；请先核对知乎账号并登记结果，禁止自动重发")
    record = {"status": "publishing", "content_hash": content_hash, "preview_hash": bundle["preview_hash"],
              "request_hash": digest({"account": account, "request": request}), "attempt": uuid.uuid4().hex,
              "updated_at": now(), "slug": bundle["slug"], "source_file": bundle["source_file"]}
    state["articles"][identity] = record
    store.write(state)  # Must persist reservation before the only network POST.
    try:
        result = transport(request, key, secret, record["attempt"])
    except PublishError as error:
        record.update(status="unknown" if error.ambiguous else "rejected", updated_at=now())
        store.write(state)
        raise
    # If this write fails, persisted 'publishing' still blocks every future POST.
    record.update(result, status="published", updated_at=now())
    try:
        store.write(state)
    except Exception:
        raise RuntimeError("知乎已返回成功，但发布记录保存失败；文章链接：" + result["url"] + "。请先登记结果，禁止重发") from None
    return {"status": "published", **result}


def verify_run(repository, token, run_id):
    if not str(run_id).isdigit():
        raise ValueError("预览 Run ID 必须是数字")
    client = GitHubStateStore(repository, token)
    run = client.api("GET", f"/actions/runs/{run_id}")
    workflow = client.api("GET", f'/actions/workflows/{run["workflow_id"]}')
    if (run.get("head_branch") != "main" or run.get("event") not in {"push", "workflow_dispatch"}
            or run.get("status") != "completed" or run.get("conclusion") != "success"
            or run.get("head_repository", {}).get("full_name") != repository
            or workflow.get("path") not in {".github/workflows/pages.yml", ".github/workflows/zhihu-prepare.yml"}
            or not re.fullmatch(r"[a-f0-9]{40}", run.get("head_sha", ""))):
        raise ValueError("预览必须来自本仓库 main 分支成功完成的博客发布/知乎准备工作流")
    artifacts = client.api("GET", f"/actions/runs/{run_id}/artifacts?per_page=100")
    matches = [a for a in artifacts["artifacts"] if a["name"] == "zhihu-previews" and not a["expired"]]
    if len(matches) != 1:
        raise ValueError("找不到唯一且未过期的知乎预览附件，请重新准备")
    return run["head_sha"], matches[0]["id"]


@contextmanager
def publication_store(path, repository, token):
    if path:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with open(str(path) + ".lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield LocalStateStore(path)
    else:
        if not repository or not token:
            raise ValueError("请配置 GITHUB_REPOSITORY / GH_TOKEN 使用共享发布记录；或明确指定 --local-state")
        yield GitHubStateStore(repository, token)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    sub = parser.add_subparsers(dest="command", required=True)
    prep = sub.add_parser("prepare", help="仅生成预览，不发布文章")
    prep.add_argument("--slug", default=os.getenv("ZHIHU_SLUG") or None)
    prep.add_argument("--output", type=Path, required=True)
    prep.add_argument("--upload-images", action="store_true")
    verify = sub.add_parser("verify-run")
    verify.add_argument("--run-id", default=os.getenv("ZHIHU_PREVIEW_RUN_ID"))
    pub = sub.add_parser("publish")
    pub.add_argument("--queue", type=Path, required=True)
    pub.add_argument("--slug", default=os.getenv("ZHIHU_SLUG"), required=False)
    pub.add_argument("--preview-hash", default=os.getenv("ZHIHU_PREVIEW_HASH"))
    pub.add_argument("--source-commit", default=os.getenv("ZHIHU_SOURCE_COMMIT"))
    pub.add_argument("--account", default=os.getenv("ZHIHU_ACCOUNT"))
    pub.add_argument("--confirm", action="store_true", default=os.getenv("ZHIHU_CONFIRM") == "true")
    pub.add_argument("--comments", choices=COMMENTS, default=os.getenv("ZHIHU_COMMENTS", "任何人都可以评论"))
    pub.add_argument("--statement", choices=STATEMENTS, default=os.getenv("ZHIHU_STATEMENT", "没有声明"))
    pub.add_argument("--toc", action="store_true", default=os.getenv("ZHIHU_TOC") == "true")
    pub.add_argument("--topics", default=os.getenv("ZHIHU_TOPICS", ""))
    pub.add_argument("--retry-rejected", action="store_true", default=os.getenv("ZHIHU_RETRY_REJECTED") == "true")
    pub.add_argument("--local-state", type=Path, help="本地专用状态；不要与 Actions 发布混用")
    record = sub.add_parser("record", help="核对知乎后登记未知/已有文章的实际链接，不调用知乎")
    record.add_argument("--bundle", type=Path, required=True)
    record.add_argument("--preview-hash", required=True)
    record.add_argument("--account", required=True)
    record.add_argument("--url", required=True)
    record.add_argument("--local-state", type=Path)
    args = parser.parse_args()
    if args.command == "prepare":
        uploader = None
        if args.upload_images:
            secret = os.getenv("ZHIHU_ACCESS_SECRET", "")
            if not secret:
                raise ValueError("图片上传需要单独的 ZHIHU_ACCESS_SECRET 媒体授权")
            try:
                from mediacloud_uploader import MediaCloudUploader
            except ImportError:
                raise ValueError("请先安装 requirements-zhihu-media.txt") from None
            logging.disable(logging.CRITICAL)  # Never let dependency logs expose auth details.
            uploader = MediaCloudUploader(access_secret=secret)
        with uploader if uploader is not None else nullcontext():
            results = prepare(args.root, args.output, args.slug, uploader)
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return
    repository, token = os.getenv("GITHUB_REPOSITORY", ""), os.getenv("GH_TOKEN", "")
    if args.command == "verify-run":
        sha, artifact_id = verify_run(repository, token, args.run_id)
        print(f"source_sha={sha}\nartifact_id={artifact_id}")
        return
    with publication_store(args.local_state, repository, token) as store:
        finish_publication(args, store)


def finish_publication(args, store):
    if args.command == "record":
        bundle = load_bundle(args.bundle, args.preview_hash)
        url = article_url(args.url)
        state = store.read()
        identity = args.account + ":" + bundle["id"]
        previous = state["articles"].get(identity, {})
        if previous.get("status") == "published" and previous.get("url") != url:
            raise ValueError("已有不同发布链接，拒绝覆盖")
        state["articles"][identity] = {**previous, "status": "published", "url": url,
            "content_token": url.rsplit("/", 1)[1], "content_hash": digest({"title": bundle["title"], "html": bundle["html"]}),
            "preview_hash": bundle["preview_hash"], "updated_at": now(), "slug": bundle["slug"]}
        state["articles"][identity]["source_file"] = bundle["source_file"]
        store.write(state)
        print("已登记：" + url)
        return
    if not args.confirm:
        raise ValueError("请查看具体 preview.html 后，用 --confirm 确认发布")
    if not args.slug or not re.fullmatch(r"[\w-]+", args.slug):
        raise ValueError("请填写有效的文章 slug")
    bundle = load_bundle(args.queue / args.slug / "bundle.json", args.preview_hash)
    if bundle["slug"] != args.slug or bundle["source_commit"] != args.source_commit:
        raise ValueError("预览文章或来源提交不匹配")
    posts = load_posts(args.root)
    post = next((p for p in posts if p["slug"] == args.slug), None)
    if post is None or selection(args.root, post) != (True, bundle["id"], bundle["source_hash"]):
        raise ValueError("文章已修改、删除或关闭同步，请重新准备预览")
    request = publish_request(bundle, args.comments, args.statement, args.toc, args.topics)
    result = publish(bundle, args.account, credentials(), store, request, retry_rejected=args.retry_rejected)
    print(json.dumps(result, ensure_ascii=False))
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as stream:
            stream.write(f'知乎同步结果：{result["status"]}\n\n{result["url"]}\n')


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
