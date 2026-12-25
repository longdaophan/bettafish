"""MySQL integration tests. These run only against the disposable CI database."""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_mindspider_database_round_trip():
    """Insert, update, and query daily news and topic records on MySQL 8.4."""
    sys.path.insert(0, str(ROOT))
    from MindSpider.BroadTopicExtraction.database_manager import DatabaseManager

    target_date = date(2099, 1, 1)
    manager = DatabaseManager()
    try:
        saved_news = manager.save_daily_news(
            [
                {
                    "id": "ci-news-001",
                    "source": "ci-test",
                    "title": "First integration test item",
                    "url": "https://example.test/one",
                    "description": "First test description",
                    "rank": 1,
                },
                {
                    "id": "ci-news-002",
                    "source": "ci-test",
                    "title": "Second integration test item",
                    "url": "https://example.test/two",
                    "description": "Second test description",
                    "rank": 2,
                },
            ],
            crawl_date=target_date,
        )
        assert saved_news == 2
        assert len(manager.get_daily_news(target_date)) == 2

        saved_topic = manager.save_daily_topics(
            ["integration", "mysql84"],
            "A deterministic integration-test summary.",
            extract_date=target_date,
        )
        assert saved_topic is True

        topic = manager.get_daily_topics(target_date)
        assert topic is not None
        assert topic["summary"] == "A deterministic integration-test summary."
        assert topic["keywords"] == ["integration", "mysql84"]
        assert topic["news_count"] == 2

        stats = manager.get_summary_stats(days=50000)
        assert any(
            str(row["crawl_date"]) == target_date.isoformat()
            for row in stats["news_stats"]
        )
        assert any(
            str(row["extract_date"]) == target_date.isoformat()
            for row in stats["topics_stats"]
        )
    finally:
        manager.close()


def test_initializer_refuses_to_overwrite_existing_database():
    """The initializer must refuse a database that already contains objects."""
    env = os.environ.copy()
    result = subprocess.run(
        [sys.executable, str(ROOT / "MindSpider" / "schema" / "init_database.py")],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 1
    assert "Refusing to initialize database" in result.stdout


def test_insight_database_search_tools_against_mysql_schema(capsys):
    """Run the real Insight database search methods on the initialized schema."""
    import sys

    sys.path.insert(0, str(ROOT))
    from InsightEngine.tools.search import MediaCrawlerDB

    client = MediaCrawlerDB()
    try:
        sentinel = "ci_no_matching_record_7f3b2a"
        hot = client.search_hot_content(time_period="week", limit=2)
        global_search = client.search_topic_globally(sentinel, limit_per_table=1)
        date_search = client.search_topic_by_date(
            sentinel, "2099-01-01", "2099-01-02", limit_per_table=1
        )
        comments = client.get_comments_for_topic(sentinel, limit=5)
        platform_search = client.search_topic_on_platform(
            platform="weibo",
            topic=sentinel,
            start_date="2099-01-01",
            end_date="2099-01-02",
            limit=1,
        )

        assert hot.tool_name == "search_hot_content"
        assert global_search.tool_name == "search_topic_globally"
        assert date_search.tool_name == "search_topic_by_date"
        assert comments.tool_name == "get_comments_for_topic"
        assert platform_search.tool_name == "search_topic_on_platform"
        assert all(
            result.results_count == 0
            for result in (hot, global_search, date_search, comments, platform_search)
        )

        output = capsys.readouterr().out
        assert "数据库查询时发生错误" not in output
    finally:
        client._table_columns_cache.clear()
