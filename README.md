# inews · 多源新闻核查

聚合关注领域的多源新闻，但不止于聚合：把同一事件的多篇报道归并成「事件」，逐条抽取可核查声明，用**原文逐字命中**的引文作证据，按固定规则给出「已核实 / 基本可信 / 存在冲突 / 未充分核实」。含 GitHub 链接的事件会被浅克隆到本地缓存，由 pi-coding-agent 只读检查代码与提交记录。

> 目标：不用每天刷应用；先看证据，再看新闻。

## 快速开始

```bash
make setup      # uv sync + bun install
make start      # 构建前端，后台启动 API + 采集 worker
make status     # 进程、健康、成本
make stop       # 停止全部后台进程（含 pi 子进程）
```

打开 <http://127.0.0.1:8871>。服务默认监听 `0.0.0.0:8871`，同一校园网内可用 `http://<本机局域网 IP>:8871` 访问。

- `/` 总览：全球覆盖、已核实、词云、趋势四个标签，默认显示地图与多国报道。
- 词云：按 1 小时 / 6 小时 / 24 小时 / 7 天统计可见事件的标题、摘要和标签，使用 `jieba` 分词与仓库内置停用词表，点击热词可筛选信息流。
- `/feed` 信息流：统一展示新闻事件、GitHub 开源项目和可持续追踪的多平台热榜条目；新闻与热榜使用一致卡片与 API 字段（含媒体摘要，封面图缓存地址相对 API Base URL 解析）；GitHub 项目以 README 摘要作为正文摘要；支持状态、时间、分类、关键词、国家、重要度/可信度阈值筛选。
- `/digest` 简报：默认按前一天（Asia/Shanghai）汇总，可切换每日 / 每周、日期、领域和完整/紧凑阅读。日报覆盖锚点当天自然日；周报覆盖以锚点为终点（省略日期时默认当天）的最近 7 个自然日，`start_date=date-6`、`end_date=date`、`window_hours=168`。领域按语义分类为 AI、科技、财经、政治、社会、文化，另有「前沿」汇集论文、项目与模型来源，以及独立「热榜」分组；热榜条目带抓取时间 `captured_at`，历史刊期读取日期快照（周报起止日期均包含），每平台最多 2 条、总计最多 12 条并合并跨平台重复标题。AI 分组只保留核心事件；低置信度边缘 AI 误分类或仅由通用 AI 标签造成的边缘事件会改归最佳非 AI 领域而不丢弃，真实 AI 边缘事件仍在候选池以 `relevance=edge` 审计。前沿由后端筛选排序，排除机器人版号与 release note，未核实条目仅保留高信号 curated 来源并限量，按首次收录/趋势记录时间归期，每条只出现一次；可信（verified/mostly）前沿条目与普通编辑条目一样附带支持 claims、完整本地媒体和媒体摘要字段，未核实 curated 条目这些字段保持为空。顶层计数包含 `story_count`（全部展示条目）、`editorial_count`（前六个编辑领域）、`research_count` 和 `hot_count`；支持分享、复制 Markdown/链接。
- `/agent` 提示词：统一列出全部数据接口和输出规范，由 agent 自行决定数据范围与输出形式。
- `/keywords` 关键词：只读知识图谱，6 个规范领域向下派生，每个领域和词条支持一步、多步、实时联想；点击节点或联想词进入信息流筛选。
- `/story/<id>` 详情：声明、代码仓库、聚合来源分标签查看；含最多 24 项图片/视频媒体轮播；左侧全局导航固定，侧栏显示下一轮时间。

- `make run-once`：前台跑一轮采集 + 核查，便于调试。
- `make logs`：跟踪 API / worker 日志。
- `make check`：TypeScript 类型检查 + Python 编译检查。
- `make test`：离线 Python 回归测试（当前 81 项）。
- `/docs`、`/openapi.json`：在线 OpenAPI 契约；`/api/agent/meta` 返回 Base URL、契约版本、文档与示例。
- 依赖管理：Python 用 **uv**（`pyproject.toml` / `uv.lock`），前端用 **bun**（`package.json` / `bun.lock`）。

## 它解决什么

| 常见问题 | 这里的处理 |
| --- | --- |
| 同一件事被多家媒体反复改写 | 事件聚类；跨源正文 5-gram 重合度检测，≥55% 判高风险洗稿并封顶可信度 |
| AI 生成内容带幻觉、转述失真 | 模型只提「声明 + 候选引文」；代码逐字校验引文是否在原文中，未命中不计支持 |
| 只有一家媒体在说 | 单源声明标「仅单源」；两个独立来源才是 `supported` |
| 官方自说自话 | 官方博客 / 更新日志的单源发布，只要引文逐字命中即可标「一手核实」；其他单源媒体仍标「仅单源」 |
| GitHub 项目只有 README 吹牛 | 浅克隆到 `data/repos/`，pi agent 用 `read` 工具只读检查 README、源码、提交；API 数据另存 |
| 成本不可控 | 每次模型调用（API 与 pi）记录 token 与人民币成本；达到硬闸自动停止 LLM 调用 |
| 只看英文/只看一地 | 总览「全球」标签：地图 / 地球、信源点、多国连线；点击国家进入对应信息流 |

## 工作流

```mermaid
flowchart LR
  A[配置信源并发采集] --> B[URL/标题去重]
  B --> C[加权 Jaccard + 实体聚类]
  C --> D[取每事件最强 4 个来源]
  D --> E[抓正文 trafilatura]
  E --> F[LLM 抽声明 + 候选引文]
  F --> G{代码逐字校验引文}
  G -->|命中| H[计入来源支持]
  G -->|未命中| I[降权/丢弃]
  H --> J[规则判定状态与可信度]
  J --> K[GitHub 链接?]
  K -->|是| L[浅克隆缓存 + pi 只读深查]
  K -->|否| M[SQLite 入库]
  L --> M
  M --> N[网站 API / 前端]
```

### 判定规则（确定性，非模型自评）

- **声明支持**：≥2 个独立信源，或 1 个一手官方来源，且有逐字命中的引文。
- **声明冲突**：双方引文都命中原文，但表述不相容。
- **事件已核实**：核心声明有据，且有独立来源 + 一手来源；或 ≥2 条声明有据、≥2 个独立来源；或官方博客 / 更新日志的单源发布，引文逐字命中且加权支持比例 ≥50%。
- **事件基本可信**：至少 1 条声明有据，加权支持比例 ≥20%；或 ≥2 个来源各有落地引文。
- **一手核实**：单源但属于 OpenAI、Google、DeepMind、Kimi、MiniMax、DeepSeek、NVIDIA、AWS、Hugging Face 或南方科技大学新闻网的官方发布；页面显示「一手核实」，不声称已跨源交叉验证。
- **事件存在冲突**：任一重要声明被可定位的冲突证据否定；或仓库核查否定关键声明。
- **洗稿降权**：跨源正文最高重合 ≥55% → 可信度封顶 55，「已核实」降为「基本可信」。若事件含一手官方来源，则跳过洗稿标记，避免把对官方公告的正常转述误判为洗稿。
- **来源门面**：来源与详情统一按「一手官方优先 → 权重 → 发布时间」排序；存在一手官方来源时，标题和摘要以官方原始表述为主，不采用较晚的聚合/媒体转述作为门面。
- **重要度**：0-100 综合分 = 可信度 30% + 独立来源广度 20% + 一手信源 15% + 报道规模 10% + 核实状态 15% + 72 小时时效 10%；冲突事件再乘 0.75。卡片、详情与总览均展示，信息流可按「重要优先」排序。
- **中文翻译**：只在每轮最后执行；仅对标题/摘要中非中文的字段分批翻译并缓存到 `title_zh / summary_zh / translated_at`，已验证过的中文事件直接标记，不重复调用模型。原文标题、引文和来源保持不动，便于核查。

模型输出 `title / summary / claims / contradictions / tags`；`summary` 与字段只作为素材，最终 `status`、`confidence` 由上述规则计算。

## 信源

| 区域 | 来源 |
| --- | --- |
| 美国 · 官方/研究 | OpenAI、OpenAI Codex Releases、Anthropic Newsroom / Research、Google、Google Research、Google DeepMind、Microsoft Research、Apple ML Research、NVIDIA、AWS、Hugging Face（hf-mirror）、Hugging Face Daily Papers / Trending Models、Meta Newsroom Technology、Together AI Blog、MIT News AI、BAIR Berkeley AI Research、AI Snake Oil、ElevenLabs Blog、NASA News、GitHub（热门项目 / Blog / Changelog / Releases：vLLM、PyTorch）、arXiv（cs.AI API + cs / math / stat RSS）、OpenAI / Google DeepMind / Anthropic / Microsoft Research / NVIDIA 官方 YouTube 视频 RSS、PyTorch Foundation / Hugging Face 官方 YouTube、Runway Dev Changelog、Cursor Changelog、Google Gemini API 发布记录、Hugging Face Transformers Releases、Ollama Releases、vLLM / PyTorch / TensorFlow / LangChain 工程博客 |
| 美国 · 媒体 | The Verge AI、MIT Technology Review、Ars Technica、WIRED、CNBC、TechCrunch、IEEE Spectrum、ScienceDaily、Science、Science News、Quanta、Scientific American、Techmeme、Hacker News、Fortune、ZDNET、Android Authority、MacRumors、The Hollywood Reporter |
| 中国 · 一手 | Kimi（月之暗面）研究博客、MiniMax 研究博客、DeepSeek Change Log、Qwen 研究博客、字节跳动 Seed 博客、智谱 ZCode 更新记录、硅基流动更新公告、科学空间 · 苏剑林、国家统计局最新发布、南方科技大学新闻网 / 数学系新闻动态（HTML 索引，无 RSS） |
| 中国 · 媒体 | 量子位、新智元、IT之家、雷锋网、InfoQ 中文、钛媒体、爱范儿、智东西、AIHOT（精选 RSS / 全部动态 API / 热点榜 API）、中国新闻网（国内/国际/财经/文化/社会）、知乎热榜、澎湃新闻、36氪、观察者网（RSSHub 公共实例，失败自动切换镜像）、Sixth Tone |
| 中国 · 地区关注 | 地区观察 RSS：山东/济南、北京、上海、广东/广州/深圳、湖北/武汉/吉林/长春 |
| 欧洲 | Google DeepMind、Mistral AI News、Nature、Sifted、Tech.eu、The Decoder、France 24、BBC Technology、The Register、Heise AI、Der Spiegel Netzwelt |
| 亚洲其他 | Tech in Asia（新加坡）、Analytics India Magazine（印度）、The Economic Times Tech、ITmedia AI+（日本）、ETNews AI（韩国） |
| 开发者 · 社区 | GitHub Blog / Changelog / Releases、Hugging Face Daily Papers / Trending Models、Simon Willison、Interconnects、Latent Space（RSS）、arXiv、vLLM / PyTorch / TensorFlow / LangChain 工程博客 |
| 军事 | 观察者网、The War Zone、Defense News |
| 政治 | Politico 政治、France 24、中国新闻网国际 |
| 财经 | CNBC 经济、中国新闻网财经、Fortune |
| 文化 | The Hollywood Reporter、中国新闻网文化 |
| 科学 | Nature、Science、Science News、Quanta、Scientific American、Ars Technica Science |
| 社会 | 中国新闻网国内、中国新闻网社会、Sixth Tone |

补充调研（2026-12-20）：新增海外官方/实验室、开发者/模型框架、海外媒体与区域信源 25 个，并将现有 5 个 Google News 地区观察、5 个 YouTube 视频源和 Gemini API 更新记录切换到出站代理；其余可直接访问的来源仍走直连。试采计数为 2026-12-19/20 单日快照，不代表长期覆盖率；未接入的观察/跳过原因、代理策略与迁移说明见 [docs/SOURCE_RESEARCH_2026-12-20.md](docs/SOURCE_RESEARCH_2026-12-20.md)。

补充调研（2026-12-18）：量子位 WordPress RSS 已接入并可用；新增新智元 WordPress RSS 和科学空间（苏剑林）RSS（一手研究者博客）；机器之心公开 `/rss` 跳到数据服务页且无稳定近期订阅，李沐博客已停更，未强行接入。详见 [docs/SOURCE_RESEARCH_2026-12-18.md](docs/SOURCE_RESEARCH_2026-12-18.md)。

补充调研（2026-12-14）：B 站「产品君」的《盘点一周 AI 大事》以官方模型发布、实验室博客、X 早期信号、arXiv / GitHub / Hugging Face 为主，媒体只做二次核对。本站据此优先接入 Kimi、MiniMax、DeepSeek、Qwen 的一手发布页（无 RSS 时用官方索引/更新日志解析），并补充 Microsoft Research、Apple ML Research 等实验室博客；AIHOT 精选使用官方 RSS `https://aihot.news/feed.xml` 直连，补足 X 早期信号；X 本身因无稳定公开接口未直接接入。中国新闻网 RSS 提供国内/国际/财经/文化/社会五个通道，补足国内权威与非 AI 主题。Quanta、Science News、Ars Technica Science 补充科学类覆盖。

补充测试（2026-12-15）：AIHOT RSS 要求 gzip 响应，httpx 默认协商 gzip 后可直接读取 50 条，但 RSS 只包含编辑精选，未入选的公开动态不会出现在 RSS。已补充调用 AIHOT 官方开放接口 `GET /api/v1/items?mode=all&window=24h&limit=100&by=published` 同步全部动态，以及 `GET /api/v1/hot-topics` 同步热点榜（User-Agent `aihot-api/2.0.0`，控制调用频率，不做网页抓取）。旧域名会自动 301 到新域名。多平台热榜改为优先使用公开 JSON 接口：百度 board API、今日头条 hot-board、B站 hotword、抖音 hot search、网易 hot news flow、掘金 article rank；知乎复用已接入的 RSSHub 热榜源；微博公开接口返回 403、RSSHub 路由不稳定，暂不纳入。实现位于 `server/hotlist.py`，每轮刷新后缓存到 `meta.hotlists_json`，通过 `/api/hotlists` 提供给总览「热点榜」。知乎官方 `/rss` 当前返回空内容，热榜通过 RSSHub 公共实例 `/zhihu/hot/total` 接入并配置 3 个镜像自动切换（公共实例可能偶尔失败）。GitHub Blog / Changelog 使用官方 RSS，热门项目继续走 GitHub Search API；arXiv 新增 `rss.arxiv.org/rss/cs|math|stat` RSS。地方关注使用 Google News RSS 检索山东/济南、北京、上海、广东/广州/深圳、湖北/武汉/吉林/长春（7 天窗口）；澎湃、36氪、观察者网使用 RSSHub 公共实例镜像。军事补充观察者网、The War Zone、Defense News。南方科技大学官网与新闻网、数学系主页均未发现 RSS/Atom（`/feed/` 404、`?feed=rss2` 返回 HTML），改用新闻网与数学系新闻动态 HTML 索引采集。Xinhua / People 的旧 RSS 通道内容停留在 2025 年或缺少发布时间，未接入；Guardian、BBC 在本机网络超时，也未接入。Hugging Face 官方 feed 直连被重置，仍使用 `hf-mirror.com/blog/feed.xml`；ModelScope 首页可直连但没有稳定的 RSS/API，Artificial Analysis 在本机 HTTP 下超时，暂均未接入。2026-12-16 按媒体质量淘汰 Phys.org AI、NPR 政治、NPR 商业、NPR 文化、Variety 五个低质量或纯文本源，新增 Fortune、France 24、ZDNET、Android Authority、MacRumors、The Hollywood Reporter、Sixth Tone 七个高图源；信源 API 同时返回可用媒体数、视频数、拒绝数和媒体评分。

信源质量分级（2026-12-20 重构）：`/api/sources` 使用五维评分：采集健康度（成功率/延迟/停更/429）、内容质量（正文/日期/低信息密度）、信息增量（独立事件/原创率/重复率）、领域价值（AI 核心率或其他领域贡献）和资源成本；不再用当前权重作为评分输入。来源记录还包含出版机构、渠道角色、证据范围、内容类型、注册状态、复核时间、最近成功/延迟/HTTP 状态/条件请求缓存头；媒体质量统计仍单独返回。旧公式仅保留在按日期归档的调研记录中。新增 6 个 2026-12-20 试采通过来源的详情、完整 124 行多维审计 JSON 和调整依据见 [docs/PRELAUNCH_REFACTOR_2026-12-20.md](docs/PRELAUNCH_REFACTOR_2026-12-20.md) 与 [docs/SOURCE_AUDIT_2026-12-20.json](docs/SOURCE_AUDIT_2026-12-20.json)。

## 选择性出站代理

仅对被网络阻断或明确需要代理的少数来源使用出站代理，**默认不全局代理**。配置在本地 `.env`（仓库只保留占位符）：

```dotenv
OUTBOUND_PROXY_URL=
OUTBOUND_PROXY_TIMEOUT_SEC=30
```

- `OUTBOUND_PROXY_URL` 为空时不启用代理；真实地址/凭据只写本地 `.env`，不提交到仓库。当前代理是临时本地/私有地址，后续迁移到正式出站代理时只需替换本地环境变量，不需要改代码。
- 每个信源在 `sources.proxy_mode` 中配置 `direct`（默认，直连）/ `proxy`（走代理）/ `auto`（先直连，仅在超时或传输网络错误时重试一次代理，不对 4xx、挑战页或空响应回退）。
- 直连客户端固定 `trust_env=False`，不会继承系统环境里的 `HTTP_PROXY` / `HTTPS_PROXY` / `ALL_PROXY`；只有标记为 `proxy` 或 `auto` 回退的请求才显式使用 `OUTBOUND_PROXY_URL`，超时使用 `OUTBOUND_PROXY_TIMEOUT_SEC`。
- 现有 11 个被阻断来源（5 个 Google News 地区观察、5 个 YouTube 官方视频、`gemini_api_changelog`）改为 `proxy`；其余来源保持 `direct`。新增海外媒体/区域源按试采结果分别设置 `direct` 或 `proxy`。
- 代理配置为空时，`proxy` 来源实际回退为直连（可能继续超时）；`/api/sources` 返回每个来源的 `proxy_mode`、`last_status`、`last_error` 与质量分，`/api/bootstrap` 的 `stats.sources_ok` / `stats.sources_error` 和 `make status` 可快速查看源健康；低发布频率导致的 0 条新内容不等同于网络故障。详见 [docs/SOURCE_RESEARCH_2026-12-20.md](docs/SOURCE_RESEARCH_2026-12-20.md)。

## 成本

- 模型：`deepseek-flash`，单价 **输入 ¥0.3 / 百万 tokens，输出 ¥1.2 / 百万，缓存读 ¥0.006**。
- 每次调用写入 `llm_calls`：用途、引擎（`api` / `pi`）、输入/输出/缓存/推理 token、延迟、费用、关联事件。
- 页面 `/cost`：总花费、今日、按用途、按事件、按引擎、最近流水、每日曲线。
- 硬闸：`.env` 的 `BUDGET_STOP_CNY`（默认 85）达到后停止所有 LLM 调用；另有 `BUDGET_DAILY_CNY`（默认 3）和 `BUDGET_CYCLE_CNY`（默认 0.5）日/周期软硬上限，采集继续。
- 智能合并：`merge_with_llm` 记录 `stories.merge_checked_at`，只对新增或更新过的单源事件调用模型；未变化条目不再每轮重复消耗。详见 `docs/COST_CONTROL.md`。
- 翻译：只翻译 `verified`、`mostly`、`disputed` 或 `开源项目` 事件，跳过大量未核实噪声；每轮最多处理 `MAX_TRANSLATE_PER_CYCLE` 条（默认 80），每批 10 条，摘要截断 800 字符。
- 事件详情页显示该事件累计核查成本；仓库卡片显示深查成本。

实测单事件核查约 **¥0.002–0.007**；单个仓库 pi 深查约 **¥0.003**（小仓库）。当前周期费用通常 **¥0.01–0.05**，日费用上限默认 **¥3**；前端只保留花费与流水。2026-12-19 快照累计约 **¥8.0**，此前 `cluster_merge` 874 次调用约占 **¥2.70**，开启合并缓存后未变化事件不会再重复调用。

## 关键词

关键词由后台维护，`/keywords` 只读展示为知识图谱；点击节点或右侧「继续联想」把信息流切到该词，属于纯前端筛选，不写库、不触发采集。

图谱根主题仅保留六个规范领域：AI、科技、财经、政治、社会、文化。原数学/科学归入科技，经济归入财经，军事归入政治，区域/其他归入社会。二级词覆盖 AI 技术/安全/产品、科技基础设施与数学/科学学科（含数学系/南科大数学系/南方科技大学数学系）、政治制度与外交、财经与量化（经济就业、财经新闻、量化投资/交易/私募、因子投资、统计套利、高频交易、算法交易、对冲基金、A股/港股/美股、债券/期货/期权、财报/IPO、央行等）、文化内容形态、社会民生（含南方科技大学/南科大/SUSTech、地方区域如山东/济南、北京、上海、广东/广州/深圳、湖北/武汉、吉林/长春及成都/重庆/西安/杭州/南京/苏州/天津/郑州/合肥/长沙/青岛/沈阳/大连/厦门/哈尔滨/昆明）和军事（国防/军队/军工/武器装备/国际冲突等）共 100+ 词条。根主题命中汇总其所有子孙；根主题之间的虚线来自事件共现。

右侧「继续联想」同时提供两类结果：**图谱**（与当前节点共现的已收录词，点击可在图谱中继续跳转）和**候选**（事件中高频出现但尚未收录的标签，点击可直接筛选信息流）。关键词集合变化时，会一次性把新增关键词回填到历史事件标签中。

关键词参与：

- 通用科技源（IT之家、CNBC、TechCrunch、Sifted、Tech.eu、Tech in Asia、AIM、钛媒体、爱范儿等）按「AI 基础词 + 当前启用的关键词」过滤；新增数学、就业等词后下一轮生效；
- 事件标签匹配与前端筛选。

新增/停用请改 `server/db.py` 的种子或直接改数据库；下一轮采集自然生效，不会打断循环。核心专业信源始终全量采集。

## 媒体与多模态
- 采集阶段从 RSS `media:content`、`media:thumbnail`、enclosure、正文图片、`og:image`、`<video>`、视频 provider iframe 中提取媒体候选；每条来源最多保留 8 个候选。
- 图片下载后使用 Pillow 校验真实格式和尺寸；低于 240×160、小于 2KB、超过 4800 万像素、宽高比极端、SVG、静态小 GIF、URL 中的图标/头像/emoji/追踪像素/logo/占位图等低质素材会被标记拒绝，不再进入前端媒体列表。
- 视频和嵌入视频统一尝试下载到本地；直接视频先用 httpx,超过直连限制或嵌入视频改用 `yt-dlp`,默认最高 720p、单文件上限 80MB、超时 60 秒。下载后使用 ffprobe 校验,低于 320×180、短于 2 秒、小于 50KB 或读取失败会被拒绝。
- YouTube 嵌入受反爬限制,未配置 `YTDLP_COOKIES_FILE` 或 `YTDLP_COOKIES_FROM_BROWSER` 时快速标记失败并排除;Bilibili 等其他 provider 直接由 yt-dlp 下载。下载失败的链接型媒体不进入 API,避免调用方拿到无本地文件的链接。
- 数据库记录 `width`、`height`、`duration`、`quality_score`、`MIME`、字节数、状态和本地路径;API 只返回 `status=cached` 且存在本地文件的媒体,前端不再渲染 iframe 或远程视频。
- 列表类接口(总览、事件列表、世界、信息流事件条目及其嵌套 `story`)不返回完整 `media` 数组,只返回摘要字段:`media_count`(可用本地媒体数)、`video_count`(可用本地视频数)、`cover_url`(首个可用本地图片,无则为空字符串)、`cover_kind`(`image` 或空字符串)。统一信息流的热榜条目同样返回这四个零值/空字段,字段结构保持一致。
- 完整 `media` 数组只在事件详情 `GET /api/stories/{id}`（最多 24 项）和简报 `GET /api/digest`（不截断，按本地媒体质量排序返回全部）中返回。
- 每个媒体项共享字段：`id`、`url`、`original_url`、`local`、`kind`、`mime`、`width`、`height`、`duration`、`quality_score`、`bytes`、`status`、`alt`、`caption`、`source_url`、`source_name`。
- 媒体 `url` 统一为相对路径 `/media/<local_path>`，前端与 agent 需相对 API Base URL（或页面 origin）解析后使用；`original_url` 保留原始来源 URL，`local` 恒为 true。
- 媒体按事件合并去重，视频优先展示，图片和视频使用同一套左右切换轮播，详情页和简报页复用。
- 历史媒体可使用 `make audit-media` 重新校验，拒绝项会同步删除本地缓存文件；历史新闻补齐媒体可运行 `make backfill-media`；补下载视频可运行 `make download-videos`。

## 目录

```
server/
  app.py          FastAPI + SPA 静态服务、统一错误/响应模型
  api_models.py   契约版本、统一错误包和核心接口模型
  source_registry.py 结构化信源注册、角色/证据范围/调度策略
  worker.py       后台循环（默认 30 分钟）
  pipeline.py     单轮：采集 → 聚类 → 核查 → 仓库 → 翻译 → 入库
  media.py        媒体提取 / 下载缓存 / story 聚合
  ingest.py       RSS / HN / arXiv / GitHub / 官方页面解析
  cluster.py      事件聚类、热度、洗稿检测
  verify.py       声明抽取、引文落地、规则判定
  translate.py    批量标题/摘要中文翻译与缓存
  digest.py       每日 / 每周精简简报
  candidates.py   完整选题候选池、分阶段统计和日期待查
  dates.py        北京时间自然日与日期来源判定
  date_audit.py   历史日期回填预览、审计和回滚
  agent_prompt.py 统一 agent 提示词与接口说明
  wordcloud.py    词云分词、停用词过滤、热点词统计与缓存
  resources/      内置停用词表 `stopwords.txt`（随仓库提供，不依赖外部路径）
  repo_verify.py  GitHub 元数据、浅克隆、pi agent
  llm.py          DeepSeek API / pi 子进程、成本记账、预算闸
  db.py           SQLite schema、关键词与信源种子、迁移与快照触发器
  source_audit.py 五维信源审计、建议权重与只读命令
  geo.py          世界地图国家坐标
web/src/          React 前端（bun build；总览 / 信息流 / 详情 / 关键词 / 信源 / 成本）
data/             SQLite、日志、仓库缓存（gitignored）
scripts/          start / stop / status
```

## API

当前精简为 20 个只读 JSON 接口，不再保留重复别名、冗余热榜/列表和远端存储接口：

- 公共调试入口：`/docs`、`/redoc`、`/openapi.json`。所有错误统一为 `{detail,error:{code,message,field,retryable,request_id}}`。
- 候选接口支持 `publisher`、`subject`、`product` 过滤；分页可携带 `snapshot_version`，过期返回 409。

- `GET /api/search?q=...&limit=20` 全站搜索:事件、原始报道、声明与信源。
- `GET /api/feed` 统一信息流（事件 + GitHub 项目 + 热榜；支持 `status category keyword country q window sort min_importance min_confidence limit offset`；列表只带媒体摘要）。
  - `GET /api/stories/{id}` 事件详情（声明、证据、来源、仓库、完整本地 `media` 与核验状态；`detail_url`/`url` 明确区分 API 与网页入口）。
  - `GET /api/stories/batch?ids=...&view=list|full` 批量读取最多 20 个事件；`view=list` 为轻量字段，不返回完整 claims/media。
- `GET /api/digest?period=daily|weekly&date=YYYY-MM-DD` 每日/每周简报。省略 `date` 时日报默认 Asia/Shanghai 前一自然日、周报默认当天；日报为当天自然日，周报为以 `date` 为锚点的最近 7 个自然日（含锚点，`start_date=date-6`、`end_date=date`、`window_hours=168`，`label`/`range_label` 为 `YYYY-MM-DD ~ YYYY-MM-DD`）。**不再按条数截断**：AI 只保留核心事件（低置信度或仅通用 AI 标签的边缘误分类回退到非 AI 领域，真实 AI 边缘语义保留在候选接口审计），主题内按 `rank_score`（重要度、来源权重、机构/来源多样性、GitHub/Hugging Face 优先位）排序；返回该窗口全部符合条件事件、全部支持 claims 和每个事件的完整本地媒体及媒体摘要字段。`sections` 固定顺序为 AI、科技、财经、政治、社会、文化、前沿、热榜并省略空分组，顶层返回 `story_count`、`editorial_count`、`research_count`、`hot_count` 等计数；可信前沿条目附带 claims/媒体/摘要，未核实 curated 条目保持空；热榜为独立 `kind=hot` 分组，条目带 `captured_at` 抓取时间与 `hot:<platform>:<id>` 身份，历史刊期（含周报起止日期）读取对应每日快照。
- `GET /api/digest/candidates` 完整选题候选池（分页、去重/公告分组、快照版本、统计；`mode=date_review` 获取日期待查，不再另设端点）。详见 [docs/DIGEST_CANDIDATES.md](docs/DIGEST_CANDIDATES.md)。
- `GET /api/bootstrap` 首页聚合（事件、统计、信源、预算、热榜摘要）。
- `GET /api/sources` 信源状态、规范主题、质量分和媒体统计。
- `GET /api/keyword-graph` 关键词知识图谱。
- `GET /api/wordcloud?hours=24` 近期热词词云。
- `GET /api/world` 全球国家分布和多国共同报道。
- `GET /api/cost` 成本账本。
- `GET /api/audit?kind=evidence|sources&days=14` 只读审计：`kind=evidence` 历史独立来源复核，`kind=sources` 信源 AI 核心相关性。
- `GET /api/vectors/status` 本地向量索引状态。
- `GET /api/vectors/map?domain=&limit=800` 事件语义地图、聚类和领域分布。
- `GET /api/vectors/related/{story_id}?limit=10&same_domain=false` 语义相关文章。
- `GET /api/vectors/search?q=...&domain=&limit=10` 本地向量语义检索。
- `GET /api/agent/prompt` 下游模型提示词；`GET /api/agent/meta` 返回 Base URL、契约版本、文档与示例。
- `GET /api/health` 服务、预算、本地媒体和向量索引状态；`/docs` 与 `/openapi.json` 提供统一契约。
- 媒体通过本地 `GET /media/<local_path>` 提供。

存储全部在本地：SQLite 保存事件、条目、证据、日期、媒体索引和向量；`data/media` 保存图片视频原始字节。向量由本地配置的私有 embedding 服务生成，仅用于领域正交化、聚类、地图和语义检索，不再使用远端知识库存储。详见 [docs/VECTORS.md](docs/VECTORS.md)。AI 简报核心相关性规则见 [docs/AI_DAILY_QUALITY.md](docs/AI_DAILY_QUALITY.md)。

## 边界与已知限制

- 付费墙/反爬站点可能只拿到标题与摘要；这类来源无法提供正文引文，会被降权。
- 日期的可信度与核实状态分开计算。无可信发布日期的事件不进入候选默认主榜，按首次发现日进入日期待查列表；当前生产快照仅对 8 条 Kimi 旧记录运行了只读预览，未执行批量日期改写。`make date-preview` 可复现预览，`uv run python -m server.date_audit apply` 与 `rollback --run <id>` 可回滚。
- `make test` 运行离线回归测试（当前 81 项）；覆盖提示词占位符、OpenAPI/错误包、快照 409、批量详情、日期 Python/SQL 一致性、未来日期与部分日期、来源注册/独立调度/退避、五维来源审计、预印本自述降级、历史热榜快照、RSS 304/429，以及此前全部证据独立性、冲突、更新日志、去重、向量和媒体用例。
- 历史 verified 的独立来源复核结果当前为 219 条中 71 条建议状态变化；优先复查集 64 条（同源 53、独立 6、无法判定 5）。这些是当前快照的只读诊断，不直接批量改写历史状态。
- 信源试采、预算影响、迁移与回滚步骤、下游调用示例和七天快照对照见 [docs/ROUND2_DELIVERY.md](docs/ROUND2_DELIVERY.md)；上线前重构、性能前后对比、信源/权重调整、Breaking changes 和回滚见 [docs/PRELAUNCH_REFACTOR_2026-12-20.md](docs/PRELAUNCH_REFACTOR_2026-12-20.md)。
- 本地向量由 `make embed` 增量生成，`make vectors-status` 查看索引状态，`make vectors-rebuild` 重建领域正交向量、聚类和语义地图；私有 embedding 地址只配置在本地 `.env` 的 `EMBED_BASE_URL`，不写入对外文档或提交到仓库。详见 [docs/VECTORS.md](docs/VECTORS.md)。
- 「已核实」是规则下的机器判定，不是终审；所有引文都可回看原文链接。
- 默认监听 `0.0.0.0` 供校园网访问；API 为只读且无鉴权，请勿做公网端口转发。如需公网部署，请在前面加反向代理与访问控制。
- `data/`、`.env` 已在 `.gitignore` 中；公开仓库前不要把本地数据库、日志、API key、出站代理地址/凭据或缓存提交进去。
