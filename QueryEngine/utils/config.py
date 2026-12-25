"""
Configuration management for Query Engine. Search is provided by local SearXNG.
"""
import os
from dataclasses import dataclass
from typing import Optional

def _get_value(source, key: str, default=None, *fallback_keys: str):
    for candidate in (key,) + fallback_keys:
        value = source.get(candidate) if isinstance(source, dict) else getattr(source, candidate, None)
        if value not in (None, ""):
            return value
    for candidate in (key,) + fallback_keys:
        value = os.getenv(candidate)
        if value not in (None, ""):
            return value
    return default

@dataclass
class Config:
    llm_api_key: Optional[str] = None
    llm_base_url: Optional[str] = None
    llm_model_name: Optional[str] = None
    llm_provider: Optional[str] = None
    tavily_api_key: Optional[str] = None  # retained for backwards compatibility
    search_timeout: int = 240
    max_content_length: int = 20000
    max_reflections: int = 2
    max_paragraphs: int = 5
    max_search_results: int = 20
    output_dir: str = "reports"
    save_intermediate_states: bool = True

    def __post_init__(self):
        if not self.llm_provider and self.llm_model_name:
            self.llm_provider = self.llm_model_name

    def validate(self) -> bool:
        if not self.llm_api_key:
            print("Error: Query Engine LLM API key is missing (QUERY_ENGINE_API_KEY).")
            return False
        if not self.llm_model_name:
            print("Error: Query Engine model name is missing (QUERY_ENGINE_MODEL_NAME).")
            return False
        return True

    @classmethod
    def from_file(cls, config_file: str) -> "Config":
        if config_file.endswith(".py"):
            import importlib.util
            spec = importlib.util.spec_from_file_location("bettafish_config", config_file)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            source = module
        else:
            source = {}
            if os.path.exists(config_file):
                with open(config_file, "r", encoding="utf-8") as stream:
                    for line in stream:
                        line=line.strip()
                        if line and not line.startswith("#") and "=" in line:
                            key,value=line.split("=",1)
                            source[key.strip()]=value.strip()
        return cls(
            llm_api_key=_get_value(source,"QUERY_ENGINE_API_KEY",None,"LITELLM_API_KEY"),
            llm_base_url=_get_value(source,"QUERY_ENGINE_BASE_URL",None,"LITELLM_BASE_URL"),
            llm_model_name=_get_value(source,"QUERY_ENGINE_MODEL_NAME",None,"BETTAFISH_MODEL"),
            tavily_api_key=_get_value(source,"TAVILY_API_KEY",""),
            search_timeout=int(_get_value(source,"SEARCH_TIMEOUT",240)),
            max_content_length=int(_get_value(source,"SEARCH_CONTENT_MAX_LENGTH",20000)),
            max_reflections=int(_get_value(source,"MAX_REFLECTIONS",2)),
            max_paragraphs=int(_get_value(source,"MAX_PARAGRAPHS",5)),
            max_search_results=int(_get_value(source,"MAX_SEARCH_RESULTS",20)),
            output_dir=_get_value(source,"OUTPUT_DIR","reports"),
            save_intermediate_states=str(_get_value(source,"SAVE_INTERMEDIATE_STATES","true")).lower() in ("true","1","yes"),
        )

def load_config(config_file: Optional[str] = None) -> Config:
    selected=config_file or "config.py"
    if not os.path.exists(selected):
        raise FileNotFoundError(f"Configuration file not found: {selected}")
    config=Config.from_file(selected)
    if not config.validate():
        raise ValueError("Query Engine configuration validation failed.")
    return config

def print_config(config: Config):
    print("\n=== Query Engine configuration ===")
    print(f"LLM model: {config.llm_model_name}")
    print(f"LLM base URL: {config.llm_base_url or '(default)'}")
    print("Search backend: local SearXNG")
    print(f"Search timeout: {config.search_timeout} seconds")
    print(f"Maximum content length: {config.max_content_length}")
    print(f"Maximum reflections: {config.max_reflections}")
    print(f"Maximum paragraphs: {config.max_paragraphs}")
    print(f"Maximum search results: {config.max_search_results}")
    print(f"Output directory: {config.output_dir}")
    print(f"Save intermediate states: {config.save_intermediate_states}")
    print(f"LLM API key: {'configured' if config.llm_api_key else 'missing'}")
    print("===============================\n")
