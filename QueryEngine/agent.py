"""
Deep Search Agent main class
Integrates all modules into the complete deep-search workflow.
"""

import json
import os
import re
from datetime import datetime
from typing import Optional, Dict, Any, List

from .llms import LLMClient
from .nodes import (
    ReportStructureNode,
    FirstSearchNode, 
    ReflectionNode,
    FirstSummaryNode,
    ReflectionSummaryNode,
    ReportFormattingNode
)
from .state import State
from .tools import SearXNG news search, TavilyResponse
from .utils import Config, load_config, format_search_results_for_prompt


class DeepSearchAgent:
    """Deep Search Agent main class"""
    
    def __init__(self, config: Optional[Config] = None):
        """
        Initialize the Deep Search Agent.
        
        Args:
            config: Optional configuration object; loads defaults when omitted.
        """
        
        self.config = config or load_config()
        os.environ["TAVILY_API_KEY"] = self.config.tavily_api_key or ""
        
        # Initialize the LLM client.
        self.llm_client = self._initialize_llm()
        
        
        self.search_agency = SearXNG news search(api_key=self.config.tavily_api_key)
        
        
        self._initialize_nodes()
        
        
        self.state = State()
        
        
        os.makedirs(self.config.output_dir, exist_ok=True)
        
        print(f"Query Agent initialized.")
        print(f"LLM:  {self.llm_client.get_model_info()}")
        print(f"Search tools:  Local SearXNG search adapter (6 compatible tools).")
    
    def _initialize_llm(self) -> LLMClient:
        """Initialize the LLM client."""
        return LLMClient(
            api_key=self.config.llm_api_key,
            model_name=self.config.llm_model_name,
            base_url=self.config.llm_base_url,
        )
    
    def _initialize_nodes(self):
        """Initialize processing nodes."""
        self.first_search_node = FirstSearchNode(self.llm_client)
        self.reflection_node = ReflectionNode(self.llm_client)
        self.first_summary_node = FirstSummaryNode(self.llm_client)
        self.reflection_summary_node = ReflectionSummaryNode(self.llm_client)
        self.report_formatting_node = ReportFormattingNode(self.llm_client)
    
    def _validate_date_format(self, date_str: str) -> bool:
        """
        Validate that the date uses YYYY-MM-DD format.
        
        Args:
            date_str: Date string.
            
        Returns:
            Whether the value is valid.
        """
        if not date_str:
            return False
        
        # Validate the date format.
        pattern = r'^\d{4}-\d{2}-\d{2}$'
        if not re.match(pattern, date_str):
            return False
        
        # Check whether the date is valid.
        try:
            datetime.strptime(date_str, '%Y-%m-%d')
            return True
        except ValueError:
            return False
    
    def execute_search_tool(self, tool_name: str, query: str, **kwargs) -> TavilyResponse:
        """
        Execute the selected search tool.
        
        Args:
            tool_name: Search tool name. Supported values:
                - "basic_search_news": Basic news search (fast and general-purpose).
                - "deep_search_news": In-depth news research.
                - "search_news_last_24_hours": News from the last 24 hours.
                - "search_news_last_week": News from the last week.
                - "search_images_for_news": News image search.
                - "search_news_by_date": Search news within a date range.
            query: Search query.
            **kwargs: Additional parameters(such as start_date, end_date, and max_results)
            
        Returns:
            TavilyResponse object.
        """
        print(f"  → Execute search tool.: {tool_name}")
        
        if tool_name == "basic_search_news":
            max_results = kwargs.get("max_results", 7)
            return self.search_agency.basic_search_news(query, max_results)
        elif tool_name == "deep_search_news":
            return self.search_agency.deep_search_news(query)
        elif tool_name == "search_news_last_24_hours":
            return self.search_agency.search_news_last_24_hours(query)
        elif tool_name == "search_news_last_week":
            return self.search_agency.search_news_last_week(query)
        elif tool_name == "search_images_for_news":
            return self.search_agency.search_images_for_news(query)
        elif tool_name == "search_news_by_date":
            start_date = kwargs.get("start_date")
            end_date = kwargs.get("end_date")
            if not start_date or not end_date:
                raise ValueError("search_news_by_date requires both start_date and end_date.")
            return self.search_agency.search_news_by_date(query, start_date, end_date)
        else:
            print(f"  ⚠️  Unknown search tool:  {tool_name}，using the default basic search.")
            return self.search_agency.basic_search_news(query)
    
    def research(self, query: str, save_report: bool = True) -> str:
        """
        Run deep research.
        
        Args:
            query: Research query.
            save_report: Whether to save the report to disk.
            
        Returns:
            Final report content.
        """
        print(f"\n{'='*60}")
        print(f"Starting deep research:  {query}")
        print(f"{'='*60}")
        
        try:
            # Step 1: Generate the report outline.
            self._generate_report_structure(query)
            
            
            self._process_paragraphs()
            
            # Step 3: Generate the final report.
            final_report = self._generate_final_report()
            
            
            if save_report:
                self._save_report(final_report)
            
            print(f"\n{'='*60}")
            print("Deep research completed!")
            print(f"{'='*60}")
            
            return final_report
            
        except Exception as e:
            print(f"Research failed:  {str(e)}")
            raise e
    
    def _generate_report_structure(self, query: str):
        """Generate the report outline."""
        print(f"\n[Step 1] Building report outline...")
        
        
        report_structure_node = ReportStructureNode(self.llm_client, query)
        
        
        self.state = report_structure_node.mutate_state(state=self.state)
        
        print(f"Report outline generated with  {len(self.state.paragraphs)}  sections:")
        for i, paragraph in enumerate(self.state.paragraphs, 1):
            print(f"  {i}. {paragraph.title}")
    
    def _process_paragraphs(self):
        """Process all report sections."""
        total_paragraphs = len(self.state.paragraphs)
        
        for i in range(total_paragraphs):
            print(f"\n[Step 2.{i+1}] Researching section: {self.state.paragraphs[i].title}")
            print("-" * 50)
            
            
            self._initial_search_and_summary(i)
            
            
            self._reflection_loop(i)
            
            
            self.state.paragraphs[i].research.mark_completed()
            
            progress = (i + 1) / total_paragraphs * 100
            print(f"Section completed ({progress:.1f}%)")
    
    def _initial_search_and_summary(self, paragraph_index: int):
        """Run the initial search and summary."""
        paragraph = self.state.paragraphs[paragraph_index]
        
        
        search_input = {
            "title": paragraph.title,
            "content": paragraph.content
        }
        
        
        print("  - Generating search query...")
        search_output = self.first_search_node.run(search_input)
        search_query = search_output["search_query"]
        search_tool = search_output.get("search_tool", "basic_search_news")  # Default tool
        reasoning = search_output["reasoning"]
        
        print(f"  - Search query:  {search_query}")
        print(f"  - Selected tool:  {search_tool}")
        print(f"  - Reasoning:  {reasoning}")
        
        
        print("  - Running web search...")
        
        
        search_kwargs = {}
        if search_tool == "search_news_by_date":
            start_date = search_output.get("start_date")
            end_date = search_output.get("end_date")
            
            if start_date and end_date:
                
                if self._validate_date_format(start_date) and self._validate_date_format(end_date):
                    search_kwargs["start_date"] = start_date
                    search_kwargs["end_date"] = end_date
                    print(f"  - Date range:  {start_date} to {end_date}")
                else:
                    print(f"  ⚠️  Invalid date format (expected YYYY-MM-DD); falling back to basic search.")
                    print(f"      Provided dates:  start_date={start_date}, end_date={end_date}")
                    search_tool = "basic_search_news"
            else:
                print(f"  ⚠️  search_news_by_date is missing date parameters; falling back to basic search.")
                search_tool = "basic_search_news"
        
        search_response = self.execute_search_tool(search_tool, search_query, **search_kwargs)
        
        
        search_results = []
        if search_response and search_response.results:
            
            max_results = min(len(search_response.results), 10)
            for result in search_response.results[:max_results]:
                search_results.append({
                    'title': result.title,
                    'url': result.url,
                    'content': result.content,
                    'score': result.score,
                    'raw_content': result.raw_content,
                    'published_date': result.published_date  # Added field
                })
        
        if search_results:
            print(f"  - Found  {len(search_results)} search results")
            for j, result in enumerate(search_results, 1):
                date_info = f" (published:  {result.get('published_date', 'N/A')})" if result.get('published_date') else ""
                print(f"    {j}. {result['title'][:50]}...{date_info}")
        else:
            print("  - No search results found.")
        
        
        paragraph.research.add_search_results(search_query, search_results)
        
        
        print("  - Generating initial summary...")
        summary_input = {
            "title": paragraph.title,
            "content": paragraph.content,
            "search_query": search_query,
            "search_results": format_search_results_for_prompt(
                search_results, self.config.max_content_length
            )
        }
        
        
        self.state = self.first_summary_node.mutate_state(
            summary_input, self.state, paragraph_index
        )
        
        print("  - Initial summary completed.")
    
    def _reflection_loop(self, paragraph_index: int):
        """Run the reflection loop."""
        paragraph = self.state.paragraphs[paragraph_index]
        
        for reflection_i in range(self.config.max_reflections):
            print(f"  - Reflection {reflection_i + 1}/{self.config.max_reflections}...")
            
            
            reflection_input = {
                "title": paragraph.title,
                "content": paragraph.content,
                "paragraph_latest_state": paragraph.research.latest_summary
            }
            
            
            reflection_output = self.reflection_node.run(reflection_input)
            search_query = reflection_output["search_query"]
            search_tool = reflection_output.get("search_tool", "basic_search_news")  # Default tool
            reasoning = reflection_output["reasoning"]
            
            print(f"    Reflection query:  {search_query}")
            print(f"    Selected tool:  {search_tool}")
            print(f"    Reflection reasoning:  {reasoning}")
            
            
            
            search_kwargs = {}
            if search_tool == "search_news_by_date":
                start_date = reflection_output.get("start_date")
                end_date = reflection_output.get("end_date")
                
                if start_date and end_date:
                    
                    if self._validate_date_format(start_date) and self._validate_date_format(end_date):
                        search_kwargs["start_date"] = start_date
                        search_kwargs["end_date"] = end_date
                        print(f"    Date range:  {start_date} to {end_date}")
                    else:
                        print(f"    ⚠️  Invalid date format (expected YYYY-MM-DD); falling back to basic search.")
                        print(f"        Provided dates:  start_date={start_date}, end_date={end_date}")
                        search_tool = "basic_search_news"
                else:
                    print(f"    ⚠️  search_news_by_date is missing date parameters; falling back to basic search.")
                    search_tool = "basic_search_news"
            
            search_response = self.execute_search_tool(search_tool, search_query, **search_kwargs)
            
            
            search_results = []
            if search_response and search_response.results:
                
                max_results = min(len(search_response.results), 10)
                for result in search_response.results[:max_results]:
                    search_results.append({
                        'title': result.title,
                        'url': result.url,
                        'content': result.content,
                        'score': result.score,
                        'raw_content': result.raw_content,
                        'published_date': result.published_date
                    })
            
            if search_results:
                print(f"    Found  {len(search_results)}  reflection search results")
                for j, result in enumerate(search_results, 1):
                    date_info = f" (published:  {result.get('published_date', 'N/A')})" if result.get('published_date') else ""
                    print(f"      {j}. {result['title'][:50]}...{date_info}")
            else:
                print("    No reflection search results found.")
            
            
            paragraph.research.add_search_results(search_query, search_results)
            
            
            reflection_summary_input = {
                "title": paragraph.title,
                "content": paragraph.content,
                "search_query": search_query,
                "search_results": format_search_results_for_prompt(
                    search_results, self.config.max_content_length
                ),
                "paragraph_latest_state": paragraph.research.latest_summary
            }
            
            
            self.state = self.reflection_summary_node.mutate_state(
                reflection_summary_input, self.state, paragraph_index
            )
            
            print(f"    Reflection {reflection_i + 1} completed.")
    
    def _generate_final_report(self) -> str:
        """Generate the final report."""
        print(f"\n[Step 3] Generating final report...")
        
        
        report_data = []
        for paragraph in self.state.paragraphs:
            report_data.append({
                "title": paragraph.title,
                "paragraph_latest_state": paragraph.research.latest_summary
            })
        
        
        try:
            final_report = self.report_formatting_node.run(report_data)
        except Exception as e:
            print(f"LLM formatting failed; using fallback formatter:  {str(e)}")
            final_report = self.report_formatting_node.format_report_manually(
                report_data, self.state.report_title
            )
        
        
        self.state.final_report = final_report
        self.state.mark_completed()
        
        print("Final report generation completed.")
        return final_report
    
    def _save_report(self, report_content: str):
        """Save the report to a file."""
        
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        query_safe = "".join(c for c in self.state.query if c.isalnum() or c in (' ', '-', '_')).rstrip()
        query_safe = query_safe.replace(' ', '_')[:30]
        
        filename = f"deep_search_report_{query_safe}_{timestamp}.md"
        filepath = os.path.join(self.config.output_dir, filename)
        
        
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(report_content)
        
        print(f"Report saved to: {filepath}")
        
        
        if self.config.save_intermediate_states:
            state_filename = f"state_{query_safe}_{timestamp}.json"
            state_filepath = os.path.join(self.config.output_dir, state_filename)
            self.state.save_to_file(state_filepath)
            print(f"State saved to: {state_filepath}")
    
    def get_progress_summary(self) -> Dict[str, Any]:
        """Get a progress summary."""
        return self.state.get_progress_summary()
    
    def load_state(self, filepath: str):
        """Load state from a file."""
        self.state = State.load_from_file(filepath)
        print(f"State loaded from {filepath}")
    
    def save_state(self, filepath: str):
        """Save state to a file."""
        self.state.save_to_file(filepath)
        print(f"State saved to {filepath}")


def create_agent(config_file: Optional[str] = None) -> DeepSearchAgent:
    """
    Create a Deep Search Agent instance.
    
    Args:
        config_file: Configuration file path.
        
    Returns:
        DeepSearchAgent instance.
    """
    config = load_config(config_file)
    return DeepSearchAgent(config)
