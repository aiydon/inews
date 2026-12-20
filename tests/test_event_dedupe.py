from server import event_dedupe, subjects


def test_bsd_story_and_hot_echoes_collapse_to_one():
    base = "OpenAI 称发布预印本证明 BSD 猜想秩部分"
    variants = [
        "OpenAI 发布896页论文宣称证明BSD秩猜想",
        "AI击破了千禧年难题BSD猜想",
        "如何评价 OpenAI 宣称攻克千禧年大奖难题「BSD 猜想」,并给出 Lean 形式化证明?",
    ]
    assert all(
        event_dedupe.same_event(base, "AI", "2026-12-20T01:32:46+00:00", title, "AI",
                                "2026-12-20T02:00:00+00:00", allow_hot=True)
        for title in variants
    )


def test_numbered_distinct_releases_do_not_merge():
    assert not event_dedupe.same_event(
        "Compact AI release 0", "AI", "2026-12-20T01:00:00+00:00",
        "Compact AI release 1", "AI", "2026-12-20T01:00:00+00:00",
    )
    assert not event_dedupe.same_event(
        "OpenAI 发布 GPT-6.3 Astra", "AI", "2026-12-20T01:00:00+00:00",
        "OpenAI 发布 GPT-7 新模型", "AI", "2026-12-20T01:00:00+00:00",
    )


def test_generic_cross_title_cases_use_subject_product_or_model_tokens():
    cases = [
        (
            "Adobe 推出可关闭全部生成式 AI 功能的设置",
            "Adobe 新增设置可一键关闭生成式 AI 功能",
            ["Adobe", "Photoshop", "Lightroom", "生成式AI", "AI"],
        ),
        (
            "GitHub Copilot 修复用量统计重复计数",
            "GitHub 修正 Copilot 使用量指标重复计数缺陷",
            ["GitHub", "Copilot", "用量统计", "修复"],
        ),
        (
            "NVIDIA 发布 Nemotron 3.5 阿拉伯语转写模型",
            "英伟达推出 Nemotron 3.5 阿拉伯语语音识别模型",
            ["NVIDIA", "Nemotron 3.5", "阿拉伯语", "语音识别"],
        ),
        (
            "Google 发布 Gemini 4 科研案例",
            "谷歌分享 Gemini 4 科学研究应用",
            ["Google", "Gemini 4", "科研"],
        ),
    ]
    for a, b, keywords in cases:
        pa = subjects.classify_subject(a, keywords, [], ["Publisher"], [], "")
        pb = subjects.classify_subject(b, keywords, [], ["Publisher"], [], "")
        assert event_dedupe.same_event(
            a, "AI", "2026-12-20T01:00:00+00:00",
            b, "AI", "2026-12-20T02:00:00+00:00",
            subject_a=pa["subject_org_key"], subject_b=pb["subject_org_key"],
            product_a=pa["product_key"], product_b=pb["product_key"],
        ), (a, b)


def test_dedupe_digest_items_keeps_primary_and_related_ids():
    items = [
        {
            "id": 9537, "title": "OpenAI 称发布预印本证明 BSD 猜想秩部分",
            "topic": "AI", "status": "verified", "source_count": 4,
            "importance": 70, "published_at": "2026-12-20T01:32:46+00:00",
        },
        {
            "id": 9508, "title": "OpenAI 发布896页论文宣称证明BSD秩猜想",
            "topic": "AI", "status": "mostly", "source_count": 3,
            "importance": 65, "published_at": "2026-12-20T01:22:26+00:00",
        },
        {
            "id": 1000030562, "title": "AI击破了千禧年难题BSD猜想",
            "topic": "AI", "status": "hot", "source_count": 1,
            "importance": 22, "external": True,
            "published_at": "2026-12-20T02:00:00+00:00",
        },
    ]
    kept = event_dedupe.dedupe_digest_items(items)
    assert len(kept) == 1
    assert kept[0]["id"] == 9537
    assert set(kept[0]["related_ids"]) == {9508, 1000030562}
