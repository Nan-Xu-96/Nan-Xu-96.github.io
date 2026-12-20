# Nan Xu’s Blog

南旭的个人博客。**日常只维护 `articles/` 里的 Markdown：提交到 GitHub 的 `main` 分支后，网站自动生成并发布。** 不需要登记文章索引，也不需要手动生成或提交 HTML。

## 写文章

在 `articles/` 新建 `.md` 文件即可，也支持子文件夹。推荐使用 `2026-12-20-文章标题.md` 这样的文件名。

普通 Markdown 可以直接发布：

```markdown
# 今天的笔记

这里开始写正文。
```

如果想指定文章信息，可以在文件最上面加 YAML 文件头，Obsidian 的属性面板也可以编辑这些字段：

```markdown
---
title: 今天的笔记
date: 2026-12-20
category: 学习笔记
---

这里开始写正文。
```

可选字段和默认规则：

| 字段 | 用途 | 不填写时 |
| --- | --- | --- |
| `title` | 显示标题 | 使用正文第一个一级标题，否则使用文件名 |
| `date` | 发表日期 | 使用文件名日期，否则使用文件首次 Git 提交日期 |
| `category` | 文章分类 | 使用 `categories` / `tags` 的第一项，否则为“未分类” |
| `summary` | 首页摘要 | 自动提取正文第一段 |
| `slug` | 固定文章网址 | 根据文件名生成，支持中文；修改标题不会改变网址 |
| `draft` | 暂不公开 | 默认 `false`；设为 `true` 后不发布 |

未提交的文件在本地预览时，日期最后回退到文件修改日期。若要固定日期或网址，填写 `date` 或 `slug`。现有文章的标题、日期、分类和网址标识已写入各自文件头，正文保留。

文章图片或 PDF 可以放在 `articles/` 的子文件夹中，使用标准 Markdown 相对链接引用，例如 `![插图](images/example.png)`。文章之间可以直接链接对应的 `.md` 文件。构建时会处理这些链接并复制附件。

## 自动更新

1. 在本地编辑 Markdown。
2. 通过 Git 或同步工具，把修改提交并推送到本仓库的 `main` 分支。
3. GitHub Actions 自动检查、构建并发布；在仓库的 **Actions → Publish blog** 中查看进度。

仅保存在本地不会更新线上网站，修改需要先同步到 GitHub。Obsidian 的具体来源文件夹和自动同步尚未接入。

删除文章、修改 `slug` 或设为草稿后，下次构建会移除相应旧页面。Pull Request 只运行检查和构建，合入 `main` 才发布。也可以从 Actions 页面手动运行工作流。

首次在其他仓库启用时，将 **Settings → Pages → Build and deployment → Source** 设为 **GitHub Actions**。

## 本地预览

使用 Python 3.10 或更新版本：

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python scripts/build.py
python3 -m http.server 8000 --bind 127.0.0.1 --directory _site
```

打开 `http://127.0.0.1:8000/`。修改文章后重新运行构建即可。`_site/` 是可丢弃的生成目录，不提交到 Git。

运行自动检查：

```sh
.venv/bin/python -m unittest discover -s tests -v
```

## 项目目录

```text
articles/                   Markdown 文章及其附件，日常写作只改这里
static/assets/              网站图片、样式和浏览器脚本源文件
scripts/                    Markdown 读取、排版和构建脚本
tests/                      自动检查
.github/workflows/pages.yml 提交后自动构建发布
site.json                   站名、简介、关于页和留言板配置
requirements.txt            构建依赖
_site/                      本地生成的网站，已忽略
```

原来的 `articles/index.json`、手动发布脚本、已生成的 `docs/`、根目录首页、旧网址跳转页以及三篇建站示例已移除。网站样式和真实文章保留。

## 网站设置

在 `site.json` 修改站名、简介和关于页文字，提交后同样自动更新。留言保存在仓库的 Issue #1；更换留言板时修改 `guestbook_issue`。

首页山景源文件是 `static/assets/ridges.webp`，由 ImageGen 生成，作为网站配图保留。

## 同步到知乎

已接入知乎官方文章发布接口。在文章文件头加 `zhihu: true` 后，博客发布成功会自动生成知乎预览；查看具体预览并在 **Actions → Publish to Zhihu** 中确认后发布。首次需要申请知乎授权并设置仓库 Secrets。尚无授权时可以照常生成预览。

支持正文、公式、代码、表格和通过官方 SDK 上传图片，并保存共享发布记录防止重复创建。已发布文章修改后需在知乎手动更新。完整配置、使用步骤和失败处理见 [知乎同步说明](guides/zhihu-sync.md)。
