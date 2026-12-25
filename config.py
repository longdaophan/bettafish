# BettaFish local configuration. Secrets belong in the ignored .env file.
from pathlib import Path
import os
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent
load_dotenv(ROOT_DIR / ".env")


def _env_value(name: str, default: str = "") -> str:
    """Return a non-empty environment value, otherwise use the supplied default."""
    value = os.getenv(name)
    return value.strip() if value and value.strip() else default


DB_HOST = os.getenv("DB_HOST", "127.0.0.1")
DB_PORT = int(os.getenv("DB_PORT", "3307"))
DB_USER = os.getenv("DB_USER", "root")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")
DB_NAME = os.getenv("DB_NAME", "mindspider")
DB_CHARSET = os.getenv("DB_CHARSET", "utf8mb4")

LITELLM_API_KEY = _env_value("LITELLM_API_KEY")
LITELLM_BASE_URL = _env_value(
    "LITELLM_BASE_URL",
    "https://litellm.toiraovat.com:404/",
)
DEFAULT_MODEL = _env_value("BETTAFISH_MODEL", "glm-4.5-flash")

# A non-empty role-specific value overrides the shared LiteLLM configuration.
# Empty assignments in .env (as in .env.example) intentionally inherit defaults.
INSIGHT_ENGINE_API_KEY = _env_value("INSIGHT_ENGINE_API_KEY", LITELLM_API_KEY)
INSIGHT_ENGINE_BASE_URL = _env_value("INSIGHT_ENGINE_BASE_URL", LITELLM_BASE_URL)
INSIGHT_ENGINE_MODEL_NAME = _env_value("INSIGHT_ENGINE_MODEL_NAME", DEFAULT_MODEL)

MEDIA_ENGINE_API_KEY = _env_value("MEDIA_ENGINE_API_KEY", LITELLM_API_KEY)
MEDIA_ENGINE_BASE_URL = _env_value("MEDIA_ENGINE_BASE_URL", LITELLM_BASE_URL)
MEDIA_ENGINE_MODEL_NAME = _env_value("MEDIA_ENGINE_MODEL_NAME", DEFAULT_MODEL)

QUERY_ENGINE_API_KEY = _env_value("QUERY_ENGINE_API_KEY", LITELLM_API_KEY)
QUERY_ENGINE_BASE_URL = _env_value("QUERY_ENGINE_BASE_URL", LITELLM_BASE_URL)
QUERY_ENGINE_MODEL_NAME = _env_value("QUERY_ENGINE_MODEL_NAME", DEFAULT_MODEL)

REPORT_ENGINE_API_KEY = _env_value("REPORT_ENGINE_API_KEY", LITELLM_API_KEY)
REPORT_ENGINE_BASE_URL = _env_value("REPORT_ENGINE_BASE_URL", LITELLM_BASE_URL)
REPORT_ENGINE_MODEL_NAME = _env_value("REPORT_ENGINE_MODEL_NAME", DEFAULT_MODEL)

FORUM_HOST_API_KEY = _env_value("FORUM_HOST_API_KEY", LITELLM_API_KEY)
FORUM_HOST_BASE_URL = _env_value("FORUM_HOST_BASE_URL", LITELLM_BASE_URL)
FORUM_HOST_MODEL_NAME = _env_value("FORUM_HOST_MODEL_NAME", DEFAULT_MODEL)

KEYWORD_OPTIMIZER_API_KEY = _env_value("KEYWORD_OPTIMIZER_API_KEY", LITELLM_API_KEY)
KEYWORD_OPTIMIZER_BASE_URL = _env_value("KEYWORD_OPTIMIZER_BASE_URL", LITELLM_BASE_URL)
KEYWORD_OPTIMIZER_MODEL_NAME = _env_value("KEYWORD_OPTIMIZER_MODEL_NAME", DEFAULT_MODEL)

SEARXNG_BASE_URL = os.getenv("SEARXNG_BASE_URL", "http://127.0.0.1:8888")
SEARXNG_TIMEOUT = int(os.getenv("SEARXNG_TIMEOUT", "30"))
SEARCH_TIMEOUT = int(os.getenv("SEARCH_TIMEOUT", "240"))
SEARCH_CONTENT_MAX_LENGTH = int(os.getenv("SEARCH_CONTENT_MAX_LENGTH", "20000"))
MAX_REFLECTIONS = int(os.getenv("MAX_REFLECTIONS", "2"))
MAX_PARAGRAPHS = int(os.getenv("MAX_PARAGRAPHS", "5"))
MAX_SEARCH_RESULTS = int(os.getenv("MAX_SEARCH_RESULTS", "20"))
OUTPUT_DIR = os.getenv("OUTPUT_DIR", "reports")
SAVE_INTERMEDIATE_STATES = os.getenv("SAVE_INTERMEDIATE_STATES", "true")

# Backward-compatible placeholders. The SearXNG adapters do not use these keys.
TAVILY_API_KEY = ""
BOCHA_WEB_SEARCH_API_KEY = ""
