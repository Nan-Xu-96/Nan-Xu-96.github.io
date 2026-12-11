"""Publish this personal homepage from a local copy using GitHub CLI and git."""

import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from article_files import article_paths, markdown_path


ROOT = Path(__file__).resolve().parent
SOURCES = (
    "README.md", "build.py", "publish.py", "article_files.py", "article_markdown.py",
    "requirements.txt", "content.json", "site.json", "articles/index.json", ".nojekyll",
    "docs/.nojekyll", "docs/assets/mark.svg", "docs/assets/ridges.webp",
    "docs/assets/style.css", "docs/assets/guestbook.js", "docs/assets/archive.js",
)
ISSUE_MARKER = "<!-- shanwai-homepage:guestbook:v1 -->"
COMMIT_MARKER = "Pages-Publisher: shanwai-homepage/v1"
PRESERVE_README = "Pages-Preserve-README: yes"
CREDENTIAL = ("-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential")


def run(args, cwd=None, stdin=None, check=True):
    result = subprocess.run(args, cwd=cwd, input=stdin, capture_output=True,
                            encoding="utf-8", errors="replace")
    if check and result.returncode:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip() or f"{args[0]} 执行失败")
    return result


def api(path, method="GET", payload=None, missing_ok=False):
    args = ["gh", "api", "--hostname", "github.com", "--method", method, path]
    if payload is not None:
        args += ["--input", "-"]
    result = run(args, stdin=json.dumps(payload) if payload is not None else None, check=False)
    if result.returncode:
        if missing_ok and re.search(r"\(HTTP 404\)", result.stderr):
            return None
        raise RuntimeError(result.stderr.strip() or "GitHub API 请求失败")
    return json.loads(result.stdout) if result.stdout.strip() else {}


def git(repo, *args):
    return run(["git", *args], cwd=repo).stdout.rstrip("\n")


def ensure_issue(repo_path, owner, configured):
    if configured:
        issue = api(f"{repo_path}/issues/{configured}")
        if ("pull_request" in issue or issue["user"]["login"].lower() != owner.lower()
                or issue["repository_url"].lower() != f"https://api.github.com/{repo_path}".lower()
                or issue["number"] != configured):
            raise RuntimeError(f"#{configured} 必须是此仓库中由 {owner} 创建的 Issue。")
        if issue["locked"] or issue["state"] != "open":
            raise RuntimeError(f"请先重新打开或解锁留言板 #{configured}。")
        return configured
    matches = []
    manual = []
    page = 1
    while True:
        issues = api(f"{repo_path}/issues?state=all&creator={owner}&per_page=100&page={page}")
        for issue in issues:
            if ("pull_request" in issue or issue["user"]["login"].lower() != owner.lower()
                    or issue["title"] != "留言板"):
                continue
            if ISSUE_MARKER in (issue["body"] or ""):
                matches.append(issue)
            elif not issue["locked"] and issue["state"] == "open":
                manual.append(issue)
        if len(issues) < 100:
            break
        page += 1
    matches = matches or manual
    if len(matches) > 1:
        raise RuntimeError("发现多个留言板，请在 site.json 的 guestbook_issue 填入要使用的编号。")
    if matches:
        issue = matches[0]
        if issue["locked"] or issue["state"] != "open":
            raise RuntimeError(f"请先重新打开或解锁留言板 #{issue['number']}。")
        return issue["number"]
    issue = api(f"{repo_path}/issues", "POST", {
        "title": "留言板", "body": f"欢迎留下阅读感想，或写一句问候。你的回复会显示在主页的留言板上。\n\n{ISSUE_MARKER}",
    })
    return issue["number"]


def post_paths(content):
    return {path.as_posix() for post in content for path in article_paths(post)}


def prepare(work):
    work.mkdir()
    articles = json.loads((ROOT / "articles/index.json").read_text(encoding="utf-8"))
    for rel in [*SOURCES, *(markdown_path(post["file"]) for post in articles)]:
        dest = work / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, dest)
    post_paths(json.loads((work / "content.json").read_text(encoding="utf-8")))
    run([sys.executable, "-B", "build.py"], cwd=work)
    if not (work / "index.html").is_file():
        raise RuntimeError("缺少根目录首页，请检查 build.py。")
    return {p.relative_to(work).as_posix() for p in work.rglob("*") if p.is_file()}


def check_target(clone, rel):
    target = clone / rel
    if target.is_symlink() or target.resolve() != target or (target.exists() and not target.is_file()):
        raise RuntimeError(f"仓库中的路径类型冲突：{rel}")
    return target


def check_files(clone, work, files, history, state, branch):
    tracked = set(git(clone, "ls-files", "-z").split("\0")) - {""}
    if not history:
        other_site = [p for p in tracked if p not in files and
                      (p.startswith(("index.", "_config.", "_layouts/", "docs/")) or p == "CNAME")]
        if other_site:
            raise RuntimeError(f"仓库已有其他站点内容：{other_site[0]}")
        changed = tracked
        obsolete = set()
    else:
        old = json.loads(git(clone, "show", f"{history}:content.json"))
        if git(clone, "ls-tree", "--name-only", history, "--", "articles/index.json"):
            old += json.loads(git(clone, "show", f"{history}:articles/index.json"))
        obsolete = (post_paths(old) - files) & tracked
        baseline = None
        if state.exists():
            baseline = state.read_text(encoding="utf-8").strip()
        elif (ROOT / ".git").exists():
            ref = run(["git", "rev-parse", "--verify", f"refs/remotes/origin/{branch}"], cwd=ROOT, check=False)
            if ref.returncode == 0:
                baseline = ref.stdout.strip()
        if baseline:
            if not re.fullmatch(r"[0-9a-f]{40,64}", baseline):
                raise RuntimeError("本地发布记录格式有误。")
            git(clone, "merge-base", "--is-ancestor", baseline, "HEAD")
            changed = set(git(clone, "diff", "--name-only", "-z", baseline, "HEAD").split("\0"))
        else:
            # A new ZIP cannot tell which existing remote edits its changes would replace.
            changed = tracked
    for rel in sorted(files | obsolete):
        target = check_target(clone, rel)
        if rel in {".nojekyll", "docs/.nojekyll"} and target.is_file() and not target.read_bytes().strip():
            shutil.copyfile(target, work / rel)
        if rel in changed and (rel in obsolete or not target.is_file()
                               or target.read_bytes() != (work / rel).read_bytes()):
            raise RuntimeError(f"发现已有或更新的文件 {rel}。请克隆最新仓库并合并修改后重新发布。")
    return obsolete


def pages_source(pages, branch):
    if pages is None:
        return {"branch": branch, "path": "/"}
    source = pages.get("source") or {}
    if (pages.get("build_type") != "workflow" and source.get("branch") == branch
            and source.get("path") in {"/", "/docs"}):
        return source
    raise RuntimeError("此仓库已从其他分支或工作流发布，请先在 Settings → Pages 确认发布来源。")


def publish():
    for tool in ("git", "gh"):
        if not shutil.which(tool):
            raise RuntimeError(f"请先安装 {tool}。GitHub CLI 可以从 https://cli.github.com/ 获取。")
    site = json.loads((ROOT / "site.json").read_text(encoding="utf-8"))
    user = api("user")
    owner = user["login"]
    if owner.lower() != site["owner"].lower():
        raise RuntimeError(f"当前账号是 {owner}，请使用 {site['owner']} 登录 gh。")
    name = f"{owner}.github.io"
    path = f"repos/{owner}/{name}"
    state = ROOT / ".pages-last-publish"
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve() / "source"
        clone = work.parent / "repository"
        files = prepare(work)
        repo = api(path, missing_ok=True)
        if repo is None:
            repo = api("user/repos", "POST", {"name": name, "private": False, "has_issues": True})
        if (repo["private"] or repo["archived"] or repo["owner"]["login"].lower() != owner.lower()
                or repo["full_name"].lower() != f"{owner}/{name}".lower()):
            raise RuntimeError("请确认目标是账号名下已启用的公开主页仓库。")
        branch = repo["default_branch"]
        git(None, *CREDENTIAL, "clone", f"https://github.com/{owner}/{name}.git", str(clone))
        head = run(["git", "rev-parse", "--verify", "HEAD"], cwd=clone, check=False)
        history = ""
        if head.returncode == 0:
            if git(clone, "branch", "--show-current") != branch:
                raise RuntimeError("仓库默认分支在读取时已变化，请重试。")
            history = git(clone, "log", "-1", "--format=%H", "--fixed-strings", f"--grep={COMMIT_MARKER}")
        pages = api(f"{path}/pages", missing_ok=True)
        source = pages_source(pages, branch)
        tracked = set(git(clone, "ls-files", "-z").split("\0")) - {""}
        template_readme = False
        preserve_readme = False
        if "README.md" in tracked:
            if history:
                preserve_readme = PRESERVE_README in git(clone, "show", "-s", "--format=%B", history).splitlines()
            else:
                existing = check_target(clone, "README.md").read_text(encoding="utf-8")
                lines = [line.strip() for line in existing.splitlines() if line.strip()]
                template_readme = (bool(lines) and lines[0].casefold() == f"# {name}".casefold()
                                   and lines[1:] in ([], [(repo.get("description") or "").strip()]))
                preserve_readme = (not template_readme
                                   and (work / "README.md").read_bytes() != (clone / "README.md").read_bytes())
        if preserve_readme:
            files.remove("README.md")
            if not history and pages and source["path"] == "/" and "index.html" not in tracked:
                raise RuntimeError("当前 Pages 主页使用现有的自定义 README，请先确认主页内容。")

        # Recover the deployed number before comparing generated files or retrying a partial run.
        if history and not site.get("guestbook_issue"):
            previous_site = json.loads(git(clone, "show", f"{history}:site.json"))
            site["guestbook_issue"] = previous_site["guestbook_issue"]
        config = work / "site.json"

        def rebuild():
            config.write_text(json.dumps(site, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            run([sys.executable, "-B", "build.py"], cwd=work)

        rebuild()
        # Only the default, GitHub-generated README is safe to replace on a first publish.
        check_paths = files - {"README.md"} if template_readme else files
        obsolete = check_files(clone, work, check_paths, history, state, branch)
        if not repo["has_issues"]:
            api(path, "PATCH", {"has_issues": True})
        site["guestbook_issue"] = ensure_issue(path, owner, site.get("guestbook_issue"))
        rebuild()
        for rel in obsolete:
            (clone / rel).unlink()
        for rel in files:
            dest = clone / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(work / rel, dest)
        git(clone, "add", "--", *sorted(files | obsolete))
        if git(clone, "diff", "--cached", "--name-only") or not history:
            email = f"{user['id']}+{owner}@users.noreply.github.com"
            trailers = COMMIT_MARKER + ("\n" + PRESERVE_README if preserve_readme else "")
            git(clone, "-c", f"user.name={owner}", "-c", f"user.email={email}", "commit",
                "--allow-empty", "-m", "发布个人主页", "-m", trailers)
            git(clone, *CREDENTIAL, "push", "origin", f"HEAD:refs/heads/{branch}")
        state.write_text(git(clone, "rev-parse", "HEAD") + "\n", encoding="utf-8")
        pages = api(f"{path}/pages", missing_ok=True)
        if pages is None:
            pages = api(f"{path}/pages", "POST", {"build_type": "legacy", "source": source})
        else:
            pages_source(pages, branch)
        print(f"主页地址 {pages['html_url']}（构建进度见仓库 Actions）")
        print(f"留言板 https://github.com/{owner}/{name}/issues/{site['guestbook_issue']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="在当前 gh 登录账号下发布 site.json 指定的 GitHub 个人主页和留言板。")
    parser.parse_args()
    try:
        publish()
    except (OSError, RuntimeError, ValueError, KeyError) as error:
        sys.exit(f"发布中止：{error}")
