SHELL := /bin/bash
.DEFAULT_GOAL := help

.PHONY: help setup build start stop restart status logs run-once typecheck test check backfill-media audit-media download-videos date-preview date-apply identity-preview evidence-preview source-audit iknow-sync migrate-media iknow-status iknow-eval clean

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
	@echo " make iknow-sync 同步新闻/事件/日报到 iknow /inews"
	@echo " make migrate-media 上传已有本地媒体到 iknow 并可选清理本地"
	@echo " make iknow-status 查看 iknow 同步状态"
	@echo " make iknow-eval 评估 iknow 语义检索质量"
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

iknow-sync:
	uv run python -m server.iknow_sync --all --workers 12

migrate-media:
	uv run python -m server.iknow_sync --media --prune-local --workers 12 --wait

iknow-status:
	uv run python -c "from server import iknow,db,config; c=db.connect(); print('enabled',iknow.enabled(),'prefix',config.IKNOW_PREFIX); print([dict(r) for r in c.execute('select kind,status,count(*) n from iknow_sync group by kind,status')]); print('media migrated', c.execute(\"select count(*) from media where status='cached' and coalesce(iknow_path,'')!=''\").fetchone()[0], '/', c.execute(\"select count(*) from media where status='cached'\").fetchone()[0]); c.close()"

iknow-eval:
	uv run python -m server.iknow_eval

check: typecheck
	uv run python -m compileall -q server

clean:
	rm -rf web/dist .pytest_cache .ruff_cache
	find server -name __pycache__ -type d -prune -exec rm -rf {} +
