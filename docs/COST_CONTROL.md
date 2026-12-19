# LLM 成本控制（2026-12-19）

## 现状审计

本地 `llm_calls` 账本累计约 **¥8.01**，主要用途：

| 用途 | 调用数 | 累计成本 | 问题 |
| --- | ---: | ---: | --- |
| `verify_story` | 1064 | ¥3.15 | 正常核实开销，单次约 ¥0.003 |
| `cluster_merge` | 874 | ¥2.70 | 每轮对同一批未合并单源事件重复调用 |
| `translate_story` | 430 | ¥1.49 | 曾对全部 `translated_at IS NULL` 事件翻译，包括大量未核实噪声 |
| `repo_agent` / `repo_fallback` | 419 | ¥0.61 | 仓库核查，成本较低 |
| `pair_merge` | 190 | ¥0.06 | 跨语言配对，成本较低 |

## 已实施优化

### 1. LLM 合并结果缓存

`stories` 新增 `merge_checked_at`：

- `merge_with_llm()` 只选择 `merge_checked_at` 为空或 `updated_at > merge_checked_at` 的单源未核实事件；
- 成功完成分组批次后记录检查时间；
- 新条目接入或事件 `updated_at` 变化时重新进入检查；
- 第二次 `merge_with_llm()` 对未变化集合不再调用 LLM。

预期效果：此前每轮约 3 个 `cluster_merge` 批次的固定开销消失；`cluster_merge` 从“每周期重复花费”变为“只在新增/变化事件时花费”。

### 2. 翻译只处理可见/可信内容

`translate._pending()` 只选择：

- `status IN ('verified','mostly','disputed')`，或
- `category='开源项目'`（精简简报兼容需要）

不再翻译大量 `unverified` 普通噪声事件。摘要截断从 1200 降至 800 字符，降低输出 token。

### 3. 日/周期预算闸

新增配置（`.env.example` 已同步）：

```env
BUDGET_STOP_CNY=85       # 全库累计硬闸（已有）
BUDGET_DAILY_CNY=3       # UTC 自然日 LLM 软硬上限
BUDGET_CYCLE_CNY=0.5     # 单个采集/核实周期 LLM 增量上限
```

`llm._guard()` 在每次 API / pi 调用前检查：

- 累计成本是否达到 `BUDGET_STOP_CNY`；
- 今日累计是否达到 `BUDGET_DAILY_CNY`；
- 当前周期增量是否达到 `BUDGET_CYCLE_CNY`。

达到上限抛出 `BudgetExceeded`，已有 pipeline 捕获后停止后续 LLM 步骤，采集和本地处理继续。`pipeline.run_cycle()` 在开始记录 `cost_before`，结束清理周期上下文。

## 兼容性与回滚

- `merge_checked_at` 是增量列，`db.init_db()` 幂等迁移；旧数据库无该列时自动添加。
- 预算默认值可通过 `.env` 覆盖；设为 `0` 可关闭对应日/周期上限（全库硬闸仍生效）。
- 回滚：恢复先前数据库备份，或删除 `merge_checked_at` 相关代码/列；预算配置回退为只保留 `BUDGET_STOP_CNY`。
- 没有改变模型供应商、核实标准、来源权重或事件 ID。

## 验证

```text
uv run ruff check server tests   通过
uv run pytest -q                 28 passed
make check                       通过
```

新增回归测试覆盖：

- `merge_with_llm()` 第二次运行对未变化候选不再调用 LLM；
- `translate._pending()` 只返回可信/可见事件，未核实普通事件不进入翻译；
- 日预算和周期预算达到阈值时触发 `BudgetExceeded`。
