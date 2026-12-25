#!/usr/bin/env python3
"""MindSpider persistence layer for the MySQL 8.4 schema."""
from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import pymysql
from pymysql.cursors import DictCursor

# Load the repository-root environment-backed configuration.
REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
try:
    from dotenv import load_dotenv
    load_dotenv(REPOSITORY_ROOT / ".env")
except ImportError:
    pass
import config


class DatabaseManager:
    """Persist daily news and the daily aggregate topic analysis."""

    DAILY_TOPIC_NAME = "Daily news summary"
    DAILY_TOPIC_DESCRIPTION = "Aggregate keyword extraction and analysis for one calendar day."

    def __init__(self):
        self.connection = pymysql.connect(
            host=config.DB_HOST,
            port=int(config.DB_PORT),
            user=config.DB_USER,
            password=config.DB_PASSWORD,
            database=config.DB_NAME,
            charset=config.DB_CHARSET,
            cursorclass=DictCursor,
            autocommit=False,
            connect_timeout=10,
        )

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close()
        return False

    def close(self):
        if self.connection and self.connection.open:
            self.connection.close()

    @staticmethod
    def _as_date(value: Optional[date]) -> date:
        if value is None:
            return date.today()
        if isinstance(value, datetime):
            return value.date()
        if not isinstance(value, date):
            raise TypeError("Date arguments must be datetime.date or datetime.datetime.")
        return value

    @staticmethod
    def _normalise_keywords(values: Optional[Sequence[Any]]) -> List[str]:
        if values is None:
            return []
        if isinstance(values, str):
            try:
                decoded = json.loads(values)
            except json.JSONDecodeError:
                return [values] if values else []
            if isinstance(decoded, list):
                return [str(item) for item in decoded]
            return [str(decoded)] if decoded is not None else []
        return [str(item) for item in values if item is not None]

    @classmethod
    def _decode_keywords(cls, value: Any) -> List[str]:
        if isinstance(value, list):
            return [str(item) for item in value]
        if value is None or value == "":
            return []
        try:
            decoded = json.loads(value)
        except (TypeError, json.JSONDecodeError):
            return [str(value)]
        if isinstance(decoded, list):
            return [str(item) for item in decoded]
        return [str(decoded)] if decoded is not None else []

    def save_daily_news(
        self, news_data: List[Dict[str, Any]], crawl_date: Optional[date] = None
    ) -> int:
        """Replace one day's news rows in a single transaction."""
        target_date = self._as_date(crawl_date)
        if not news_data:
            print("No news items supplied; existing rows were left unchanged.")
            return 0

        now_ts = int(datetime.now().timestamp())
        unique_rows: Dict[Tuple[str, str, date], tuple] = {}
        for index, item in enumerate(news_data, start=1):
            if not isinstance(item, dict):
                continue
            source = str(item.get("source") or item.get("source_platform") or "unknown").strip()
            raw_id = item.get("id") or item.get("news_id") or f"{source}_rank_{index}"
            news_id = str(raw_id).strip()
            title = str(item.get("title") or "").strip()
            url = str(item.get("url") or "")[:512] or None
            if not source or len(source) > 32:
                raise ValueError(f"Invalid source platform for news item {index}.")
            if not news_id or len(news_id) > 128:
                raise ValueError(f"Invalid news ID for news item {index}.")
            if len(title) > 500:
                title = title[:500]

            extra = item.get("extra_info")
            if extra is None:
                extra = {
                    key: value for key, value in item.items()
                    if key not in {"id", "news_id", "source", "source_platform", "title", "url",
                                   "description", "rank"}
                }
            if isinstance(extra, (dict, list)):
                extra = json.dumps(extra, ensure_ascii=False)
            elif extra is not None:
                extra = str(extra)

            try:
                rank = int(item.get("rank")) if item.get("rank") is not None else None
            except (TypeError, ValueError):
                rank = None

            key = (news_id, source, target_date)
            unique_rows[key] = (
                news_id, source, title, url, item.get("description"), extra,
                target_date, rank, now_ts, now_ts
            )

        rows = list(unique_rows.values())
        if not rows:
            return 0

        delete_sql = "DELETE FROM daily_news WHERE crawl_date = %s"
        insert_sql = """
            INSERT INTO daily_news (
                news_id, source_platform, title, url, description, extra_info,
                crawl_date, rank_position, add_ts, last_modify_ts
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """
        try:
            with self.connection.cursor() as cursor:
                cursor.execute(delete_sql, (target_date,))
                cursor.executemany(insert_sql, rows)
            self.connection.commit()
            print(f"Saved {len(rows)} news items for {target_date}.")
            return len(rows)
        except Exception as exc:
            self.connection.rollback()
            print(f"Could not save daily news; transaction rolled back: {exc}")
            return 0

    def get_daily_news(self, crawl_date: Optional[date] = None) -> List[Dict[str, Any]]:
        target_date = self._as_date(crawl_date)
        with self.connection.cursor() as cursor:
            cursor.execute(
                "SELECT * FROM daily_news WHERE crawl_date = %s "
                "ORDER BY rank_position ASC, id ASC",
                (target_date,),
            )
            return cursor.fetchall()

    def save_daily_topics(
        self, keywords: List[str], summary: str, extract_date: Optional[date] = None
    ) -> bool:
        """Upsert one daily aggregate topic row, including summary and keywords."""
        target_date = self._as_date(extract_date)
        topic_id = f"daily-summary-{target_date:%Y%m%d}"
        now_ts = int(datetime.now().timestamp())
        encoded_keywords = json.dumps(self._normalise_keywords(keywords), ensure_ascii=False)
        summary_text = str(summary or "")

        query = """
            INSERT INTO daily_topics (
                topic_id, topic_name, topic_description, summary, keywords,
                extract_date, news_count, processing_status, add_ts, last_modify_ts
            )
            SELECT %s, %s, %s, %s, %s, %s,
                   (SELECT COUNT(*) FROM daily_news WHERE crawl_date = %s),
                   'completed', %s, %s
            FROM DUAL
            ON DUPLICATE KEY UPDATE
                topic_name = %s,
                topic_description = %s,
                summary = %s,
                keywords = %s,
                news_count = (SELECT COUNT(*) FROM daily_news WHERE crawl_date = %s),
                processing_status = 'completed',
                last_modify_ts = %s
        """
        params = (
            topic_id, self.DAILY_TOPIC_NAME, self.DAILY_TOPIC_DESCRIPTION,
            summary_text, encoded_keywords, target_date, target_date, now_ts, now_ts,
            self.DAILY_TOPIC_NAME, self.DAILY_TOPIC_DESCRIPTION, summary_text,
            encoded_keywords, target_date, now_ts,
        )
        try:
            with self.connection.cursor() as cursor:
                cursor.execute(query, params)
            self.connection.commit()
            print(f"Saved daily topic analysis for {target_date}.")
            return True
        except Exception as exc:
            self.connection.rollback()
            print(f"Could not save daily topic analysis: {exc}")
            return False

    def get_daily_topics(self, extract_date: Optional[date] = None) -> Optional[Dict[str, Any]]:
        target_date = self._as_date(extract_date)
        try:
            with self.connection.cursor() as cursor:
                cursor.execute(
                    "SELECT * FROM daily_topics WHERE extract_date = %s "
                    "ORDER BY id DESC LIMIT 1",
                    (target_date,),
                )
                row = cursor.fetchone()
            if row:
                row["keywords"] = self._decode_keywords(row.get("keywords"))
            return row
        except Exception as exc:
            print(f"Could not load daily topics: {exc}")
            return None

    def get_recent_topics(self, days: int = 7) -> List[Dict[str, Any]]:
        if days < 0:
            raise ValueError("days must be non-negative.")
        try:
            with self.connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT *
                    FROM daily_topics
                    WHERE extract_date >= DATE_SUB(CURDATE(), INTERVAL %s DAY)
                    ORDER BY extract_date DESC, id DESC
                    """,
                    (days,),
                )
                rows = cursor.fetchall()
            for row in rows:
                row["keywords"] = self._decode_keywords(row.get("keywords"))
            return rows
        except Exception as exc:
            print(f"Could not load recent topic analyses: {exc}")
            return []

    def get_summary_stats(self, days: int = 7) -> Dict[str, List[Dict[str, Any]]]:
        if days < 0:
            raise ValueError("days must be non-negative.")
        try:
            with self.connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT crawl_date, COUNT(*) AS news_count,
                           COUNT(DISTINCT source_platform) AS platforms_count
                    FROM daily_news
                    WHERE crawl_date >= DATE_SUB(CURDATE(), INTERVAL %s DAY)
                    GROUP BY crawl_date ORDER BY crawl_date DESC
                    """,
                    (days,),
                )
                news_stats = cursor.fetchall()
                cursor.execute(
                    """
                    SELECT extract_date, keywords, CHAR_LENGTH(summary) AS summary_length,
                           news_count, processing_status
                    FROM daily_topics
                    WHERE extract_date >= DATE_SUB(CURDATE(), INTERVAL %s DAY)
                    ORDER BY extract_date DESC
                    """,
                    (days,),
                )
                topic_stats = cursor.fetchall()
            for row in topic_stats:
                row["keywords"] = self._decode_keywords(row.get("keywords"))
            return {"news_stats": news_stats, "topics_stats": topic_stats}
        except Exception as exc:
            print(f"Could not load summary statistics: {exc}")
            return {"news_stats": [], "topics_stats": []}
