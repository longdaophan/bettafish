# MindSpider database configuration. Credentials are loaded from repo-root .env.
from pathlib import Path
import os
from dotenv import load_dotenv

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(REPOSITORY_ROOT / ".env")

DB_HOST = os.getenv("DB_HOST", "127.0.0.1")
DB_PORT = int(os.getenv("DB_PORT", "3307"))
DB_USER = os.getenv("DB_USER", "root")
DB_PASSWORD = os.getenv("DB_PASSWORD", "YOUR_MYSQL_PASSWORD")
DB_NAME = os.getenv("DB_NAME", "mindspider")
DB_CHARSET = os.getenv("DB_CHARSET", "utf8mb4")
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
