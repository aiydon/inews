# Digest Candidate Pool API

本文件记录 `inews` 面向次日 AI 日报选题的只读候选接口、日期可信度规则、兼容性、离线测试和回滚方式。实现基线为 `d51a4ca` 之后的当前工作区版本。所有接口只读，不调用付费模型。

> 第二轮（基线 `d906001`）新增独立来源、跨状态冲突、更新日志身份、主体/出版机构/供应商集中度、核心/边缘相关性、轻量列表、快照版本和 8 个试采验证来源。最新的字段、统计口径、快照对照、下游示例和回滚说明以 [ROUND2_DELIVERY.md](ROUND2_DELIVERY.md) 为准；本文件中 `d906001` 前的数字为历史基线。

## 接口

### 完整候选池

```http
GET /api/digest/candidates?date=2026-12-16&topic=AI&status=verified,mostly&sort=diverse&limit=50&offset=0
```

参数：

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `date` | 北京时间昨天 | `YYYY-MM-DD`，按 `Asia/Shanghai` 自然日切分，左闭右开 |
| `topic` | 全部领域 | `AI`、`财经`、`科技`、`政治`、`社会`、`文化` 等，由 `_domain_for` 规则判断 |
| `status` | `verified,mostly` | 逗号分隔的核实状态；`all` 表示所有故事状态；默认不混入 `disputed`、`unverified`、热榜 |
| `sort` | `importance` | `importance` 或 `diverse` |
| `limit` | `50` | 1 到 200 |
| `offset` | `0` | 分页偏移 |
| `mode` | `published` | `published` 或 `date_review` |

响应顶层字段：

```json
{
  "date": "2026-12-16",
  "timezone": "Asia/Shanghai",
  "mode": "published",
  "window": {
    "start": "2026-12-15T16:00:00+00:00",
    "end": "2026-12-16T16:00:00+00:00",
    "start_local": "2026-12-16T00:00:00+08:00",
    "end_local": "2026-12-17T00:00:00+08:00",
    "date_basis": "reliable_published_at"
  },
  "generated_at": "2026-12-16T18:00:00+00:00",
  "topic": "AI",
  "status": ["verified", "mostly"],
  "sort": "diverse",
  "total": 91,
  "total_before_pagination": 91,
  "limit": 50,
  "offset": 0,
  "count": 50,
  "has_more": true,
  "items": [],
  "stats": {}
}
```

每条事件保留稳定事件 ID、标题、摘要、类别、领域、核实状态、可信度、重要度、发布时间、日期依据、原文链接、来源聚合、支持证据 claims、媒体摘要、详情入口、关联 ID 和来源条目。完整媒体通过 `GET /api/stories/{id}` 或旧 `/api/digest` 按需读取。

事件字段样例：

```json
{
  "id": 4044,
  "title": "德国电信将实时翻译直接集成进手机通话",
  "summary": "...",
  "category": "产品应用",
  "topic": "AI",
  "status": "verified",
  "confidence": 77,
  "importance": 67.0,
  "published_at": "2026-12-16T00:00:00+00:00",
  "published_date": "2026-12-16",
  "date_status": "reliable",
  "date_source": "article_metadata",
  "date_reliable": true,
  "date_basis": {
    "reliable_item_count": 1,
    "suspect_item_count": 0,
    "first_seen": "2026-12-16T10:19:14+00:00",
    "first_seen_date": "2026-12-16"
  },
  "published_at_basis": {
    "event_published_at": "2026-12-16T00:00:00+00:00",
    "event_date_status": "reliable"
  },
  "url": "/story/4044",
  "primary_url": "https://openai.com/...",
  "source_names": ["OpenAI News"],
  "source_count": 1,
  "item_ids": [4563, 4996, 4997],
  "related_ids": [],
  "merged_story_ids": [],
  "source_items": [],
  "claims": [],
  "media_count": 4,
  "video_count": 0,
  "cover_url": "/media/0b/0b48...png",
  "cover_kind": "image"
}
```

### 日期待查列表

```http
GET /api/digest/candidates?date=2026-12-14&topic=AI&mode=date_review&limit=50&offset=0
```

等价于 `GET /api/digest/candidates?...&mode=date_review`。按 `first_seen` 的北京时间自然日分组，只返回没有可信发布日期的事件。`date_status` 为 `missing`、`updated_only` 或 `fallback`，原始 `published_at` 和 `fetched_at` 保留在 `source_items` 中，不会冒充发布时间。

### 排序与去重

- `importance`：按重要度降序，同一重要度按稳定事件 ID 升序。
- `diverse`：在完整过滤结果上对同一机构或产品已入选数量施加惩罚，再按重要度与稳定 ID 决定顺序。所有候选最终都会返回，不会因为去重或多样性而丢弃独立事件。
- 同一公告跨站重复：候选查询按规范化标题和指纹合并事件，主事件保留稳定 ID，从事件 ID、原文条目 ID 和来源名称合并到主事件，重复事件 ID 写入 `related_ids` 和 `merged_story_ids`。
- 同一厂商不同版本：标题不同或产品版本不同，不按机构合并，只在 `diverse` 排序中适度降权。
- 热榜不混入默认事件列表，只在 `stats.hot_items_window` 和 `stats.hot_topic_count` 单独计数。

## 分阶段统计与口径

`stats.filter_order` 固定为：

1. 日期窗口：`published` 模式按可信发布时间 `[start, end)`；`date_review` 模式按首次发现时间 `[start, end)`。
2. 领域：在完整日期窗口上先判断 `_domain_for`，不做全局 `LIMIT 400` 预截断。
3. 去重：规范化标题或指纹相同的事件合并，保留 `related_ids` 和 `item_ids`。
4. 状态：先统计全部状态，再按请求的状态过滤。
5. 排序：在完整过滤集合上排序，稳定 ID 打破同分。
6. 分页：排序后再切 `offset` 和 `limit`。

字段含义：

| 字段 | 单位与含义 |
| --- | --- |
| `raw_items_window` | 日期窗口内的原文条目数 |
| `raw_items_topic_pool` | 命中目标领域的事件关联的原文条目数 |
| `events_before_dedupe` / `dedupe_before` | 目标领域过滤后、事件去重前的事件数 |
| `events_after_dedupe` / `dedupe_after` | 事件去重后的事件数 |
| `status_counts_pool` | 去重后全部核实状态的计数 |
| `status_counts_filtered` | 应用状态过滤后的核实状态计数 |
| `events_after_status_filter` | 状态过滤后的分页前总数 |
| `date_review` | 同一北京日期与领域下日期待查事件总数、按状态计数，按 `first_seen` 分日 |
| `hot_items_window` / `hot_topic_count` | 日期窗口内热榜原始条目数、目标领域热榜条目数，单独计算 |
| `top12_max_org` / `top12_max_org_share` | 完整排序结果前 12 条中最大单一机构出现次数及占比 |
| `query_ms` | 服务端本次查询耗时，不包括网络传输 |

## 日期可信度

新增字段：

- `items.published_at`：仅保存可追溯发布时间；缺失时为空，不再写入抓取时间。
- `items.fetched_at`：首次采集时间。
- `items.source_updated_at`：来源显式更新时间，仅当来源只提供更新时间时使用。
- `items.date_status`：`reliable`、`updated_only`、`missing`、`fallback`。
- `items.date_source`：`feed_published`、`article_metadata`、`html_context`、`feed_updated_only`、`feed_missing` 等。

事件可信日期取所有来源中最早的可信发布日期；如果存在回退日期，不会被用来覆盖或提前可信日期。旧数据中没有显式 `date_status` 且 `published_at = fetched_at` 的行按待查处理，不篡改原始记录。

## 历史回填预览与回滚

```bash
make date-preview
# 只读预览，输出受影响条目、故事、来源和首次发现日期

uv run python -m server.date_audit apply
# 仅示例：将登记待查元数据；写入 date_backfill_audit

uv run python -m server.date_audit rollback --run <run_id>
# 恢复 date_status 和 date_source 旧值，审计记录标记 rolled_back_at
```

当前生产快照只运行了只读预览，识别 8 条 Kimi 博客旧记录（故事 503 至 510），没有批量修改数据库。Kimi 页面只有 `dateModified` 2026-10-24 元数据，没有可信 `datePublished`，因此保留原始记录并进入日期待查列表。重复执行预览不会反复改期，回填命令以审计行和 `rolled_back_at` 保证可回滚。

## 迁移与兼容性

- 迁移是只增不改：新增 `items.date_status`、`items.date_source`、`items.source_updated_at`、`story_merges`、`date_backfill_audit`。
- `db.init_db()` 可重复执行；已有 `stories.id`、事件 URL、`/api/feed`、`/api/digest` 默认字段和媒体地址保持不变。
- 新候选接口省略 `date` 时默认北京时间昨天；`/api/digest` 默认日期仍按北京时间当天。精简简报不再按条数截断，主题内按 `rank_score`（重要度、来源权重、来源多样性、GitHub/Hugging Face 优先位）排序。
- 回滚软件可用 git 回退；新增数据库列可保留不影响旧查询，若需清理先备份并使用可逆审计记录。
- 没有新增付费模型预算；候选、日期统计、去重和排序全部复用 SQLite 现有数据。新增 Anthropic 文字公告源只走公开页面解析，不改变核查预算上限。

## 离线测试

```bash
uv run pytest -q
make check
uv run ruff check server
```

离线覆盖：

- 其他领域占据全局前 400 名后，73 条 AI 事件按 50 条分页返回 50、23、0；按 10 条分页拼接 ID 顺序一致；精简简报不截断事件并按权重排序。
- 北京时间日边界、跨年默认昨天、延迟入库、缺失发布日期、仅更新时间、可靠日期与回退日期冲突。
- 跨源重复合并与关联 ID、同厂商独立事件、同分稳定排序、无媒体、空结果、核实状态隔离、热榜独立计数。
- `store_item` 不伪造抓取时间，已有无日期链接后续可以补全可信日期；feed 只有更新时间不会被当作发布日期。
- 日期回填预览、应用、回滚和重复运行幂等。

## 信源审计与核查队列

- 当前信源共 84 个，最近一次只读检查全部为 `ok`。
- `qwen_blog` 原先记录 ConnectTimeout；重试后公开 RSS 返回 200，最新条目日期为 2026-12-09，7 天窗口内 0 条新内容，属于正常低频而不是解析失效。采集层 RSS 瞬时错误重试从 2 次提升到 3 次，并保留超时/连接错误分类。
- 新增 `Anthropic Newsroom`：`https://www.anthropic.com/news` 可公开访问，首页文章链接通过文章页 `article:published_time` 提取日期；排除 announcements/features/security/policy 分类导航链接。首次抓取解析 12 条、入库 11 条（1 条为已有 URL），日期均为可信日期。未新增无法验证日期或内容的 Zhipu/Meta/Mistral 页面。
- 现有国内厂商一手源 Kimi、MiniMax、DeepSeek Change Log、Qwen 继续保留；DeepSeek 更新日志与 GitHub Changelog 等产品更新源继续采集。厂商自述只能证明其公开表述，仓库热度和单篇论文仍不会自动升级为 verified。
- `choose_stories` 原先先按 `updated_at` 30 小时和 `heat DESC LIMIT 120` 预截断，再过滤来源条件，导致高热度无资格单源条目占满窗口、返回 0 条可选候选。改为在 SQL 中先过滤 7 天内、具备多源或规定一手源条件的候选，再按未核实优先和热度排序；当前可返回 20 条候选，能把 12 月 12 日至 15 日的积压多源事件纳入核查。核查单轮上限和 LLM 预算未增加。

## 分页与兼容性示例

固定快照下，`date=2026-12-16&topic=AI&status=verified,mostly&sort=diverse` 当前共 91 条：

```text
GET /api/digest/candidates?...&limit=50&offset=0   -> count=50, total=91, has_more=true
GET /api/digest/candidates?...&limit=50&offset=50  -> count=41, total=91, has_more=false
GET /api/digest/candidates?...&limit=50&offset=100 -> count=0, total=91, has_more=false
```

离线测试中的 400 条其他领域前置加 73 条 AI 事件场景则按 50 条返回 50、23、0，按 10 条拼接的 ID 顺序与前者一致。`GET /api/digest` 不再按主题或总量截断，主题内按 `rank_score` 排序；日期过滤只接受可信发布日期，不再把抓取回退时间当成发布日。

## 真实快照结果与限制

以下是 2026-12-16 18:35 UTC 左右在当前本地 SQLite 快照上的只读测量。它不是在 2026-12-17 凌晨原观察时刻的同一数据库快照；当前快照在改动前运行旧接口得到的前哨数字与题目参考表一致，但无法追溯当时之后发生的新采集和核实。

| 日期 | 改动前信息流 AI | 其中 verified | 改动前 AI 简报 | 完整候选数 | verified | 日期待查 | 去重前 | 去重后 | diverse 前12最大机构占比 | 查询耗时 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 12-10 | 6 | 1 | 6 | 6 | 1 | 0 | 71 | 71 | 0.333 | 46.8 |
| 12-11 | 13 | 6 | 12 | 13 | 6 | 0 | 145 | 145 | 0.250 | 60.4 |
| 12-12 | 8 | 1 | 8 | 8 | 1 | 0 | 84 | 84 | 0.250 | 43.3 |
| 12-13 | 8 | 3 | 8 | 8 | 3 | 0 | 84 | 84 | 0.375 | 45.9 |
| 12-14 | 30 | 22 | 12 | 22 | 14 | 8 | 208 | 207 | 0.167 | 78.6 |
| 12-15 | 66 | 42 | 12 | 66 | 42 | 0 | 463 | 460 | 0.250 | 191.7 |
| 12-16 | 91 | 68 | 12 | 91 | 68 | 0 | 504 | 504 | 0.083 | 239.5 |

代表事件去留：

- 933、941（12-14）、932、2464（12-15）、2791、3719（12-16）都是可靠日期且状态 verified，旧简报因每领域 12 条上限未展示，完整候选接口全部返回。
- 503 至 510（Kimi 博客）原发布时间与抓取时间完全相同，页面无 datePublished，只提取到 dateModified 2026-10-24；改为 `date_status=fallback`，不进入 12-14 默认主候选，按 first_seen 出现在 12-14 日期待查列表。
- 12-14 去重合并 1 条，12-15 合并 3 条，12-16 合并 0 条；去重只在候选层合并并保留关联 ID，不删除原事件记录。

未解决事项：

- 参考任务的 2026-12-17 凌晨原始只读快照无法在当前时刻精确复现；上表是当前快照同口径对比，合成测试与真实结果分开列出。
- 日期待查中的 Kimi 旧条目没有可靠原文发布时间，保持原记录与原 URL，等待人工或后续页面元数据补全。
- `choose_stories` 的积压和单轮核查上限仍受现有 LLM 预算控制；已修复预筛选顺序，但不会把未核实单源新闻升级为已核实。
- 部分外部站点（如 Meta AI、Mistral）网络不稳定；没有为凑信源数量添加无法验证日期或内容地址的来源。
