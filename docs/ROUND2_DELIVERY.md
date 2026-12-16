# inews 第二轮交付：独立信源、日期一致性与选题覆盖

基线提交：`d906001`  
数据库只读快照时间：`2026-12-16T18:58:13Z`（北京时间 2026-12-17 02:58）  
快照备份：`/tmp/inews-round2-before.db`（用于本轮前后对照，不用于提交）

本文件区分设计/实现、离线验证和部署状态。生产历史日期待查记录没有执行批量改写。

## 部署状态

- 实现提交：`ad589a1866`；详情 `source_items` 别名修复提交：`a37ae9deb6`。
- 生产迁移前备份：`/tmp/inews-round2-pre-migration.db`；迁移前只读预览为旧唯一索引存在、canonical 冲突 0、item_key 冲突 0、日期待查 8 条。
- 已执行增量 schema 迁移并重启 API/worker：部署后 92 个配置源全部 `ok`；API 与 worker 均运行。
- 部署后正常 worker 周期 `run 210` 完成：`status=ok`，新增条目 12、新增事件 44、核验 8 条，成本 `¥0.045457`。
- 生产日期元数据没有执行 `date_audit apply`；8 条 Kimi 待查记录仍保留原始字段。
- 本轮新增源在部署时完成实际入库：Runway、Seed、Gemini API、ZCode、SiliconFlow、Transformers Releases 有新增；Cursor、Ollama Releases 当前窗口 0 条按低频观察。
- 当前 API 实测：12 月 16 日默认核心候选 `total=74`（快照口径，worker 继续补录后可变），`snapshot_version` 随写入变化；12 月 14 日日期待查 `total=8`（503-510）；642 详情 `source_items`、媒体来源、独立来源数 2 正常；1831 详情返回 `status=verified`、`evaluated_status=mostly`、`verification_review_required=true`。

## 一、已实现并验证的能力

### 1. 采集渠道、原文、出版机构和独立证据

`items` 新增并持久化以下字段：

- `raw_url` / `url`：网页可点击的采集渠道地址；更新日志保留带章节 fragment 的深链接。
- `request_url` / `canonical_url`：去除 fragment 后的请求页面地址和规范化页面地址。
- `original_url` / `origin_key`：聚合条目 `links.original` 或直接来源原文地址，以及归一化后的原文身份。
- `publisher` / `publisher_key`：原始出版机构名称与归一化机构 key。
- `item_key`：入库去重身份；普通文章为 `source:url:<canonical_url>`，更新日志按稳定 GUID、章节锚点或可解释后备键生成。
- `date_precision`、`published_at_raw`、`source_discovered_at`：保留日期精度和发现时间。

`provenance.resolve_item_provenance()` 在原始数据截短前解析 AIHOT `raw` 中的 `links.original`、`source.name` 和聚合页 URL；解析结果同时写入条目，并在读取旧记录时作为兜底。`source_items` 和详情条目都返回渠道、原文、聚合页和出版机构字段。

独立支持规则在 `verify._assess_claim_evidence()` 和 `verify.evaluate_story()` 中统一实现：

- 只有 `quote_ok=1` 且 `supports=1` 的证据参与支持统计；反驳、仅提及、不支持和无关引文不增加支持来源数。
- 只有原文 `origin_key` 和出版机构 `publisher_key` 不重复的来源才计为独立来源；聚合页、镜像、翻译、转载和同一机构不同渠道合并为同一来源。
- `source_count` 保留原义，即来源渠道数量；新增 `independent_source_count`、`independent_support_count`、`support_origins_json`、`contradiction_count`、`verification_reason`、`verification_kind`。
- `verification_kind=official_self_report` 表示仅有一手官方自述；当有另一个独立机构验证时标为 `independent_verification`；独立矛盾来源达到两个时进入 `disputed`。
- `choose_stories()`、`verify_story()`、候选摘要和事件详情共用同一独立来源判断；纯仓库自述或同源渠道不再满足跨源核查资格。
- 新增只读历史复核入口：
  ```http
  GET /api/audit/evidence
  ```
  或：
  ```text
  make evidence-preview
  ```
  输出修正前后独立来源数、建议状态、原因、是否吸收置信度风险和优先复查标记；不会调用模型或修改数据库。

验证结果（当前快照）：

- 历史 `verified` 共 219 条，建议状态或独立来源规则发生变化 71 条，不变 148 条。
- 满足“恰好两个来源键、包含 `aihot_all`、无一手来源”的优先复查记录在当前快照为 64 条；旧观察的 60 条不强行复现，差异来自服务持续补录和核实。
- 这 64 条只读复核分类：同源 53 条、独立 6 条、无法判定 5 条；不把抽查比例外推到其他数据。
- 五条样本：1831、2648、2450 的同源证据修正后独立来源数为 0/1 级别并按单源复核；2751、2781 保留一手官方自述标记，不再当作独立第三方验证；具体见响应样例中的字段。

### 2. 同标题跨状态合并修正

`candidates._dedupe()` 先按成员状态分组合并同一状态下的事件，跨状态同标题记录不互相合并：

- `verified/mostly` 可信状态组只有在同组内才合并转载；不取成员最大置信度，不借关联关系提高状态或证据。
- `disputed` 和 `unverified` 成员保留独立事件记录，默认可信视图不吸收其置信度、证据或支持来源。
- 跨状态同标题成员在 `conflict_ids`、`conflict_statuses`、`verification_review_required` 中显式标出，可通过 `status=disputed` 或 `status=all` 取回各自成员。
- `related_ids` / `member_ids` 只表示同组关联；`all_member_ids` 包含冲突成员链接，但默认 claims、source_items 和媒体不吸收冲突成员内容。
- 候选 claims 先按 `quote_ok=1 AND supports=1` 过滤，再评估并按展示上限排序，避免无引文证据的高分项挤走有效项。

### 3. 更新日志条目身份和章节归属

新增更新日志身份规则：

- 已知订阅与 `/changelog`、`/release-notes` 路径按来源范围内的 GUID / Atom ID 优先；没有 GUID 时使用有效章节 fragment；再没有时用发布日期和标题建立可解释后备键。
- `url` 保留可点击深链接；`request_url` / `canonical_url` 使用页面地址；同一页面不同章节分别入库。
- 同 GUID 正文修订更新原记录；相同链接带追踪参数重放保持同一记录；跨源转载按来源键分别保留；同一页面多个锚点可同时存在。
- `enrich_content()` 在需要抓取整页更新文档时只抽取匹配章节的正文和媒体，找不到章节时不会回退到整页混合内容。
- DeepSeek Change Log 的 URL 不再拼接虚构的 `?entry=` 参数。
- `identity_audit.py` 提供旧库到新唯一索引的只读冲突预览：
  ```text
  make identity-preview
  ```
  当前旧库预览：旧唯一 URL 索引存在，canonical URL 冲突组 0，item_key 冲突 0；迁移前备份 `/tmp/inews-round2-before.db`。

### 4. 日期规则统一

`server/dates.py` 统一 Python 和 SQL 判断：

- 所有比较使用 UTC 归一化；`published_at` 与 `fetched_at` 时间值相等时，历史无显式 `date_status` 的记录按回退时间处理。
- 旧记录中 `published_at` 与 `fetched_at` 不等、且保留 `source_updated_at` 的记录按可靠发布日期处理；明确发布时间和后续更新时间同时保留，不再清空更新时间字段。
- 只有日期没有时分秒的输入标记 `date_precision=date`，并保留 `published_at_raw`；有时间的输入标记 `datetime`。
- AIHOT 的 `discoveredAt`、`latestAt` 不再充当 `published_at`；缺失 `publishedAt` 时进入日期待查，同时保留发现/更新时间。
- 数据库窗口筛选、旧简报日期过滤、候选、事件详情、`date_audit.py` 使用同一 SQL/规则。
- `make date-preview` 当前生产快照仍预览 8 条 Kimi 旧记录（故事 503-510，来源 `kimi_blog`，首次发现日 `2026-12-14`）。未执行 `date_audit apply`，原始记录保留；`apply` 和 `rollback --run <id>` 在离线测试中验证可逆且幂等。

### 5. 主体、产品、出版机构与多样性

`server/subjects.py` 把事件主体、产品、供应商、客户和原始出版机构分开：

- `subject_org_key/label`：优先依据标题中的动作主体和产品归属，不再让对比产品（如 2751 中背景提到的 Claude）覆盖标题主体 GitHub/微软。
- `product_key/label`、`supplier_key/label`、`customer_key/label`：支持第三方客户案例同时记录客户和供应商。
- `publisher_key/label`：来自每条原文的出版机构，不由关键词或事件主题推断。
- `diverse` 排序在完整候选集上对同一主体机构、出版机构、产品、供应商和连续教程软性降权，候选不足自然回填；固定快照下分页大小不改变拼接顺序。

`stats` 保留并新增指标：

- `top12_max_org_share`：前 12 条最大主体机构占比。
- `top12_max_publisher_share`：按原文出版机构计算的集中度。
- `top12_max_supplier_share`：同一供应商占比。
- `top12_unique_events` / `top12_independent_events`、`top12_unique_publishers`、`top12_unique_subjects`、`top12_unique_suppliers`、`top12_topic_distribution`。
- 12 月 16 日 importance 前 12 条：主体、出版机构、供应商最大占比均为 0.333；diverse 前 12 条三者均为 0.167，AWS 相关事件不再挤占同一供应商全部前排。
- 2751 主体为 GitHub（产品 Copilot Fusion），2781/2782/2883/2887/2780/2913 的原始出版机构为 `aws`、供应商为 AWS；客户案例同时保留客户线索。

### 6. 重复公告、弱相关和轻量列表

- `_same_announcement()` 使用规范原文重叠、同日、同主体、同产品和高标题词集合重合度做可逆分组；不删除成员，保留 `related_ids` / `member_ids` / `all_member_ids` 和成员原文/媒体。
- 12 月 16 日 Adobe Photoshop/Lightroom 关闭生成式 AI 的 4314、4411、4565 合并为一个展示事件，`related_ids=[4411,4565]`；保留三个成员的 ID 和媒体归属。
- 不再把同日同厂商但产品/公告不同的条目自动合并；同厂商独立版本仍分别出现在完整候选集。
- 主题相关性新增 `relevance=core|edge|all`：
  - AI 类别或标题明确命中 AI 主题属于 `core`。
  - 仅在摘要背景、通用 AI 标签或关键词出现 AI 的事件属于 `edge`。
  - 默认 `topic=AI` 返回 `core`；`relevance=edge` 或 `all` 保留边缘候选路径，且每条返回 `relevance_reasons`。
  - 1831、2648、3775 归入 `edge`；2640（AI 使用率调查）和 2848（Google Flow 视频编辑）归入 `core`。
- `claim_state` 区分 `not_checked`、`no_qualifying_evidence`、`repository_self_report`、`list_excerpt_only`、`has_qualifying_claims`。
- 新增轻量列表模式：
  ```http
  GET /api/digest/candidates?date=2026-12-16&topic=AI&view=list&limit=50&offset=0
  ```
  或 `light=1`。仅返回标题、短摘要、核心依据、状态、日期、原文和媒体计数，完整证据/媒体按 ID 读取详情。
- 无媒体事件仍可入选，`media_count=0` 不会成为排除原因。

### 7. 快照版本与下游调用

候选 API 顶层返回 `snapshot_version`（同义 `data_version`），由数据库故事、条目、声明、证据、媒体数量和最大写入时间确定性计算；只读请求之间稳定，后台写入后变化，不使用每次变化的 `generated_at`。

下游流程（可直接照写）：

```text
1. 固定唯一日期
   GET /api/digest/candidates?date=2026-12-14&topic=AI&status=verified,mostly&sort=diverse&limit=50&offset=0
   保存返回的 snapshot_version；按 count 推进 offset，直到 has_more=false。
   每页比较 snapshot_version，变化则从 offset=0 重读，避免后台补录造成漏项。

2. 选一个未进入同日精简简报的事件（快照示例：642）
   GET /api/stories/642
   读取 media、source_items、claims、evaluated_status、verification_review_required。
   合并事件用 member_ids/related_ids 查成员；conflict_ids 不是默认主榜证据。

3. 字段映射
   列表 id -> 详情 id
   列表 status -> 当前存储状态
   列表 evaluated_status/verification_review_required -> 当前独立来源规则重算建议
   列表 primary_url -> 事件主条目链接（可能为聚合页）
   列表 source_items[].url/raw_url -> 采集渠道可点击地址（更新日志保留 fragment）
   列表 source_items[].canonical_url -> 页面请求/去重地址
   列表 source_items[].original_url -> 原文地址；无法确定时为空
   列表 source_items[].aggregate_url -> AIHOT 等聚合页地址
   详情 media[].url -> 本地 /media/... 素材
   详情 media[].source_item_id -> source_items[].id
   详情 media[].source_url/source_channel_url/source_original_url -> 实际抽取页面与原文出处
```

实际快照示例（642）：

```json
{
  "id": 642,
  "title": "微软总裁史密斯警告公众信任缺失或阻碍AI创新",
  "status": "verified",
  "evaluated_status": "verified",
  "confidence": 73,
  "independent_source_count": 2,
  "published_at": "2026-12-13T23:26:16+00:00",
  "primary_url": "https://www.cnbc.com/2026/12/14/microsoft-ai-safety-public-trust.html",
  "media_count": 2,
  "cover_url": "/media/1c/1cdc5dd7f2072e48c3aab0bb0fd5.jpg",
  "url": "/story/642",
  "source_items": [
    {"source_key": "ithome", "url": "https://www.ithome.com/1/041/278.htm", "original_url": "https://www.ithome.com/1/041/278.htm"},
    {"source_key": "cnbc_tech", "url": "https://www.cnbc.com/2026/12/14/microsoft-ai-safety-public-trust.html", "original_url": "https://www.cnbc.com/2026/12/14/microsoft-ai-safety-public-trust.html"}
  ]
}
```

该事件不在当前精简简报 `date=2026-12-14` 的 AI 列表中，仍可从候选池按 ID 完整校验。  
无媒体示例：事件 981（`OXIL：在64GB M1 Max上24秒冷恢复100万token的LLM上下文`），`media_count=0`，仍有效。  
关联媒体示例：事件 4314 分组 `related_ids=[4411,4565]`，主事件有 4 项媒体，成员 4411 有 3 项媒体，成员 4565 无媒体；按 `member_ids` 查询成员，只使用实际入稿成员的素材。  
详情状态变化示例：事件 1831 存储状态 `verified`，当前评估 `evaluated_status=mostly`、`independent_source_count=1`、`verification_kind=single_origin`、`verification_review_required=true`。

## 二、离线回归测试

命令：

```text
uv run pytest -q
uv run ruff check server tests
make check
```

结果：`19 passed`，`ruff` 通过，`make check` 通过。

覆盖的新增离线场景：

- 同原文的 AIHOT 聚合入口与直接来源不构成独立多源。
- 两个真实不同出版机构/原文来源可构成独立验证。
- 同一公司跨渠道（如 chinanews 不同频道）不增加独立来源。
- 非支持、反驳和未通过引文核对的证据不计入支持。
- 跨状态同标题：verified 61 与 disputed 97 分别可查，默认视图不吸收 97、证据或来源；冲突成员显式标记。
- 同页两条不同章节更新、同 GUID 正文修订、追踪参数重放、跨源转载和连续重放。
- 时间等价写法（不同时区偏移）的 Python 与 SQL 判定一致。
- 缺失日期、仅更新时间、可靠日期与回退日期冲突、AIHOT discoveredAt/latestAt 不冒充发布日期。
- 日期精度（date-only 与 datetime）、更新日志入口、章节抽取不混入其他版本。
- 跨标题同一公告（Adobe 三标题）可逆分组并保留成员 ID；同厂商独立事件不被合并。
- 主体/产品/供应商/出版机构指标；AWS 供应商集中度；Claude 仅作为对比词时不改变 2751 主体。
- 核心/边缘相关性、轻量列表模式、无媒体、claim 缺失原因。
- 快照版本稳定与写入后变化。

## 三、真实快照对照（2026-12-10 至 2026-12-16）

口径：同一数据库快照，默认 `topic=AI`、`status=verified,mostly`、`sort=diverse`、`relevance=core`。`empty_claims` 为没有返回任何带引文证据 claim 的事件数；`no_supported_claims` 为没有状态为 `supported` claim 的事件数（包含仅有 partly 的情况）；`视频` 为该事件本地媒体摘要中 `video_count>0` 的事件数。查询耗时为本机该次读取值，会随缓存和并发波动。

| 日期 | 候选数 | verified | mostly | 日期待查 | edge 保留量 | 合并公告 | 最大出版机构占比 | 最大供应商占比 | 最大主体占比 | empty claims | 无 supported claims | 有视频事件 | 查询 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 12-10 | 6 | 1 | 5 | 0 | 12 | 0 | 0.500 | 0.333 | 0.500 | 3 | 5 | 1 | 90.6 |
| 12-11 | 12 | 6 | 6 | 0 | 32 | 0 | 0.333 | 0.333 | 0.250 | 4 | 5 | 2 | 148.7 |
| 12-12 | 8 | 1 | 7 | 0 | 7 | 0 | 0.500 | 0.250 | 0.500 | 3 | 4 | 0 | 95.5 |
| 12-13 | 8 | 4 | 4 | 0 | 13 | 0 | 0.250 | 0.250 | 0.375 | 1 | 1 | 0 | 94.0 |
| 12-14 | 20 | 14 | 6 | 8 | 46 | 0 | 0.250 | 0.250 | 0.250 | 1 | 6 | 2 | 238.3 |
| 12-15 | 58 | 36 | 22 | 0 | 106 | 3 | 0.167 | 0.250 | 0.167 | 1 | 18 | 3 | 613.4 |
| 12-16 | 74 | 58 | 16 | 0 | 115 | 2 | 0.167 | 0.167 | 0.167 | 1 | 38 | 5 | 682.9 |

与上一轮观测口径的差异：

- 上一轮默认 AI 候选包含边缘 AI 标签事件；本轮默认只取 `relevance=core`，边缘事件仍可通过 `relevance=edge` 或 `all` 查看。
- 上一轮跨标题同公告未分组，本轮 Adobe 等公告按主体/产品/同源规则可逆分组；统计中的 status counts 在分组后计算。
- 上一轮 verified/mostly 状态来自旧证据计数；本轮 `evaluated_status` 与 `independent_source_count` 按独立来源规则重算，但历史存储状态不自动改写，由只读复核清单列出。
- 原始简报在 `12-14` 的旧记录包含 503-509 的 Kimi 回退日期；本轮主候选将其移入日期待查，12-14 日期待查仍为 8 条（503-510）。

代表性事件去留：

| 事件 | 结果 | 原因 |
| --- | --- | --- |
| 933 / 941（12-14） | 进入默认核心候选 | 原精简简报每领域 12 条上限截断；日期可靠、verified |
| 932 / 2464（12-15） | 进入默认核心候选 | 同上，完整候选查询不受简报截断 |
| 2791 / 3719（12-16） | 进入默认核心候选 | 同上 |
| 503-510（12-14） | 移入日期待查 | `published_at == fetched_at`，Kimi 页元数据仅见 `dateModified` |
| 1831 / 2648（12-15）、3775（12-16） | 移出默认核心，保留在 edge | 标题无核心 AI 动作，仅摘要背景/通用 AI 标签 |
| 2640（12-15）、2848（12-16） | 保留在默认核心 | 标题或核心功能明确命中 AI |
| 4314 / 4411 / 4565（12-16） | 合并显示，成员保留 | 同日、同 Adobe、同 Photoshop/Lightroom、同关闭生成式 AI 功能 |
| 2751 / 2781 | 保留但标记官方自述 | 原文和出版机构为同一手来源，不是独立第三方验证 |
| 642（12-14） | 候选保留，未进精简简报 | 用于下游按 ID 取详情的示例 |

## 四、新增信源试采结果（2026-12-17 观察窗口）

以下数量是本次公开 HTTP 试采结果，不代表长期固定覆盖率；所有源已按来源级重试/并发控制，更新日志来源使用稳定身份，不把转载计入独立证据。

| 试采源 | 结果 | 接入状态与理由 |
| --- | --- | --- |
| 字节跳动 Seed | 列表 6 条，本次 7 日 1 条，日期 `date` 精度，文章含图片/视频 | 已接入 `seed_blog`；HTML 列表抽取，文章页补齐正文/媒体 |
| Google Workspace Updates | 本次连接超时，未验证 HTTP/feed | 暂缓，网络不可达，不能标成健康源 |
| Claude Platform 更新说明 | 本次 HTTP 200 但 feedparser 解析 0 条 | 暂缓；需要单独解析器或确认实际响应格式，不虚构地址 |
| ChatGPT 与 Codex 更新说明 | 本次 ConnectError | 暂缓；网络不可达 |
| Runway Dev | XML 4 条，7 日 4 条，fragment/GUID 可区分 | 已接入 `runway_dev`；章节抽取和深链接保留 |
| Google Gemini API | Markdown 更新记录解析 11 条，日期标题分段 | 已接入 `gemini_api_changelog`；同日多条独立，日期精度 `date` |
| 智谱 ZCode | 版本记录解析 1 条（4.2.1，12-15） | 已接入 `zcode_changelog`；仅代表 ZCode 工具，不代表 GLM 模型发布 |
| 硅基流动 | 公告锚点解析 2 条（12-10/12-11） | 已接入 `siliconflow_updates`；保留公告链接和日期精度 |
| Cursor RSS | 50 条独立链接，7 日 0 条 | 已接入 `cursor_changelog` 观察低频，不把 0 条当作故障 |
| Ollama Releases API | 19 个 API release，7 日稳定版 0（预发布过滤） | 已配置 `ollama_releases` 观察；不把预发布当稳定版 |
| Transformers Releases API | 20 个 API release，7 日稳定版 1 条（v5.27.1） | 已接入 `transformers_releases`；仅稳定版，重大发布由排序决定 |
| 阿里云百炼模型更新 | 可见最新节为 2026 年 8 月 | 暂缓；仅作历史补证，不用于当日数量 |
| Kimi 开放平台记录 | 条目偏旧 | 暂缓；现有 Kimi 博客保留，旧记录不补当日 |
| 智谱通用博客 / 腾讯云产品动态 | 404 或普通 HTML 无有效正文 | 未接入；不以 HTTP 200 或品牌名判定健康 |
| Meta AI / Mistral 页面 | 本次连接超时 | 未接入；待网络可用时重试 |

部署后配置源总数为 92 个，最近一次状态均为 `ok`；本轮新增源实际入库观察值为：Runway 4 条、Seed 6 条、Gemini API 11 条、ZCode 1 条、SiliconFlow 2 条、Transformers Releases 1 条；Cursor 与 Ollama Releases 在当前 7 日窗口为 0 条，按低频观察处理。部署时 Gemini API 首次连接失败、重试后成功，证据是本次 HTTP 试采结果而非长期覆盖率。

## 五、兼容性、迁移与回滚

兼容性：

- 旧 `GET /api/digest` 默认日期、字段、精简上限和媒体地址保持兼容；旧候选接口路径和已有的 `date`、`topic`、`status`、`sort`、`limit`、`offset`、`mode` 参数继续可用；新增参数 `relevance`、`view`、`light` 均为可选。
- 事件 ID 不重建；媒体地址仍为 `/media/<local_path>`。
- 旧数据没有新列的，在迁移时增量加列；普通文章 `item_key` 迁移为 `source_key:url:<canonical_url>`。

迁移步骤（已先在临时数据库验证）：

1. 停止服务并备份数据库：`sqlite3 data/factlayer.db ".backup '/tmp/inews-round2-pre-migration.db'"`。
2. 只读预览：
   ```text
   make identity-preview
   make date-preview
   make evidence-preview
   ```
3. 运行 `db.init_db()`（增量添加列、创建 `story_merges`、`date_backfill_audit`、替换旧唯一 URL 索引为部分唯一 `item_key` 索引）。
4. 历史日期元数据回填只在人工确认后执行 `uv run python -m server.date_audit apply`；回滚使用 `uv run python -m server.date_audit rollback --run <run_id>`，或恢复数据库备份。
5. 旧唯一 URL 索引回滚：删除本轮多锚点同 URL 记录后，重建 `UNIQUE INDEX idx_items_url ON items(canonical_url)` 并删除 `idx_items_item_key`；最安全方式是恢复迁移前 SQLite 备份。

成本影响：候选、条款独立性、主题分类、去重、日期审计、质检和信源试采不新增付费模型调用；核查队列仍受现有 `MAX_VERIFY_PER_CYCLE` 和预算上限控制，不提高模型预算。部署后的正常 worker 周期成本记录在 `/api/cost`。

## 六、未解决事项

- 8 条 Kimi 旧记录只做日期待查登记预览，不自动猜测发布时间；页面仅见 `dateModified`，需要人工或后续元数据确认。
- 历史 verified 有 71 条建议状态变化、其中优先复查集 64 条（同源 53、独立 6、无法判定 5）；本轮提供只读清单，不直接批量改写生产状态。
- Google Workspace、Claude Platform、ChatGPT/Codex、Meta AI、Mistral 等公开入口在本环境不可达或解析不完整，暂缓接入，不能声称长期健康。
- 核查积压仍存在；本轮通过 `choose_stories` 先过滤资格和扩大时间窗改善调度，但不增加单轮 LLM 预算。
- 主题相关性和机构/供应商识别是基于标题、关键词、来源和正文的确定性启发式规则；已保留 `edge` 路径和原始覆盖，后续可用人工复核修正规则。
