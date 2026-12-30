import asyncio

from app.publishing import publish_queue, revisit
from app.publishing.article import Article, article_from_draft, article_mapping, article_to_draft_fields


def test_article_model_roundtrip_and_mapping() -> None:
    draft = {
        "id": "draft-1",
        "title": "统一文章",
        "content_md": "正文",
        "summary": "摘要",
        "tags": ["Python", "Agent"],
        "featured_image": "cover.png",
        "type": "article",
        "article_type": "original",
        "source_url": "",
    }
    article = article_from_draft(draft)
    assert isinstance(article, Article)
    fields = article_to_draft_fields(article, platform="csdn")
    assert fields["platform"] == "csdn" and fields["title"] == "统一文章"
    assert article_mapping(draft, [draft])["mappings"][0]["differs_from_article"] is False
    same_content_copy = {**draft, "id": "draft-copy"}
    assert article_mapping(draft, [same_content_copy])["mappings"][0]["differs_from_article"] is False
    changed = {**draft, "id": "draft-2", "title": "改了标题"}
    assert article_mapping(draft, [changed])["mappings"][0]["differs_from_article"] is True


def test_platform_publish_slot_limits_concurrency(monkeypatch) -> None:
    monkeypatch.setenv("HARBOR_PUBLISH_CONCURRENCY_DEMO", "1")
    publish_queue.reset_semaphores()

    async def run() -> int:
        active = 0
        peak = 0

        async def worker() -> None:
            nonlocal active, peak
            async with publish_queue.platform_publish_slot("demo"):
                active += 1
                peak = max(peak, active)
                await asyncio.sleep(0.02)
                active -= 1

        await asyncio.gather(worker(), worker(), worker())
        return peak

    assert asyncio.run(run()) == 1
    publish_queue.reset_semaphores()


def test_revisit_windows_and_title_scoring(monkeypatch, tmp_path) -> None:
    insights = {
        "platforms": [
            {
                "platform": "csdn",
                "last_7d": {"median_views": 120},
                "top_concepts": [{"keyword": "SQLite", "median_views": 300}],
                "bottom_concepts": [{"keyword": "部署", "median_views": 20}],
                "top_articles": [],
                "low_articles": [],
            }
        ]
    }
    scored = revisit.score_title_candidates(
        [
            {"id": "1", "title": "SQLite 查询实战"},
            {"id": "2", "title": "模型部署记录"},
            {"id": "3", "title": "普通标题"},
        ],
        insights,
        "csdn",
    )
    assert scored[0]["title"] == "SQLite 查询实战"
    assert scored[0]["matched_top"] == ["SQLite"]
    by_id = {item["id"]: item for item in scored}
    assert by_id["2"]["matched_bottom"] == ["部署"]
    assert by_id["2"]["score"] < 0
    dict_insights = {"platforms": {"csdn": {**insights["platforms"][0], "platform": "csdn"}}}
    dict_scored = revisit.score_title_candidates(
        [{"id": "1", "title": "SQLite 查询实战"}], dict_insights, "csdn"
    )
    assert dict_scored[0]["score"] == 300
