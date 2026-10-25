# CricXAI API + web console container image (Render, Google Cloud Run or Hugging Face Spaces).
# Self-contained: models and the processed Parquet tables are baked into the image.
# Build context is the repo root, staged by E:\Career\deploy\deploy_hf.py (Parquet only, no CSVs).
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
EXPOSE 7860
CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "7860"]
