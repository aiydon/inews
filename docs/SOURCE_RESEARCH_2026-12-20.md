# 海外官方、媒体、区域与开发者信源调研（2026-12-20）

本记录覆盖 2026-12-19/20（北京时间）对海外官方/实验室、开发者/模型框架、海外媒体、区域科技/科学媒体和社区来源的一次性试采，以及现有被阻断来源的直连/代理分流结果。所有计数都是该次快照和 7 日窗口 `2026-12-12 ~ 2026-12-19` 内的观察值，**不是长期覆盖率或可用性保证**。

## 1. 试采口径

- **时间**：2026-12-19 17:00–17:25 UTC（北京时间 2026-12-20 01:00–01:25）；7 日窗口为 `2026-12-12T17:00Z` 至快照时刻，未来日期条目排除。
- **直连 vs 代理**：每个候选分别用直连和临时本地/私有 HTTP 代理探测；文档不记录代理地址。结果只区分 `direct`（直连可用）、`proxy`（直连超时/被阻断，代理可用）和 `auto`（先直连，仅传输/超时错误时回退代理）。
- **计数**：`返回 / 近 7 日` 中，`返回` 是 feed 或索引当次返回的条目数（RSS 通常只保留最近 10/15/20/50/100 条，不是历史总量）；`近 7 日` 是按可解析日期落在窗口内的条目数，HTML 索引按唯一文章链接计。GitHub Releases 不做 7 日截断，接入时通过 `max_items` 限制回填；Hugging Face API 按当次请求 `limit` 计。
- **解析器**：表中 `rss`/`atom` 走通用 feed 解析，`github_releases` 走 GitHub Releases API，`hf_daily_papers`/`hf_models` 走 Hugging Face JSON API，`html_links` 为 HTML 索引 + 文章页日期回填。
- **其它**：AI 相关性由 `server.ingest.is_ai_relevant()` 观察，非英文关键词会低估 AI 条目数；试采只做 HTTP 探测和解析验证，不改变核验标准。

## 2. 本轮新增接入的来源（25 个）

| 来源 key | 名称 | 解析器 | 返回 / 近 7 日（快照） | proxy_mode |
| --- | --- | --- | ---: | --- |
| `anthropic_research` | Anthropic Research | `html_links` | 23 / 5 | `direct` |
| `mistral_news` | Mistral AI News | `rss` | 100 / 1 | `proxy` |
| `google_research` | Google Research Blog | `rss` | 100 / 5 | `proxy` |
| `meta_newsroom_tech` | Meta Newsroom · Technology & Innovation | `rss` | 10 / 2 | `direct` |
| `together_blog` | Together AI Blog | `rss` | 100 / 2 | `direct` |
| `hf_daily_papers` | Hugging Face Daily Papers | `hf_daily_papers` | 50 / 47 | `proxy` |
| `hf_models_trending` | Hugging Face Trending Models | `hf_models` | 50 / 15 | `proxy` |
| `youtube_pytorch` | PyTorch Foundation · YouTube | `atom` | 15 / 15 | `proxy` |
| `youtube_huggingface` | Hugging Face · YouTube | `atom` | 15 / 1 | `proxy` |
| `vllm_blog` | vLLM Blog | `rss` | 50 / 8 | `direct` |
| `pytorch_blog` | PyTorch Blog | `rss` | 10 / 5 | `direct` |
| `tensorflow_blog` | TensorFlow Blog | `rss` | 25 / 1 | `proxy` |
| `langchain_blog` | LangChain Blog | `rss` | 100 / 40 | `direct` |
| `simonwillison_ai` | Simon Willison · AI | `rss` | 30 / 6 | `direct` |
| `interconnects` | Interconnects | `rss` | 20 / 3 | `direct` |
| `latent_space_rss` | Latent Space（原生 RSS） | `rss` | 20 / 11 | `direct` |
| `gh_vllm` | vLLM Releases | `github_releases` | 30 / 0 | `direct` |
| `gh_pytorch` | PyTorch Releases | `github_releases` | 30 / 1 | `direct` |
| `bbc_tech` | BBC News · Technology | `rss` | 21 / 15 | `proxy` |
| `register_home` | The Register（home feed） | `rss` | 50 / 50 | `proxy` |
| `heise_ai` | Heise online · Künstliche Intelligenz | `rss` | 100 / 83 | `proxy` |
| `itmedia_aiplus` | ITmedia AI＋ | `rss` | 20 / 20 | `direct` |
| `etnews_ai` | 전자신문 ETNews · AI | `rss` | 50 / 50 | `direct` |
| `economictimes_tech` | The Economic Times · Tech | `rss` | 50 / 50 | `proxy` |
| `sciam` | Scientific American | `rss` | 50 / 30 | `direct` |

补充说明：

- `anthropic_research` 索引卡片使用缩写日期（如 `Dec 17, 2026`），部分文章通过 JSON-LD `datePublished` 回填；`anthropic_news` 只解析 `/news/`，研究页仍存在内容缺口。
- `hf_daily_papers` 列表不严格按时间排序，需按日期过滤/排序；`hf_models_trending` 的 `createdAt` 可靠，但包含 GGUF/量化/uncensored 等衍生仓库，接入时过滤衍生模型噪声并控制条数。
- `register_home`、`economictimes_tech` 等宽泛科技 feed 需要走 AI 相关性过滤；`heise_ai`、`langchain_blog`、`etnews_ai` 等高频来源通过 `max_items` 控制单轮量。
- `bbc_tech` 等 feed 中的追踪参数可能保留在 canonical URL 中，当前依赖标题指纹和规范化去重；`sciam`、`itmedia_aiplus`、`etnews_ai` feed 没有图片，文章页仍可做正文/媒体补全。
- GitHub API 为未认证调用（每小时 60 次），只新增 `gh_vllm` 和 `gh_pytorch` 两个 Releases 源；`gh_pytorch` 的旧版本跨度较大，必须限制 `max_items`。

## 3. 现有被阻断来源切换代理

2026-12-19 快照中 93 个配置源里 82 个 `ok`、11 个 `error`（均为直连 `ConnectTimeout`）。直连 TCP 不可达，代理返回正常内容，因此将这些现有来源改为 `proxy`，不重复新增同渠道 key：

| 来源 key | 直连结果 | 代理结果（7 日入库行数，快照） | 处理 |
| --- | --- | ---: | --- |
| `gnews_shandong` | ConnectTimeout | 12 | 改为 `proxy` |
| `gnews_beijing` | ConnectTimeout | 9 | 改为 `proxy` |
| `gnews_shanghai` | ConnectTimeout | 12（偶发 429，需重试） | 改为 `proxy` |
| `gnews_south` | ConnectTimeout | 7 | 改为 `proxy` |
| `gnews_central` | ConnectTimeout | 15 | 改为 `proxy` |
| `youtube_openai` | ConnectTimeout | 10 | 改为 `proxy` |
| `youtube_deepmind` | ConnectTimeout | 7 | 改为 `proxy` |
| `youtube_anthropic` | ConnectTimeout | 3 | 改为 `proxy` |
| `youtube_nvidia` | ConnectTimeout | 3 | 改为 `proxy` |
| `youtube_msr` | ConnectTimeout | 2 | 改为 `proxy` |
| `gemini_api_changelog` | ConnectTimeout | 12 | 改为 `proxy` |

对照验证：OpenAI、Anthropic Newsroom、The Verge AI、MIT Technology Review、Ars Technica AI、TechCrunch AI、Google DeepMind、Google The Keyword AI、The Decoder、WIRED AI、ZDNET、MacRumors 等直连均返回 200 且与代理返回相同字节，代理没有正确性优势，因此不把全部海外源导向代理。`cursor_changelog` 的 0 条是 7 日截断（最新 2026-12-07）而非故障，保持 `direct` 观察。

## 4. 观察与跳过（未接入）

以下来源只记录观察/跳过原因，不代表永久排除；后续出现稳定入口或解析器工作量可接受时可在新研究中重新试采。

### 4.1 观察（可用但暂不接入或需后续解析改造）

| 来源 | 观察结果 | 暂不接入原因 |
| --- | --- | --- |
| Anthropic Engineering | 研究/工程页与 `anthropic_research` 高度重叠，近 7 日 0 条 | 由 `anthropic_research` 覆盖，后续如需要可做独立解析 |
| Anthropic Release Notes | API/平台更新详细，近 7 日 5 个日期段；现有 `markdown_updates` 格式不兼容 | 需新增解析器，且与新品发布可能重复 |
| Mistral Docs Release Notes | 128 个日期卡片 / 近 7 日 6 条；与 `mistral_news` 发布重叠 | 先接官方 RSS，文档更新作为备选 |
| Cohere Blog / Release Notes | HTML 需自定义解析；Release Notes 近 7 日 1 条 | 自定义 HTML 解析与产品发布去重尚未实现 |
| Stability AI News | HTML 索引无日期，需逐文章回填 JSON-LD，近 7 日 1 条 | 逐篇请求增加每轮延迟/请求量 |
| Cerebras Blog | HTML 自定义解析，近 7 日 1 条 | 低频率，HTML 解析工作量高 |
| ElevenLabs Blog / Docs Changelog | Blog RSS 近 7 日 20 条但含大量 SEO/用例内容；Changelog 为 HTML | 需更强过滤与条数上限 |
| Runway Changelog / News / Research | Changelog 已能 HTML 解析（近 7 日 5 条）；News 为客户端渲染，Research 近 7 日 0 条 | 产品更新与现有 `runway_dev` 有职责重叠，新闻/研究信号低 |
| Perplexity API Changelog | 近 7 日约 11 条，但大量条目只有月份、含未来日期 | 日期精度不足，暂不接入 |
| Meta AI Blog / Meta Engineering | AI Blog 代理不稳定且近 7 日 0 条；Engineering 近 7 日 3 条但 AI 占比低 | 区分 Meta 官方新闻与工程泛内容后再评估 |
| xAI News / Release Notes | 新闻域名跳转至 `spacexsi.com` 且近 7 日 0 条；发布说明只有月级日期 | 域名迁移与日期粒度均不稳定 |
| Replicate Blog / Changelog、Groq Blog | 近 7 日多为 0 条，Changelog 最新仅 2026-04-21 | 低频率 / 暂不可用 |
| Dwarkesh Podcast RSS | 原生 RSS 内容完整但近 7 日 0 条；YouTube 全为 Shorts | 7 日截断会漏掉低频长访谈，待调整窗口策略再评估 |
| LlamaIndex Blog / LMSYS Blog | 需要自定义页面/嵌入 JSON 解析；LMSYS 近 7 日 1 条 | 解析器成本高、频率低 |
| Ollama Blog | RSS 正常但近 7 日 0 条，最新 2026-11-16 | 低频；现有 `ollama_releases` 已覆盖发布 |
| Import AI | 每周更新，近 7 日 0 条且代理可达 | 7 日 cutoff 与周更节奏不匹配 |
| LessWrong / Alignment Forum | LessWrong 近 7 日 10 条但含大量非 AI 话题；Alignment Forum 与 LessWrong 交叉转载 | 需过滤和低权重，避免与社区/聚合源重复 |
| Ahead of AI / Understanding AI / One Useful Thing / AI Snake Oil | 低频且近 7 日 0–1 条 | 待持续观察再决定 |
| VentureBeat Home | 近 7 日 7 条，其中 3 条为 “Presented by” 赞助内容 | 需先过滤赞助内容 |
| Le Monde Tech / Der Spiegel Wissenschaft | RSS 可用，但文章页 402/付费墙或 AI 占比极低（近 7 日 1 条） | 正文可核查性不足 |
| AI Times / LiveMint Tech | 近 7 日分别 50 / 35 条，分别与 ETNews AI、Economic Times Tech 重叠 | 避免同地区同质重复 |
| YouTube Meta AI / Google for Developers / No Priors / Lex Fridman / Latent Space | 官方或可访问，但近 7 日 0–4 条；Lex/No Priors Shorts 多；Latent Space YouTube 与原生 RSS 重复 | 已有原生 RSS 优先；其余待视频量评估 |
| 其它视频候选（Cohere、ElevenLabs、Cerebras、Runway、ElevenLabs Developers） | 代理可读，近 7 日 1–5 条 | 视频源边际增量有限，先保留官方博客/RSS |

### 4.2 跳过（阻断、付费墙、过期或重复）

| 来源 | 原因分类 | 说明 |
| --- | --- | --- |
| Reuters Tech、The Guardian Tech/AI、AP Tech、Les Echos Tech | 阻断/反爬 | 直连超时或代理 401/403；无可用公开 RSS |
| Reddit r/LocalLLaMA、r/MachineLearning | 阻断/登录墙 | 代理 404/403/429，RSSHub 路由不稳定；需专用凭据或 API，当前跳过 |
| Meta Research Blog | 不可用 | 直连超时、代理 400；无可用 feed |
| Perplexity Blog | Cloudflare/403 | 页面与 sitemap 均 403 |
| Hugging Face Papers RSS | 认证/破坏 | 401，改用 `hf_daily_papers` API |
| OpenReview API、Semantic Scholar Search | 阻断/限流 | 403/429；后者不是近期动态 feed，需查询和限流机制 |
| FT Tech、Bloomberg Tech、WSJ Tech | 付费墙/不可公开访问 | feed 可解析但文章页 403/401；WSJ 返回约 2025-01 旧条目 |
| Nikkei Asia | 无日期 + 付费墙 | 50 条均无 published/updated，标题链接外无摘要 |
| Phys.org | 聚合/阻断 | AI 分类失效，文章页 403；聚合转载与现有科学源重复 |
| WSJ Tech、VentureBeat AI、The Register AI tag、Replicate Changelog、Groq Blog | 过期/低频 | 多月或长期无新条目；The Register 的当前 AI 内容在 home feed 的 `/ai-and-ml/` 下 |
| The Gradient、Chip Huyen、smol.ai AINews | 过期 | 最新条目远早于本轮窗口 |
| gh_langchain | 重复/噪声 | 多为逐包 patch 版本号，实质内容由 LangChain Blog 覆盖 |
| gh_tensorflow | 重复 | 与 TensorFlow Blog 发布重叠，且近 7 日 0 条 |
| gh_llama_cpp | 解析不可用 | 返回 30 条全部为 prerelease，被现有过滤器过滤为 0 |
| hf_datasets_trending、hf_spaces_trending | 低信号 | 社区数据集/演示应用噪声大，近 7 日新增均 3/30 左右 |
| arxiv_cscl_api | 重复 | 与已有 `arxiv` / `arxiv_cs` 重叠 |
| Papers with Code Home/API | 失效/重定向 | 跳转到 HF Papers，API 返回 HTML |
| Cohere Blog RSS、Anyscale Blog、EleutherAI Blog、DeepLearning.AI The Batch | 解析失败 | RSS 为空/返回 HTML/404，无可用订阅 |
| Engadget、CNET News | 低 AI / 重复 | Engadget 直连返回 202 空响应，`auto` 不会回退；且与消费科技现有源重叠 |
| Yonhap Economy、Korea Herald Business | 范围过宽 | 综合财经/商业，AI 占比低；韩国 AI 由 ETNews AI 覆盖 |
| No Priors 原生 RSS | 链接损坏 | 171/192 条无 `<link>`，其余只指向首页 |
| Dwarkesh YouTube | Shorts-only | 15/15 为 Shorts，无完整访谈 |
| Google AI YouTube（`@GoogleAI`） | 非官方/误识别 | 解析到无关个人频道；现有 `youtube_deepmind` 与 `google_ai` 博客已覆盖官方视频/博客 |
| Lobsters AI | 聚合重复 | 链接聚合，与 HN/现有来源重叠 |
| YouTube Latent Space | 重复 | 与 `latent_space_rss` 同一批节目，原生 RSS 内容更完整 |

## 5. 代理策略与配置

- **默认直连，不做全局代理**：`server/net.py` 为每个请求按信源 `sources.proxy_mode` 选择客户端。`direct` 客户端的 `trust_env=False`，不读取系统 `HTTP_PROXY`/`HTTPS_PROXY`/`ALL_PROXY`，避免校园网/服务器代理环境变量意外改变所有抓取。
- **三种模式**：`direct`（默认，始终直连）；`proxy`（显式使用 `OUTBOUND_PROXY_URL`）；`auto`（先直连，仅 `TimeoutException`/`TransportError` 时重试一次代理）。`auto` **不**对 HTTP 4xx、HTTP 200 挑战页或 HTTP 202 空响应回退，因此需要代理的源应显式配置 `proxy`。
- **环境变量**：在本地 `.env` 设置 `OUTBOUND_PROXY_URL` 与 `OUTBOUND_PROXY_TIMEOUT_SEC`（默认 30 秒；代理客户端 connect 超时取 `min(10, timeout)`）。仓库 `.env.example` 只保留空占位 `OUTBOUND_PROXY_URL=`，**不要把真实代理地址、端口或凭据写入仓库或文档**。
- **无代理时回退**：`OUTBOUND_PROXY_URL` 为空时，标记为 `proxy` 的来源实际按直连执行（`effective_proxy_mode` 回退为 `direct`），相关来源可能继续超时；这是显式配置缺失而非解析错误。
- **数据迁移**：`sources.proxy_mode` 随 `server/db.py` 的幂等 schema 迁移新增（默认 `direct`）；再次运行初始化会保留/更新种子的 `proxy_mode`。
- **当前代理性质**：本轮使用的是临时本地/私有地址，仅用于当前采集环境；后续迁移到正式出站代理只需替换本地 `.env` 中的 `OUTBOUND_PROXY_URL`（以及按需调整超时），信源模式和代码无需改动。

### 5.1 排障

| 现象 | 排查 |
| --- | --- |
| 所有 `proxy` 来源同时连接失败 | 检查本地 `.env` 的 `OUTBOUND_PROXY_URL` 是否设置、代理进程是否可达、`OUTBOUND_PROXY_TIMEOUT_SEC` 是否过小；改配置后需重启 API/worker |
| 单个来源 `last_error` 为 `ConnectTimeout` | 用 `/api/sources` 查看该源 `proxy_mode`；若直连被阻断且仍为 `direct`，按试采结论切换为 `proxy`；若已是 `proxy`，检查代理出口或目标站点是否临时限流 |
| `gnews_shanghai` 偶发 429 | 代理侧瞬时限流，保留重试；持续出现时增加退避或检查代理出口 |
| 来源 `last_status=ok` 但新条目为 0 | 先看 `latest_published`/7 日窗口：低频官方博客和更新日志属于正常现象，不直接判故障；可在 `/api/sources` 查看质量分与最近日期 |
| 代理后仍 403/401 或只拿到挑战页 | `auto` 不会对 HTTP 状态回退，且这是目标站反爬/付费墙；不要通过改为代理强行解决，应保持跳过或换公开入口 |
| 看整体源健康 | `/api/sources` 返回逐源 `proxy_mode`、`last_status`、`last_error`、条目数与质量分；`/api/bootstrap` 的 `stats.sources_ok` / `stats.sources_error` 与 `make status` 可快速概览；worker 日志含逐轮采集错误 |

### 5.2 后续替换与再评估

1. 迁移代理时只改本地 `.env`，不把地址写入 README、研究文档或 `.env.example`。
2. 正式代理稳定后，优先复核当前 22 个 `proxy` 源（11 个原有被阻断源 + 11 个新增 proxy 源：Mistral、Google Research、HF API/YouTube、PyTorch YouTube、TensorFlow、BBC、Register、Heise、Economic Times 等）的延迟、429 与成功入库率；直连恢复的来源可改回 `direct`。
3. 若未来取消代理，需要把 `proxy_mode=proxy` 的来源改为可直连入口或停用，否则它们会在直连下继续超时；`auto` 可作为直连优先的迁移过渡模式，但不会处理 4xx/挑战页。
4. 观察列表中的来源在入口格式、频率或解析器满足后再做单源试采；海量/聚合/付费墙来源不应仅为了增加源数而接入。
5. 本文计数仅为 2026-12-19/20 单次快照，不用于承诺长期覆盖、稳定性或每日产出。
6. 部署实测（2026-12-20）：118 个配置源最近一次均 `ok`；`direct=96`、`proxy=22`。新增源实际入库 345 条，`tensorflow_blog` 在实时复测中直连超时、代理返回 1 条有效近期文章，因此已改为 `proxy`；其余新源按表中模式运行。
