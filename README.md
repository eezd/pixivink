# PixivInk

PixivInk 是一个非官方的 Pixiv App API Python 客户端，支持同步和 asyncio 调用。你
可以按标签搜索插画，浏览漫画和小说，查询作者与收藏列表，或将作品图片下载到本地。

[项目仓库](https://git.134333.xyz/eezd/pixivink) ·
[问题反馈](https://git.134333.xyz/eezd/pixivink/issues)

## 安装

使用 Python 3.8.1 或更高版本的 Python 3。从
[PyPI](https://pypi.org/project/pixivink/) 安装并检查导入。

```sh
python -m pip install pixivink
python -c "from pixivink import AppPixivAPI; print(AppPixivAPI.__name__)"
```

高级搜索、自动分页和异步客户端需要 `3.15.0` 或更高版本。已安装旧版时，运行
`python -m pip install --upgrade pixivink`。要运行本仓库的完整示例和 Notebook，
请在独立虚拟环境中进入项目根目录，执行 `python -m pip install -e .`。

从 PixivPy3 迁移时，把导入路径 `pixivpy3` 改为 `pixivink`。`AppPixivAPI` 和
`PixivError` 沿用原类名。PixivInk 不提供 `pixivpy3` 导入路径。

## 查看日榜

多数接口默认需要登录。将你自己的 Pixiv 刷新令牌设置为环境变量
`PIXIV_REFRESH_TOKEN`，再运行下面的示例。请勿将令牌写入源码、Notebook 或问题报告
。

```python
import os

from pixivink import AppPixivAPI

api = AppPixivAPI(timeout=15)
api.auth(refresh_token=os.environ["PIXIV_REFRESH_TOKEN"])

ranking = api.illust_ranking(mode="day")
for work in ranking.illusts[:5]:
    print(work.title, work.user.name, work.image_urls.large)
```

`image_urls.large` 是大图链接。单页作品的原图链接在
`meta_single_page.original_image_url`，多页作品的各页信息在 `meta_pages`。

## 3.15.0 客户端用法

### 控制请求间隔、重试和令牌刷新

默认每个请求只尝试一次，不额外等待，也不自动刷新。下面的示例让同一客户端的两次请
求至少间隔 5 秒，遇到临时错误时最多重试两次。这些值是示例，请按服务端反馈调整。

```python
import os
from pixivink import AppPixivAPI, RequestPolicy

policy = RequestPolicy(min_interval=5, max_retries=2, auto_refresh=True)
api = AppPixivAPI(policy=policy, timeout=15)
api.auth(refresh_token=os.environ["PIXIV_REFRESH_TOKEN"])
```

| `RequestPolicy` 参数 | 默认值  | 行为                                                                                                                                                     |
| -------------------- | ------- | -------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `min_interval`       | `0`     | 同一客户端每次发起请求的最小间隔，单位为秒。登录、重试和下载共用该间隔。                                                                                 |
| `max_retries`        | `0`     | GET 请求发生连接错误、超时或收到 HTTP 429、500、502、503、504 时允许的额外尝试次数。一次调用在令牌刷新前后共用这个上限，刷新后的重发不占用该次数。       |
| `backoff`            | `1`     | 第一次重试前等待的秒数，此后每次翻倍。                                                                                                                   |
| `max_delay`          | `60`    | 单次退避的秒数上限。若 `Retry-After` 要求等待更久，直接返回错误。                                                                                        |
| `auto_refresh`       | `False` | 启用后，已登录的官方 App API 请求会在等待请求间隔后检查令牌有效期，已过期时先刷新。GET 收到非限流的 401 时允许刷新并重新请求一次。每次调用最多刷新一次。 |

自动刷新需要客户端持有刷新令牌。也可以调用
`api.set_auth(access_token, refresh_token, expires_in=3600)`，其中 `expires_in`
是剩余有效秒数，省略时不预判过期。手动调用 `set_auth()` 会将 `user_id` 重置为
`0`，成功调用 `auth()` 后才会设置已验证的用户 ID。刷新成功后从
`api.refresh_token` 读取最新值。如果新令牌在等待请求间隔时再次过期，本次调用抛出
`PixivError`，不会发送已过期的令牌。客户端只保存在内存中，持久化由调用方负责。避
免跨线程共享同步客户端。

登录和业务写入收到重定向时直接报错，避免重复提交。底层 `requests_call()` 对 POST
和 DELETE 返回原始重定向响应。SDK 不自动重试登录、写入、证书错误、响应内容校验失
败或下载中途的断流。HTTP 429 按配置重试。若其他错误状态的 JSON 明确返回
`Rate Limit`，客户端直接报告限流。自定义响应钩子抛出的 HTTP 异常会直接传给错误处
理逻辑。`timeout` 由 Requests 使用，等待间隔和重试会增加调用总耗时。

### 自动翻页与统一响应

以下示例沿用已登录的 `api`。`iter_items()` 逐条返回作品，`iter_pages()` 每次返回
一个 `ApiResponse`。传入方法名和该方法的关键字参数即可。

```python
from pixivink import ApiResponse

for novel in api.iter_items("search_novel", word="原神", lang="zh-cn", limit=40, max_pages=2):
    print(novel.id, novel.title)

for page in api.iter_pages("illust_ranking", mode="day", max_pages=2):
    print(len(page.items("illusts")), bool(page.next_url))

first = ApiResponse(api.search_novel("原神", lang="zh-cn"))
print(len(first.items("novels")), first.data.search_span_limit)
```

- `max_pages` 限制页数，`limit` 限制条数，均默认为 `None`。设为 `0` 时不请求。迭
  代器按需取下一页，保留返回顺序和重复项。没有分页链接时停止。合并分页参数后，如
  果下一页与起始页或其他已请求页面的查询相同，客户端会在再次请求前抛出
  `PixivError`。无法解析的分页链接或未知分页参数也会触发 `PixivError`。
- 仅支持中文 API 参考中标有分页字段的读取方法。可用
  `key="categorized_info.info_list"` 等路径指定集合字段。翻页固定调用原方法，并
  沿用调用方的 `req_auth` 设置。
- 直接调用业务方法时保留原来的返回类型。`ApiResponse(result)` 可将模型和字典转换
  为支持属性访问的独立数据副本，读取 `.data`、`.next_url` 和
  `.items("字段名")`。顶层列表用 `.items()`。空响应的 `.data` 为 `None`，读取不
  存在或非列表的集合会抛出 `PixivError`。

### 小说正文和插图

```python
from pixivink import parse_novel

for novel in api.iter_items("search_novel", word="雪", lang="zh-cn", limit=1):
    work = api.novel_text(novel.id)
    doc = parse_novel(work)
    print(doc.chapters, doc.pages[0][:100])
    for image in doc.images:
        print(image.page, image.kind, image.id, image.image_page, bool(image.url))
```

`parse_novel()` 也接受正文字符串。`NovelDocument.pages` 按 `[newpage]` 切分并保
留空页，`text` 用空行连接各页。`chapters` 按顺序列出页码和章名，页码从 1 开始。
注音 `rb` 和链接 `jumpuri` 转成带括号的文本。插图占位符和未知标记保留在正文中。

`NovelImage.page` 表示小说页码，`image_page` 是 `[pixivimage:作品ID-页号]` 中的
页号。`metadata` 来自阅读页中的作品插图或作者上传图片信息。列表中同一作品有多页
时，按 `作品ID-页号` 或 `id` 和 `page` 匹配。无法确定对应页时，`metadata` 和
`url` 均为 `None`。`url` 优先取 HTTPS 原图地址，缺少可用链接时为 `None`。解析过
程不访问网络，原始正文仍在 `work.text`。

### 批量下载

```python
works = api.iter_items("illust_ranking", limit=5)
urls = (work.image_urls.large for work in works)
for result in api.download_many(urls, path="previews"):
    print(result.path, result.status)
    if result.error is not None:
        print(result.error.reason)
```

`download_many()` 自动创建目录，按输入顺序串行下载，返回 `DownloadResult` 列表。
每项含 `url`、`path`、`status` 和 `error`。状态为 `saved`、`skipped` 或
`failed`。单项下载失败后继续，目录创建或输入迭代器发生错误时向调用方抛出
。`replace=True` 允许替换已有文件。同一批中不同 URL 使用相同文件名时，后者记为失
败。只传入可信的图片链接。

### asyncio 异步调用

```python
import asyncio
import os
from pixivink import AsyncAppPixivAPI, RequestPolicy

async def main():
    async with AsyncAppPixivAPI(policy=RequestPolicy(min_interval=5), timeout=15) as api:
        await api.auth(refresh_token=os.environ["PIXIV_REFRESH_TOKEN"])
        async for novel in api.iter_items("search_novel", word="雪", lang="zh-cn", limit=5):
            print(novel.id, novel.title)

asyncio.run(main())
```

业务方法、登录、设置和下载使用 `await`，两个迭代器直接使用 `async for`。每个异步
客户端用一个工作线程串行执行同步请求，等待网络和退避时事件循环可处理其他任务。取
消等待无法中断已开始的单次操作。取消分页等待后，即使当前页为空也不会请求下一页。
取消批量下载后不会再提交下一项。使用 `async with` 或 `await api.aclose()` 等待已
提交的任务结束并关闭会话。请设置合适的超时。

## 搜索与翻页

下列示例沿用上面已登录的 `api`。这里按完整标签搜索「風景」，最多读取两页
。`parse_qs()` 从 `next_url` 提取下一页参数，结果为空时停止翻页。

```python
query = {"word": "風景", "search_target": "exact_match_for_tags"}
page = api.search_illust(**query)
for work in page.illusts:
    print(work.id, work.title)

params = api.parse_qs(page.next_url, previous=query)
if params:
    second_page = api.search_illust(**params)
    for work in second_page.illusts:
        print(work.id, work.title)
```

手动翻页时，`previous` 传入上一页的调用参数。下一页链接只提供游标时，原有用户
ID、日期、收藏可见范围等条件会保留。链接不能覆盖调用方的 `req_auth`。自动分页会
自行合并这些参数。

`parse_qs()` 会保留数组参数的顺序，游标以字符串返回。日期、偏移量等单值参数收到
数组时会抛出 `PixivError`。没有下一页或链接中没有有效查询参数时，返回 `None`。作
品搜索和小说评论会为只有查询串的 `next_url` 补上接口路径。插画和小说搜索的分页链
接省略 `search_target` 时，手动和自动翻页都会沿用上一页的搜索范围，包括空字符串
和 `None`。请将返回的 `next_url` 直接传给 `parse_qs()`，单独的查询串无法区分作品
搜索和用户搜索。推荐接口可能在不同页返回同一作品，采集时可以按作品 `id` 去重。客
户端会保留 Pixiv 返回的顺序和重复项。

搜索和排行榜接受 `YYYY-MM-DD` 字符串或 Python 的 `date`、`datetime` 对象。传入带
时区的 `datetime` 时，客户端按该对象的日历日期发起查询。登录认证时间使用 UTC。

### 按作品语言筛选

用 `search_options()` 获取当前可选的语言代码，再把 `lang` 传给小说或插画搜索。省
略 `lang` 时不限定作品语言。`set_accept_language()` 控制标签译文等本地化内容，作
品语言由 `lang` 单独指定。

```python
options = api.search_options("原神")
for language in options.novel.lang.options:
    print(language.code, language.name)

page = api.search_novel("原神", lang="zh-cn", text_length_max=4999, search_target=None)
for novel in page.novels:
    print(novel.id, novel.title, novel.text_length)

params = api.parse_qs(page.next_url)
if params:
    page = api.search_novel(**params)

manga = api.search_illust("原神", content_type="manga", lang="zh-tw")
```

两类作品分别使用 `options.novel.lang.options` 和
`options.illust.lang.options`。`zh-cn` 和 `zh-tw` 分别表示简体中文和繁体中文，语
言取决于作品的标注。可用选项和排序可能随账号权限变化。

| 搜索条件      | 参数及用法                                                                                                                                                                             |
| ------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 搜索范围      | 保留默认的 `partial_match_for_tags`。传 `search_target=None` 可省略该条件，配合 `merge_plain_keyword_results=True` 合并关键词结果。`include_translated_tag_results` 控制标签译文匹配。 |
| 投稿日期      | `start_date` 和 `end_date` 接受 `date` 对象或 `YYYY-MM-DD` 字符串。空字符串和 `None` 表示不限制该端。                                                                                  |
| 收藏数        | `bookmark_num_min`、`bookmark_num_max`。选项中的 `"*"` 表示不限，客户端会省略该端。                                                                                                    |
| AI 与结果范围 | `search_ai_type=1` 排除标注为 AI 生成的作品，`0` 不应用此排除条件。`include_potential_violation_works` 控制是否包含可能干扰搜索的作品。                                                |
| 热门预览      | `sort="popular_preview"` 返回单页预览，不能指定非零 `offset`。                                                                                                                         |
| 小说类型      | `genre` 取自 `options.novel.genre.options` 中的 `id`。`is_original_only` 筛选原创，`is_replaceable_only` 筛选支持词语替换的作品。                                                      |
| 小说长度      | 从 `text_length_min/max`（字符）、`word_count_min/max`（单词）、`reading_time_min/max`（分钟）中选一组，例如 `reading_time_max=10`。                                                   |
| 插画和漫画    | `content_type`、`tool`、`ratio_pattern`（`landscape`、`portrait`、`square`），以及 `width_min`、`width_max`、`height_min`、`height_max`（像素）。                                      |

## 下载一张预览图

```python
from pathlib import Path

folder = Path("previews")
folder.mkdir(exist_ok=True)
for work in ranking.illusts[:1]:
    saved = api.download(work.image_urls.large, path=str(folder))
    print("已保存" if saved else "文件已存在", work.title)
```

`download()` 默认从 URL 路径提取文件名，忽略查询参数和片段。也可以通过 `fname`
指定文件路径。客户端先在目标目录写入临时文件，下载完成后用硬链接保存，遇到同名文
件会跳过并返回 `False`。默认模式需要文件系统支持硬链接。指定 `replace=True` 时，
客户端会以原子替换方式更新文件。

HTTP 错误、空响应、可识别的 HTML 或 JSON 错误页，以及未压缩响应与
`Content-Length` 不符时会抛出 `PixivError`。对流式 gzip 响应，即使没有
`Content-Length`，也会校验压缩流结尾和校验和。这些检查无法保证每张图片都能解码。
通过 `fname` 传入已打开的二进制流时，客户端会直接写入，调用方负责关闭流并处理失
败时的部分数据。

请尊重作者的使用许可和 Pixiv 的服务条款。

## AppPixivAPI 接口索引

[PyPI 源码包](https://pypi.org/project/pixivink/3.15.0/#files)内的中文 API 参考
`docs/api.md` 列出每个方法的参数、默认值、返回类型和可用的分页字段。当前源码有
63 个读取方法和 20 个写入方法。按 Python 方法计数，热门预览由两个搜索方法选择
，`novel_text()` 与 `webview_novel()` 共用阅读页。

### 读取

| 用途                 | 方法                                                                                                                                              |
| -------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| 搜索及提示           | `search_options()`、`search_autocomplete()`、`search_illust()`、`search_novel()`、`search_user()`                                                 |
| 热门标签             | `trending_tags_illust()`、`trending_tags_novel()`                                                                                                 |
| 插画、漫画与动图     | `illust_detail()`、`illust_related()`、`illust_series()`、`ugoira_metadata()`                                                                     |
| 插画与漫画动态       | `illust_ranking()`、`illust_new()`、`illust_recommended()`、`manga_recommended()`、`illust_follow()`、`illust_mypixiv()`、`walkthrough_illusts()` |
| 小说与阅读           | `novel_detail()`、`novel_series()`、`webview_novel()`、`novel_text()`、`novel_markers()`                                                          |
| 小说动态             | `novel_ranking()`、`novel_new()`、`novel_recommended()`、`novel_follow()`                                                                         |
| 系列追更             | `watchlist_manga()`、`watchlist_novel()`                                                                                                          |
| 作者与作品           | `user_detail()`、`user_illusts()`、`user_novels()`、`user_illust_series()`、`user_novel_series()`、`user_request_plans()`                         |
| 用户关系             | `user_related()`、`user_recommended()`、`user_following()`、`user_follower()`、`user_follow_detail()`、`user_mypixiv()`、`user_list()`（黑名单）  |
| 收藏与标签           | `user_bookmarks_illust()`、`user_bookmarks_novel()`、`user_bookmark_tags_illust()`、`user_bookmark_tags_novel()`                                  |
| 收藏状态与收藏者     | `illust_bookmark_detail()`、`novel_bookmark_detail()`、`illust_bookmark_users()`、`novel_bookmark_users()`                                        |
| 评论、回复与贴图     | `illust_comments()`、`novel_comments()`、`illust_comment_replies()`、`novel_comment_replies()`、`stamps()`                                        |
| 账号和举报选项       | `user_me_state()`、`user_profile_presets()`、`illust_report_topic_list()`                                                                         |
| 通知、资讯与特辑列表 | `notification_list()`、`notification_view_more()`、`info_latest()`、`info_list()`、`spotlight_articles()`                                         |

### 写入

这些方法会修改账号数据、发布评论或提交举报。请确认目标和参数后再调用。接口返回
HTTP 204 时，方法返回 `None`。

| 用途             | 方法                                                                                                                        |
| ---------------- | --------------------------------------------------------------------------------------------------------------------------- |
| 收藏作品         | `illust_bookmark_add()`、`illust_bookmark_delete()`、`novel_bookmark_add()`、`novel_bookmark_delete()`                      |
| 小说阅读位置     | `novel_marker_add()`、`novel_marker_delete()`                                                                               |
| 追更系列         | `watchlist_manga_add()`、`watchlist_manga_delete()`、`watchlist_novel_add()`、`watchlist_novel_delete()`                    |
| 评论、回复与举报 | `illust_comment_add()`、`illust_comment_delete()`、`novel_comment_add()`、`novel_comment_delete()`、`illust_report()`       |
| 关注、资料和设置 | `user_follow_add()`、`user_follow_delete()`、`user_profile_edit()`、`user_workspace_edit()`、`user_edit_ai_show_settings()` |

收藏时可传 `tags=["風景", "旅行"]`，每个标签单独提交。阅读位置使用小说 ID 和从 1
开始的 `page`，同一小说再次保存会更新页码。追更使用 `series_id`。回复评论时传入
`parent_comment_id`。举报的 `topic_id` 从 `illust_report_topic_list()` 获取。

### 返回值与版本兼容

`search_illust()` 等方法返回 Pydantic 模型，`illust_ranking()` 等方法返回支持属
性访问的字典。两者都可以用 `.illusts` 读取作品列表。`novel_detail()` 直接返回小
说模型，可用 `.title` 读取标题。

`illust_comments()` 和 `novel_comments()` 默认使用 v3。用 `comments` 读取当前页
、`next_url` 翻页，遇到 `has_replies` 为真时可用评论 ID 查询回复。总数从
`illust_detail()` 的 `illust.total_comments` 或 `novel_detail()` 的
`total_comments` 获取。旧参数 `include_total_comments` 对插画无效，小说显式传入
`True` 或 `False` 会使用 v1。v1 翻页时沿用链接里的 `include_total_comments`，链
接省略时沿用上一页的设置。直接解析未带该参数的独立 v1 链接时，默认按 `False` 处
理。

`user_detail()` 默认使用 v2，未公开的个人资料可能为 `None`。需要公开插画收藏总数
时，使用 `user_detail(user_id, version=1)` 读取
`profile.total_illust_bookmarks_public`。

搜索结果中的 `show_ai`、用户资料中的 `profile.background_image_url` 和作品作者的
`user.is_followed` 可能为 `None`。判断是否明确关闭某个选项时，请使用
`is False`。

## 处理请求错误

业务接口遇到 HTTP 错误、Pixiv 返回的错误对象或响应校验失败时会抛出
`PixivError`。可通过 `error.status_code` 查看 HTTP 状态码。尚未收到响应时该值为
`None`，响应内容校验失败时则可能是 `200`。HTTP 429 或 Pixiv 返回的
`error.message` 为 `Rate Limit` 时，客户端会抛出 `PixivError`，`reason` 为
`Rate Limit`，并保留实际状态码。遇到限流请暂停请求。客户端不会自动重试写操作。

提交问题时请附上 Python 和 PixivInk 版本、调用的方法及脱敏后的错误信息。异常的
`header`、`body` 和底层异常可能包含敏感信息，请勿直接分享。

## 示例与开发

- `demo.py` 演示作品、作者、排行和小说查询。写入收藏的示例默认关闭。
- `example_tag_translations.py` 演示如何指定标签译文的语言。
- `download_illusts.py` 演示如何指定下载目录、文件名或文件对象。
- `notebooks/` 包含使用 SQLite 保存作品信息和读取记录下载图片的示例。请先用
  `pixivCrawler.ipynb` 采集数据，再在同一目录运行 `pixivDownloader.ipynb`。排行
  榜的 `total` 限制不同作品的数量。采集示例会按作品 ID 合并记录并替换 `illusts`
  表，请使用独立的示例数据库。

Notebook 依赖 NumPy、pandas、SQLAlchemy 和 tqdm。安装这些依赖后，可以在项目根目
录运行 `python tests/check_notebooks/check.py`，用临时数据库离线检查翻页、去重和
写入失败时的回滚。

在项目根目录使用 Poetry 安装依赖、运行测试并构建发行包。单元测试使用模拟响应，无
需 Pixiv 账号。

```sh
poetry install --with test
poetry run pytest
poetry build
```

## 项目来源与许可

PixivInk 由 [eezd](https://git.134333.xyz/eezd) 维护，基于 upbit 和其他贡献者开
发的 [PixivPy3](https://github.com/upbit/pixivpy) 继续开发。感谢上游作者与贡献者
。本项目与 Pixiv 官方无隶属关系。

App API 的路径与参数参考了
[Pixiv-Shaft 的 API.kt](https://github.com/CeuiLiSA/Pixiv-Shaft/blob/76761dbe0516cdcf060cf131ea9e5397f78a26f6/app/src/main/java/ceui/pixiv/api/API.kt)。
该范围不含 Shaft 自有服务、Fanbox 或网页端接口。

项目沿用 [The Unlicense](https://unlicense.org/)，完整许可文本见仓库中的
`LICENSE`。
