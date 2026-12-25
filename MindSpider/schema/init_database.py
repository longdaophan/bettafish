#!/usr/bin/env python3
"""Safely initialize the MySQL 8.4 MediaCrawler and MindSpider schemas.

The target database must be empty. Existing tables and views cause an abort,
so this script will not overwrite data from a prior installation.
"""
from __future__ import annotations
import sys
from pathlib import Path
from typing import List
import pymysql

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
try:
    import config
except ImportError as exc:
    raise SystemExit("Could not import MindSpider/config.py.") from exc

REQUIRED_TABLES = {"daily_news", "daily_topics", "topic_news_relation", "crawling_tasks"}
REQUIRED_VIEWS = {"v_topic_crawling_stats", "v_daily_summary"}


def split_sql_statements(sql_text: str) -> List[str]:
    """Split SQL on semicolons outside quoted values, identifiers, and comments."""
    statements, current = [], []
    quote = None
    line_comment = block_comment = False
    i = 0
    while i < len(sql_text):
        ch = sql_text[i]
        nxt = sql_text[i + 1] if i + 1 < len(sql_text) else ""
        if line_comment:
            if ord(ch) == 10:
                line_comment = False
                current.append(chr(10))
            i += 1
            continue
        if block_comment:
            if ch == "*" and nxt == "/":
                block_comment = False
                current.append(" ")
                i += 2
            else:
                i += 1
            continue
        if quote:
            current.append(ch)
            if ord(ch) == 92 and quote in ("'", '"') and nxt:
                current.append(nxt)
                i += 2
                continue
            if ch == quote:
                if nxt == quote:
                    current.append(nxt)
                    i += 2
                    continue
                quote = None
            i += 1
            continue
        if ch in ("'", '"', chr(96)):
            quote = ch
            current.append(ch)
            i += 1
            continue
        if ch == "#" or (
            ch == "-" and nxt == "-"
            and (i + 2 == len(sql_text) or sql_text[i + 2].isspace())
        ):
            line_comment = True
            i += 1 if ch == "#" else 2
            continue
        if ch == "/" and nxt == "*":
            block_comment = True
            i += 2
            continue
        if ch == ";":
            statement = "".join(current).strip()
            if statement:
                statements.append(statement)
            current = []
        else:
            current.append(ch)
        i += 1
    if quote or block_comment:
        raise ValueError("SQL contains an unterminated quote or block comment.")
    trailing = "".join(current).strip()
    if trailing:
        statements.append(trailing)
    return statements

def connect_server():
    return pymysql.connect(
        host=config.DB_HOST, port=int(config.DB_PORT), user=config.DB_USER,
        password=config.DB_PASSWORD, charset=config.DB_CHARSET,
        autocommit=True, connect_timeout=10,
    )


def create_database(connection):
    name = str(config.DB_NAME)
    charset = str(config.DB_CHARSET)
    if not name or not name.replace("_", "").isalnum():
        raise ValueError("DB_NAME must contain only letters, numbers, and underscores.")
    if not charset.replace("_", "").isalnum():
        raise ValueError("DB_CHARSET is invalid.")
    with connection.cursor() as cursor:
        cursor.execute(
            f"CREATE DATABASE IF NOT EXISTS {name} "
            f"CHARACTER SET {charset} COLLATE utf8mb4_0900_ai_ci"
        )
    connection.select_db(name)


def existing_objects(connection):
    with connection.cursor() as cursor:
        cursor.execute("SHOW FULL TABLES")
        return cursor.fetchall()


def execute_sql_file(connection, path: Path, label: str) -> bool:
    if not path.is_file():
        print(f"Missing SQL file: {path}")
        return False
    try:
        statements = split_sql_statements(path.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        print(f"Could not parse {path}: {exc}")
        return False
    with connection.cursor() as cursor:
        for index, statement in enumerate(statements, 1):
            try:
                cursor.execute(statement)
            except Exception as exc:
                preview = " ".join(statement.split())[:220]
                print(f"{label}: statement {index}/{len(statements)} failed: {exc}")
                print(f"SQL: {preview}")
                return False
    print(f"{label}: executed {len(statements)} statements.")
    return True


def verify_schema(connection) -> bool:
    with connection.cursor() as cursor:
        cursor.execute("SHOW FULL TABLES")
        rows = cursor.fetchall()
    tables = {row[0] for row in rows if row[1] == "BASE TABLE"}
    views = {row[0] for row in rows if row[1] == "VIEW"}
    missing_tables = sorted(REQUIRED_TABLES - tables)
    missing_views = sorted(REQUIRED_VIEWS - views)
    if missing_tables or missing_views:
        print(f"Missing required tables: {missing_tables}")
        print(f"Missing required views: {missing_views}")
        return False
    print(f"Schema verified: {len(tables)} tables and {len(views)} views.")
    return True


def main() -> int:
    print(f"Connecting to MySQL at {config.DB_HOST}:{config.DB_PORT}")
    connection = connect_server()
    try:
        create_database(connection)
        objects = existing_objects(connection)
        if objects:
            print(
                f"Refusing to initialize database '{config.DB_NAME}': "
                f"it already contains {len(objects)} tables/views."
            )
            print("Use a new, empty database. No existing data has been changed.")
            return 1

        schema_dir = Path(__file__).resolve().parent
        crawler_sql = (
            schema_dir.parent / "DeepSentimentCrawling" / "MediaCrawler"
            / "schema" / "tables.sql"
        )
        mindspider_sql = schema_dir / "mindspider_tables.sql"
        if not execute_sql_file(connection, crawler_sql, "MediaCrawler schema"):
            return 1
        if not execute_sql_file(connection, mindspider_sql, "MindSpider schema"):
            return 1
        if not verify_schema(connection):
            return 1
        print("Database initialization completed successfully.")
        return 0
    except Exception as exc:
        print(f"Database initialization failed: {exc}")
        return 1
    finally:
        connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
