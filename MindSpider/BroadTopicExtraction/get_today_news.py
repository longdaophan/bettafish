#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
BroadTopicExtraction news retrieval and collection
Combines news API calls with database persistence.
"""

import sys
import asyncio
import httpx
import json
from datetime import datetime, date
from pathlib import Path
from typing import List, Dict, Optional


project_root = Path(__file__).parent.parent
sys.path.append(str(project_root))

try:
    from BroadTopicExtraction.database_manager import DatabaseManager
except ImportError as e:
    raise ImportError(f"Module import failed: {e}")


BASE_URL = "https://newsnow.busiyi.world"


SOURCE_NAMES = {
    "weibo": "Weibo Trending",
    "zhihu": "Zhihu Trending",
    "bilibili-hot-search": "Bilibili Trending",
    "toutiao": "Toutiao Trending",
    "douyin": "Douyin Trending",
    "github-trending-today": "GitHub Trending",
    "coolapk": "Coolapk Trending",
    "tieba": "Baidu Tieba",
    "wallstreetcn": "WallstreetCN",
    "thepaper": "The Paper",
    "cls-hot": "CLS Finance",
    "xueqiu": "Xueqiu Trending",
    "kuaishou": "Kuaishou Trending"
}

class NewsCollector:
    """News collector combining API retrieval and database persistence."""
    
    def __init__(self):
        """Initialize the news collector."""
        self.db_manager = DatabaseManager()
        self.supported_sources = list(SOURCE_NAMES.keys())
    
    def close(self):
        """Close resources."""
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
    

    
    async def fetch_news(self, source: str) -> dict:
        """Retrieve the latest news from a specified source."""
        url = f"{BASE_URL}/api/s?id={source}&latest"
        headers = {"Accept": "application/json"}
        
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.get(url, headers=headers)
                response.raise_for_status()
                

                data = json.loads(response.text)
                return {
                    "source": source,
                    "status": "success",
                    "data": data,
                    "timestamp": datetime.now().isoformat()
                }
        except httpx.TimeoutException:
            return {
                "source": source,
                "status": "timeout",
                "error": "Request timed out",
                "timestamp": datetime.now().isoformat()
            }
        except httpx.HTTPStatusError as e:
            return {
                "source": source,
                "status": "http_error",
                "error": f"HTTP error:  {e.response.status_code}",
                "timestamp": datetime.now().isoformat()
            }
        except Exception as e:
            return {
                "source": source,
                "status": "error",
                "error": f"Unknown error:  {str(e)}",
                "timestamp": datetime.now().isoformat()
            }
    
    async def get_popular_news(self, sources: List[str] = None) -> List[dict]:
        """Retrieve trending news."""
        if sources is None:
            sources = list(SOURCE_NAMES.keys())
        
        print(f"Retrieving  {len(sources)}  news sources...")
        print("=" * 80)
        
        results = []
        for source in sources:
            source_name = SOURCE_NAMES.get(source, source)
            print(f"Retrieving  {source_name} ...")
            result = await self.fetch_news(source)
            results.append(result)
            
            if result["status"] == "success":
                data = result["data"]
                if 'items' in data and isinstance(data['items'], list):
                    count = len(data['items'])
                    print(f"✓ {source_name}: retrieved  {count}  news items")
                else:
                    print(f"✓ {source_name}: retrieval successful")
            else:
                print(f"✗ {source_name}: {result.get('error', 'retrieval failed')}")
            

            await asyncio.sleep(0.5)
        
        return results
    

    
    async def collect_and_save_news(self, sources: Optional[List[str]] = None) -> Dict:
        """
        Collect and save daily trending news.
        
        Args:
            sources: Optional source list; None selects all supported sources.
            
        Returns:
            Dictionary containing collection results.
        """
        print(f"Starting daily trending-news collection...")
        print(f"Time:  {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        

        if sources is None:

            sources = list(SOURCE_NAMES.keys())
        
        print(f"Collecting from  {len(sources)}  news sources:")
        for source in sources:
            source_name = SOURCE_NAMES.get(source, source)
            print(f"  - {source_name}")
        
        try:

            results = await self.get_popular_news(sources)
            

            processed_data = self._process_news_results(results)
            

            if processed_data['news_list']:
                saved_count = self.db_manager.save_daily_news(
                    processed_data['news_list'], 
                    date.today()
                )
                processed_data['saved_count'] = saved_count
            

            self._print_collection_summary(processed_data)
            
            return processed_data
            
        except Exception as e:
            print(f"News collection failed:  {e}")
            return {
                'success': False,
                'error': str(e),
                'news_list': [],
                'total_news': 0
            }
    
    def _process_news_results(self, results: List[Dict]) -> Dict:
        """Process retrieved news results."""
        news_list = []
        successful_sources = 0
        total_news = 0
        
        for result in results:
            source = result['source']
            status = result['status']
            
            if status == 'success':
                successful_sources += 1
                data = result['data']
                
                if 'items' in data and isinstance(data['items'], list):
                    source_news_count = len(data['items'])
                    total_news += source_news_count
                    

                    for i, item in enumerate(data['items'], 1):
                        processed_news = self._process_news_item(item, source, i)
                        if processed_news:
                            news_list.append(processed_news)
        
        return {
            'success': True,
            'news_list': news_list,
            'successful_sources': successful_sources,
            'total_sources': len(results),
            'total_news': total_news,
            'collection_time': datetime.now().isoformat()
        }
    
    def _process_news_item(self, item: Dict, source: str, rank: int) -> Optional[Dict]:

        try:
            if isinstance(item, dict):
                title = item.get('title', 'Untitled').strip()
                url = item.get('url', '')
                

                news_id = f"{source}_{item.get('id', f'rank_{rank}')}"
                
                return {
                    'id': news_id,
                    'title': title,
                    'url': url,
                    'source': source,
                    'rank': rank
                }
            else:

                title = str(item)[:100] if len(str(item)) > 100 else str(item)
                return {
                    'id': f"{source}_rank_{rank}",
                    'title': title,
                    'url': '',
                    'source': source,
                    'rank': rank
                }
                
        except Exception as e:
            print(f"Could not process a news item:  {e}")
            return None
    
    def _print_collection_summary(self, data: Dict):
        """Print the collection summary."""
        print("\n" + "=" * 50)
        print("News Collection Summary")
        print("=" * 50)
        
        print(f"Total sources:  {data['total_sources']}")
        print(f"Successful sources:  {data['successful_sources']}")
        print(f"Total news items:  {data['total_news']}")
        
        if 'saved_count' in data:
            print(f"Saved items:  {data['saved_count']}")
        
        print("=" * 50)
    
    def get_today_news(self) -> List[Dict]:
        """Retrieve today's news."""
        try:
            return self.db_manager.get_daily_news(date.today())
        except Exception as e:
            print(f"Could not retrieve today's news:  {e}")
            return []

async def main():
    """Test the news collector."""
    print("Test the news collector....")
    
    async with NewsCollector() as collector:

        result = await collector.collect_and_save_news(
            sources=["weibo", "zhihu"]  
        )
        
        if result['success']:
            print(f"Collection successful; retrieved  {result['total_news']}  news items")
        else:
            print(f"Collection failed:  {result.get('error', '')}")

if __name__ == "__main__":
    asyncio.run(main())
