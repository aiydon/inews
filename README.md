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
- `/digest` 简报：按每日 / 每周与指定日期区间汇总，合并为 AI、科技、财经、政治、社会、文化 6 个领域（科学与数学并入科技，经济并入财经，军事并入政治，区域并入社会；开源项目与热榜按语义归入对应领域）；每个事件带最多 12 项媒体的 `media` 数组与摘要字段；支持领域标签切换，页面只展示简报内容。
- `/agent` 提示词：统一列出全部数据接口和输出规范，由 agent 自行决定数据范围与输出形式。
- `/keywords` 关键词：只读知识图谱，11 个领域向下派生，每个领域和词条支持一步、多步、实时联想；点击节点或联想词进入信息流筛选。
- `/story/<id>` 详情：声明、代码仓库、聚合来源分标签查看；含最多 24 项图片/视频媒体轮播；左侧全局导航固定，侧栏显示下一轮时间。

- `make run-once`：前台跑一轮采集 + 核查，便于调试。
- `make logs`：跟踪 API / worker 日志。
- `make check`：TypeScript 类型检查 + Python 编译检查。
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
  A[45 个信源并发采集] --> B[URL/标题去重]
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
| 美国 · 官方/研究 | OpenAI、Anthropic Newsroom、Google、Google DeepMind、Microsoft Research、Apple ML Research、NVIDIA、AWS、Hugging Face（hf-mirror）、MIT News AI、GitHub（热门项目 / Blog / Changelog）、arXiv（cs.AI API + cs / math / stat RSS）、OpenAI / Google DeepMind / Anthropic / Meta AI / Microsoft Research / NVIDIA 官方 YouTube 视频 RSS、Runway Dev Changelog、Cursor Changelog、Google Gemini API 发布记录、Hugging Face Transformers Releases、Ollama Releases |
| 美国 · 媒体 | The Verge AI、MIT Technology Review、Ars Technica、WIRED、CNBC、TechCrunch、IEEE Spectrum、ScienceDaily、Science、Science News、Quanta、Techmeme、Hacker News、Fortune、ZDNET、Android Authority、MacRumors、The Hollywood Reporter |
| 中国 · 一手 | Kimi（月之暗面）研究博客、MiniMax 研究博客、DeepSeek Change Log、Qwen 研究博客、字节跳动 Seed 博客、智谱 ZCode 更新记录、硅基流动更新公告、科学空间 · 苏剑林、南方科技大学新闻网 / 数学系新闻动态（HTML 索引，无 RSS） |
| 中国 · 媒体 | 量子位、新智元、IT之家、雷锋网、InfoQ 中文、钛媒体、爱范儿、智东西、AIHOT（精选 RSS / 全部动态 API / 热点榜 API）、中国新闻网（国内/国际/财经/文化/社会）、知乎热榜、澎湃新闻、36氪、观察者网（RSSHub 公共实例，失败自动切换镜像）、Sixth Tone |
| 中国 · 地区关注 | 地区观察 RSS：山东/济南、北京、上海、广东/广州/深圳、湖北/武汉/吉林/长春 |
| 欧洲 | Google DeepMind、Nature、Sifted、Tech.eu、The Decoder、France 24 |
| 亚洲其他 | Tech in Asia（新加坡）、Analytics India Magazine（印度） |
| 军事 | 观察者网、The War Zone、Defense News |
| 政治 | Politico 政治、France 24、中国新闻网国际 |
| 财经 | CNBC 经济、中国新闻网财经、Fortune |
| 文化 | The Hollywood Reporter、中国新闻网文化 |
| 科学 | Nature、Science、Science News、Quanta、Ars Technica Science |
| 社会 | 中国新闻网国内、中国新闻网社会、Sixth Tone |

补充调研（2026-12-18）：量子位 WordPress RSS 已接入并可用；新增新智元 WordPress RSS 和科学空间（苏剑林）RSS（一手研究者博客）；机器之心公开 `/rss` 跳到数据服务页且无稳定近期订阅，李沐博客已停更，未强行接入。详见 [docs/SOURCE_RESEARCH_2026-12-18.md](docs/SOURCE_RESEARCH_2026-12-18.md)。

补充调研（2026-12-14）：B 站「产品君」的《盘点一周 AI 大事》以官方模型发布、实验室博客、X 早期信号、arXiv / GitHub / Hugging Face 为主，媒体只做二次核对。本站据此优先接入 Kimi、MiniMax、DeepSeek、Qwen 的一手发布页（无 RSS 时用官方索引/更新日志解析），并补充 Microsoft Research、Apple ML Research 等实验室博客；AIHOT 精选使用官方 RSS `https://aihot.news/feed.xml` 直连，补足 X 早期信号；X 本身因无稳定公开接口未直接接入。中国新闻网 RSS 提供国内/国际/财经/文化/社会五个通道，补足国内权威与非 AI 主题。Quanta、Science News、Ars Technica Science 补充科学类覆盖。

补充测试（2026-12-15）：AIHOT RSS 要求 gzip 响应，httpx 默认协商 gzip 后可直接读取 50 条，但 RSS 只包含编辑精选，未入选的公开动态不会出现在 RSS。已补充调用 AIHOT 官方开放接口 `GET /api/v1/items?mode=all&window=24h&limit=100&by=published` 同步全部动态，以及 `GET /api/v1/hot-topics` 同步热点榜（User-Agent `aihot-api/2.0.0`，控制调用频率，不做网页抓取）。旧域名会自动 301 到新域名。多平台热榜改为优先使用公开 JSON 接口：百度 board API、今日头条 hot-board、B站 hotword、抖音 hot search、网易 hot news flow、掘金 article rank；知乎复用已接入的 RSSHub 热榜源；微博公开接口返回 403、RSSHub 路由不稳定，暂不纳入。实现位于 `server/hotlist.py`，每轮刷新后缓存到 `meta.hotlists_json`，通过 `/api/hotlists` 提供给总览「热点榜」。知乎官方 `/rss` 当前返回空内容，热榜通过 RSSHub 公共实例 `/zhihu/hot/total` 接入并配置 3 个镜像自动切换（公共实例可能偶尔失败）。GitHub Blog / Changelog 使用官方 RSS，热门项目继续走 GitHub Search API；arXiv 新增 `rss.arxiv.org/rss/cs|math|stat` RSS。地方关注使用 Google News RSS 检索山东/济南、北京、上海、广东/广州/深圳、湖北/武汉/吉林/长春（7 天窗口）；澎湃、36氪、观察者网使用 RSSHub 公共实例镜像。军事补充观察者网、The War Zone、Defense News。南方科技大学官网与新闻网、数学系主页均未发现 RSS/Atom（`/feed/` 404、`?feed=rss2` 返回 HTML），改用新闻网与数学系新闻动态 HTML 索引采集。Xinhua / People 的旧 RSS 通道内容停留在 2025 年或缺少发布时间，未接入；Guardian、BBC 在本机网络超时，也未接入。Hugging Face 官方 feed 直连被重置，仍使用 `hf-mirror.com/blog/feed.xml`；ModelScope 首页可直连但没有稳定的 RSS/API，Artificial Analysis 在本机 HTTP 下超时，暂均未接入。2026-12-16 按媒体质量淘汰 Phys.org AI、NPR 政治、NPR 商业、NPR 文化、Variety 五个低质量或纯文本源，新增 Fortune、France 24、ZDNET、Android Authority、MacRumors、The Hollywood Reporter、Sixth Tone 七个高图源；信源 API 同时返回可用媒体数、视频数、拒绝数和媒体评分。

信源质量分级：`/api/sources` 按时效、30 日更新频率、权威性和可用性计算 0-100 分，分为 A 优质 / B 稳定 / C 观察 / D 低质，同时返回媒体总数、可用媒体数、视频数、拒绝数、平均图片质量分和媒体分级；质量分基于 Pillow/ffprobe 校验后的分辨率与规范，低清图片、图标/追踪像素/logo、短视频等被拒绝项不计入可用媒体。本轮删除长期停更的环球时报（1 条）；南方科技大学数学系新闻因官方相关但低频评为 C 观察保留。HTML 索引源现在从标题上下文和文章页提取真实发布日期，南科大数学系国自然基金新闻已回填为 2026-08-28。

## 成本

- 模型：`deepseek-flash`，单价 **输入 ¥0.3 / 百万 tokens，输出 ¥1.2 / 百万，缓存读 ¥0.006**。
- 每次调用写入 `llm_calls`：用途、引擎（`api` / `pi`）、输入/输出/缓存/推理 token、延迟、费用、关联事件。
- 页面 `/cost`：总花费、今日、按用途、按事件、按引擎、最近流水、每日曲线。
- 硬闸：`.env` 的 `BUDGET_STOP_CNY`（默认 85）达到后停止所有 LLM 调用；采集继续。
- 翻译：每轮末尾最多处理 `MAX_TRANSLATE_PER_CYCLE`（默认 80）条未翻译事件，每批 10 条并缓存；仅翻译中文缺失的标题/摘要字段，预计单条成本远低于核查。
- 事件详情页显示该事件累计核查成本；仓库卡片显示深查成本。

实测单事件核查约 **¥0.002–0.007**；单个仓库 pi 深查约 **¥0.003**（小仓库）。按每 30 分钟一轮、每轮 12 个事件 + 3 个仓库估算，日成本约 **¥1–2**。前端不再展示预算进度条，只保留花费与流水。

## 关键词

关键词由后台维护，`/keywords` 只读展示为知识图谱；点击节点或右侧「继续联想」把信息流切到该词，属于纯前端筛选，不写库、不触发采集。

图谱根主题：AI、数学、政治、经济、财经、文化、科技、科学、社会、区域、军事。二级词覆盖 AI 技术/安全/产品、数学基础学科（含数学系/南科大数学系/南方科技大学数学系）、政治制度与外交、经济就业、财经与量化（财经新闻、量化投资/交易/私募、因子投资、统计套利、高频交易、算法交易、对冲基金、A股/港股/美股、债券/期货/期权、财报/IPO、央行等）、文化内容形态、科技基础设施、科学学科、社会民生（含南方科技大学/南科大/SUSTech）、地方区域（含山东/济南、北京、上海、广东/广州/深圳、湖北/武汉、吉林/长春及成都/重庆/西安/杭州/南京/苏州/天津/郑州/合肥/长沙/青岛/沈阳/大连/厦门/哈尔滨/昆明）和军事（国防/军队/军工/武器装备/国际冲突等）共 100+ 词条。根主题命中汇总其所有子孙；根主题之间的虚线来自事件共现。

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
- 完整 `media` 数组只在事件详情 `GET /api/stories/{id}`（最多 24 项）和简报 `GET /api/digest`（每事件最多 12 项）中返回，避免单个聚合事件媒体过多。
- 每个媒体项共享字段：`id`、`url`、`original_url`、`local`、`kind`、`mime`、`width`、`height`、`duration`、`quality_score`、`bytes`、`status`、`alt`、`caption`、`source_url`、`source_name`。
- 媒体 `url` 统一为相对路径 `/media/<local_path>`，前端与 agent 需相对 API Base URL（或页面 origin）解析后使用；`original_url` 保留原始来源 URL，`local` 恒为 true。
- 媒体按事件合并去重，视频优先展示，图片和视频使用同一套左右切换轮播，详情页和简报页复用。
- 历史媒体可使用 `make audit-media` 重新校验，拒绝项会同步删除本地缓存文件；历史新闻补齐媒体可运行 `make backfill-media`；补下载视频可运行 `make download-videos`。

## 目录

```
server/
  app.py          FastAPI + SPA 静态服务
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
  db.py           SQLite schema、关键词与信源种子
  geo.py          世界地图国家坐标
web/src/          React 前端（bun build；总览 / 信息流 / 详情 / 关键词 / 信源 / 成本）
data/             SQLite、日志、仓库缓存（gitignored）
scripts/          start / stop / status
```

## API

- `GET /api/bootstrap` 首页聚合（事件、统计、信源、预算；事件带 `media_count/video_count/cover_url/cover_kind` 摘要字段，不含完整 `media`）
- `GET /api/feed?status=&window=&category=&q=&keyword=&country=&min_confidence=&min_importance=&sort=` 统一信息流（事件 + GitHub 项目 + 热榜；每条 item 都包含 `kind/title/summary/category/status/importance/confidence/published_at/url/source_names`，事件条目额外带 `media_count/video_count/cover_url/cover_kind` 摘要字段，热榜条目同样带四个零值/空摘要字段；结构体里保留 `story` / `hot` 原始对象且 `story` 内也带相同媒体摘要；GitHub 项目摘要来自 README；热榜历史首次/最近时间和持续次数持久化在 `hot_items`）
- `GET /api/digest?period=daily|weekly&date=YYYY-MM-DD` 每日/每周精简简报（保留旧默认日期和字段；按可信发布日期、领域归类、关键声明、来源、媒体数组，含 GitHub 项目与热榜；每个事件的 `media` 最多 12 项）
- `GET /api/digest/candidates?date=YYYY-MM-DD&topic=AI&status=verified,mostly&sort=diverse&limit=50&offset=0` 完整选题候选池。默认日期为北京时间昨天，完整窗口内先领域判断、核心/边缘相关性过滤、日期可信度过滤、同状态去重、跨标题同公告可逆分组、状态统计，再排序分页；返回 `snapshot_version`、`total`、`total_before_pagination`、`count`、`has_more`、事件列表和分阶段 `stats`。支持 `relevance=core|edge|all`、`view=list`/`light=1`。日期待查用 `mode=date_review` 或 `GET /api/digest/date-review` 按首次发现日读取。详见 [docs/DIGEST_CANDIDATES.md](docs/DIGEST_CANDIDATES.md) 和 [docs/ROUND2_DELIVERY.md](docs/ROUND2_DELIVERY.md)。
- `GET /api/audit/evidence` 历史 verified 独立来源只读复核清单（修正前后独立来源数、建议状态、原因和优先复查标记，不修改数据）
- `GET /api/audit/sources?days=14` 信源 AI 核心相关性只读审计（核心/边缘数量、核心率和建议动作）
- `GET /api/search?q=...&mode=hybrid&prefix=/inews/knowledge&limit=20` / `GET /api/iknow/search` 检索 iknow `/inews/knowledge` 知识卡和日报；`GET /api/iknow/status` 查看本地媒体与知识同步状态
- 分层存储：本地 SQLite 保存全部事件/来源/证据/日期元数据和新闻原文，本地 `data/media` 保存图片视频原始字节（约 2.2GB，直接由本地文件服务）；iknow 只保存 `/inews/knowledge/stories/<日期>.md`（verified/mostly 每日合并知识卡）与 `/inews/knowledge/digests/<日期>.md`（日报）。不再把逐条原文、历史归档或媒体写入 iknow，避免元数据和 embedding 噪声。详见 [docs/IKNOW_STORAGE.md](docs/IKNOW_STORAGE.md)。
- AI 简报只保留核心 AI 事件：普通消费电子、政治人物听证、仅含通用 AI 标签/摘要背景提及不会进入 AI 分组；边缘事件保留在候选 `relevance=edge|all`。GitHub Copilot 与 Hugging Face 官方 AI 更新有核查队列和简报展示优先位。详见 [docs/AI_DAILY_QUALITY.md](docs/AI_DAILY_QUALITY.md)。
- `GET /api/agent/prompt` 返回完整 agent 提示词，包含全部数据接口、日期可信度、候选分页和输出规范
- `GET /api/stories?status=&window=&category=&q=&keyword=&country=&min_confidence=&min_importance=` 事件列表（支持可信度/重要度阈值；每项带 `media_count/video_count/cover_url/cover_kind` 摘要，不含完整 `media`）
- `GET /api/world` 全球国家分布、信源清单、多国共同报道（总览使用；事件条目带媒体摘要字段）
- `GET /api/hot-topics` AIHOT 热点榜（来自已同步的开放接口热点榜数据）
- `GET /api/hotlists` 多平台热榜缓存（百度/今日头条/B站/抖音/网易/掘金/知乎，来源为公开 JSON 接口或已有知乎 RSSHub 同步结果）
- `GET /api/wordcloud?hours=24` 近期热词词云（1-168 小时，使用内置停用词表去噪）
- `GET /api/stories/{id}` 事件详情（声明、证据、来源、仓库、完整 `media` 数组，最多 24 项）
- `GET /api/cost` 成本账本
- `GET /api/keyword-graph` 关键词知识图谱（节点、父子/共现边、联想词）
- `GET /api/sources`
- `GET /api/health`

## 边界与已知限制

- 付费墙/反爬站点可能只拿到标题与摘要；这类来源无法提供正文引文，会被降权。
- 日期的可信度与核实状态分开计算。无可信发布日期的事件不进入候选默认主榜，按首次发现日进入日期待查列表；当前生产快照仅对 8 条 Kimi 旧记录运行了只读预览，未执行批量日期改写。`make date-preview` 可复现预览，`uv run python -m server.date_audit apply` 与 `rollback --run <id>` 可回滚。
- `make test` 运行离线回归测试（当前 25 项）；覆盖北京时间日界、跨年、延迟入库、缺失和仅更新时间、回退日期冲突、独立来源与同公司跨渠道、非支持引文、跨状态同标题冲突、更新日志多锚点/修订/重放/跨源转载、同厂商独立事件、稳定排序、空结果、状态隔离、主体/出版机构/供应商集中度、核心与边缘相关性、轻量列表和日期/身份审计回滚。
- 历史 verified 的独立来源复核结果当前为 219 条中 71 条建议状态变化；优先复查集 64 条（同源 53、独立 6、无法判定 5）。这些是当前快照的只读诊断，不直接批量改写历史状态。
- 信源试采、预算影响、迁移与回滚步骤、下游调用示例和七天快照对照见 [docs/ROUND2_DELIVERY.md](docs/ROUND2_DELIVERY.md)。
- iknow 知识同步使用 `make iknow-sync`、`make iknow-status`；离线测试、语义检索评估结论和本地/远端边界见 [docs/IKNOW_STORAGE.md](docs/IKNOW_STORAGE.md)。
- 「已核实」是规则下的机器判定，不是终审；所有引文都可回看原文链接。
- 默认监听 `0.0.0.0` 供校园网访问；API 为只读且无鉴权，请勿做公网端口转发。如需公网部署，请在前面加反向代理与访问控制。
- `data/`、`.env` 已在 `.gitignore` 中；公开仓库前不要把本地数据库、日志、API key 或缓存提交进去。
