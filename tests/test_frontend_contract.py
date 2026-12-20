from __future__ import annotations

import re
from pathlib import Path

from fastapi.testclient import TestClient

from server import config

ROOT = Path(__file__).resolve().parent.parent
CSS = ROOT / "web" / "src" / "styles.css"
GRAPH_CSS = ROOT / "web" / "src" / "keyword-graph.css"
INDEX = ROOT / "web" / "index.html"
DIST = ROOT / "web" / "dist"


def test_design_tokens_and_type_scale_contract() -> None:
    css = CSS.read_text(encoding="utf-8")
    graph_css = GRAPH_CSS.read_text(encoding="utf-8")
    for token in (
        "--page-bg", "--surface", "--nav-bg", "--toolbar-bg", "--evidence-bg",
        "--selected-bg", "--hover-bg", "--text-primary", "--text-secondary",
        "--text-muted", "--border", "--border-strong", "--control-border",
        "--accent", "--on-accent", "--success", "--warning", "--danger",
    ):
        assert token in css, f"missing design token {token}"
    assert 'html[data-theme="dark"]' in css
    assert "prefers-reduced-motion" in css
    # No user-visible text below 12px in either stylesheet.
    sizes = [float(x) for x in re.findall(r"font-size:\s*([0-9]+(?:\.[0-9]+)?)px", css + graph_css)]
    assert sizes and min(sizes) >= 12, f"font size below 12px: {min(sizes)}"
    # Core responsive breakpoints and container queries exist.
    for width in ("1180px", "1024px", "900px", "720px"):
        assert f"max-width: {width}" in css
    assert "@container" in css
    assert css.count("!important") <= 12


def test_build_references_existing_assets() -> None:
    html = INDEX.read_text(encoding="utf-8")
    refs = re.findall(r'(?:href|src)="(/assets/[^"?]+)', html)
    assert "/assets/styles.css" in refs
    assert "/assets/main.js" in refs
    if not DIST.exists():
        return
    for ref in refs:
        path = DIST / ref.lstrip("/")
        assert path.exists() and path.stat().st_size > 0, f"missing built asset {ref}"
    built_index = (DIST / "index.html").read_text(encoding="utf-8")
    for ref in re.findall(r'(?:href|src)="(/assets/[^"?]+)', built_index):
        assert (DIST / ref.lstrip("/")).exists()
    assert (DIST / "assets" / "styles.css").read_text(encoding="utf-8") == CSS.read_text(encoding="utf-8")


def test_spa_cache_headers_and_agent_prompt(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "frontend-contract.db")
    from server.app import app

    with TestClient(app) as client:
        index = client.get("/")
        assert index.status_code in {200, 503}
        assert "no-store" in index.headers.get("cache-control", "")
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["contract_version"]
        prompt = client.get("/api/agent/prompt")
        assert prompt.status_code == 200
        assert "built-in function" not in prompt.text
        if DIST.exists():
            asset = client.get("/assets/styles.css")
            assert asset.status_code == 200
            assert "must-revalidate" in asset.headers.get("cache-control", "")
