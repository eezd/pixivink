# PixivInk 3.15.0 的 Git 版本补录

PyPI 上的 `3.15.0` 已经发布。两个 Gitea 工作流仅支持手动触发，使用 `main` 上的控
制代码，共用 `pixivink-delivery` 并发组。普通推送不发版，发布不会触发 GitHub 同
步。

## 在 Gitea 补录原件

1. 确认 `eezd/pixivink` 的 `main` 已包含待发布源码和工作流。仓库保持公开
   ，`docker` Runner 可用，Actions 可读取 `RELEASE_TOKEN`。该凭据需要读取账号身
   份、仓库和草稿，以及写入标签、Release 和附件的权限。
2. 在 Gitea Actions 的 `Manual release (PixivInk 3.15.0)` 选择
   `main`。`source_branch` 只支持 `main`，建议将 `source_sha` 填为已经核对过的完
   整提交 SHA。留空会在运行开始时取远端 `main` 的提交。重跑应指定首次使用的
   SHA。
3. 工作流用新的 Git 快照检查提交可达性，按固定 SHA-256 校验 PyPI 的 wheel 和源码
   包，再逐字节比对包内模块及 Git 中的发行文件。工作流不运行所选来源中的代码，也
   不向 PyPI 写入。
4. 验收 `v3.15.0` 指向指定提交，Release 正式可见，包含 PyPI 原始 wheel、源码包
   、`SHA256SUMS`、`build.json` 和最后写入的 `release-complete.json`。重跑会核验
   已有内容，并可补齐未完成草稿中缺失的附件。标签或附件有冲突、正式版本缺少完成
   记录时会停止，保留现场供核对。

这是一次历史 Python 发行包补录。`build.json` 格式为 `pixivink-pypi-v1`，仅证明原
件摘要及对应的 Git 来源。工作流不生成六平台可执行包、OCI 镜像或新的 PyPI 版本，
不部署服务。新增版本需重新核对发行契约、版本号和原件摘要。

## 在 GitHub 同步代码和 Release

获得 GitHub 写入授权，确认 `github.com/eezd/pixivink` 是预期的公开仓库、已关闭该
仓库的 GitHub Actions，并配置 `MIRROR_TOKEN` 后，再手动运行
`Manual GitHub sync (PixivInk)`。该凭据需要读取账号身份和 Actions 设置、向目标
Git 仓库推送包含工作流的历史以及写入 Release。同步从 `RELEASE_TOKEN` 读取 Gitea
来源，不使用本机 Git 配置。

同步只快进 `main`，并在 Gitea 存在已验收的正式版本时复制 `v3.15.0` 和四个公开附
件。完成记录只在 Gitea 保留。同步不会创建仓库、修改仓库设置、强推、删除目标引用
或重写已有 Release 正文。

创建 GitHub 草稿前，控制器把正文中 `https://git.134333.xyz/eezd/pixivink` 的仓库
链接改为 `https://github.com/eezd/pixivink`，将源文件路径 `/src/commit/` 转为
`/blob/`。提交 SHA、比较区间、查询参数、锚点和第三方链接保持不变。超长正文的尾注
指向 GitHub 提交历史。发布前、发布后和重跑时均按同一份转换结果和附件摘要验收。

## 离线验证

在装有 Git、Python 3.11 或更新版本及 PyYAML 的隔离环境中，从项目根目录运行
`python -B tests/check_delivery/check.py`。测试使用临时 Git 仓库、合成凭据和模拟
平台，不需要生产凭据，也不会触发远程工作流。
