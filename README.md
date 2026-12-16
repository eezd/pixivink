# PixivInk

PixivInk 是一个非官方的 Pixiv App API 同步 Python 客户端。你可以按标签搜索插画，浏览漫画和小说，查询作者与收藏列表，或将作品图片下载到本地。

[项目仓库](https://git.134333.xyz/eezd/pixivink) · [问题反馈](https://git.134333.xyz/eezd/pixivink/issues)

## 安装

使用 Python 3.8.1 或更高版本的 Python 3。在项目根目录执行以下命令，从本地源码安装并检查导入。

```sh
python -m pip install .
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

## 下载一张预览图

```python
from pathlib import Path

folder = Path("previews")
folder.mkdir(exist_ok=True)
for work in ranking.illusts[:1]:
    saved = api.download(work.image_urls.large, path=str(folder))
    print("已保存" if saved else "文件已存在", work.title)
```

`download()` 默认跳过同名文件并返回 `False`。请尊重作者的使用许可和 Pixiv 的服务条款。

## 常用接口

| 用途 | `AppPixivAPI` 方法 |
| --- | --- |
| 插画与漫画 | `illust_detail()`、`illust_related()`、`illust_recommended()`、`illust_ranking()` |
| 动图 | `ugoira_metadata()` |
| 搜索 | `search_illust()`、`search_novel()`、`search_user()` |
| 作者与作品 | `user_detail()`、`user_illusts()`、`user_novels()` |
| 小说 | `novel_detail()`、`novel_text()`、`novel_series()`、`novel_comments()` |
| 收藏与关注 | `user_bookmarks_illust()`、`user_bookmarks_novel()`、`user_following()` |
| 修改账号数据 | `illust_bookmark_add()`、`illust_bookmark_delete()`、`user_follow_add()`、`user_follow_delete()` |

`search_illust()` 等方法返回 Pydantic 模型，`illust_ranking()` 等方法返回支持属性访问的字典。两者都可以用 `.illusts` 读取作品列表。`novel_detail()` 直接返回小说模型，可用 `.title` 读取标题。

请求失败或响应校验失败时，客户端可能抛出 `PixivError`。提交问题时请附上 Python 和 PixivInk 版本、调用的方法及脱敏后的错误信息。异常可能包含响应正文，请先检查再分享。

## 示例与开发

- `demo.py` 演示作品、作者、排行和小说查询。写入收藏的示例默认关闭。
- `example_tag_translations.py` 演示如何指定标签译文的语言。
- `download_illusts.py` 演示如何指定下载目录、文件名或文件对象。
- `notebooks/` 包含使用 SQLite 保存作品信息和读取记录下载图片的示例。

在项目根目录使用 Poetry 安装依赖、运行测试并构建发行包。单元测试使用模拟响应，无需 Pixiv 账号。

```sh
poetry install --with test
poetry run pytest
poetry build
```

## 项目来源与许可

PixivInk 由 [eezd](https://git.134333.xyz/eezd) 维护，基于 upbit 和其他贡献者开发的 [PixivPy3](https://github.com/upbit/pixivpy) 继续开发。感谢上游作者与贡献者。本项目与 Pixiv 官方无隶属关系。

项目沿用 [The Unlicense](https://unlicense.org/)，完整许可文本见仓库中的 `LICENSE`。
