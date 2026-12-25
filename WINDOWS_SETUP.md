# Windows local setup

Tested target: Windows 10/11, Python 3.11, MySQL 8.4, local SearXNG, and an OpenAI-compatible LiteLLM gateway.

## Python environment (Command Prompt)

```bat
py -3.11 -m venv .venv311
.venv311\Scripts\activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

The pinned `pyarrow==17.0.0` avoids the PyArrow/NumPy import incompatibility observed with newer PyArrow builds in this environment.

## Configure services

Copy `.env.example` to `.env`. Set `DB_PASSWORD` and `LITELLM_API_KEY`. The six agent roles inherit the shared LiteLLM key, base URL, and model unless overridden.

Defaults:
- MySQL: `127.0.0.1:3307`, database `mindspider`
- LiteLLM: `https://litellm.toiraovat.com:404/`
- Model: `glm-4.5-flash`
- SearXNG: `http://127.0.0.1:8888`

Start MySQL and SearXNG separately. Enable JSON in SearXNG's `settings.yml` under `search.formats`, then test `http://127.0.0.1:8888/search?q=BettaFish&format=json`.

Query and Media agents use local SearXNG. Tavily and Bocha API keys are not required.

## Database initialization

**Existing installation:** If your `mindspider` database already contains the repaired tables and views, skip this section and do not rerun the initializer or SQL file. The initializer is not a migration tool; it intentionally exits without changes when it finds any existing tables or views.\n\n**Fresh installation only:** Back up any other databases as a precaution, configure a new, empty MindSpider database, then run:

```bat
python MindSpider\schema\init_database.py
```

The initializer refuses to proceed if the target database contains any tables or views. It has no force option. The schema contains DROP statements for MindSpider objects, so it is intended only for a newly created, empty database. Do not remove this safety check or run the SQL manually against an existing database.

## Start

```bat
python app.py
```

Optional PyTorch/Transformers sentiment analysis is not required for the core agents. Keep secrets in ignored `.env`; never commit keys, passwords, database dumps, logs, or private reports.
