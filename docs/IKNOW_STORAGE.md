# iknow 统一知识库存储

日期：2026-12-18。inews 将新闻条目、事件、日报和媒体统一归档到 iknow 工作区的 `/inews` 前缀；本地 SQLite 仅保留事件聚合、核实状态、日期/来源元数据和轻量索引，不再保留 `data/media` 下的图片和视频文件。

配置（`.env` / 环境变量）：

```env
IKNOW_BASE_URL=http://127.0.0.1:8787
IKNOW_API_KEY=...
IKNOW_PREFIX=/inews
IKNOW_CLIENT=inews
IKNOW_SYNC_PER_CYCLE=400
```

## 1. `/inews` 文件结构

| 路径 | 内容 | 解析 |
| --- | --- | --- |
| `/inews/articles/<YYYY-MM-DD>/<source_key>/<item_id>.md` | 原始新闻条目 Markdown，含通道、原文/聚合链接、日期依据、摘要、正文和媒体引用 | 默认 `parse=true`，语义可检索；批量原始归档可 `--raw-only` |
| `/inews/stories/<YYYY-MM-DD>/<story_id>.md` | 聚合事件文档：标题、摘要、状态、claims、来源条目和媒体引用 | 默认 `parse=true` |
| `/inews/digests/<YYYY-MM-DD>.md` | 每日精简简报 Markdown | `parse=true` |
| `/inews/archive/articles/<YYYY-MM-DD>.md` | 历史新闻按日归档，覆盖全部条目以免只依赖最近解析集合 | 默认 `parse=true`，大历史可用 `--raw-only` 快速原始归档 |
| `/inews/archive/stories/<YYYY-MM-DD>.md` | 历史事件按日归档 | 同上 |
| `/inews/media/<分片>/<文件>` | 图片/视频原始字节，沿用 `media.local_path` 分片文件名 | `parse=false` |

路径规则由 `server/iknow_sync.py` 生成；同一路径内容变化时使用稳定 `submission` + `overwrite=true` 更新，重放不会生成重复文件。媒体 `local_path` 仍是逻辑键，API 继续返回兼容的 `/media/<local_path>`。

## 2. 写入和读取链路

- `server/iknow.py`：带 `Authorization: Bearer`、`x-iknow-client: inews` 的 httpx 客户端；只重试 `retryable=true` 的 429/5xx 和网络传输错误；上传、job、search、file/read、file bytes/Range、manifest、stats。
- `server/iknow_sync.py`：
  - `sync_articles` / `sync_stories` / `sync_digests` / `sync_media`
  - `iknow_sync` 表记录对象路径、内容 hash、状态、job_id 和错误，重复同步按 hash 跳过
  - `poll_jobs(wait=...)` 更新 job 终态
  - `make iknow-sync`、`make migrate-media`、`make iknow-status`
- 新媒体下载（`server/media.py`）：图片/视频下载校验后直接上传 `/inews/media/...`，不再写入 `data/media`；`media.iknow_path` + `storage_backend=iknow` 记录归档路径。
- API 媒体路由：`GET /media/{path}` 根据 DB `local_path` 查 `iknow_path`，通过 iknow `/file?path=...&mode=file` 代理原始字节并转发 Range（206/416）；迁移期间本地文件仍作为后备。
- 新增接口：
  - `GET /api/iknow/status`：连接状态、同步统计、媒体迁移计数、iknow workspace stats。
  - `GET /api/search?q=...&mode=hybrid&prefix=/inews...` 与 `/api/iknow/search`：语义/关键词检索。
- 离线测试：`tests/test_iknow.py` 用 FakeClient 覆盖上传重试、错误分类、文章修订、媒体归档与本地清理、story 文档同步，不访问外网。

## 3. 本地数据保留边界

- 新闻原始文件、事件文档、日报、图片和视频：iknow `/inews`。
- 本地 SQLite `data/factlayer.db`：事件/核实/日期/来源元数据与同步索引（必要运行状态，约几十 MB）。
- `data/cache` / `data/repos`：GitHub 验证用临时仓库缓存，不属于新闻媒体清单；不迁移到 `/inews`，可由现有清理策略处理。
- 媒体迁移后 `data/media` 下已迁移的缓存文件由 `--prune-local` 删除；DB 中的 `local_path` 保留用于兼容 URL，`iknow_path` 指向真实字节。

## 4. 语义检索测试

测试目标：判断 iknow `hybrid` 检索是否可以直接替代 AI 核心相关性硬筛选。样本为当前快照最近上传的 152 条文章文档，查询包含 AI 通用主题、Moto 手机样本和 Lutnick/黄仁勋政治听证样本；用本地 `digest.assess_relevance` 给召回结果打 `core/edge/none` 标签。

结果摘要（单次试采，不代表长期覆盖率）：

用 `server/iknow_eval.py` 对 152 条最近已解析文章做 3 个通用 query 的 top20 评估：

- 152 条样本评估合计 60 个 top20 命中：core 41、edge 8、none 11；core precision **0.683**。生产 500 条已解析文档复跑同为 **0.683**（41 core / 14 edge / 5 none）。
- 逐 query（生产复跑）：
  - 通用 AI 模型/智能体 query：core precision **0.85**（17/20）；
  - 芯片/算力/数据中心 query：core precision **0.55**（11/20），行业评论、政策芯片新闻被归为边缘/非核心；
  - 生成式 AI/机器人/多模态/开源 query：core precision **0.65**（13/20）。
- 精确检索测试：`摩托罗拉 Moto G Power 2027 手机渲染图` 在对应文章已入库后 top1 score 约 0.93；`美商务部长 Lutnick 黄仁勋 参议院听证会` top1 score 约 0.925。通用 AI 查询中非 AI 文档也会得到约 0.5–0.65 分，与部分 AI 文档重叠；没有 `min_score` 时低分候选也会返回。
- 因此结论是：iknow hybrid 语义检索适合**发现、召回、关联素材和跨新闻检索**，但不作为 AI 核心相关性硬筛选；默认 AI 筛选仍使用本地 `assess_relevance`，并由候选/简报共享同一规则。

实现结论：保留本地确定性 `assess_relevance` 作为 AI 日报核心门槛；iknow 作为统一存储、原文检索和语义召回层。`server/iknow_eval.py` / `make iknow-eval` 可复跑评估；`/api/search` 可用于编辑或下游按语义查找相关新闻、历史素材，引用时返回 iknow 路径和事件/条目 ID。

评估命令：

```text
uv run python -m server.iknow_eval --json
make iknow-eval
```

## 5. 迁移与回滚

1. 迁移前备份：`sqlite3 data/factlayer.db ".backup '/tmp/inews-before-iknow.db'"`。
2. `uv run python -c "from server import db; db.init_db()"` 添加 `media.iknow_path`、`media.storage_backend` 和 `iknow_sync` 表。
3. 媒体迁移：`make migrate-media`，上传成功后才删除本地缓存文件；失败/缺失本地文件的条目保留状态和错误，不会静默丢失 DB 记录。本次生产迁移完成 **3908/3908 cached** 媒体归档，`media.iknow_path` 全部写入，`iknow_sync media:done=3908`，本地 `data/media` 已清理到 **0 个文件**（目录 4KB）。
4. 文档迁移：`make iknow-sync`（或 `python -m server.iknow_sync --articles --stories --digests --workers 8`）；大历史量可先用 `--raw-only` 存档，再按需解析。本次已归档：
   - 15 份日报（`/inews/digests/...`，parse=true，done=15）
   - 62 天新闻日归档（`/inews/archive/articles/...`，共约 14.7MB，60 done + 2 个当天大文件仍在 iknow processing）
   - 38 天事件日归档（`/inews/archive/stories/...`，done=38）
   - 逐条文章文档已按周期继续解析：done=1679，stored_raw=906；后台每轮按 `IKNOW_SYNC_PER_CYCLE` 限额继续补全逐条解析。
   - 本地 SQLite `data/factlayer.db` 约 61MB，保留事件索引/核实元数据；`data/repos` 为 GitHub 仓库校验缓存（约 611MB），不属于新闻/图片/视频归档范围。
5. 回滚：恢复 `/tmp/inews-before-iknow.db`；对于未清理本地文件的情况 `data/media` 仍是原始文件；已清理的文件可从 iknow `/file?path=/inews/media/...` 下载恢复。修改本地配置删除 `IKNOW_BASE_URL`/`IKNOW_API_KEY` 后，媒体保存逻辑回落本地 `data/media`（兼容旧模式）。
6. 部署验证：`GET /api/iknow/status` 返回 3908/3908 媒体归档；`GET /media/<local_path>` 实测来自 iknow 代理，`200` 全量与 `206` Range 均正常；故事 40 页面 24 项媒体全部从 iknow 加载，图片自然宽度有效、视频 readyState=4、浏览器控制台 0 错误。

## 6. 成本与限制

- iknow 本地调用不计入 LLM 付费预算；本轮没有增加付费模型调用或核实标准。
- iknow 上传限制 200MB/文件；当前缓存媒体均满足阈值；超过上限的视频不会上传并保留失败状态。
- `raw-only` 文档只保证原件入库与可下载，`text_ok=false` 不进入全文/向量检索；要可检索需再次 parse/reparse。
- 语义检索返回的 `snippet` 最多 280 字符，引用前应读取 `/file/read` 或通过 inews 事件详情核对原文与证据。
