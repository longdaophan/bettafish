#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MindSpider database administration utility.
Provides database inspection, statistics, and optional data cleanup.
"""

import os
import sys
import pymysql
import argparse
from pathlib import Path
from datetime import datetime, timedelta


project_root = Path(__file__).parent.parent
sys.path.append(str(project_root))

try:
    import config
except ImportError:
    print("Error: could not import config.py.")
    sys.exit(1)

class DatabaseManager:
    def __init__(self):
        self.connection = None
        self.connect()
    
    def connect(self):
        """Connect to the database."""
        try:
            self.connection = pymysql.connect(
                host=config.DB_HOST,
                port=config.DB_PORT,
                user=config.DB_USER,
                password=config.DB_PASSWORD,
                database=config.DB_NAME,
                charset=config.DB_CHARSET,
                autocommit=True
            )
            print(f"Connected to database:  {config.DB_NAME}")
        except Exception as e:
            print(f"Database connection failed:  {e}")
            sys.exit(1)
    
    def close(self):
        """Close the database connection."""
        if self.connection:
            self.connection.close()
    
    def show_tables(self):
        """Show all database tables."""
        print("\n" + "=" * 60)
        print("Database tables")
        print("=" * 60)
        
        cursor = self.connection.cursor()
        cursor.execute("SHOW TABLES")
        tables = cursor.fetchall()
        
        if not tables:
            print("No tables found in the database.")
            return
        

        mindspider_tables = []
        mediacrawler_tables = []
        
        for table in tables:
            table_name = table[0]
            if table_name in ['daily_news', 'daily_topics', 'topic_news_relation', 'crawling_tasks']:
                mindspider_tables.append(table_name)
            else:
                mediacrawler_tables.append(table_name)
        
        print("MindSpider core tables:")
        for table in mindspider_tables:
            cursor.execute(f"SELECT COUNT(*) FROM {table}")
            count = cursor.fetchone()[0]
            print(f"  - {table:<25} ({count:>6}  records)")
        
        print("\nMediaCrawler platform tables:")
        for table in mediacrawler_tables:
            try:
                cursor.execute(f"SELECT COUNT(*) FROM {table}")
                count = cursor.fetchone()[0]
                print(f"  - {table:<25} ({count:>6}  records)")
            except:
                print(f"  - {table:<25} (query failed)")
    
    def show_statistics(self):
        """Display database statistics."""
        print("\n" + "=" * 60)
        print("Database statistics")
        print("=" * 60)
        
        cursor = self.connection.cursor()
        
        try:

            cursor.execute("SELECT COUNT(*) FROM daily_news")
            news_count = cursor.fetchone()[0]
            
            cursor.execute("SELECT COUNT(DISTINCT crawl_date) FROM daily_news")
            news_days = cursor.fetchone()[0]
            
            cursor.execute("SELECT COUNT(DISTINCT source_platform) FROM daily_news")
            platforms = cursor.fetchone()[0]
            
            print(f"News data:")
            print(f"  - Total news:  {news_count}")
            print(f"  - Days covered:  {news_days}")
            print(f"  - News platforms:  {platforms}")
            

            cursor.execute("SELECT COUNT(*) FROM daily_topics")
            topic_count = cursor.fetchone()[0]
            
            cursor.execute("SELECT COUNT(DISTINCT extract_date) FROM daily_topics")
            topic_days = cursor.fetchone()[0]
            
            print(f"\nTopic data:")
            print(f"  - Total topics:  {topic_count}")
            print(f"  - Extraction days:  {topic_days}")
            

            cursor.execute("SELECT COUNT(*) FROM crawling_tasks")
            task_count = cursor.fetchone()[0]
            
            cursor.execute("SELECT task_status, COUNT(*) FROM crawling_tasks GROUP BY task_status")
            task_status = cursor.fetchall()
            
            print(f"\nCrawling tasks:")
            print(f"  - Total tasks:  {task_count}")
            for status, count in task_status:
                print(f"  - {status}: {count}")
            

            print(f"\nContent by platform:")
            platform_tables = {
                'xhs_note': 'Xiaohongshu',
                'douyin_aweme': 'Douyin',
                'kuaishou_video': 'Kuaishou',
                'bilibili_video': 'Bilibili',
                'weibo_note': 'Weibo',
                'tieba_note': 'Tieba',
                'zhihu_content': 'Zhihu'
            }
            
            for table, platform in platform_tables.items():
                try:
                    cursor.execute(f"SELECT COUNT(*) FROM {table}")
                    count = cursor.fetchone()[0]
                    print(f"  - {platform}: {count}")
                except:
                    print(f"  - {platform}: table does not exist")
                    
        except Exception as e:
            print(f"query failed: {e}")
    
    def show_recent_data(self, days=7):
        """Show data from recent days."""
        print(f"\n" + "=" * 60)
        print(f"Last {days} days of data")
        print("=" * 60)
        
        cursor = self.connection.cursor()
        

        cursor.execute("""
            SELECT crawl_date, COUNT(*) as news_count, COUNT(DISTINCT source_platform) as platforms
            FROM daily_news 
            WHERE crawl_date >= DATE_SUB(CURDATE(), INTERVAL %s DAY)
            GROUP BY crawl_date 
            ORDER BY crawl_date DESC
        """, (days,))
        
        news_data = cursor.fetchall()
        if news_data:
            print("Daily news statistics:")
            for date, count, platforms in news_data:
                print(f"  {date}: {count}  news items,  {platforms}  platforms")
        

        cursor.execute("""
            SELECT extract_date, COUNT(*) as topic_count
            FROM daily_topics 
            WHERE extract_date >= DATE_SUB(CURDATE(), INTERVAL %s DAY)
            GROUP BY extract_date 
            ORDER BY extract_date DESC
        """, (days,))
        
        topic_data = cursor.fetchall()
        if topic_data:
            print("\nDaily topic statistics:")
            for date, count in topic_data:
                print(f"  {date}: {count}  topics")
    
    def cleanup_old_data(self, days=90, dry_run=True):
        """Clean up old data."""
        print(f"\n" + "=" * 60)
        print(f"{days}-day-old data ({'preview mode' if dry_run else 'execution mode'})")
        print("=" * 60)
        
        cursor = self.connection.cursor()
        cutoff_date = datetime.now() - timedelta(days=days)
        

        cleanup_queries = [
            ("daily_news", f"SELECT COUNT(*) FROM daily_news WHERE crawl_date < '{cutoff_date.date()}'"),
            ("daily_topics", f"SELECT COUNT(*) FROM daily_topics WHERE extract_date < '{cutoff_date.date()}'"),
            ("crawling_tasks", f"SELECT COUNT(*) FROM crawling_tasks WHERE scheduled_date < '{cutoff_date.date()}'")
        ]
        
        for table, query in cleanup_queries:
            cursor.execute(query)
            count = cursor.fetchone()[0]
            if count > 0:
                print(f"  {table}: {count}  records")
                if not dry_run:
                    delete_query = query.replace("SELECT COUNT(*)", "DELETE")
                    cursor.execute(delete_query)
                    print(f"    Deleted  {count}  records")
            else:
                print(f"  {table}: no cleanup required")
        
        if dry_run:
            print("\npreview mode，。 --execute 。")

def main():
    parser = argparse.ArgumentParser(description="MindSpider database administration utility")
    parser.add_argument("--tables", action="store_true", help="Show all database tables.")
    parser.add_argument("--stats", action="store_true", help="Display database statistics.")
    parser.add_argument("--recent", type=int, default=7, help="Last N days of data (7)")
    parser.add_argument("--cleanup", type=int, help="N-day-old data")
    parser.add_argument("--execute", action="store_true", help="Execute the cleanup operation")
    
    args = parser.parse_args()
    

    if not any([args.tables, args.stats, args.recent != 7, args.cleanup]):
        args.tables = True
        args.stats = True
    
    db_manager = DatabaseManager()
    
    try:
        if args.tables:
            db_manager.show_tables()
        
        if args.stats:
            db_manager.show_statistics()
        
        if args.recent != 7 or not any([args.tables, args.stats, args.cleanup]):
            db_manager.show_recent_data(args.recent)
        
        if args.cleanup:
            db_manager.cleanup_old_data(args.cleanup, dry_run=not args.execute)
    
    finally:
        db_manager.close()

if __name__ == "__main__":
    main()
