# 从 Markdown 同步到知乎

已接入知乎官方文章发布 OpenAPI；没有授权时可以完成排版检查和预览。**博客部署后自动准备稿件，查看具体预览并确认后才创建知乎文章。** 博客照常只维护 Markdown。

## 一次性授权

到 [知乎同步助手授权页面](https://www.zhihu.com/playground/zhihu-publisher) 申请文章发布权限。该入口是否开放以知乎账号实际显示为准。

拿到授权后，在本仓库 **Settings → Secrets and variables → Actions → New repository secret** 设置：

| Secret | 内容 |
| --- | --- |
| `ZHIHU_OPENAPI_APP_KEY` | 知乎账号 URLToken，即官方发放的 App Key |
| `ZHIHU_OPENAPI_APP_SECRET` | 官方发放的文章发布密钥 |
| `ZHIHU_ACCESS_SECRET` | 可选，官方媒体云的 Access Secret，仅含图片的文章需要 |

媒体云 SDK 当前使用单独的 Bearer 授权，不能把文章发布 App Secret 当作媒体 Access Secret。不要将密钥写入文章、Git、Actions 输入框或聊天。

## 选择文章

在文章原有 YAML 文件头增加 `zhihu: true`，提交并推送到 `main`：

```yaml
---
title: 我的文章
slug: my-first-article
zhihu: true
---
```

这样固定的同步 ID 默认等于 `slug`。推荐从首次同步起明确写一个永远不变的 ID：

```yaml
zhihu:
  enabled: true
  id: my-first-article
```

之后可改标题、文件名和 `slug`，但不要改 `zhihu.id`。如果最初用 `zhihu: true`，改网址之前先把当时的 `slug` 写成 `zhihu.id`。同一路径更换 ID 会被程序阻止；同时改路径和 ID 无法可靠识别为同一文章。

不填 `zhihu` 或设为 `false` 不准备同步；`draft: true` 的文章也不会同步。不会将所有旧文章一次性发布。

## 查看预览并发布

1. 推送 Markdown 后，等待 **Actions → Publish blog** 完成。网站部署成功后会自动生成 `zhihu-previews` 附件，运行摘要列出文章 `slug` 和预览哈希。
2. 下载并解压附件，用浏览器打开该文章文件夹的 `preview.html`。核对全文、图片和格式降级提示。这里是本地格式预览，知乎最终排版可能不同。
3. 打开 **Actions → Publish to Zhihu → Run workflow**，分支选择 `main`。填写 `slug`、生成预览那次运行的 Run ID（运行网址末尾数字）、预览内完整哈希，以及知乎账号 URLToken。
4. 在同一表单选择评论权限、创作声明、目录和可选话题。默认所有人可评论、无声明、不建目录、不关联话题。话题粘贴知乎链接，如 `https://www.zhihu.com/topic/19555547/hot`，最多三个，空格分隔。如果正文由 AI 代写、改写或成段润色，建议选择对应声明；单纯格式转换不会自动添加声明。
5. 勾选“已打开本次 preview.html 并确认……”再运行。成功后运行摘要会显示知乎文章链接。

未勾确认时不会执行发布任务。发布只读取已确认附件中的正文，不会临时用新版正文替换；文章修改或关闭同步后，旧预览会被拒绝，需重新准备。附件保留 30 天，过期后重新准备。

也可以随时运行 **Prepare Zhihu preview** 工作流：填 `slug` 只准备一篇，留空准备所有已启用的文章；该工作流不会发布文章。显式预览未启用文章时，只能查看，不能发布。

## 含图片的文章

自动准备阶段不会上传图片，会显示原图并标记“暂不可发布”。拿到媒体授权后，手动运行 **Prepare Zhihu preview**，勾选“将正文图片上传知乎媒体云”，再下载本次生成的新预览并确认发布。

本地图片须已提交到 `articles/` 内，以标准 Markdown 相对路径引用。支持 PNG、JPEG、GIF、WebP、AVIF、HEIC、HEIF；非知乎公网图片也需由官方 SDK 转存。只有真实上传结果会写入发布正文，不会编造媒体 URL 或水印属性。上传不成功时不发布文章。

旧笔记里的 `C:\Users\...` 图片没有随仓库上传，需要先找回原图并改成相对路径。Obsidian 的 `![[图片]]`、脚注及任意原始 HTML 暂不支持，请改成标准 Markdown；简单的 `<mark>` / `<u>` 会保留文字，转成普通文本并提示。三级及以下标题、表格内格式和删除线也会提示降级。标题超过 100 字、正文少于 9 字或超过 10 万字时会停止，不会自动删改或截断。

## 已发布文章和失败处理

- 发布记录保存在单独的 `zhihu-sync-state` 分支 `state.json`，不依赖临时 Actions 缓存。记录只有固定 ID、文章链接、内容/请求哈希和尝试状态，没有密钥。
- 同一账号、同一 ID、相同正文再次运行会跳过。**当前官方公开协议没有文章更新接口**；已发布正文修改后需在知乎手动编辑，程序会提示，不会再新建一篇。修改评论等设置也需在知乎处理。
- 每次 POST 前先保存 `publishing` 预留记录；网络超时、异常响应或成功后状态写回失败会阻止再次 POST。先打开知乎检查文章是否实际创建，不能用反复运行来碰运气。
- 若知乎明确拒绝（例如鉴权失败、限流），修复原因、确认预览后，可在发布表单选择“仅在上次知乎明确拒绝……后重试”。此选项不能绕过未知结果的阻断。
- 若未知结果实际已成功，使用下面的 `record` 命令登记真实链接。若确认未创建，核对对应 `attempt` 后再人工处理状态分支；不要删除整个状态分支或整个记录文件，否则会失去防重信息。
- 不要多处使用独立的本地状态同步同一账号。推荐一直使用 Actions 的共享状态。不要修改已发布文章的固定 ID 来绕过防重。

## 本地命令

无需密钥即可预览任意博客文章（输出目录须不存在）：

```sh
.venv/bin/python scripts/zhihu_sync.py prepare \
  --slug thinking-about-the-world --output .zhihu-sync/preview-1
```

只准备启用同步的文章时省略 `--slug`。图片上传额外安装官方 SDK：

```sh
.venv/bin/python -m pip install -r requirements-zhihu-media.txt
# 在自己的终端安全配置 ZHIHU_ACCESS_SECRET 后：
.venv/bin/python scripts/zhihu_sync.py prepare --upload-images \
  --slug my-first-article --output .zhihu-sync/preview-2
```

本地文章发布凭证可用上述两个环境变量，或放在 `~/.zhihu/openapi-credentials.json`，键名与环境变量相同，权限 `600`。两种来源冲突或任一来源仅填写一半都会停止，不混用凭证。

本地发布需指定已确认预览的 `--queue`、`--slug`、`--preview-hash`、`--source-commit`、`--account`、`--confirm`。可用 `--comments` / `--statement` 选择中文选项，`--toc` 和 `--topics` 设置目录/话题。默认通过 `GITHUB_REPOSITORY` 和 `GH_TOKEN` 读取同一共享状态；只有明确用于独立本地测试时才用 `--local-state .zhihu-sync/state.json`。

核对未知结果后登记已有文章（不调用知乎发布接口）：

```sh
# 先在终端安全配置 GITHUB_REPOSITORY、GH_TOKEN；不要将实际 token 写进脚本。
.venv/bin/python scripts/zhihu_sync.py record \
  --bundle .zhihu-sync/preview-2/my-first-article/bundle.json \
  --preview-hash '<预览中的完整哈希>' \
  --account '<账号 URLToken>' \
  --url 'https://zhuanlan.zhihu.com/p/123456'
```

测试均离线运行，不向知乎提交内容：

```sh
.venv/bin/python -m unittest discover -s tests -v
```

## 官方协议来源

- [知乎同步助手发布协议与内容转换规范](https://github.com/zhihu/ZhihuSync/tree/420a19d305e67960ad1c4eaca651e5aca406f370)，按文章类型组装请求，固定官方 HTTPS endpoint。
- [知乎官方媒体云 Python SDK](https://github.com/zhihu/zhihu-mediacloud-uploader/tree/9c3cd9e8fd2ec959272285ae9e31ae2cea90481c)，可选依赖固定到已核对的提交。

未使用账号 Cookie、浏览器模拟点击或未公开的编辑接口。后续官方协议调整时应核对以上来源再升级。
