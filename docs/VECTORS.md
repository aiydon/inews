# 本地向量、领域正交与语义地图

inews 不再使用远端知识库存储。新闻、证据、元数据、本地媒体和向量全部保存在本地 SQLite 与 `data/media`。

## 配置

私有 embedding 服务地址只配置在本机 `.env`，不写入仓库：

```env
EMBED_BASE_URL=http://127.0.0.1:8791
EMBED_BATCH_SIZE=32
EMBED_PER_CYCLE=80
CROSS_DOMAIN_PENALTY=0.25
```

`.env.example` 只提供占位地址。生产环境使用实际私有服务时，设置本地 `.env` 的 `EMBED_BASE_URL` 即可。

## 向量生成与存储

`server/vectors.py` 负责：

1. 对 `verified` / `mostly` 事件生成文本：
   - 标题
   - 摘要
   - 关键词
   - 最多 3 条支持性 claims
2. 通过私有 embedding 接口先上传原始文本，再批量提交上传 ID；接口返回 768 维向量。
3. 在本地 SQLite 表 `story_vectors` 保存：
   - `vector`：L2 归一化原始向量 BLOB（float32）
   - `orth_vector`：领域正交化后的向量 BLOB
   - `domain`、`model`、`dim`、`content_hash`
   - 聚类和二维地图坐标字段 `cluster_id`、`cluster_label`、`x`、`y`
4. 以 `content_hash` 判断是否需要重嵌，重复运行不会重复编码未变化事件。

`vector_domains` 保存各领域质心；`vector_clusters` 保存每领域聚类标签与质心。

## 领域正交化

领域由 `digest._domain_for` 使用标题、摘要、关键词和领域规则划分。

1. 对每个领域计算归一化质心。
2. 对所有领域质心做 Gram-Schmidt 正交化，得到领域基底。
3. 对每条事件向量，从其向量中减去“其他领域”基底上的投影，再归一化得到 `orth_vector`。
4. 因此其他领域质心在事件正交向量上的投影接近 0；同领域事件保留共同语义成分。
5. 相关文章和语义搜索对跨领域结果再乘 `CROSS_DOMAIN_PENALTY`（默认 0.25），也可以 `same_domain=true` 只看同领域。

该处理保证不同领域的向量空间相互正交，不把“政治/消费电子/财经”偶然提及 AI 的内容误混入 AI 语义邻近结果。

## 聚类与二维地图

- 每个领域内按 `sqrt(n/4)` 做确定性 k-means（最多 8 个簇，固定迭代次数）。
- 簇标签取成员关键词中出现频率最高的非通用词。
- 每个领域内对 `orth_vector` 做中心化 SVD，取前两个主成分作为领域内局部坐标。
- 为避免不同领域点云挤在一起，各领域在二维地图上占据独立环形锚点，再叠加领域内局部 PCA 坐标，最终裁剪到 [-1, 1]。
- `rebuild_index` 每次重新计算正交向量、领域质心、聚类和地图坐标，幂等可重跑。

## API

| 接口 | 用途 |
| --- | --- |
| `GET /api/vectors/status` | 已索引/待索引数量、领域数、聚类数、模型和维度 |
| `GET /api/vectors/map?domain=&limit=800` | 语义地图点、领域分布和聚类列表 |
| `GET /api/vectors/related/{story_id}?limit=10&same_domain=false` | 相关文章；分数带跨领域惩罚 |
| `GET /api/vectors/search?q=...&domain=&limit=10` | 对本地事件向量做语义检索 |
| `GET /api/stories/{id}` | 详情内附带前 5 条 `semantic_related` |
| `GET /api/health` | 包含 `vectors` 索引统计 |

前端 `/vectors` 页面展示可交互的点云地图、领域筛选、聚类列表、相关文章和语义搜索。

## 流水线

每个 worker 周期在翻译之后执行：

- 若 `EMBED_BASE_URL` 已配置，增量嵌入最多 `EMBED_PER_CYCLE` 条 `verified`/`mostly` 事件；
- 新增向量后自动重建领域正交向量、聚类和地图坐标；
- 未配置 embedding 时跳过，不影响采集、核实、简报和媒体。

## 命令

```text
make embed           # 增量嵌入并重建索引
make vectors-status  # 查看索引状态
make vectors-rebuild # 只重建正交向量、聚类和地图
make check           # 类型检查和 Python 编译检查
make test            # 离线测试（使用 mock embedding transport）
```

## 清理说明

旧的远端知识库存储同步模块、配置、API、数据库表、文档和测试已经移除。远端检索入口不再使用；本地语义检索使用 `/api/vectors/search`，本地媒体仍由 `/media/<local_path>` 提供。
