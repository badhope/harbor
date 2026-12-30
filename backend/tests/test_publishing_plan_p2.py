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


def test_platform_failure_backoff_is_exponential_and_clears() -> None:
    publish_queue.reset_failures()
    first = publish_queue.record_failure("csdn", base_seconds=30, now=1000.0)
    assert first == 30
    assert publish_queue.retry_after_seconds("csdn", now=1010.0) == 20
    second = publish_queue.record_failure("csdn", base_seconds=30, now=1030.0)
    assert second == 60
    assert publish_queue.retry_after_seconds("csdn", now=1040.0) == 50
    publish_queue.clear_failures("csdn")
    assert publish_queue.retry_after_seconds("csdn", now=1040.0) == 0


def test_run_due_revisits_skips_unpublished_and_collects_windows(monkeypatch) -> None:
    calls = []

    def fake_list(user_id, limit=80):
        return [
            {"id": "pub-1", "platform": "csdn", "published_at": "2026-12-29T00:00:00Z"},
            {"id": "pub-2", "platform": "juejin", "published_at": None},
        ]

    def fake_revisit(user_id, publication_id, *, now=None, insights=None):
        calls.append(publication_id)
        return {"publication_id": publication_id, "recorded_windows": [24], "age_hours": 25.0}

    monkeypatch.setattr(revisit, "list_publications", fake_list)
    monkeypatch.setattr(revisit, "publication_revisit", fake_revisit)
    done = revisit.run_due_revisits("user-1", platform="csdn")
    assert calls == ["pub-1"]
    assert done == [{"publication_id": "pub-1", "windows": [24], "age_hours": 25.0}]


def test_batch_run_persists_progress_and_cancel(monkeypatch, tmp_path) -> None:
    from app.publishing import collab

    monkeypatch.setattr(collab, "_root", lambda user_id: tmp_path)
    run = collab.start_batch_run("u1", "root1", 3)
    assert run["status"] == "running" and run["total"] == 3
    collab.mark_batch_cancel("u1", "root1")
    current = collab.get_batch_run("u1", "root1")
    assert current is not None and current["cancel_requested"] is True
    finished = collab.finish_batch_run("u1", "root1", status="cancelled", published=1, failed=0, skipped=2)
    assert finished is not None and finished["status"] == "cancelled" and finished["skipped"] == 2
    assert finished["run_id"] == run["run_id"]


def test_metaweblog_remote_drafts_update_delete() -> None:
    from app.publishing.adapters.metaweblog import MetaWeblogAdapter

    class FakeMetaWeblog:
        def getRecentPosts(self, *args):
            return [{"postid": "7", "title": "旧文", "post_status": "draft", "permaLink": "https://blog.example/?p=7"}]

        def editPost(self, post_id, user, password, struct, publish):
            assert post_id == "7" and publish is True and struct["title"] == "新标题"
            return True

    class FakeBlogger:
        def deletePost(self, *args):
            return True

    class FakeProxy:
        metaWeblog = FakeMetaWeblog()
        blogger = FakeBlogger()

    adapter = MetaWeblogAdapter()
    adapter._remote_context = lambda user_id: (FakeProxy(), {"username": "u", "password": "p"}, "1")  # type: ignore[method-assign]
    drafts = adapter.get_drafts("u1")
    assert drafts[0]["id"] == "7" and drafts[0]["status"] == "draft"
    updated = adapter.update_post("u1", "7", {"title": "新标题", "content_md": "正文", "access": "public"})
    assert updated["ok"] is True
    deleted = adapter.delete_post("u1", "7")
    assert deleted["ok"] is True
