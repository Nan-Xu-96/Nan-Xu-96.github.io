# Nan Xu’s Blog

为 GitHub 账号 `Nan-Xu-96` 准备的中文个人博客。双击 [index.html](index.html) 即可在本地阅读。首页、文章列表、留言板和关于页沿用了[参考站](https://sinyalee.com/blog/)的栏目结构，站名、配图和三篇示例文章为本次制作。

## 发布到 GitHub Pages

主页发布在 `Nan-Xu-96/Nan-Xu-96.github.io` 仓库。默认从分支根目录发布，已有站点也可以继续使用 `/docs`。[仓库](https://github.com/Nan-Xu-96/Nan-Xu-96.github.io)

电脑上准备好 Python 3.10 或更新版本、Git 和 [GitHub CLI](https://cli.github.com/)，在本项目的 Python 环境中安装文章排版依赖，然后发布。已经登录 GitHub CLI 时可跳过登录命令。

```sh
python3 -m pip install -r requirements.txt
gh auth login --hostname github.com
python3 publish.py
```

发布脚本会使用已登录的账号准备仓库，连接一条专门的留言板 Issue，生成网页，推送站点文件并设置 Pages。登录凭据由 GitHub CLI 管理。到仓库的 **Settings → Pages** 可以查看正式网址与部署进度。

### 通过 GitHub 网页发布

1. 打开仓库，选择 **Add file → Upload files**。将项目根目录的 `index.html`、`.nojekyll` 和整个 `docs` 文件夹上传到默认分支，保留 `docs/index.html` 这一层。仓库中已有的空 `.nojekyll` 可以保留。
   根目录下按旧文章网址生成的目录也随同上传，以便旧路径可以打开对应文章。
2. 在 **Settings → Pages → Build and deployment** 检查发布来源。使用根目录时，选择 **Deploy from a branch**、默认分支和 **/(root)**。以前使用 **/docs** 的站点可以保留该设置，只需更新整个 `docs` 文件夹。部署成功后点击 **Visit site**。[GitHub Pages 官方说明](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site)

## 留言如何保存

访客在站内可以阅读公开留言。点击“去 GitHub 留言”，登录 GitHub 后在固定的 Issue #1 下回复，回到主页刷新即可看到。站主可以在 GitHub 管理留言。访客浏览器直接读取公开评论，网页无需配置令牌。GitHub API 暂时不可用时，页面仍提供讨论入口。[留言板 Issue #1](https://github.com/Nan-Xu-96/Nan-Xu-96.github.io/issues/1)

如需更换留言板，在 [site.json](site.json) 的 `guestbook_issue` 中填入新 Issue 编号，运行 `python3 build.py` 后重新发布。

## 改站名与写文章

- 在 [site.json](site.json) 修改站名、简介和关于页文字。
- 在 [content.json](content.json) 参照已有格式添加文章。每篇使用唯一的英文短名作为 `slug`，正文每段是 `paragraphs` 数组中的一个字符串。日期使用 `YYYY-MM-DD`。发表自己的文章时可去掉 `sample` 字段。
- 从 Khalil-Nan 博客迁入的 Markdown 原文在 [articles](articles/)，展示标题、分类、日期和原网址记录在[文章索引](articles/index.json)。修改这些原文后重新生成即可。[迁移来源](https://github.com/Khalil-Nan/Khalil-Nan.github.io/tree/e644e0ddd6c71dbd05c97f6f43a57e6b4998bb17/_posts)
- 运行 `python3 build.py` 更新根目录的 `index.html` 和 `docs/`。首页自动展示日期最近的文章，文章列表自动更新年份、分类和搜索。同一天的文章按文件中的顺序排列。

## 配图

[首页山景](docs/assets/ridges.webp)由内置 imagegen 生成，并已压缩为 WebP。生成提示词如下。

> 原创自然风景摄影。横幅 16:10，江南清晨层层低山，近处苍绿松林沿画面右下山脊伸向谷地，中景树木真实可辨，数重山岭在蓝绿色薄雾中逐渐变浅，远处是温暖苍白的天空。柔和散射晨光，安静、明净，克制的胶片质感。无人物、建筑、文字或水印。
