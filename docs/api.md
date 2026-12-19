# PixivInk 3.15.0 中文 API 参考

[返回使用指南](../README.md) · [搜索和标签](#搜索和标签) ·
[小说和阅读](#小说和阅读) · [用户和关系](#用户和关系) · [写入操作](#写入操作)

## 调用约定

`AppPixivAPI` 和 `AsyncAppPixivAPI` 提供相同的 63 个读取方法与 20 个写入方法。下
列签名省略客户端实例，星号后的参数必须使用关键字。异步客户端调用业务方法时加
`await`。

- **登录**　`api.auth(refresh_token=...)` 使用调用方提供的令牌登录
  。`api.set_auth(access_token, refresh_token=None, *, expires_in=None)` 在内存
  中设置已有令牌，过期时长以秒为单位。手动设置令牌会将 `user_id` 清零，登录成功
  后可读取已验证的用户 ID。`req_auth=False` 跳过 SDK 的登录检查和令牌附加，服务
  端仍可能要求登录。
- **参数**　作品和用户 ID 一般接受整数或数字字符串。`filter` 选择服务端的客户端
  筛选方式。`restrict` 常用 `public` 或 `private`，具体权限取决于账号。日期传
  `YYYY-MM-DD` 字符串、`date` 或 `datetime`。`api.set_accept_language("zh-cn")`
  设置译文偏好，作品语言请用 `lang`。
- **返回结果**　表中的 JSON 表示原始结构，字典支持属性访问。其他返回类型来自
  `pixivink.models`。用 `ApiResponse(result).data` 可统一读取不同类型的结果。请
  求失败或返回格式错误抛出 `PixivError`，本地不合法的选项可能抛出 `ValueError`。
- **自动分页**　列出分页字段的方法可用
  `api.iter_items("方法名", limit=条数, max_pages=页数, **查询参数)`。每页的列表
  从标注的字段读取，可用 `key` 指定其他字段
  。`api.iter_pages("方法名", max_pages=页数, **查询参数)` 逐页返回
  `ApiResponse`。仅传关键字参数，异步客户端用 `async for`。手动翻页时用
  `api.parse_qs(result.next_url, previous=params)` 合并上一页的调用参数，避免链
  接只包含游标时丢失筛选条件。`previous` 可省略，链接中的 `req_auth` 始终忽略。
  没有下一页时返回 `None`。
- **下载和正文**　`api.download(url, path=".", replace=False)` 返回是否保存成功
  ，`api.download_many(urls, path=".", replace=False)` 返回每个文件的状态
  。`parse_novel(text_or_model)` 在本地解析小说。详见
  [README 示例](../README.md)。

## 搜索和标签

`search_target` 常用 `partial_match_for_tags`、`exact_match_for_tags` 或
`title_and_caption`。传 `None` 省略此条件。`sort` 支持 `date_desc`、`date_asc`，
热门排序受账号权限限制。作品搜索的 `popular_preview` 仅提供单页预览。`lang` 可用
`zh-cn` 或 `zh-tw` 等作品语言代码，优先参考 `search_options()` 返回的选项。

收藏上下限支持 `"*"` 表示不限。`search_ai_type=1` 排除标注为 AI 的作品。小说长度
可选一组上下限，`text_length` 按字符、`word_count` 按单词、`reading_time` 按分钟
。插画宽高以像素为单位，纵横比 `ratio_pattern` 可选 `landscape`、`portrait` 或
`square`。

**`search_options(word, search_target='partial_match_for_tags', merge_plain_keyword_results=True, include_translated_tag_results=True, search_ai_type=0, req_auth=True)`**

按关键词查询可用筛选项。作品语言在 `novel.lang.options` 和
`illust.lang.options`，小说分类在 `novel.genre.options`。返回 `JSON`。

**`search_autocomplete(word, merge_plain_keyword_results=True, req_auth=True)`**

输入部分关键词，获取搜索建议。`merge_plain_keyword_results` 控制是否合并普通关键
词结果。返回 `JSON`。

**`search_illust(word, search_target='partial_match_for_tags', sort='date_desc', duration=None, start_date=None, end_date=None, filter='for_ios', search_ai_type=None, offset=None, req_auth=True, *, lang=None, bookmark_num_min=None, bookmark_num_max=None, include_potential_violation_works=None, merge_plain_keyword_results=None, include_translated_tag_results=None, tool=None, ratio_pattern=None, content_type=None, width_min=None, width_max=None, height_min=None, height_max=None)`**

搜索插画或漫画。通过 `content_type`、`tool`、`ratio_pattern`、宽高上下限和
`lang` 筛选作品。返回 `SearchIllustrations`。分页字段为 `illusts`。

**`search_novel(word, search_target='partial_match_for_tags', sort='date_desc', merge_plain_keyword_results='true', include_translated_tag_results='true', start_date=None, end_date=None, filter=None, search_ai_type=None, offset=None, req_auth=True, *, lang=None, bookmark_num_min=None, bookmark_num_max=None, include_potential_violation_works=None, genre=None, is_original_only=None, is_replaceable_only=None, text_length_min=None, text_length_max=None, word_count_min=None, word_count_max=None, reading_time_min=None, reading_time_max=None)`**

搜索小说。`genre` 用分类 ID，可按原创、可替换文字、正文长度或阅读时间筛选。返回
`SearchNovel`。分页字段为 `novels`。

**`search_user(word, sort='date_desc', duration=None, filter='for_ios', offset=None, req_auth=True)`**

按关键词搜索用户。`duration` 可选 `within_last_day`、`within_last_week` 或
`within_last_month`。返回 `JSON`。分页字段为 `user_previews`。

**`trending_tags_illust(filter='for_ios', req_auth=True, *, include_translated_tag_results=None)`**

获取插画热门标签。需要标签译文时可开启 `include_translated_tag_results`。返回
`JSON`。

**`trending_tags_novel(filter='for_ios', req_auth=True, *, include_translated_tag_results=None)`**

获取小说热门标签，`include_translated_tag_results` 控制是否包含标签译文。返回
`JSON`。

## 插画、漫画和动图

**`illust_detail(illust_id, req_auth=True, *, filter=None)`**

根据作品 ID 获取详情。作品对象位于 `illust`，原图地址见 `meta_single_page` 或
`meta_pages`。返回 `JSON`。

**`illust_related(illust_id, filter='for_ios', seed_illust_ids=None, offset=None, viewed=None, req_auth=True)`**

获取关联作品。`seed_illust_ids` 可传单个 ID 或 ID 列表，`viewed` 表示已浏览的作
品。返回 `JSON`。分页字段为 `illusts`。

**`illust_series(illust_series_id, last_order=None, req_auth=True, *, offset=None)`**

按插画系列 ID 获取系列详情和作品。翻页时使用 `next_url` 中的 `offset`，旧调用仍
可传入 `last_order`。返回 `JSON`。分页字段为 `illusts`。

**`ugoira_metadata(illust_id, req_auth=True)`**

获取动图元数据，包括压缩包链接及各帧时间。客户端不自动生成动画。返回 `JSON`。

**`illust_ranking(mode='day', filter='for_ios', date=None, offset=None, req_auth=True)`**

查询插画排行榜，常用 `mode` 为 `day`、`week`、`month` 或 `day_manga`。`date` 选
择榜单日期。返回 `JSON`。分页字段为 `illusts`。

**`illust_new(content_type='illust', filter='for_ios', max_illust_id=None, req_auth=True)`**

获取最新作品，`content_type` 可选 `illust` 或 `manga`。使用 `max_illust_id` 继续
读取。返回 `JSON`。分页字段为 `illusts`。

**`illust_recommended(content_type='illust', include_ranking_label=True, filter='for_ios', max_bookmark_id_for_recommend=None, min_bookmark_id_for_recent_illust=None, offset=None, include_ranking_illusts=None, bookmark_illust_ids=None, include_privacy_policy=None, viewed=None, req_auth=True)`**

获取推荐作品。`include_ranking_illusts` 控制是否包含排行作品，`viewed` 记录已浏
览作品。`bookmark_illust_ids` 仅用于未登录请求。返回 `JSON`。分页字段为
`illusts`。

**`manga_recommended(include_ranking_illusts=True, include_privacy_policy=True, filter='for_ios', offset=None, viewed=None, req_auth=True)`**

获取漫画推荐。可指定是否包含排行作品、隐私说明及已浏览作品 ID。返回 `JSON`。分页
字段为 `illusts`。

**`illust_follow(restrict='public', offset=None, req_auth=True)`**

查看已关注用户的新作，`restrict` 指定关注范围。返回 `JSON`。分页字段为
`illusts`。

**`illust_mypixiv(offset=None, req_auth=True)`**

查看好 P 友的作品动态。返回 `JSON`。分页字段为 `illusts`。

**`walkthrough_illusts(req_auth=True)`**

获取引导页的示例作品。返回 `JSON`。

## 小说和阅读

**`novel_detail(novel_id, req_auth=True)`**

获取小说详情，直接读取 `title`、`user`、`total_comments` 等字段。返回
`NovelInfo`。

**`novel_series(series_id, filter='for_ios', last_order=None, req_auth=True)`**

根据系列 ID 读取系列信息和小说，`last_order` 为上一页的顺序游标。返回 `JSON`。分
页字段为 `novels`。

**`webview_novel(novel_id, raw=False, req_auth=True)`**

获取阅读页。默认返回正文和元数据模型，`raw=True` 返回原始 HTML 字符串。返回
`WebviewNovel | str`。

**`novel_text(novel_id, req_auth=True)`**

获取含 `text` 和兼容字段 `novel_text` 的阅读页模型。传给 `parse_novel()` 可解析
章节和插图。返回 `WebviewNovel`。

**`novel_markers(offset=None, req_auth=True)`**

获取当前账号保存的小说阅读位置。返回 `JSON`。分页字段为 `marked_novels`。

**`novel_ranking(mode='day', filter='for_ios', date=None, offset=None, req_auth=True)`**

查询小说排行榜，`mode` 选择榜单，`date` 选择日期。返回 `JSON`。分页字段为
`novels`。

**`novel_new(filter='for_ios', max_novel_id=None, req_auth=True)`**

查询最新小说，`max_novel_id` 是翻页用的作品 ID 上界。返回 `JSON`。分页字段为
`novels`。

**`novel_recommended(include_ranking_label=True, filter='for_ios', offset=None, include_ranking_novels=None, already_recommended=None, max_bookmark_id_for_recommend=None, include_privacy_policy=None, req_auth=True)`**

获取小说推荐。可在 `already_recommended` 中传入已推荐的 ID 列表。返回 `JSON`。分
页字段为 `novels`。

**`novel_follow(restrict='public', offset=None, req_auth=True)`**

查看已关注用户发布的小说，`restrict` 指定关注范围。返回 `JSON`。分页字段为
`novels`。

**`watchlist_manga(offset=None, req_auth=True)`**

获取已追更的漫画系列。返回 `JSON`。分页字段为 `series`。

**`watchlist_novel(offset=None, req_auth=True)`**

获取已追更的小说系列。返回 `JSON`。分页字段为 `series`。

## 用户和关系

**`user_detail(user_id, filter='for_ios', req_auth=True, *, version=2)`**

查询用户、个人资料、公开设置和工作环境。默认 v2，读取公开插画收藏总数时请使用
`version=1`。返回 `UserInfoDetailed`。

**`user_illusts(user_id, type='illust', filter='for_ios', offset=None, req_auth=True)`**

列出作者发布的作品，`type` 可选 `illust` 或 `manga`。返回 `UserIllustrations`。
分页字段为 `illusts`。

**`user_novels(user_id, filter='for_ios', offset=None, req_auth=True)`**

列出作者发布的小说。返回 `UserNovels`。分页字段为 `novels`。

**`user_illust_series(user_id, offset=None, req_auth=True)`**

列出作者创建的插画和漫画系列。返回 `JSON`。分页字段为 `illust_series_details`。

**`user_novel_series(user_id, offset=None, req_auth=True)`**

列出作者创建的小说系列。返回 `JSON`。分页字段为 `novel_series_details`。

**`user_request_plans(user_id, req_auth=True)`**

查询作者提供的约稿方案。返回 `JSON`。

**`user_related(seed_user_id, filter='for_ios', offset=None, req_auth=True)`**

根据 `seed_user_id` 查询相似用户。返回 `JSON`。分页字段为 `user_previews`。

**`user_recommended(filter='for_ios', offset=None, req_auth=True)`**

查询推荐关注的用户。返回 `JSON`。分页字段为 `user_previews`。

**`user_following(user_id, restrict='public', offset=None, req_auth=True, *, filter='for_android')`**

查询指定用户关注的账号。非公开关注受账号权限限制。返回 `UserFollowing`。分页字段
为 `user_previews`。

**`user_follower(user_id, filter='for_ios', offset=None, req_auth=True)`**

查询指定用户的关注者。返回 `JSON`。分页字段为 `user_previews`。

**`user_follow_detail(user_id, req_auth=True)`**

查看当前账号与指定用户的关注关系。返回 `JSON`。

**`user_mypixiv(user_id, offset=None, req_auth=True, *, filter='for_android')`**

查询指定用户的好 P 友。返回 `JSON`。分页字段为 `user_previews`。

**`user_list(user_id, filter='for_ios', offset=None, req_auth=True)`**

查询屏蔽列表。请仅在当前账号可访问的范围内使用。返回 `JSON`。分页字段为
`users`。

**`user_me_state(req_auth=True)`**

查询当前登录账号的状态。返回 `JSON`。

**`user_profile_presets(req_auth=True)`**

获取编辑个人资料时可用的预设选项。返回 `JSON`。

## 收藏和标签

**`user_bookmarks_illust(user_id, restrict='public', filter='for_ios', max_bookmark_id=None, tag=None, req_auth=True)`**

查询用户收藏的插画。`tag` 是收藏标签，`max_bookmark_id` 是收藏记录游标。返回
`UserBookmarksIllustrations`。分页字段为 `illusts`。

**`user_bookmarks_novel(user_id, restrict='public', filter='for_ios', max_bookmark_id=None, tag=None, req_auth=True)`**

查询用户收藏的小说，支持按收藏标签和公开范围筛选。返回 `UserBookmarksNovel`。分
页字段为 `novels`。

**`user_bookmark_tags_illust(user_id, restrict='public', offset=None, req_auth=True)`**

获取用户的插画收藏标签。返回 `JSON`。分页字段为 `bookmark_tags`。

**`user_bookmark_tags_novel(user_id, restrict='public', offset=None, req_auth=True)`**

获取用户的小说收藏标签。返回 `JSON`。分页字段为 `bookmark_tags`。

**`illust_bookmark_detail(illust_id, req_auth=True)`**

查询当前账号对指定插画的收藏状态和标签。返回 `JSON`。

**`novel_bookmark_detail(novel_id, req_auth=True)`**

查询当前账号对指定小说的收藏状态和标签。返回 `JSON`。

**`illust_bookmark_users(illust_id, filter='for_android', offset=None, req_auth=True)`**

查询公开收藏了该插画的用户。返回 `JSON`。分页字段为 `users`。

**`novel_bookmark_users(novel_id, filter='for_android', offset=None, req_auth=True)`**

查询公开收藏了该小说的用户。返回 `JSON`。分页字段为 `users`。

## 评论和举报选项

**`illust_comments(illust_id, offset=None, include_total_comments=None, req_auth=True)`**

查询插画评论。使用 v3，兼容参数 `include_total_comments` 会被忽略。总数从作品详
情获取。返回 `JSON`。分页字段为 `comments`。

**`novel_comments(novel_id, offset=None, include_total_comments=None, req_auth=True)`**

查询小说评论。省略总数开关使用 v3，显式传 `True` 或 `False` 使用 v1。返回
`NovelComments`。分页字段为 `comments`。

**`illust_comment_replies(comment_id, offset=None, req_auth=True)`**

按父评论 ID 查询插画评论的回复。返回 `JSON`。分页字段为 `comments`。

**`novel_comment_replies(comment_id, offset=None, req_auth=True)`**

按父评论 ID 查询小说评论的回复。返回 `JSON`。分页字段为 `comments`。

**`stamps(req_auth=True)`**

查询评论可用的表情贴图。返回 `JSON`。

**`illust_report_topic_list(req_auth=True)`**

获取可用于插画举报的主题列表。返回 `JSON`。

## 通知和资讯

**`notification_list(offset=None, req_auth=True)`**

查询当前账号的通知。返回 `JSON`。分页字段为 `notifications`。

**`notification_view_more(notification_id, offset=None, req_auth=True)`**

通过分组通知的 `notification_id` 展开该组中的通知。返回 `JSON`。分页字段为
`notifications`。

**`info_latest(req_auth=True)`**

获取按分类组织的最新资讯，分类集合位于 `categorized_infos`。返回 `JSON`。

**`info_list(cid, offset=None, req_auth=True)`**

用分类 ID `cid` 查询该分类的资讯列表。返回 `JSON`。分页字段为
`categorized_info.info_list`。

**`spotlight_articles(category='all', filter='for_ios', offset=None, req_auth=True)`**

查询特辑文章列表，`category` 默认包含所有分类。返回 `JSON`。分页字段为
`spotlight_articles`。

## 写入操作

以下方法会修改账号数据、发表评论或提交举报。请先核对参数。SDK 不会自动重发写入请
求。若返回 HTTP 204，Python 结果为 `None`，其他正常响应保留 JSON 结构。

### 写入收藏、阅读位置和追更

**`illust_bookmark_add(illust_id, restrict='public', tags=None, req_auth=True)`**

收藏插画。`tags` 传字符串列表，`restrict` 指定公开范围。

**`illust_bookmark_delete(illust_id, req_auth=True)`**

按插画 ID 移除收藏。

**`novel_bookmark_add(novel_id, restrict='public', tags=None, req_auth=True)`**

收藏小说。支持标签列表和公开范围。

**`novel_bookmark_delete(novel_id, req_auth=True)`**

按小说 ID 移除收藏。

**`novel_marker_add(novel_id, page, req_auth=True)`**

保存或更新阅读位置。`page` 必须是从 1 开始的正整数，不接受布尔值或浮点数。

**`novel_marker_delete(novel_id, req_auth=True)`**

清除指定小说的阅读位置。

**`watchlist_manga_add(series_id, req_auth=True)`**

将漫画系列加入追更列表，传系列 ID。

**`watchlist_manga_delete(series_id, req_auth=True)`**

取消追更指定漫画系列。

**`watchlist_novel_add(series_id, req_auth=True)`**

将小说系列加入追更列表，传系列 ID。

**`watchlist_novel_delete(series_id, req_auth=True)`**

取消追更指定小说系列。

### 写入评论和举报

**`illust_comment_add(illust_id, comment, parent_comment_id=None, stamp_id=None, req_auth=True)`**

发表插画评论。回复时提供 `parent_comment_id`，贴图来自 `stamps()`。

**`novel_comment_add(novel_id, comment, parent_comment_id=None, stamp_id=None, req_auth=True)`**

发表小说评论。可指定父评论 ID 和贴图 ID。

**`illust_comment_delete(comment_id, req_auth=True)`**

按评论 ID 删除有权限移除的插画评论。

**`novel_comment_delete(comment_id, req_auth=True)`**

按评论 ID 删除有权限移除的小说评论。

**`illust_report(illust_id, topic_id, description, req_auth=True)`**

提交插画举报。`topic_id` 来自举报主题列表，`description` 填写具体原因。

### 写入关注和个人设置

**`user_follow_add(user_id, restrict='public', req_auth=True)`**

关注用户。`restrict` 控制关注关系是否公开。

**`user_follow_delete(user_id, req_auth=True)`**

取消关注指定用户。

**`user_profile_edit(fields, profile_image=None, req_auth=True)`**

通过 multipart 提交字符串字典。支持
`user_name`、`gender`、`address`、`country`、`job`、`webpage`、`twitter`、`comment`
和 `birthday`。头像参数为文件名、二进制内容、MIME 类型组成的三元组，可仅更新头像
。

**`user_workspace_edit(fields, req_auth=True)`**

提交非空字符串字典。可用键为
`pc`、`monitor`、`tool`、`scanner`、`tablet`、`mouse`、`printer`、`desktop`、`music`、`desk`、`chair`、`comment`。
空字符串会清空对应字段。

**`user_edit_ai_show_settings(setting, req_auth=True)`**

设置账号是否显示 AI 作品，`setting` 可用布尔值。该设置会影响账号，单次搜索请用
`search_ai_type`。
