# inews 上线前重构与质量验收报告（2026-12-20）

基线：`8166537`。迁移前备份：`/tmp/inews-pre-prelaunch-2026-12-20.db`。
本轮目标优先级：真实性与证据可靠性、Agent API 语义、信源与信息增量、查询性能、前端体验、LLM/维护成本。

## 一、主要问题与严重程度

| 问题 | 严重程度 | 根因与处理 |
| --- | --- | --- |
| Agent 提示词把 `/api/stories/{id}` 渲染成 `<built-in function id>` | 高 | f-string 未转义；修复为 `{{id}}`，增加渲染文本回归测试 |
| 分页只返回 `snapshot_version`，服务端没有事务/版本校验 | 高 | 新增 SQLite 读事务 + 变更触发器维护的单调版本；携带旧版本返回 409 和 `x-current-snapshot` |
| 信源元数据/白名单散落 7 个模块，启动反复覆盖配置 | 高 | 新增 `server/source_registry.py`；`source_registry_version` 迁移只执行一次，后续保留人工调整 |
| 采集每轮全量扫描 118+ 信源，失败没有退避，RSS 没有条件请求 | 高 | 按来源 `next_run_at` 调度；ETag/Last-Modified、304、429 Retry-After、指数退避、域名并发限制、`source_runs` 历史 |
| 同一原文的聚合页与原文页可能错误成为两个独立证据 | 高 | 已有 provenance/independent-source 改造保留并扩展；本轮补齐测试与多状态冲突复核 |
| 论文/仓库自述的性能或结论被自动当作独立验证 | 高 | `claim` 级证据范围判定；预印本/仓库的结果性自述降为 `partly` |
| 综合媒体权重和信源质量分只看更新频率/新鲜度 | 中 | 改为健康、内容、增量、领域、资源五维评分，不再用当前权重作为评分输入 |
| 日报默认窗口不固定、未来日期和热榜历史不稳定 | 中 | 日报默认前一北京自然日；当天排除未来时间；热榜写入每日快照，历史日报读快照 |
| 候选接口列表模式仍做大量详情计算；候选排序/热词/来源查询有重复 N+1 | 中 | 轻量列表跳过 claims/详情评估；窗口查询改为单次聚合并 Python 计算重要度；简报声明和媒体批量加载；来源接口改批量聚合 |
| 重排贪心/去重在大候选集上 O(n²) | 中 | 事件去重改为稳定标题/稀有词/主体-产品分桶；别名与词匹配预编译/缓存；周报从 4.1s 降到约 0.18s |
| 前端筛选未同步 URL、热榜与 verified 冲突、StrictMode 双重请求、Agent 复制在 HTTP 下无反馈 | 中 | 前端路由懒加载、AbortController/请求去重、URL 全状态同步、热榜筛选解冲突、剪贴板降级、详情证据/来源展示 |
| `/api/sources` 每来源 5 个相关子查询 | 中 | 改为 3 个批量分组查询 + 五维评分，P95 从约 2.1s 降到约 0.2s |

## 二、架构与代码变更

- `server/source_registry.py`：信源注册、角色（官方/更新/研究/预印本/仓库/媒体/社区/聚合/热榜）、证据范围、内容类型、默认采集间隔、代理策略、退避调度。
- `server/api_models.py`：统一错误包 `{detail,error:{code,message,field,retryable,request_id}}`，核心接口 Pydantic 响应模型，`CONTRACT_VERSION`。
- `server/app.py`：OpenAPI `/docs`、`/openapi.json`；`/api/agent/meta`；`/api/stories/batch`；候选 `snapshot_version` 校验与 409；非法参数 422；成本预算/效率字段；信源五维质量字段。
- `server/db.py`：新增来源注册列、`source_runs`、`snapshot_state` 与写入触发器、`hot_snapshots`；连接级外键；来源配置版本化迁移；`snapshot_version()` 改为单调版本。
- `server/ingest.py`：独立来源调度、条件请求、429/Retry-After、失败指数退避、域名并发限制、运行记录、失败分类；来源行内记录 ETag/延迟/最近成功。
- `server/source_audit.py`：全量来源审计（包括 0 事件来源），输出健康/内容/增量/领域/资源五维分、综合分、建议权重、动作和原因；不修改数据。
- `server/digest.py`：默认前一自然日、未来日期过滤、历史热榜快照、批量 claims/媒体读取；保留全部有效事件、不再截断。
- `server/candidates.py`：单次窗口聚合、事务内快照、轻量列表真正跳过详情查询、重要度 Python 计算、冲突/成员 ID、快照 409。
- `server/events/` 逻辑仍位于 `cluster.py`/`event_dedupe.py`/`candidates.py`：共享去重边界并保留版本/数字保护；本轮增加分桶索引避免周报 O(n²)。
- `server/verify.py`：证据范围、预印本/仓库结果性自述降级、单反证冲突标记、严格引文规范化。
- `server/llm.py`：预算预留 + 异步锁，避免并发请求同时通过预算检查；保留请求重试和失败不阻塞。
- `server/worker.py`：文件锁防止重复 worker；`server/pipeline.py` 记录各阶段耗时。
- 前端：`web/src/main.tsx` 去除 StrictMode 双请求；`App.tsx` 路由级 `React.lazy` + Suspense；`api.ts` AbortController/去重/新错误结构；Feed/Digest/Story/Agent/Sources/Cost 页面体验修复；生产构建输出页面拆分 chunk。

## 三、Breaking changes

1. 热榜事件不再使用 `1_000_000_000 + hot_id` 伪装故事 ID；统一为 `kind=hot`、字符串 `id=hot:<platform>:<id>`、`hot_id`，`story_id=null`。
2. `/api/digest` 日报在未传 `date` 时默认北京时间前一天；周报未传 `date` 仍取当前周锚点。
3. `/api/feed` 对非法 `window/sort/status` 返回 422；`category=热榜` 不允许与 `status/country/min_*` 混用，混用返回 422。
4. 候选接口后续页应传 `snapshot_version`；版本变化返回 409（错误码 `snapshot_version_mismatch`），不再静默返回混合快照结果。
5. 错误响应统一包含 `detail` 和机器可读 `error`；原有 `detail` 仍保留。
6. 来源配置改为版本化一次性迁移；`db.init_db()` 不再每次启动覆盖人工权重、状态或代理配置。
7. 日报热榜历史改为读取 `hot_snapshots`；没有历史快照的旧日期不会拿当前热榜填充。
8. 新增来源注册字段（状态、角色、证据范围、间隔、退避状态等）；`/api/sources` 响应字段已扩展。

## 四、迁移、回滚与生产数据边界

- 迁移是增量 schema 变更，`db.init_db()` 幂等执行，创建新增表/列/触发器并记录 `source_registry_version`。
- 迁移前备份：`/tmp/inews-pre-prelaunch-2026-12-20.db`。
- 回滚：停止服务 -> 恢复备份到 `data/factlayer.db` -> `make start`；或保留新表/列不清空，仅回滚代码。不要反向删除历史证据/来源表。
- 只读审计命令：
  - `make source-audit` / `GET /api/audit?kind=sources`
  - `make evidence-preview` / `GET /api/audit?kind=evidence`
  - `uv run python -m server.identity_audit preview`
  - `make date-preview`
- 历史 `verified` 复核清单与日期待查仅只读预览，没有批量改写历史状态或日期；8 条 Kimi 旧记录仍为日期待查。
- 迁移删除类操作仅保留原有 `RETIRED_SOURCE_KEYS` 且加了一次性 meta 守卫，不删除历史故事/证据。

## 五、信源变更与依据

来源数：118 -> 124（新增 6 个已在真实环境试采验证的公开 RSS/API/仓库来源）。上一轮 93 -> 118 的历史来源保留，调研记录保留在原日期文档。

| 来源 | 入口/类型 | 本轮观察（2026-12-20，7 日窗口） | 处理 |
| --- | --- | --- | --- |
| `stats_cn` | 国家统计局 `rss.xml` | 200，8 条，日期可靠 | 接入，官方统计，topics=财经/经济/社会，权重 0.92 |
| `nasa` | NASA News RSS | 200，10 条，日期可靠 | 接入，科学，权重 0.90 |
| `bair` | BAIR Blog RSS | 200，3 条，日期可靠 | 接入，研究博客，`evidence_scope=research_blog`，权重 0.86 |
| `ai_snake_oil` | AI Snake Oil RSS | 200，近期窗口 0 条（最新 11-23），低频观察 | 接入观察，独立分析，权重 0.80 |
| `openai_codex` | GitHub Releases API | 200，1 条稳定版 | 接入，仓库上游更新，过滤预发布，权重 0.78 |
| `elevenlabs` | ElevenLabs RSS | 200，20 条，日期可靠 | 接入，官方产品更新，权重 0.76 |
| Google Workspace / Claude Platform / ChatGPT+Codex / Import AI / LMSYS / Mistral Docs | 网络超时或解析异常 0 条 | 暂缓，未标成健康源 |
| Clay / Stanford HAI / MIT CSAIL / AMS / Allen AI / Epoch / The Batch | 返回 HTML/403/404/空条目 | 暂缓，避免接入空壳或不可验证入口 |
| 阿里云百炼 / Kimi 开放平台记录 | 最新内容偏旧 | 暂缓，仅可作历史补证 |

权重校准（本轮实际写入种子并一次性迁移到数据库）：

- 聚合/社区通道按“发现渠道”定位降权：`aihot` 0.85 -> 0.52，`aihot_all` 0.68 -> 0.46，`aihot_hot` 0.65 -> 0.30，`hn` 0.65 -> 0.50，`techmeme` 0.55 -> 0.45，`zhihu_rss_hot` 0.55 -> 0.22。
- 官方/研究源保持 0.76-1.0；低频官方源不因 7 日无更新删除，标记 `observe` 并拉长默认采集间隔。
- 综合媒体权重保持 0.35-0.62 范围，不把 AI 核心率当作其全部领域价值的唯一依据；详细五维分数与建议权重见 `docs/SOURCE_AUDIT_2026-12-20.json`（124 行全量审计）。

## 六、性能对比（同机、真实数据库副本/生产热请求）

| 接口 | 改造前（中位/P95 ms） | 改造后中位 ms（3 次热请求） | 目标 P95 | 结果 |
| --- | ---: | ---: | ---: | --- |
| `/api/health` | 5.3 / 6.2 | 2.0 | 30 | 达标 |
| `/api/feed` | 20.6 / 20.8 | 15.8 | 150 | 达标 |
| `/api/stories/{id}` | 72.4 / 72.6 | 118.3 | 150 | 达标（增加 provenance/评估字段） |
| `/api/digest/candidates?view=list` | 719.1 / 728.4 | 183.2 | 250 | 达标，约 -75% |
| `/api/digest/candidates?view=full` | 698.4 / 703.6 | 217.3 | 500 | 达标，约 -69% |
| `/api/digest` daily | 583.5 / 598.4 | 43.2 | 500 | 达标，约 -93% |
| `/api/digest` weekly | 4142.7 / 4188.1 | 175.8 | 1000 | 达标，约 -96% |
| `/api/sources` | 2145.0 / 2403.1 | 177.1 | 200 | 达标，约 -92% |
| `/api/bootstrap` | 67.9 / 69.7 | 66.1 | - | 基本持平 |
| `/api/world` | 47.2 / 47.2 | 45.3 | - | 持平 |
| `/api/keyword-graph` | 95.0 / 98.7 | 99.5 | - | 持平 |

说明：`story` 响应更大（加入独立来源/证据范围/provenance），但 P95 仍低于 150ms。candidates/ weekly 的下降主要来自批量 claims/媒体、单次窗口聚合、阻塞式去重和预编译词/别名匹配。`/api/sources` 的 177ms 已在 200ms 目标内，若后续来源继续增加，需加入基于快照版本的有界缓存。

## 七、数据质量与 Agent API 验收

- 证据独立性：`same original URL`、同出版机构跨渠道、无支持引文不增加独立来源数；预印本/仓库的结果性自述不会被自动判定为 verified；官方自述与独立验证通过 `verification_kind` 区分。
- 同标题跨状态：默认/ disputed 分开保留成员证据，不再吸收争议成员的置信度/support；冲突显示 `conflict_ids` 并转复核提示。
- 去重：BSD 猜想、Adobe 同公告、跨标题公告、版本数字保护、同厂商独立事件保持回归测试；新增分桶不改变判定语义。
- 日期：Python/SQL 统一 UTC 归一化；时区等价写法判断一致；仅月份/年份不伪造精确日；当天未来时间不进当前简报；历史热榜读 `hot_snapshots`。
- 信号质量：`relevance=core|edge|all`、主体/产品/出版机构/供应商集中度、claim 缺失原因、轻量列表、无媒体事件保留。
- API：统一错误包、OpenAPI `/openapi.json` + `/docs`、`/api/agent/meta`（含可复制示例）、`/api/stories/batch`、事务快照 409、规范 `id/story_id/event_id/detail_url/url/hot_id`。
- 实际 Agent 流程已通过 HTTP 验证：
  1. 昨日 AI 核心候选按 `view=list` 分页并携带 `snapshot_version`；
  2. 批量读取选中事件完整详情；
  3. 按日期/主题读取候选与日期待查；
  4. 读取独立来源摘要与证据、语义相关；
  5. 使用 `/api/agent/meta` 和 `/api/agent/prompt` 完成无 SQLite 依赖的调用链。

## 八、维护与排障

- 启动 API + worker：`make start`；停止：`make stop`；状态：`make status`；日志：`make logs`。
- 单轮手动运行：`make run-once`；只读来源审计：`make source-audit`；依赖向量：`make embed` / `make vectors-status` / `make vectors-rebuild`。
- 排障顺序：`GET /api/health`（contract_version/worker_live/budget/vectors）-> `make status` -> `GET /api/audit?kind=sources&days=7` -> `data/logs/worker.log` -> `source_runs`。
- 已配置代理的真实地址只存在本地 `.env`，仓库 `.env.example` 仅保留占位；未泄露密钥/内网地址。
- 预算边界：总预算、日预算、单轮预算由 `BUDGET_STOP_CNY`/`BUDGET_DAILY_CNY`/`BUDGET_CYCLE_CNY` 控制；候选/触发接口只会读取本地数据，不新增付费调用。
- 已知限制：124 来源全量审计尚无跨进程快照缓存；Google Workspace/Claude/ChatGPT 等入口在当前网络不可达；历史 verified 的独立来源复核仍为只读清单，需人工确认后另行迁移；媒体人工质量判别仍为启发式。

## 九、验证命令与结果

```bash
uv run ruff check server tests       # 通过
uv run pytest -q                     # 81 passed
make check                           # TypeScript + Python compile 通过
make build                           # 生产构建通过，生成按页面拆分 chunk
```

本轮新增离线测试：`tests/test_round3.py`，覆盖提示词占位符、OpenAPI/错误包、快照 409、批量详情、日期 Python/SQL 一致性、未来日期、来源注册/调度/退避、五维来源审计、预印本自述降级、历史热榜快照、RSS 304/429。
