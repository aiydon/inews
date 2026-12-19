# AI 日报相关性、信源质量与 GitHub/Hugging Face 覆盖

观察时间：北京时间 2026-12-18。基线实现：`0c1274f`。

## 1. 用户反馈的两个案例

| 事件 | 来源 | 为什么进入 AI 简报 | 修正 |
| --- | --- | --- | --- |
| 6531 美商务部长 Lutnick 出席参议院听证会为黄仁勋辩护 | TechCrunch · AI、Techmeme、AIHOT 全部动态/热点榜 | 摘要和关键词含英伟达/黄仁勋/出口管制，旧 `_domain_for` 将 AI 领域公司词和宽泛的 `产品应用` 类别当作核心主题；精简简报没有复用核心相关性过滤 | `core` 需要标题明确 AI 术语、严格的模型发布/开源类别或专用一手 AI 来源；该事件归为行业/政治边缘，不进入 AI 简报 |
| 6634 泄露渲染图显示 Moto G Power 2027 延续织物质感后盖 | Android Authority、IT之家 | 模型返回类别 `产品应用`，旧规则把整个 `AI_CATEGORIES` 当核心 AI；标题/摘要没有 AI 产品、模型或研究内容 | 普通 `产品应用`/`硬件算力` 不再单独构成核心；默认 AI 简报排除，候选接口仍可通过 `relevance=edge/all` 查看 |

## 2. 精简简报修正

`server/digest.py`：

- AI 分组使用与候选接口相同的 `assess_relevance()` 核心规则。
- 标题明确命中核心 AI 术语、类别为 `模型发布`/`开源项目`，或来源属于专用一手 AI 产品/研究源时才判为核心。
- 仅有通用 AI 标签、摘要背景提及、英伟达/算力等公司/行业词或宽泛产品类别归为 `edge`，不进入默认 AI 简报。
- AI 热榜条目同样经过核心相关性检查，避免“贝森特谈英伟达股价”之类进入 AI 分组。
- 主题内排序加入来源权重和机构多样性惩罚，避免单一供应商连续占满前排；GitHub/Hugging Face 官方更新获得小幅展示优先，但不能突破核实标准；不再按主题/总量截断。
- `/api/digest` 不再按条数截断事件、claims 或媒体；主题内按 `rank_score`（重要度、来源权重、来源多样性、GitHub/Hugging Face 优先位）排序；`eligible_count` 仍是跨领域总量，AI 分组只展示核心 AI 事件。

候选接口同步使用 `AI_OFFICIAL_SOURCES` 做来源感知的 AI 主题判断：Apple ML、Hugging Face 等一手 AI 来源的条目即使在标题未出现 “AI” 时也能进入 AI 候选；`relevance=core|edge|all` 仍保留边缘查看路径。

## 3. 信源 AI 核心精度审计

只读审计命令：

```text
make source-audit
GET /api/audit/sources?days=14
```

口径：统计最近 14 天按可信发布日期归日的故事，先按领域规则判断 AI，再按当前核心相关性规则计算 `core/edge`；一故事多来源时分别记账。数量是 2026-12-18 的观察值，不是长期保证。

| 信源 | AI 领域事件 | core | edge | core 率 | 观察动作 |
| --- | ---: | ---: | ---: | ---: | --- |
| AIHOT 精选 | 90 | 81 | 9 | 0.90 | 提高精选权重 0.65→0.85 |
| AIHOT 全部动态 | 474 | 398 | 76 | 0.84 | 保留 |
| IT之家 | 383 | 235 | 148 | 0.61 | 降级 0.55→0.45 |
| 36氪 | 186 | 111 | 75 | 0.60 | 降级 0.60→0.45 |
| Techmeme | 142 | 95 | 47 | 0.67 | 降级 0.65→0.50 |
| 雷锋网 | 70 | 43 | 27 | 0.61 | 降级 0.60→0.50 |
| CNBC Tech | 52 | 33 | 18 | 0.64 | 降级 0.70→0.55 |
| TechCrunch AI | 50 | 36 | 14 | 0.72 | 小幅降级 0.70→0.62 |
| Android Authority | 21 | 12 | 9 | 0.57 | 降级 0.65→0.50 |
| 澎湃新闻 | 19 | 8 | 11 | 0.42 | 降级 0.65→0.50 |
| 中国新闻网国内 | 19 | 6 | 13 | 0.32 | 降级 0.65→0.50 |
| 中国新闻网国际 | 1 | 0 | 1 | 0.00 | 降级 0.65→0.50；保留其政治主题用途 |
| 中国新闻网财经 | 32 | 18 | 14 | 0.56 | 小幅降级 0.65→0.55 |
| 钛媒体 | 102 | 76 | 26 | 0.74 | 小幅降级 0.55→0.45 |
| Google News 地区观察 | 低量 | - | - | - | 降级 0.55→0.42，避免聚合噪声 |
| Hugging Face、OpenAI、Anthropic、Google AI、DeepMind、AWS ML、Apple ML、GitHub、GitHub Changelog、arXiv、量子位、The Decoder、The Verge AI、Ars AI 等 | - | 高 | 低 | 0.80-1.00 | 保留/官方源保护 |

实现改动位于 `server/db.py` 的来源种子权重（`db.init_db()` 可幂等更新现有来源）和 `server/digest.py` 的主题内排序权重；没有删除任何来源，因为低精度综合媒体仍服务于政治、社会、财经等其他主题，直接删除会损失非 AI 覆盖。AI 日报通过核心相关性硬门槛和权重降级处理噪声。`server/source_audit.py` 提供可重复的只读调查与后续建议。

## 4. GitHub 与 Hugging Face 覆盖

排查结果：

- Hugging Face 实际已在 12 月 15-18 日的候选与部分简报中出现；由于旧简报按重要度排序且每领域 12 条上限，容易被 AWS/OpenAI/Google 等高频官方源挤出。
- GitHub 之前缺少展示有两个原因：GitHub Copilot 更新是多条单源官方更新但未进入单人官方核查队列；GitHub 热门项目多为 `mostly`/开源项目，在旧排序中排在后面被 12 条上限截掉。

修正：

- 增加 `github_blog`、`github_changelog` 的 AI 核心内容优先核查规则；只对标题/摘要明确与 Copilot、Model、Agent 等 AI 相关的 GitHub 官方更新优先，通用计费、安全检查日志不会消耗核查预算。
- `choose_stories()` 每轮最多优先 2 条 GitHub/Hugging Face 官方更新，其余名额保持原有跨源队列；不增加单轮调用数量或模型预算。
- 精简简报主题内给 GitHub/Hugging Face 官方更新首屏软性优先（当前首次 +12，后续 +5），并增加来源多样性惩罚，避免单个 AWS/OpenAI 源占满前 12。
- 2026-12-19 修复周报问题：政治领导人/峰会/议会/选举等政治语境即使标题提到“人工智能”，如果没有专门 AI 一手来源或严格 AI 类别，只进入边缘候选，不进入 AI 简报；`8480`（习近平在 G20 峰会阐述人工智能主张）已从默认 AI 分组移出。
- 重复来源惩罚改为对数衰减，并把 GitHub/Hugging Face 来源权重提高到 `0.85-0.92`，避免同源第 8、第 9 条官方更新被线性惩罚压到简报末页；2026-12-19 周报中 GitHub/Hugging Face 相关事件进入前 30 多个位置，Hugging Face 模型/研究更新分别位于第 7、17、26、58 位。
- 候选接口继续保留 GitHub/Hugging Face 事件，`source_keys`、媒体摘要和详情中的 `source_items` 均可追溯。

修正后 2026-12-18 快照验证：
- 12 月 16 日简报 AI 组含 Hugging Face、GitHub Blog、GitHub 热门项目；
- 12 月 17 日简报 AI 组含 Hugging Face 两篇、GitHub Blog、GitHub Copilot Changelog 和 GitHub 热门项目，且 6531、6634 等非核心条目不再出现；
- 12 月 18 日简报 AI 组含 Hugging Face 的 Granite Switch、Molmo 3，以及 GitHub Copilot 的用量指标修正、API 版本字段、dotfiles 定制和 Copilot Fusion 模型选择说明；
- 部署后正常 worker 验证周期 `run 273` 完成，`status=ok`，核验 8 条，成本约 `¥0.04`；优先队列中的 GitHub Copilot 官方更新完成核查后已即时反映到精简简报。

## 5. 离线测试

新增覆盖：

- `assess_relevance`：Moto 手机、黄仁勋政治听证不判核心；AI 采用率调查、Google Flow、官方 Hugging Face 模型更新、GitHub Copilot 更新判核心；通用 GitHub 企业成员更新不判核心。
- 同一 12 月 18 日测试数据下：精简简报排除 Moto 与 Lutnick 政治事件，保留 core OpenAI、GitHub、Hugging Face，即使前 12 槽位被多个 AWS 事件挤压。
- `source_audit.audit_sources()` 为只读并给出官方保护/降级建议。
- 2026-12-19 新增政治语境边缘判定和周报官方源排序回归测试；当前合计 26 项全部通过。

命令：

```text
uv run ruff check server tests
uv run pytest -q
make check
make source-audit
```

## 6. 海外媒体、区域与开发者信源补充（2026-12-20）

本轮新增的海外媒体、区域科技/科学媒体和开发者/社区来源仍按来源权重参与排序，并经过核心相关性闸门过滤：`bbc_tech`、`heise_ai`、`itmedia_aiplus`、`etnews_ai`、`economictimes_tech`、`sciam` 等媒体源沿用来源权重与 `core/edge` 判定；`register_home`、`economictimes_tech` 等宽泛科技源额外走标题/摘要 AI 过滤，避免泛科技内容挤入 AI 简报。开发者/模型框架与官方渠道（GitHub Releases、Hugging Face Daily Papers / Trending Models、Hugging Face Blog、PyTorch / vLLM / TensorFlow / LangChain 工程博客、官方 YouTube 等）保留官方/一手来源权重与展示优先，但同样必须通过核心相关性闸门和既有核验标准，不会突破引文与独立来源规则。各新增来源的试采计数、代理模式和观察/跳过记录见 [SOURCE_RESEARCH_2026-12-20.md](SOURCE_RESEARCH_2026-12-20.md)，不要把单日快照当作长期覆盖率。

## 7. 兼容性、预算与回滚

- 无付费模型新增配置；部署后手动/正常周期 `run 273` 使用既有核查上限核验 8 条（均为 GitHub Copilot 官方更新），成本约 `¥0.04`；GitHub/Hugging Face 优先核查仅调整已有队列顺序和最多 2 个优先名额，单轮 LLM 上限不变。
- 部署后生产库来源权重已由 `db.init_db()` 幂等更新；迁移前备份为 `/tmp/inews-ai-quality-before.db`。API 与 worker 正常运行，当前 93 个配置源全部 `ok`；2026-12-19 周报 AI 分组为 280 条，`8480` 不再出现，GitHub/Hugging Face 条目进入前排。`youtube_meta_ai` 因长期停更已撤销，低精度来源降权但仍服务非 AI 主题。
- 数据库 schema 本轮无新增列；来源权重修改是配置数据变更，可由 `db.init_db()` 幂等应用。
- 回滚：恢复迁移前数据库备份，或将 `server/db.py` 中上述来源权重恢复原值后重新运行 `db.init_db()`；不涉及数据删除或事件 ID 变更。
- 未解决：信源审计基于当前 14 天窗口；低精度综合源仍保留给其他主题；AI 核心判定仍是确定性启发式规则，政治语境和官方来源覆盖后续应按编辑反馈继续调整关键词、来源白名单和权重。
