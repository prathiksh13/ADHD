# Attune API container (FastAPI + Firebase Admin). See docs/deployment.md.
#
# No credentials are baked in. On Google Cloud, attach a service account to the service and the
# Firebase Admin SDK picks it up through Application Default Credentials (workload identity).
# Never copy a service-account key file into this image.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8080

WORKDIR /srv

# Run as an unprivileged user.
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin appuser

# Dependencies first, so this layer is cached until requirements.txt changes.
COPY requirements.txt requirements-rag.txt ./

# Install CPU-only PyTorch
RUN pip install torch --index-url https://download.pytorch.org/whl/cpu

# Install backend and RAG dependencies
RUN pip install -r requirements.txt -r requirements-rag.txt

COPY app ./app
COPY models ./models

# Copy RAG knowledge index
COPY --chown=appuser:appuser .attune-rag ./.attune-rag

# Download embedding and reranker models
RUN python -c "from sentence_transformers import SentenceTransformer, CrossEncoder; SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2', cache_folder='/srv/.attune-rag/models'); CrossEncoder('cross-encoder/ms-marco-MiniLM-L-6-v2', cache_folder='/srv/.attune-rag/models')"

RUN chown -R appuser:appuser /srv/.attune-rag

USER appuser
EXPOSE 8080

# Liveness only (does not touch Firestore). Readiness is /health/ready.
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:%s/health/live' % os.environ.get('PORT','8080'), timeout=2)"

# uvicorn honours X-Forwarded-For only from addresses in FORWARDED_ALLOW_IPS (default 127.0.0.1).
# Set it to your proxy/load-balancer addresses so rate limiting sees real client addresses.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
