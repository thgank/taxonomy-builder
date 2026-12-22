FROM python:3.11-slim

WORKDIR /app

# System deps for lxml, psycopg2
RUN apt-get update && apt-get install -y --no-install-recommends \
        gcc g++ libpq-dev libxml2-dev libxslt-dev \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
# The worker has no GPU: torch without the CUDA libraries saves several gigabytes
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu && \
    pip install --no-cache-dir -r requirements.txt

# Download spaCy models
ARG SPACY_MODEL_EN=en_core_web_sm
ARG SPACY_MODEL_RU=ru_core_news_sm
RUN python -m spacy download ${SPACY_MODEL_EN} && \
    python -m spacy download ${SPACY_MODEL_RU}

COPY . .

RUN addgroup --system app && adduser --system --ingroup app app
# The user has no home directory: the text encoder is downloaded to HF_HOME on first use
ENV HF_HOME=/data/models
RUN mkdir -p /data/uploads /data/models && chown -R app:app /data/uploads /data/models
USER app

# Start both health server and worker consumer
CMD ["python", "-m", "app.main"]
