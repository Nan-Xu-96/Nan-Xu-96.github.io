"""Durable publication records. Remote writes use the Contents API's SHA CAS."""

import base64
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener


def empty_state():
    return {"schema": 1, "articles": {}}


def validate(state):
    if (not isinstance(state, dict) or type(state.get("schema")) is not int
            or state["schema"] != 1 or not isinstance(state.get("articles"), dict)):
        raise ValueError("无效的知乎发布记录；拒绝重置")
    return state


def encode(state):
    return (json.dumps(validate(state), ensure_ascii=False, sort_keys=True,
                       indent=2, allow_nan=False) + "\n").encode()


class LocalStateStore:
    def __init__(self, path):
        self.path = Path(path)

    def read(self):
        try:
            return validate(json.loads(self.path.read_bytes()))
        except FileNotFoundError:
            return empty_state()

    def write(self, state):
        raw = encode(state)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, name = tempfile.mkstemp(prefix=".state-", dir=self.path.parent)
        try:
            with os.fdopen(fd, "wb") as stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, self.path)
            directory = os.open(self.path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            Path(name).unlink(missing_ok=True)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class GitHubStateStore:
    def __init__(self, repository, token, branch="zhihu-sync-state"):
        if (not re.fullmatch(r"[\w.-]+/[\w.-]+", repository, re.ASCII)
                or any(p in {".", ".."} for p in repository.split("/"))):
            raise ValueError("无效的 GitHub 仓库")
        self.base = "https://api.github.com/repos/" + repository
        self.token, self.branch, self.sha = token, branch, None
        self.opener = build_opener(NoRedirect())

    def api(self, method, path, payload=None, missing_ok=False):
        try:
            body = None if payload is None else json.dumps(payload).encode()
            request = Request(self.base + path, data=body, method=method, headers={
                "Authorization": "Bearer " + self.token,
                "Accept": "application/vnd.github+json",
                "Content-Type": "application/json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "nan-xu-zhihu-sync",
            })
            with self.opener.open(request, timeout=30) as response:
                return json.load(response)
        except HTTPError as error:
            status = error.code
            error.close()
            if status == 404 and missing_ok:
                return None
            raise RuntimeError(f"GitHub 状态请求失败 (HTTP {status})；请核对记录") from None
        except Exception:
            # Never include request objects, headers or server bodies in errors.
            raise RuntimeError("GitHub 状态请求失败；远程写入结果可能未知，请核对记录") from None

    def read(self):
        self.sha = None
        path = "/contents/state.json?" + urlencode({"ref": self.branch})
        document = self.api("GET", path, missing_ok=True)
        if document is None:
            if self.api("GET", "/git/ref/heads/" + quote(self.branch, safe=""), missing_ok=True) is not None:
                raise RuntimeError("已有状态分支缺少 state.json；拒绝自动重置")
            tree = self.api("POST", "/git/trees", {"tree": [{
                "path": "state.json", "mode": "100644", "type": "blob",
                "content": encode(empty_state()).decode(),
            }]})
            commit = self.api("POST", "/git/commits", {
                "message": "Initialize Zhihu synchronization state",
                "tree": tree["sha"], "parents": [],
            })
            self.api("POST", "/git/refs", {"ref": "refs/heads/" + self.branch, "sha": commit["sha"]})
            document = self.api("GET", path)
        try:
            if document["encoding"] != "base64" or not document["sha"]:
                raise ValueError()
            state = validate(json.loads(base64.b64decode(
                "".join(document["content"].split()), validate=True)))
        except (KeyError, TypeError, ValueError, AttributeError):
            raise RuntimeError("无效的 GitHub 发布记录；拒绝重置") from None
        self.sha = document["sha"]
        return state

    def write(self, state):
        raw = encode(state)
        if self.sha is None:
            raise RuntimeError("必须先成功读取状态，写入冲突后不能直接重试")
        previous, self.sha = self.sha, None
        result = self.api("PUT", "/contents/state.json", {
            "message": "Update Zhihu synchronization state", "branch": self.branch,
            "sha": previous, "content": base64.b64encode(raw).decode("ascii"),
        })
        sha = result.get("content", {}).get("sha")
        if not isinstance(sha, str) or not sha:
            raise RuntimeError("状态写入结果未知；请重新读取核对")
        self.sha = sha
