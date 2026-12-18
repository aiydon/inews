# 本地数据与 iknow 知识库分工

日期：2026-12-18。经过对本地 SQLite/媒体目录与 iknow 实际文件、解析和检索元数据的审计，inews 改为**分层存储**，不再把所有内容不加区分地塞进 iknow。

## 1. 结论：什么放本地，什么放 iknow

| 数据类型 | 存放位置 | 原因 |
| --- | --- | --- |
| 事件、条目、来源、日期、claims/evidence、媒体索引等元数据 | 本地 SQLite `data/factlayer.db`（约 61MB） | 关系查询、核实、日期判断、分页、去重和可靠性规则需要快速事务查询；这些元数据进入 iknow 会制造无意义的 chunk/embedding 和文件元数据，污染语义检索 |
| 新闻原文、摘要、备注、声明/证据正文 | 本地 SQLite `items.content/excerpt/raw`、`stories.summary` 等（约 15MB） | 单条内容短，本地读取无需网络和 embedding；原文只在本地用于核查、归类和候选查询，不需要逐条向量化 |
| 图片、视频原始字节 | 本地 `data/media/<分片>/<文件>`（当前 4020 个缓存文件，约 2.2GB） | 媒体不需要 embedding；放入 iknow 会让 iknow 解析/建元数据并增加知识库噪声，且视频代理不如本地静态文件直接；本地磁盘有 939GB 可用 |
| GitHub 验证仓库缓存 | 本地 `data/repos`（约 662MB） | 是临时验证缓存，不属于知识库内容，继续按仓库缓存清理策略处理 |
| 每日 AI 简报 | iknow `/inews/knowledge/digests/<YYYY-MM-DD>.md` | 精炼、可跨天语义检索的知识文档，体积小、embedding 价值高 |
| 已核实/基本可信事件知识卡 | iknow `/inews/knowledge/stories/<YYYY-MM-DD>.md`（每天一个合并文档，约 36 个日期文档；当前 651 条事件约 1MB） | 按日期合并避免逐事件制造 651 份文件/元数据；每段保留事件 ID、摘要、支持性 claims、来源链接；便于按主题/事实跨天语义检索，原始新闻和完整条目仍从本地 `/api/stories/{id}` 读取 |
| 历史原始新闻归档、逐条文章、媒体归档 | 不再写入 iknow；已从 iknow 删除 | 与本地重复，每个文件都会产生 iknow 元数据/解析/索引，绝大部分不需要 embedding |

iknow 目录最终只保留：

```text
/inews/knowledge/
  stories/<YYYY-MM-DD>.md   # 当天 verified / mostly 事件合并知识卡
  digests/<YYYY-MM-DD>.md   # 每日精简简报
```

路径通过 `server/iknow_sync.py` 生成；同一路径内容变化使用稳定 `submission` + `overwrite=true` 更新，重放不会生成重复文件。

## 2. 语义检索评估

此前把 `/inews/articles` 全量文章交给 iknow，使用 `hybrid` 检索做了对照：

- 152 条样本 / 500 条生产复跑的 aggregate core precision 约 **0.683**；
- 通用 AI 模型/智能体 query 约 0.85，芯片/算力 query 约 0.55，生成式 AI/机器人/多模态/开源 query 约 0.65；
- 非 AI 文档 (Moto G 手机、Lutnick/黄仁勋政治听证) 在通用 query 下也能拿到约 0.5–0.65 分，与部分 AI 文档重叠；当前 iknow search 没有 `min_score` 参数；
- 精确查询命中目标文章，但不能证明「检索相关性」等于「AI 日报核心新闻」。

结论：**保留本地 `assess_relevance` 作为 AI 核心门槛，iknow 只做知识库语义检索和已验证事件召回**。语义检索不能替代来源独立性、引文核对、日期可信度和核实规则。此前的 `/api/iknow/eval` 评估脚本已删除（不要再把全量原文库当作语义过滤测试集）；如需重新评估，使用 `/api/search?prefix=/inews/knowledge` 或直接调用 iknow，以事件知识卡为样本。

## 3. 运行时链路

- `server/iknow.py`：通用 httpx 客户端，支持 Bearer + `x-iknow-client: inews`，只重试 `retryable=true` 的 429/5xx/传输错误；方法包含上传、jobs、search、file/read、Range/file bytes、manifest、delete、stats。
- `server/iknow_sync.py`：只做知识同步：
  - `sync_stories`：只选择 `status IN ('verified','mostly')` 的事件，按北京时间日期合并成每天一份文档（减少文件与元数据），写入 `/inews/knowledge/stories/<YYYY-MM-DD>.md`。
  - `sync_digests`：只生成每日精简简报；写入 `/inews/knowledge/digests/<日期>.md`。
  - `sync_recent(days=2)`：worker 每轮只刷新最近 3 天的合并知识卡和最近 2 份日报，避免每轮扫描全部历史。
  - 不再有文章逐条上传、历史归档上传、媒体上传或本地清理逻辑。
- `server/media.py`：媒体下载/校验后直接写入本地 `data/media`；`/media/{path}` 继续由本地 `FileResponse` 提供，保持兼容 URL。
- `server/iknow_sync` 表保留同步对象、路径、hash、状态、job_id；重复同步按 hash 跳过。
- API：
  - `GET /api/iknow/status`：本地媒体文件数/大小、知识卡数量、iknow 同步统计。
  - `GET /api/search?q=...&mode=hybrid&prefix=/inews/knowledge` 与 `/api/iknow/search`：跨知识卡/日报的语义或关键词检索。
  - `GET /api/audit/sources`、`/api/audit/evidence` 继续只读。

## 4. 一次清理与回滚记录

2026-12-18 发现上一轮把 4002 个媒体（2.33GB）、2671 个逐条文章、100 个日归档等共 6965 个文件写入 iknow，且这些文件与本地 SQLite/媒体重复，其中媒体被 iknow 解析出大量元数据。已按新边界处理：

1. 先把 iknow 中的 4002 个缓存媒体完整恢复到本地 `data/media/<local_path>`（DB `bytes` 与文件大小逐个核对：4002/4002，无缺失/无不匹配），恢复约 2.2GB；对旧 worker 期间新增的媒体从原出处重新下载补齐，当前本地 4020/4020 cached 文件齐全；清空 `iknow_path`/`storage_backend` 旧字段并删除本地 media 表遗留列。
2. 删除 iknow 旧前缀 `/inews/media`、`/inews/articles`、`/inews/archive`、`/inews/stories`、`/inews/digests` 共 6965 个活跃文件（iknow 删除为逐文件 API；删除进入 iknow trash 保留策略，不再出现在活跃搜索和 manifest 工作区；服务统计 `trashed` 保留 7361 条）；同时删除中途产生的 69 个旧知识卡文件；活跃 `/inews` 最终仅剩 51 个文件。保留迁移前备份 `/tmp/inews-before-iknow.db` 和清理日志。
3. 清理本地 `iknow_sync` 旧的对象记录，重建 `/inews/knowledge/` 知识卡和日报同步。
4. 本地 `data/media` 恢复为 4020 个 cached 文件、2235MB；本地 SQLite 约 61MB；`data/repos` 约 662MB；iknow 活跃 `/inews` 只保留 `/inews/knowledge` 下 36 个每日事件知识卡 + 15 份日报（共 51 文件）；新源 Aiera/科学空间只把条目/原文写入本地，不写入 iknow。
5. 回滚：
   - 数据库备份：`/tmp/inews-before-iknow.db`（本轮开始前）和 `/tmp/inews-round2-pre-migration.db`（第二轮迁移前）；本轮删除了媒体表的旧 `iknow_path`/`storage_backend` 列，旧库可从备份恢复；
   - 本地 `data/media` 文件由迁移脚本从 iknow 恢复并逐字节校验；旧 iknow 文件在删除前已不再依赖，删除后的 `/inews` 旧前缀不再出现在活跃搜索/manifest，iknow `/trash` 按服务策略保留；
   - 新知识卡可按 `make iknow-sync` 幂等重建；如停用 iknow，媒体读写仍完全在本地进行。

## 5. 命令

```text
make iknow-status   # 查看本地媒体、知识卡和 iknow 同步状态
make iknow-sync     # 同步 verified/mostly 事件知识卡 + 最近日报
make test           # 含 iknow 客户端重试和知识同步离线测试
```

## 6. 成本与限制

- iknow 调用是本地服务，不计入 LLM 付费预算；本轮没有增加付费模型调用或核实标准。
- 知识卡只放 verified/mostly 事件的摘要、claims 和来源，并按日期合并为 36 个文件；全量原文、完整证据和媒体仍从本地 SQLite/文件读取。
- 本轮中文信源调研另见 [SOURCE_RESEARCH_2026-12-18.md](SOURCE_RESEARCH_2026-12-18.md)：量子位已存在、新智元新增 RSS、科学空间（苏剑林）新增 RSS；机器之心无稳定订阅、李沐博客停更，不接入。
- iknow 的垃圾回收/trash 保留由服务端策略决定；删除的旧文件不再出现在 `/inews` 活跃 manifest、搜索或分析范围。
- 本地磁盘成本高于仅用 iknow，但避免了 2.3GB 媒体元数据/索引污染，并保持本地可离线读取和低延迟；当前本地磁盘剩余约 939GB。
