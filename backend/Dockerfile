# Build from the repository root (the image needs data/ too):
#   docker build -f backend/Dockerfile -t contractreview-api .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/opt/hf

WORKDIR /app

# Exact versions of every dependency (pip constraints), so a rebuild installs what was tested.
COPY backend/requirements.lock ./
# CPU-only PyTorch first, so sentence-transformers doesn't pull the multi-GB CUDA build. The lock
# pins torch==X; the CPU wheel X+cpu satisfies it and sorts above X, so pip prefers it. PyPI is an
# extra index only for torch's own (pinned) dependencies, which the CPU index doesn't carry.
RUN pip install -c requirements.lock torch --index-url https://download.pytorch.org/whl/cpu \
      --extra-index-url https://pypi.org/simple

COPY backend/pyproject.toml ./
COPY backend/app ./app
RUN pip install -c requirements.lock ".[rerank]"

# Bake the reranker model into the image: no download (or Hugging Face outage) at startup.
RUN python -c "from sentence_transformers import CrossEncoder; \
CrossEncoder('cross-encoder/ms-marco-MiniLM-L-6-v2')" \
 && chmod -R a+rX /opt/hf

COPY backend/scripts ./scripts
# The firm playbook, the golden eval set and the sample library. Settings resolve data/ from the
# repository root, which is / in the image (docker compose still mounts ./data over it).
COPY data /data

RUN useradd --create-home appuser
USER appuser

EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:8000/health')"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
