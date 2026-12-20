SHELL := /bin/bash
.DEFAULT_GOAL := help

.PHONY: help setup build start stop restart status logs run-once typecheck test check backfill-media audit-media download-videos date-preview date-apply identity-preview evidence-preview source-audit embed vectors-status vectors-rebuild clean

help:
	@echo "inews"
	@echo "  make setup     uv sync + bun install"
	@echo "  make build     构建前端到 web/dist"
	@echo "  make start     构建并后台启动 API + 采集 worker"
	@echo "  make stop      停止全部后台进程"
	@echo "  make restart   重启"
	@echo "  make status    查看进程与健康状态"
	@echo "  make logs      跟踪后台日志"
	@echo "  make run-once  前台跑一轮采集+核查"
	@echo "  make check     类型检查 + Python 编译检查"
	@echo "  make test      离线回归测试"
	@echo "  make date-preview  日期待查只读预览"
	@echo " make date-apply 应用日期待查元数据回填(写入审计表)"
	@echo " make identity-preview 更新日志唯一索引迁移预览"
	@echo " make evidence-preview 历史 verified 独立来源只读复核"
	@echo " make source-audit 信源 AI 核心相关性审计"
	@echo " make embed 嵌入待处理事件并重建领域/聚类索引"
	@echo " make vectors-status 查看本地向量索引状态"
	@echo " make vectors-rebuild 只重建正交向量和聚类/地图"
	@echo "  make download-videos  补下载待处理的本地视频"
	@echo "  make audit-media       重新校验媒体质量"

setup:
	uv sync
	bun install

build:
	@test -d node_modules || bun install
	bun run build

start:
	@test -d .venv || uv sync
	@test -d node_modules || bun install
	@bun run build
	@scripts/start.sh

stop:
	@scripts/stop.sh

restart: stop start

status:
	@scripts/status.sh

logs:
	@tail -n 80 -f data/logs/worker.log data/logs/api.log

run-once:
	uv run python -m server.pipeline
backfill-media:
	uv run python -m server.backfill --days 7 --digest-only --concurrency 16 --download-limit 1000

audit-media:
	uv run python -m server.media

download-videos:
	uv run python -m server.media --videos

typecheck:
	bun run typecheck

test:
	bun test web/tests/ui.test.ts
	uv run pytest -q

date-preview:
	uv run python -m server.date_audit preview

date-apply:
	uv run python -m server.date_audit apply

identity-preview:
	uv run python -m server.identity_audit --json

evidence-preview:
	uv run python -m server.evidence_audit --json

source-audit:
	uv run python -m server.source_audit

embed:
	uv run python -m server.vectors embed --limit 500 --rebuild

vectors-status:
	uv run python -m server.vectors status

vectors-rebuild:
	uv run python -m server.vectors rebuild

check: typecheck
	uv run python -m compileall -q server

clean:
	rm -rf web/dist .pytest_cache .ruff_cache
	find server -name __pycache__ -type d -prune -exec rm -rf {} +
