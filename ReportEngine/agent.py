"""
Report Agent main class
Integrates all modules into the complete report-generation workflow.
"""

import json
import os
import logging
from datetime import datetime
from typing import Optional, Dict, Any, List

from .llms import LLMClient
from .nodes import (
    TemplateSelectionNode,
    HTMLGenerationNode
)
from .state import ReportState
from .utils import Config, load_config


class FileCountBaseline:
    """File-count baseline manager."""
    
    def __init__(self):
        self.baseline_file = 'logs/report_baseline.json'
        self.baseline_data = self._load_baseline()
    
    def _load_baseline(self) -> Dict[str, int]:
        """Load baseline data."""
        try:
            if os.path.exists(self.baseline_file):
                with open(self.baseline_file, 'r', encoding='utf-8') as f:
                    return json.load(f)
        except Exception as e:
            print(f"Failed to load baseline data: {e}")
        return {}
    
    def _save_baseline(self):
        """Save baseline data."""
        try:
            os.makedirs(os.path.dirname(self.baseline_file), exist_ok=True)
            with open(self.baseline_file, 'w', encoding='utf-8') as f:
                json.dump(self.baseline_data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"Failed to save baseline data: {e}")
    
    def initialize_baseline(self, directories: Dict[str, str]) -> Dict[str, int]:
        """Initialize file-count baseline."""
        current_counts = {}
        
        for engine, directory in directories.items():
            if os.path.exists(directory):
                md_files = [f for f in os.listdir(directory) if f.endswith('.md')]
                current_counts[engine] = len(md_files)
            else:
                current_counts[engine] = 0
        
        # Save baseline data.
        self.baseline_data = current_counts.copy()
        self._save_baseline()
        
        print(f"File-count baseline initialized: {current_counts}")
        return current_counts
    
    def check_new_files(self, directories: Dict[str, str]) -> Dict[str, Any]:
        """Check for new files."""
        current_counts = {}
        new_files_found = {}
        all_have_new = True
        
        for engine, directory in directories.items():
            if os.path.exists(directory):
                md_files = [f for f in os.listdir(directory) if f.endswith('.md')]
                current_counts[engine] = len(md_files)
                baseline_count = self.baseline_data.get(engine, 0)
                
                if current_counts[engine] > baseline_count:
                    new_files_found[engine] = current_counts[engine] - baseline_count
                else:
                    new_files_found[engine] = 0
                    all_have_new = False
            else:
                current_counts[engine] = 0
                new_files_found[engine] = 0
                all_have_new = False
        
        return {
            'ready': all_have_new,
            'baseline_counts': self.baseline_data,
            'current_counts': current_counts,
            'new_files_found': new_files_found,
            'missing_engines': [engine for engine, count in new_files_found.items() if count == 0]
        }
    
    def get_latest_files(self, directories: Dict[str, str]) -> Dict[str, str]:
        """Get the latest file in each directory."""
        latest_files = {}
        
        for engine, directory in directories.items():
            if os.path.exists(directory):
                md_files = [f for f in os.listdir(directory) if f.endswith('.md')]
                if md_files:
                    latest_file = max(md_files, key=lambda x: os.path.getmtime(os.path.join(directory, x)))
                    latest_files[engine] = os.path.join(directory, latest_file)
        
        return latest_files


class ReportAgent:
    """Report Agent main class"""
    
    def __init__(self, config: Optional[Config] = None):
        """
        Initialize the Report Agent.
        
        Args:
            config: Optional configuration object; load defaults when omitted.
        """

        self.config = config or load_config()
        

        self.file_baseline = FileCountBaseline()
        

        self._setup_logging()
        
        # Initialize the LLM client.
        self.llm_client = self._initialize_llm()
        

        self._initialize_nodes()
        
        # Initialize file-count baseline.
        self._initialize_file_baseline()
        

        self.state = ReportState()
        

        os.makedirs(self.config.output_dir, exist_ok=True)
        
        self.logger.info("Report Agent initialized.")
        self.logger.info(f"LLM: {self.llm_client.get_model_info()}")
        
    def _setup_logging(self):
        """Configure logging."""

        log_dir = os.path.dirname(self.config.log_file)
        os.makedirs(log_dir, exist_ok=True)
        

        self.logger = logging.getLogger('ReportEngine')
        self.logger.setLevel(logging.INFO)
        

        if self.logger.handlers:
            self.logger.handlers.clear()
        

        file_handler = logging.FileHandler(self.config.log_file, encoding='utf-8')
        file_handler.setLevel(logging.INFO)
        

        console_handler = logging.StreamHandler()
        console_handler.setLevel(logging.INFO)
        

        formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
        file_handler.setFormatter(formatter)
        console_handler.setFormatter(formatter)
        

        self.logger.addHandler(file_handler)
        self.logger.addHandler(console_handler)
        

        self.logger.propagate = False
    
    def _report_directories(self) -> Dict[str, str]:
        """Return the three output directories consumed by Report Engine."""
        return {
            'insight': 'insight_engine_streamlit_reports',
            'media': 'media_engine_streamlit_reports',
            'query': 'query_engine_streamlit_reports'
        }

    def _initialize_file_baseline(self):
        """Initialize file-count baseline."""
        self.file_baseline.initialize_baseline(self._report_directories())

    def reset_file_baseline(self) -> Dict[str, int]:
        """Mark the current report counts as old before a new research request."""
        counts = self.file_baseline.initialize_baseline(self._report_directories())
        self.logger.info(f"Report input baseline reset before new search: {counts}")
        return counts
    
    def _initialize_llm(self) -> LLMClient:
        """Initialize the LLM client."""
        return LLMClient(
            api_key=self.config.llm_api_key,
            model_name=self.config.llm_model_name,
            base_url=self.config.llm_base_url,
        )
    
    def _initialize_nodes(self):
        """Initialize the processing nodes."""
        self.template_selection_node = TemplateSelectionNode(
            self.llm_client, 
            self.config.template_dir
        )
        self.html_generation_node = HTMLGenerationNode(self.llm_client)
    
    def generate_report(self, query: str, reports: List[Any], forum_logs: str = "", 
                       custom_template: str = "", save_report: bool = True) -> str:
        """
        Generate the consolidated report.
        
        Args:
            query: Original research query.
            reports: Agent reports in order: QueryEngine, MediaEngine, InsightEngine.
            forum_logs: Forum discussion log content.
            custom_template: Optional user-supplied report template.
            save_report: Whether to save the report to disk.
            
        Returns:
            Final HTML report content.
        """
        start_time = datetime.now()

        # Keep state metadata aligned with this task. In particular, _save_report
        # uses metadata.query when constructing the output filename.
        self.state = ReportState(query=query)
        
        self.logger.info(f"Starting report generation: {query}")
        self.logger.info(f"Input data - reports: {len(reports)}, forum log length: {len(forum_logs)}")
        
        try:

            template_result = self._select_template(query, reports, forum_logs, custom_template)
            

            html_report = self._generate_html_report(query, reports, forum_logs, template_result)
            

            if save_report:
                self._save_report(html_report)
            

            end_time = datetime.now()
            generation_time = (end_time - start_time).total_seconds()
            self.state.metadata.generation_time = generation_time
            
            self.logger.info(f"Report generation completed in {generation_time:.2f} seconds.")
            
            return html_report
            
        except Exception as e:
            self.logger.error(f"Report generation failed: {str(e)}")
            raise e
    
    def _select_template(self, query: str, reports: List[Any], forum_logs: str, custom_template: str):
        """Select a report template."""
        self.logger.info("Select a report template....")
        

        if custom_template:
            self.logger.info("Using the user-provided template")
            return {
                'template_name': 'custom',
                'template_content': custom_template,
                'selection_reason': 'User-provided custom template'
            }
        
        template_input = {
            'query': query,
            'reports': reports,
            'forum_logs': forum_logs
        }
        
        try:
            template_result = self.template_selection_node.run(template_input)
            

            self.state.metadata.template_used = template_result['template_name']
            
            self.logger.info(f"Selected template:  {template_result['template_name']}")
            self.logger.info(f"Selection reason:  {template_result['selection_reason']}")
            
            return template_result
        except Exception as e:
            self.logger.error(f"Template selection failed; using the default template: {str(e)}")

            fallback_template = {
                'template_name': 'public_hot_topic_event_analysis',
                'template_content': self._get_fallback_template_content(),
                'selection_reason': 'Template selection failed; using the default public hot-topic template'
            }
            self.state.metadata.template_used = fallback_template['template_name']
            return fallback_template
    
    def _generate_html_report(self, query: str, reports: List[Any], forum_logs: str, template_result: Dict[str, Any]) -> str:
        """Generate the HTML report."""
        self.logger.info("Generating the HTML report...")
        

        query_report = reports[0] if len(reports) > 0 else ""
        media_report = reports[1] if len(reports) > 1 else ""
        insight_report = reports[2] if len(reports) > 2 else ""
        

        query_report = str(query_report) if query_report else ""
        media_report = str(media_report) if media_report else ""
        insight_report = str(insight_report) if insight_report else ""
        
        html_input = {
            'query': query,
            'query_engine_report': query_report,
            'media_engine_report': media_report,
            'insight_engine_report': insight_report,
            'forum_logs': forum_logs,
            'selected_template': template_result.get('template_content', '')
        }
        

        html_content = self.html_generation_node.run(html_input)
        

        self.state.html_content = html_content
        self.state.mark_completed()
        
        self.logger.info("HTML report generation completed")
        return html_content
    
    def _get_fallback_template_content(self) -> str:
        """Get the fallback template content."""
        return """# Public Hot-Topic and Event Analysis

## Executive Summary
Provide an evidence-based overview of the event, the central findings, and its relevance to the research query.

## Event Overview
### Background and Key Facts
- Event type: {event_nature}
- Relevant dates: {event_time}
- People, organizations, and locations involved: {event_scope}

## Public Discussion and Sentiment
### Discussion Trends
{sentiment_analysis}

### Main Viewpoints
{opinion_distribution}

## Media and Source Coverage
### Media Coverage and Official Statements
{media_analysis}

### Key Reporting Themes
{report_focus}

## Impact Assessment
### Direct Impacts
{direct_impact}

### Potential Longer-Term Impacts
{potential_impact}

## Recommendations
### Immediate Actions
{immediate_actions}

### Longer-Term Strategy
{long_term_strategy}

## Conclusions
{conclusion}

---
*Report type: Public hot-topic and event analysis*
*Generated: {generation_time}*
"""

    def _save_report(self, html_content: str):
        """Save the report to a file."""

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        query_safe = "".join(c for c in self.state.metadata.query if c.isalnum() or c in (' ', '-', '_')).rstrip()
        query_safe = query_safe.replace(' ', '_')[:30]
        
        filename = f"final_report_{query_safe}_{timestamp}.html"
        filepath = os.path.join(self.config.output_dir, filename)
        

        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(html_content)
        
        self.logger.info(f"Report saved to:  {filepath}")
        

        state_filename = f"report_state_{query_safe}_{timestamp}.json"
        state_filepath = os.path.join(self.config.output_dir, state_filename)
        self.state.save_to_file(state_filepath)
        self.logger.info(f"State saved to:  {state_filepath}")
    
    def get_progress_summary(self) -> Dict[str, Any]:
        """Get the progress summary."""
        return self.state.to_dict()
    
    def load_state(self, filepath: str):
        """Load state from a file."""
        self.state = ReportState.load_from_file(filepath)
        self.logger.info(f"State loaded from {filepath} Loaded")
    
    def save_state(self, filepath: str):
        """Save state to a file."""
        self.state.save_to_file(filepath)
        self.logger.info(f"State saved to {filepath}")
    
    def check_input_files(self, insight_dir: str, media_dir: str, query_dir: str, forum_log_path: str) -> Dict[str, Any]:
        """
        Check whether input files are ready based on file-count increases.
        
        Args:
            insight_dir: Insight Engine report directory.
            media_dir: Media Engine report directory.
            query_dir: Query Engine report directory.
            forum_log_path: Forum log file path.
            
        Returns:
            Readiness-check result.
        """

        directories = {
            'insight': insight_dir,
            'media': media_dir,
            'query': query_dir
        }
        

        check_result = self.file_baseline.check_new_files(directories)
        

        forum_ready = os.path.exists(forum_log_path)
        

        result = {
            'ready': check_result['ready'] and forum_ready,
            'baseline_counts': check_result['baseline_counts'],
            'current_counts': check_result['current_counts'],
            'new_files_found': check_result['new_files_found'],
            'missing_files': [],
            'files_found': [],
            'latest_files': {}
        }
        

        for engine, new_count in check_result['new_files_found'].items():
            current_count = check_result['current_counts'][engine]
            baseline_count = check_result['baseline_counts'].get(engine, 0)
            
            if new_count > 0:
                result['files_found'].append(f"{engine}: {current_count} files ( new{new_count})")
            else:
                result['missing_files'].append(f"{engine}: {current_count} files (baseline {baseline_count}; no new files)")
        

        if forum_ready:
            result['files_found'].append(f"forum: {os.path.basename(forum_log_path)}")
        else:
            result['missing_files'].append("forum: log file does not exist")
        

        if result['ready']:
            result['latest_files'] = self.file_baseline.get_latest_files(directories)
            if forum_ready:
                result['latest_files']['forum'] = forum_log_path
        
        return result
    
    def load_input_files(self, file_paths: Dict[str, str]) -> Dict[str, Any]:
        """
        Load input file contents.
        
        Args:
            file_paths: Mapping of input names to file paths.
            
        Returns:
            Dictionary containing loaded content.
        """
        content = {
            'reports': [],
            'forum_logs': ''
        }
        

        engines = ['query', 'media', 'insight']
        for engine in engines:
            if engine in file_paths:
                try:
                    with open(file_paths[engine], 'r', encoding='utf-8') as f:
                        report_content = f.read()
                    content['reports'].append(report_content)
                    self.logger.info(f"Loaded {engine} report: {len(report_content)} characters")
                except Exception as e:
                    self.logger.error(f"Loaded {engine} report failed: {str(e)}")
                    content['reports'].append("")
        

        if 'forum' in file_paths:
            try:
                with open(file_paths['forum'], 'r', encoding='utf-8') as f:
                    content['forum_logs'] = f.read()
                self.logger.info(f"Loaded forum log: {len(content['forum_logs'])} characters")
            except Exception as e:
                self.logger.error(f"Failed to load forum log: {str(e)}")
        
        return content


def create_agent(config_file: Optional[str] = None) -> ReportAgent:
    """
    Create a Report Agent instance.
    
    Args:
        config_file: Configuration file path.
        
    Returns:
        ReportAgent instance.
    """
    config = load_config(config_file)
    return ReportAgent(config)
