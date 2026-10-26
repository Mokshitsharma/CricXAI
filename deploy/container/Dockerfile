# CricXAI API + web console container image (Google Cloud Run, Render or Hugging Face Spaces).
# Self-contained: models and the processed Parquet tables are baked into the image.
# Build context is the repo root: docker build -f deploy/container/Dockerfile -t cricxai .
# .dockerignore keeps the CSV copies out, so only the Parquet tables are baked in.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1

# libgomp1 is required by LightGBM at runtime.
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# Spaces run the container as uid 1000.
RUN useradd -m -u 1000 user
WORKDIR /app

COPY requirements.txt ./
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY app ./app
COPY scripts ./scripts
COPY pyproject.toml ./
COPY data/models ./data/models
COPY data/processed ./data/processed
RUN mkdir -p data/logs && chown -R user /app

ENV CRICXAI_MODEL_DIR=/app/data/models CRICXAI_PROCESSED_DIR=/app/data/processed
USER user
# Cloud Run injects $PORT (8080); Hugging Face Spaces uses 7860.
ENV PORT=7860
EXPOSE 7860
CMD ["sh", "-c", "exec uvicorn app.api.main:app --host 0.0.0.0 --port ${PORT}"]
