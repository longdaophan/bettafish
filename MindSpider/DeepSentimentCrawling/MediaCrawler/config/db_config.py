"""Database and cache connection settings loaded from the repository .env file."""
from pathlib import Path
import os

try:
    from dotenv import load_dotenv
    REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
    load_dotenv(REPOSITORY_ROOT / ".env")
except ImportError:
    REPOSITORY_ROOT = Path(__file__).resolve().parents[4]

# Use the same local MySQL configuration as the rest of BettaFish.
# Explicit MYSQL_DB_* variables can override the shared DB_* values.
MYSQL_DB_PWD = os.getenv("MYSQL_DB_PWD") or os.getenv("DB_PASSWORD", "")
MYSQL_DB_USER = os.getenv("MYSQL_DB_USER") or os.getenv("DB_USER", "root")
MYSQL_DB_HOST = os.getenv("MYSQL_DB_HOST") or os.getenv("DB_HOST", "127.0.0.1")
MYSQL_DB_PORT = int(os.getenv("MYSQL_DB_PORT") or os.getenv("DB_PORT", "3307"))
MYSQL_DB_NAME = os.getenv("MYSQL_DB_NAME") or os.getenv("DB_NAME", "mindspider")

# Redis is optional and local by default. Do not ship a default password.
REDIS_DB_HOST = os.getenv("REDIS_DB_HOST", "127.0.0.1")
REDIS_DB_PWD = os.getenv("REDIS_DB_PWD", "")
REDIS_DB_PORT = int(os.getenv("REDIS_DB_PORT", "6379"))
REDIS_DB_NUM = int(os.getenv("REDIS_DB_NUM", "0"))

# Cache type
CACHE_TYPE_REDIS = "redis"
CACHE_TYPE_MEMORY = "memory"

# SQLite fallback database path
SQLITE_DB_PATH = os.path.join(
    os.path.dirname(os.path.dirname(__file__)),
    "schema",
    "sqlite_tables.db",
)
