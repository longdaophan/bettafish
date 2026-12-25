"""
论坛主持人模块
使用硅基流动的Qwen3模型作为论坛主持人，引导多个agent进行讨论
"""

from openai import OpenAI
import sys
import os
from typing import List, Dict, Any, Optional
from datetime import datetime
import re

# 添加项目根目录到Python路径以导入config
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import FORUM_HOST_API_KEY, FORUM_HOST_BASE_URL, FORUM_HOST_MODEL_NAME

# 添加utils目录到Python路径
current_dir = os.path.dirname(os.path.abspath(__file__))
root_dir = os.path.dirname(current_dir)
utils_dir = os.path.join(root_dir, 'utils')
if utils_dir not in sys.path:
    sys.path.append(utils_dir)

from retry_helper import with_graceful_retry, SEARCH_API_RETRY_CONFIG


class ForumHost:
    """
    论坛主持人类
    使用Qwen3-235B模型作为智能主持人
    """
    
    def __init__(self, api_key: str = None, base_url: Optional[str] = None, model_name: Optional[str] = None):
        """
        初始化论坛主持人
        
        Args:
            api_key: 硅基流动API密钥，如果不提供则从配置文件读取
            base_url: 接口基础地址，默认使用配置文件提供的SiliconFlow地址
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
        生成主持人发言
        
        Args:
            forum_logs: 论坛日志内容列表
            
        Returns:
            主持人发言内容，如果生成失败返回None
        """
        try:
            # 解析论坛日志，提取有效内容
            parsed_content = self._parse_forum_logs(forum_logs)
            
            if not parsed_content['agent_speeches']:
                print("ForumHost: No valid agent messages were found")
                return None
            
            # 构建prompt
            system_prompt = self._build_system_prompt()
            user_prompt = self._build_user_prompt(parsed_content)
            
            # 调用API生成发言
            response = self._call_qwen_api(system_prompt, user_prompt)
            
            if response["success"]:
                speech = response["content"]
                # 清理和格式化发言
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
        解析论坛日志，提取agent发言
        
        Returns:
            包含agent发言的字典
        """
        parsed = {
            'agent_speeches': []
        }
        
        for line in forum_logs:
            if not line.strip():
                continue
            
            # 解析时间戳和发言者
            match = re.match(r'\[(\d{2}:\d{2}:\d{2})\]\s*\[(\w+)\]\s*(.+)', line)
            if match:
                timestamp, speaker, content = match.groups()
                
                # 跳过系统消息和HOST自己的发言
                if speaker in ['SYSTEM', 'HOST']:
                    continue
                
                # 记录agent发言
                if speaker in ['INSIGHT', 'MEDIA', 'QUERY']:
                    # 处理转义的换行符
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

    @with_graceful_retry(SEARCH_API_RETRY_CONFIG, default_return={"success": False, "error": "API服务暂时不可用"})
    def _call_qwen_api(self, system_prompt: str, user_prompt: str) -> Dict[str, Any]:
        """调用Qwen API"""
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
                return {"success": False, "error": "API返回格式异常"}
        except Exception as e:
            return {"success": False, "error": f"API调用异常: {str(e)}"}
    
    def _format_host_speech(self, speech: str) -> str:
        """格式化主持人发言"""
        # 移除多余的空行
        speech = re.sub(r'\n{3,}', '\n\n', speech)
        
        # 移除可能的引号
        speech = speech.strip('"\'""‘’')
        
        return speech.strip()


# 创建全局实例
_host_instance = None

def get_forum_host() -> ForumHost:
    """获取全局论坛主持人实例"""
    global _host_instance
    if _host_instance is None:
        _host_instance = ForumHost()
    return _host_instance

def generate_host_speech(forum_logs: List[str]) -> Optional[str]:
    """生成主持人发言的便捷函数"""
    return get_forum_host().generate_host_speech(forum_logs)
