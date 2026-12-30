FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

# Runtime libraries required by OpenCV, Playwright Chromium, Streamlit and FFmpeg.
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    ca-certificates \
    curl \
    ffmpeg \
    fonts-liberation \
    git \
    libasound2 \
    libatk-bridge2.0-0 \
    libatk1.0-0 \
    libatspi2.0-0 \
    libcairo2 \
    libdbus-1-3 \
    libdrm2 \
    libcups2 \
    libgbm1 \
    libgl1 \
    libx11-6 \
    libxcb-dri3-0 \
    libxcb-shm0 \
    libglib2.0-0 \
    libgtk-3-0 \
    libnspr4 \
    libnss3 \
    libpango-1.0-0 \
    libpangocairo-1.0-0 \
    libx11-xcb1 \
    libxcb1 \
    libxcomposite1 \
    libxdamage1 \
    libxext6 \
    libxfixes3 \
    libxkbcommon0 \
    libxrandr2 \
    libxshmfence1 \
    libxtst6 \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Use uv as the existing repository Dockerfile did, keeping dependency installs
# reproducible and avoiding pip's resolver startup overhead.
ENV PATH="/root/.local/bin:${PATH}"
RUN curl -LsSf https://astral.sh/uv/install.sh | sh

WORKDIR /app

COPY requirements.txt requirements-opportunity-social.txt ./
RUN uv pip install --system -r requirements.txt -r requirements-opportunity-social.txt \
    && python -m playwright install chromium

COPY . .

RUN mkdir -p \
    /app/logs \
    /app/final_reports \
    /app/insight_engine_streamlit_reports \
    /app/media_engine_streamlit_reports \
    /app/query_engine_streamlit_reports \
    && chmod +x /app/scripts/searxng.sh

EXPOSE 5000 8501 8502 8503 8080

CMD ["python", "app.py"]
