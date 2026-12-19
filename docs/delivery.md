# PixivInk 版本交付

[Gitea](https://git.134333.xyz/eezd/pixivink) 保存主仓库和正式版本。`dev` 用于开
发，`main` 用于稳定版本。GitHub 只分发公开的 `main` 历史及已经验收的正式版本。普
通推送不触发构建、发布或同步。

## 三个独立手动入口

在 Gitea Actions 选择 `main` 上的控制代码。三个工作流共用 `pixivink-delivery` 并
发组，不取消运行中的任务，也不自动触发下一个任务。

1. **Manual promote dev to main** 在运行时冻结两个分支，确认 `main` 是 `dev` 的
   祖先后普通快进。相同提交只读核验，分叉、分支变化或保护规则拒绝时停止。如果推
   送结果未知，先核对两端完整 SHA。
2. **Manual release** 发布 Python SDK。将 `pyproject.toml` 的版本更新为新的
   `x.y.z` 正式版本并推送、提升后，选择 `source_branch=main`。`source_sha` 留空
   会取任务开始时的远端分支头，也可以输入该分支历史中的完整 SHA。重跑时显式指定
   原 SHA。只发布 Gitea，不向 PyPI 上传。
3. **Manual GitHub sync** 一次同步全部缺失正式版本和 `main`。仅允许快进，拒绝目
   标分叉和同名内容冲突，不删除目标独有引用。`dev`、上游遗留标签、草稿、预发布和
   未验收版本不分发。当前确认的历史没有 Git LFS 对象，引入 LFS 前需要扩展传输和
   验证。

## 构建与验收

新版本使用稳定标签 `vX.Y.Z`。脚本从冻结的 Git 对象读取版本与文件，重新验证提交可
达性。可信控制代码从本次运行的 `main` 读取。构建预置 `scripts/candidate` 中固定
版本的工具和依赖，只把来源 Git 归档复制到非 root、断网、无宿主挂载及 Docker 连接
的候选容器。候选代码无法取得发布凭据。

候选检查包含 Ruff、严格 mypy、交付测试、源码包构建、从源码包构建
wheel、`twine check --strict`、安装后依赖检查、Python 3.8 与 Pydantic 1、Python
3.14 与 Pydantic 2 两组回归，以及离线 Notebook 检查。需要与源码依赖同步维护
`minimum.txt` 和 `current.txt`。真实 Pixiv 账号验证独立进行。

只接收项目的 `py3-none-any.whl` 和 `.tar.gz` 两个普通文件，每个最多 8 MiB。核对
包名、版本、模块内容及源码和 Git 的一致性。Gitea 另附 `SHA256SUMS`、`build.json`
和最后写入的 `release-complete.json`。新清单使用 `pixivink-sdk-v2` 格式，记录来
源、前一版本、工作流身份和原始输入、工具链及校验结果。该项目分发纯 Python 通用包
，不发布平台专属二进制或容器镜像，不涉及应用部署。

已有的 `v3.14.0` 和 `v3.15.0` 使用 `pixivink-pypi-v1`，仅允许其原始提交。补录时
从 PyPI 按固定摘要下载原件，不重新构建。在 `main` 已有后续提交但版本号仍未变化时
，要核验旧版本请使用旧标签对应的原始提交 SHA。

| 历史版本  | 原始提交                                   |
| --------- | ------------------------------------------ |
| `v3.14.0` | `726d5f8925cc53f679257e87cefe579fd8872eb5` |
| `v3.15.0` | `89f81ee3bdc8719868ac90e34c2451fea211ce20` |

## 失败恢复与同步

已完成的版本只读复核。重跑可补齐一致草稿缺少的附件。如果已转正式但缺少完成记录，
必须先验证全部原件和同一标签指向。新格式还要从已结束的原运行和指定 attempt 日志
独立确认解析记录。证据缺失、草稿与重建产物不同、标签或既有附件冲突时保留现场，不
自动删除、重写或覆盖。下载计数和附件排列不参与身份比较。

GitHub 同步前会分页核对正式版本、完成证明、目标标签和附件，复制四个公开文件，完
成记录仅在 Gitea 保留。创建 GitHub 草稿前，正文中的
`https://git.134333.xyz/eezd/pixivink` 会改为
`https://github.com/eezd/pixivink`，文件路径从 `/src/commit/` 转为 `/blob/`。提
交、比较区间、查询参数、锚点、第三方链接和附件不变。超长正文尾注使用 GitHub 地址
。创建、发布、回读和重跑均使用同一转换结果。

## 环境与权限

使用 `docker` 标签的 Gitea Runner。新版本构建需要任务内可用的 Docker daemon，历
史原件补录不需要。工作流只使用 Actions Secrets，不能依赖宿主 HOME 或 Git
helper。建议使用专用凭据并定期轮换。

- `RELEASE_TOKEN` 需要读取 Gitea 用户身份、仓库、草稿、运行及作业日志，写入项目
  分支、标签、Release 和附件。提升、发布和同步分别映射到对应步骤。
- `MIRROR_TOKEN` 仅用于独立同步，需读取 GitHub 用户身份、公开目标仓库及 Actions
  设置，推送含工作流文件的历史并写入 Release。目标 `eezd/pixivink` 的 GitHub
  Actions 必须关闭，控制器只核对状态。

从项目根目录使用安装了 Git、Python 3.11 或更新版本和 PyYAML 的隔离环境运行
`python -B tests/check_delivery/check.py`。测试使用临时 Git 仓库、合成凭据和模拟
平台，不连接真实账号。
