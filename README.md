# PixivInk

PixivInk 是一个非官方的 Pixiv App API 同步 Python 客户端。你可以按标签搜索插画，浏览漫画和小说，查询作者与收藏列表，或将作品图片下载到本地。

[项目仓库](https://git.134333.xyz/eezd/pixivink) · [问题反馈](https://git.134333.xyz/eezd/pixivink/issues)

## 安装

使用 Python 3.8.1 或更高版本的 Python 3。从 [PyPI](https://pypi.org/project/pixivink/) 安装并检查导入。

```sh
python -m pip install pixivink
python -c "from pixivink import AppPixivAPI; print(AppPixivAPI.__name__)"
```

从 PixivPy3 迁移时，把导入路径 `pixivpy3` 改为 `pixivink`。`AppPixivAPI` 和 `PixivError` 沿用原类名。PixivInk 不提供 `pixivpy3` 导入路径。

## 查看日榜

多数接口默认需要登录。将你自己的 Pixiv 刷新令牌设置为环境变量 `PIXIV_REFRESH_TOKEN`，再运行下面的示例。请勿将令牌写入源码、Notebook 或问题报告。

```python
import os

from pixivink import AppPixivAPI

api = AppPixivAPI(timeout=15)
api.auth(refresh_token=os.environ["PIXIV_REFRESH_TOKEN"])

ranking = api.illust_ranking(mode="day")
for work in ranking.illusts[:5]:
    print(work.title, work.user.name, work.image_urls.large)
```

`image_urls.large` 是大图链接。单页作品的原图链接在 `meta_single_page.original_image_url`，多页作品的各页信息在 `meta_pages`。

## 搜索与翻页

下列示例沿用上面已登录的 `api`。这里按完整标签搜索「風景」，最多读取两页。`parse_qs()` 从 `next_url` 提取下一页参数，结果为空时停止翻页。

```python
page = api.search_illust("風景", search_target="exact_match_for_tags")
for work in page.illusts:
    print(work.id, work.title)

params = api.parse_qs(page.next_url)
if params:
    second_page = api.search_illust(**params)
    for work in second_page.illusts:
        print(work.id, work.title)
```

`parse_qs()` 会保留数组参数的顺序，游标以字符串返回。没有下一页或链接中没有有效查询参数时，返回 `None`。推荐接口可能在不同页返回同一作品，采集时可以按作品 `id` 去重。客户端会保留 Pixiv 返回的顺序和重复项。

搜索和排行榜接受 `YYYY-MM-DD` 字符串或 Python 的 `date`、`datetime` 对象。传入带时区的 `datetime` 时，客户端按该对象的日历日期发起查询。登录认证时间使用 UTC。

## 下载一张预览图

```python
from pathlib import Path

folder = Path("previews")
folder.mkdir(exist_ok=True)
for work in ranking.illusts[:1]:
    saved = api.download(work.image_urls.large, path=str(folder))
    print("已保存" if saved else "文件已存在", work.title)
```

`download()` 默认从 URL 路径提取文件名，忽略查询参数和片段。也可以通过 `fname` 指定文件路径。客户端先在目标目录写入临时文件，下载完成后用硬链接保存，遇到同名文件会跳过并返回 `False`。默认模式需要文件系统支持硬链接。指定 `replace=True` 时，客户端会以原子替换方式更新文件。

HTTP 错误、空响应、可识别的 HTML 或 JSON 错误页，以及未压缩响应与 `Content-Length` 不符时会抛出 `PixivError`。这些检查无法保证每张图片都能解码。通过 `fname` 传入已打开的二进制流时，客户端会直接写入，调用方负责关闭流并处理失败时的部分数据。

请尊重作者的使用许可和 Pixiv 的服务条款。

## 常用接口

| 用途 | `AppPixivAPI` 方法 |
| --- | --- |
| 插画与漫画 | `illust_detail()`、`illust_comments()`、`illust_related()`、`illust_recommended()`、`illust_ranking()` |
| 动图 | `ugoira_metadata()` |
| 搜索 | `search_illust()`、`search_novel()`、`search_user()` |
| 作者与作品 | `user_detail()`、`user_illusts()`、`user_novels()` |
| 小说 | `novel_detail()`、`novel_text()`、`novel_series()`、`novel_comments()` |
| 收藏与关注 | `user_bookmarks_illust()`、`user_bookmarks_novel()`、`user_following()` |
| 修改账号数据 | `illust_bookmark_add()`、`illust_bookmark_delete()`、`user_follow_add()`、`user_follow_delete()` |

`search_illust()` 等方法返回 Pydantic 模型，`illust_ranking()` 等方法返回支持属性访问的字典。两者都可以用 `.illusts` 读取作品列表。`novel_detail()` 直接返回小说模型，可用 `.title` 读取标题。

`illust_comments()` 使用 Pixiv 的 v3 接口。读取 `comments` 获取当前页评论，用 `next_url` 翻页。旧参数 `include_total_comments` 仍可传入，客户端会忽略它。需要评论总数时，请查看 `illust_detail()` 返回的 `illust.total_comments`。

搜索结果中的 `show_ai`、用户资料中的 `profile.background_image_url` 和作品作者的 `user.is_followed` 可能为 `None`。判断是否明确关闭某个选项时，请使用 `is False`。

### 旧版特辑接口

`showcase_article()` 仍调用 Pixiv 的旧版 Web JSON 接口。复测时，[上游示例](https://github.com/upbit/pixivpy/pull/62) 的特辑编号 `1789` 和另一篇公开文章的编号均返回 HTTP 404，客户端会抛出 `PixivError`。如需阅读特辑，可在浏览器中打开 `https://www.pixivision.net/ja/a/<编号>`，例如[文章 1789](https://www.pixivision.net/ja/a/1789)。该网页提供 HTML，无法直接代替旧接口的 JSON 数据。

## 处理请求错误

业务接口遇到 HTTP 错误、Pixiv 返回的错误对象或响应校验失败时会抛出 `PixivError`。可通过 `error.status_code` 查看 HTTP 状态码。尚未收到响应时该值为 `None`，响应内容校验失败时则可能是 `200`。HTTP 429 或 Pixiv 返回的 `error.message` 为 `Rate Limit` 时，客户端会抛出 `PixivError`，`reason` 为 `Rate Limit`，并保留实际状态码。遇到限流请暂停请求。客户端不会自动重试写操作。

提交问题时请附上 Python 和 PixivInk 版本、调用的方法及脱敏后的错误信息。异常的 `header`、`body` 和底层异常可能包含敏感信息，请勿直接分享。

## 示例与开发

- `demo.py` 演示作品、作者、排行和小说查询。写入收藏的示例默认关闭。
- `example_tag_translations.py` 演示如何指定标签译文的语言。
- `download_illusts.py` 演示如何指定下载目录、文件名或文件对象。
- `notebooks/` 包含使用 SQLite 保存作品信息和读取记录下载图片的示例。请先用 `pixivCrawler.ipynb` 采集数据，再在同一目录运行 `pixivDownloader.ipynb`。排行榜的 `total` 限制不同作品的数量。采集示例会按作品 ID 合并记录并替换 `illusts` 表，请使用独立的示例数据库。

Notebook 依赖 NumPy、pandas、SQLAlchemy 和 tqdm。安装这些依赖后，可以在项目根目录运行 `python tests/check_notebooks/check.py`，用临时数据库离线检查翻页、去重和写入失败时的回滚。

在项目根目录使用 Poetry 安装依赖、运行测试并构建发行包。单元测试使用模拟响应，无需 Pixiv 账号。

```sh
poetry install --with test
poetry run pytest
poetry build
```

## 项目来源与许可

PixivInk 由 [eezd](https://git.134333.xyz/eezd) 维护，基于 upbit 和其他贡献者开发的 [PixivPy3](https://github.com/upbit/pixivpy) 继续开发。感谢上游作者与贡献者。本项目与 Pixiv 官方无隶属关系。

项目沿用 [The Unlicense](https://unlicense.org/)，完整许可文本见仓库中的 `LICENSE`。
