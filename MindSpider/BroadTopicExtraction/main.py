#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
BroadTopicExtraction main program
Runs the complete topic-extraction workflow and provides a command-line interface.
"""

import sys
import asyncio
import argparse
from datetime import datetime, date
from pathlib import Path
from typing import List, Dict, Optional


project_root = Path(__file__).parent.parent
sys.path.append(str(project_root))

try:
    from BroadTopicExtraction.get_today_news import NewsCollector, SOURCE_NAMES
    from BroadTopicExtraction.topic_extractor import TopicExtractor
    from BroadTopicExtraction.database_manager import DatabaseManager
except ImportError as e:
    print(f"Module import failed: {e}")
    print("Run this command from the repository root and install all required dependencies.")
    sys.exit(1)

class BroadTopicExtraction:
    """Main BroadTopicExtraction workflow."""
    
    def __init__(self):
        """Initialize resources."""
        self.news_collector = NewsCollector()
        self.topic_extractor = TopicExtractor()
        self.db_manager = DatabaseManager()
        
        print("BroadTopicExtraction Initialize resources.")
    
    def close(self):
        """Close resources."""
        if self.news_collector:
            self.news_collector.close()
        if self.db_manager:
            self.db_manager.close()
    
    def __enter__(self):
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
    
    async def __aenter__(self):
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        self.close()
    
    async def run_daily_extraction(self, 
                                  news_sources: Optional[List[str]] = None,
                                  max_keywords: int = 100) -> Dict:
        """
        Run the daily topic-extraction workflow.
        
        Args:
            news_sources: Optional source list; None selects all supported sources.
            max_keywords: Maximum number of keywords.
            
        Returns:
            Dictionary containing the complete extraction result.
        """
        print("\n" + "=" * 80)
        print("MindSpider - Daily Topic Extraction")
        print("=" * 80)
        print(f"Execution time:  {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        print(f"Target date:  {date.today()}")
        
        if news_sources:
            print(f"Selected platforms:  {len(news_sources)} ")
            for source in news_sources:
                source_name = SOURCE_NAMES.get(source, source)
                print(f"  - {source_name}")
        else:
            print(f"Source platforms: all {len(SOURCE_NAMES)} ")
        
        print(f"Maximum keywords:  {max_keywords} ")
        
        extraction_result = {
            'success': False,
            'extraction_date': date.today().isoformat(),
            'start_time': datetime.now().isoformat(),
            'news_collection': {},
            'topic_extraction': {},
            'database_save': {},
            'error': None
        }
        
        try:

            print("\n[Step 1] Collecting trending news...")
            news_result = await self.news_collector.collect_and_save_news(
                sources=news_sources
            )
            
            extraction_result['news_collection'] = {
                'success': news_result['success'],
                'total_news': news_result.get('total_news', 0),
                'successful_sources': news_result.get('successful_sources', 0),
                'total_sources': news_result.get('total_sources', 0)
            }
            
            if not news_result['success'] or not news_result['news_list']:
                raise Exception("News collection failed or no news was returned.")
            

            print("\n[Step 2] Extracting keywords and generating a summary...")
            keywords, summary = self.topic_extractor.extract_keywords_and_summary(
                news_result['news_list'], 
                max_keywords=max_keywords
            )
            
            extraction_result['topic_extraction'] = {
                'success': len(keywords) > 0,
                'keywords_count': len(keywords),
                'keywords': keywords,
                'summary': summary
            }
            
            if not keywords:
                print("Warning: no valid keywords were extracted.")
            

            print("\n[Step 3] Saving analysis results to the database...")
            save_success = self.db_manager.save_daily_topics(
                keywords, summary, date.today()
            )
            
            extraction_result['database_save'] = {
                'success': save_success
            }
            
            extraction_result['success'] = True
            extraction_result['end_time'] = datetime.now().isoformat()
            
            print("\n" + "=" * 80)
            print("Daily topic extraction completed.")
            print("=" * 80)
            
            return extraction_result
            
        except Exception as e:
            print(f"\nTopic extraction failed:  {e}")
            extraction_result['error'] = str(e)
            extraction_result['end_time'] = datetime.now().isoformat()
            return extraction_result
    
    def print_extraction_results(self, extraction_result: Dict):
        """Print the extraction results."""
        print("\n" + "=" * 80)
        print("Topic Extraction Results")
        print("=" * 80)
        
        if not extraction_result['success']:
            print(f"❌ Extraction failed:  {extraction_result.get('error', '')}")
            return
        

        news_data = extraction_result.get('news_collection', {})
        print(f"📰 News collected:  {news_data.get('total_news', 0)}  news items")
        print(f"   Successful sources:  {news_data.get('successful_sources', 0)}/{news_data.get('total_sources', 0)}")
        

        topic_data = extraction_result.get('topic_extraction', {})
        keywords = topic_data.get('keywords', [])
        summary = topic_data.get('summary', '')
        
        print(f"\n🔑 Keywords extracted:  {len(keywords)} ")
        if keywords:

            for i in range(0, len(keywords), 5):
                keyword_group = keywords[i:i+5]
                print(f"   {', '.join(keyword_group)}")
        
        print(f"\n📝 News summary:")
        print(f"   {summary}")
        

        db_data = extraction_result.get('database_save', {})
        if db_data.get('success'):
            print(f"\n💾 Database save: successful")
        else:
            print(f"\n💾 Database save: failed")
        
        print("\n" + "=" * 80)
    
    def get_keywords_for_crawling(self, extract_date: date = None) -> List[str]:
        """
        Get keywords for downstream crawling.
        
        Args:
            extract_date: Extraction date; defaults to today.
            
        Returns:
            List of keywords.
        """
        try:

            topics_data = self.db_manager.get_daily_topics(extract_date)
            
            if not topics_data:
                print(f"No topic data found for  {extract_date or date.today()} ")
                return []
            
            keywords = topics_data['keywords']
            

            search_keywords = self.topic_extractor.get_search_keywords(keywords)
            
            print(f"Prepared  {len(search_keywords)} ")
            return search_keywords
            
        except Exception as e:
            print(f"Could not retrieve crawling keywords:  {e}")
            return []
    
    def get_daily_analysis(self, target_date: date = None) -> Optional[Dict]:
        """Get analysis results for a specified date."""
        try:
            return self.db_manager.get_daily_topics(target_date)
        except Exception as e:
            print(f"Could not retrieve daily analysis:  {e}")
            return None
    
    def get_recent_analysis(self, days: int = 7) -> List[Dict]:
        """Get analysis results for recent days."""
        try:
            return self.db_manager.get_recent_topics(days)
        except Exception as e:
            print(f"Could not retrieve recent analyses:  {e}")
            return []



async def run_extraction_command(sources=None, keywords_count=100, show_details=True):
    """Run the topic-extraction command."""
    
    try:
        async with BroadTopicExtraction() as extractor:

            result = await extractor.run_daily_extraction(
                news_sources=sources,
                max_keywords=keywords_count
            )
            
            if result['success']:
                if show_details:

                    extractor.print_extraction_results(result)
                else:

                    news_data = result.get('news_collection', {})
                    topic_data = result.get('topic_extraction', {})
                    
                    print(f"✅ Topic extraction completed successfully.")
                    print(f"   News collected:  {news_data.get('total_news', 0)} ")
                    print(f"   Keywords extracted:  {len(topic_data.get('keywords', []))} ")
                    print(f"   Summary length:  {len(topic_data.get('summary', ''))} characters")
                

                crawling_keywords = extractor.get_keywords_for_crawling()
                
                if crawling_keywords:
                    print(f"\n🔑 Search keywords prepared for DeepSentimentCrawling:")
                    print(f"   {', '.join(crawling_keywords)}")
                    

                    keywords_file = project_root / "data" / "daily_keywords.txt"
                    keywords_file.parent.mkdir(exist_ok=True)
                    
                    with open(keywords_file, 'w', encoding='utf-8') as f:
                        f.write('\n'.join(crawling_keywords))
                    
                    print(f"   Keywords saved to:  {keywords_file}")
                
                return True
                
            else:
                print(f"❌ Topic extraction failed:  {result.get('error', '')}")
                return False
                
    except Exception as e:
        print(f"❌ Execution failed:  {e}")
        return False

def main():

    parser = argparse.ArgumentParser(description="MindSpider daily topic extraction utility")
    parser.add_argument("--sources", nargs="+", help="Specify news-source platforms", 
                       choices=list(SOURCE_NAMES.keys()))
    parser.add_argument("--keywords", type=int, default=100, help="Maximum number of keywords (default: 100)")
    parser.add_argument("--quiet", action="store_true", help="Use concise output")
    parser.add_argument("--list-sources", action="store_true", help="List supported news sources")
    
    args = parser.parse_args()
    
    # List supported news sources
    if args.list_sources:
        print("Supported news-source platforms:")
        for source, name in SOURCE_NAMES.items():
            print(f"  {source:<25} {name}")
        return
    

    if args.keywords < 1 or args.keywords > 200:
        print("Keyword count must be between 1 and 200.")
        sys.exit(1)
    

    try:
        success = asyncio.run(run_extraction_command(
            sources=args.sources,
            keywords_count=args.keywords,
            show_details=not args.quiet
        ))
        
        sys.exit(0 if success else 1)
        
    except KeyboardInterrupt:
        print("\nOperation interrupted by the user.")
        sys.exit(1)

if __name__ == "__main__":
    main()
