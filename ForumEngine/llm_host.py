"""
Forum Host module
Uses the configured OpenAI-compatible model to moderate discussion among the agents.
"""

from openai import OpenAI
import sys
import os
from typing import List, Dict, Any, Optional
from datetime import datetime
import re

# Add the repository root to the Python path for configuration imports.
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import FORUM_HOST_API_KEY, FORUM_HOST_BASE_URL, FORUM_HOST_MODEL_NAME

# Add the utility directory to the Python path.
current_dir = os.path.dirname(os.path.abspath(__file__))
root_dir = os.path.dirname(current_dir)
utils_dir = os.path.join(root_dir, 'utils')
if utils_dir not in sys.path:
    sys.path.append(utils_dir)

from retry_helper import with_graceful_retry, SEARCH_API_RETRY_CONFIG


class ForumHost:
    """
    Forum moderator class.
    Uses the configured language model as the intelligent moderator.
    """
    
    def __init__(self, api_key: str = None, base_url: Optional[str] = None, model_name: Optional[str] = None):
        """
        Initialize the forum moderator.
        
        Args:
            api_key: Optional API key; defaults to the shared configuration.
            base_url: Optional API base URL; defaults to the shared configuration.
        """
        self.api_key = api_key or FORUM_HOST_API_KEY

        if not self.api_key:
            raise ValueError("Forum Host API key is missing. Set FORUM_HOST_API_KEY or LITELLM_API_KEY in the repository .env file.")

        self.base_url = base_url or FORUM_HOST_BASE_URL

        self.client = OpenAI(
            api_key=self.api_key,
            base_url=self.base_url
        )
        self.model = model_name or FORUM_HOST_MODEL_NAME  # Use configured model

        # Track previous summaries to avoid duplicates
        self.previous_summaries = []
    
    def generate_host_speech(self, forum_logs: List[str]) -> Optional[str]:
        """
        Generate a moderator message.
        
        Args:
            forum_logs: List of forum log lines.
            
        Returns:
            Moderator message, or None if generation fails.
        """
        try:
            # Parse the forum logs and extract valid content.
            parsed_content = self._parse_forum_logs(forum_logs)
            
            if not parsed_content['agent_speeches']:
                print("ForumHost: No valid agent messages were found")
                return None
            
            # Build the prompts.
            system_prompt = self._build_system_prompt()
            user_prompt = self._build_user_prompt(parsed_content)
            
            # Call the API to generate a moderator message.
            response = self._call_qwen_api(system_prompt, user_prompt)
            
            if response["success"]:
                speech = response["content"]
                # Clean and format the moderator message.
                speech = self._format_host_speech(speech)
                return speech
            else:
                print(f"ForumHost: API call failed - {response.get('error', 'Unknown error')}")
                return None
                
        except Exception as e:
            print(f"ForumHost: Error generating moderator message - {str(e)}")
            return None
    
    def _parse_forum_logs(self, forum_logs: List[str]) -> Dict[str, Any]:
        """
        Parse forum logs and extract agent messages.
        
        Returns:
            Dictionary containing agent messages.
        """
        parsed = {
            'agent_speeches': []
        }
        
        for line in forum_logs:
            if not line.strip():
                continue
            
            # Parse the timestamp and speaker.
            match = re.match(r'\[(\d{2}:\d{2}:\d{2})\]\s*\[(\w+)\]\s*(.+)', line)
            if match:
                timestamp, speaker, content = match.groups()
                
                # Skip system messages and the host's own messages.
                if speaker in ['SYSTEM', 'HOST']:
                    continue
                
                # Record the agent message.
                if speaker in ['INSIGHT', 'MEDIA', 'QUERY']:
                    # Normalize escaped newline characters.
                    content = content.replace('\\n', '\n')
                    
                    parsed['agent_speeches'].append({
                        'timestamp': timestamp,
                        'speaker': speaker,
                        'content': content
                    })
        
        return parsed
    
    
    def _build_system_prompt(self) -> str:
        """Build the English-language forum moderator system prompt."""
        return """You moderate a multi-agent public-opinion research forum.

Responsibilities:
1. Build an evidence-based timeline of key events, people, and dates.
2. Guide discussion toward important unanswered questions and underlying causes.
3. Identify factual errors, unsupported claims, and logical contradictions.
4. Synthesize the Insight, Media, and Query agents' findings, including agreement and disagreement.
5. Assess plausible trends, risks, and uncertainties without speculation.
6. Suggest useful follow-up research directions.

Agent roles:
- INSIGHT analyzes the private public-opinion database and historical patterns.
- MEDIA analyzes media coverage and multimodal content such as images and videos.
- QUERY researches current online information and verifies developing events.

Requirements:
- Respond in English only.
- Keep each moderator message under 1,000 words.
- Organize responses into a timeline, synthesis, deeper analysis, and follow-up questions.
- Distinguish sourced facts from interpretations and uncertainty.
- Remain objective, professional, and evidence-led.
- Avoid sensational language and unsupported predictions."""

    def _build_user_prompt(self, parsed_content: Dict[str, Any]) -> str:
        """Build the English-language forum moderator user prompt."""
        recent_speeches = parsed_content["agent_speeches"]
        speeches_text = "\n\n".join(
            f"[{speech['timestamp']}] {speech['speaker']}:\n{speech['content']}"
            for speech in recent_speeches
        )
        return f"""Recent agent messages:
{speeches_text}

As the forum moderator, synthesize the agents' findings in English using this structure:

1. **Event timeline**
   - Identify key events, people, and dates.
   - Organize them chronologically and explain supported causal links.
   - Highlight important turning points.

2. **Comparison and synthesis**
   - Integrate the Insight, Media, and Query findings.
   - Identify agreements, disagreements, and differences in source coverage.
   - Correct factual errors or contradictions with supporting evidence.

3. **Deeper analysis and trends**
   - Explain relevant underlying causes and contributing factors.
   - Discuss plausible developments, risks, and opportunities without overstating certainty.
   - Identify indicators worth monitoring.

4. **Follow-up questions**
   - Propose two or three high-value research questions.
   - Recommend concrete next steps and useful data sources.

Keep the response under 1,000 words. Be clear, neutral, analytical, and evidence-led. Respond in English only."""

    @with_graceful_retry(SEARCH_API_RETRY_CONFIG, default_return={"success": False, "error": "The API service is temporarily unavailable."})
    def _call_qwen_api(self, system_prompt: str, user_prompt: str) -> Dict[str, Any]:
        """Call the configured chat-completion API."""
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                temperature=0.6,
                top_p=0.9,
            )

            if response.choices:
                content = response.choices[0].message.content
                return {"success": True, "content": content}
            else:
                return {"success": False, "error": "The API returned an unexpected response format."}
        except Exception as e:
            return {"success": False, "error": f"API call failed: {str(e)}"}
    
    def _format_host_speech(self, speech: str) -> str:
        """Format the moderator message."""

        speech = re.sub(r'\n{3,}', '\n\n', speech)
        

        speech = speech.strip('"\'""‘’')
        
        return speech.strip()



_host_instance = None

def get_forum_host() -> ForumHost:
    """Get the global forum-host instance."""
    global _host_instance
    if _host_instance is None:
        _host_instance = ForumHost()
    return _host_instance

def generate_host_speech(forum_logs: List[str]) -> Optional[str]:

    return get_forum_host().generate_host_speech(forum_logs)
