# syntax=docker/dockerfile:1
# GeoAlert NER API. Build arg EXTRAS picks which ML stacks are installed:
#   docker build --build-arg EXTRAS=risk .          # no torch, much smaller image
#   docker build --build-arg EXTRAS=risk,vision .   # default: everything
ARG PYTHON_VERSION=3.12

FROM python:${PYTHON_VERSION}-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv

# libgl/libglib: OpenCV runtime deps (pulled in by ultralytics even with -headless).
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

FROM base AS deps
ARG EXTRAS=risk,vision
# CPU-only PyTorch by default. Plain `pip install ultralytics` on Linux pulls
# the CUDA build plus several GB of NVIDIA libraries, useless without a GPU.
# For a GPU host, build with --build-arg TORCH_INDEX_URL=https://download.pytorch.org/whl/cu124
ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/cpu
# Install dependencies in their own layer so code changes don't reinstall torch.
COPY pyproject.toml ./
RUN mkdir app && touch app/__init__.py \
    && case ",${EXTRAS}," in \
         *,vision,*) pip install torch torchvision --index-url "${TORCH_INDEX_URL}" ;; \
       esac \
    && pip install ".[${EXTRAS}]" \
    && pip uninstall -y geoalert-ner

FROM deps AS runtime
RUN useradd --create-home --uid 10001 appuser
COPY --chown=appuser:appuser app ./app
COPY --chown=appuser:appuser alembic ./alembic
COPY --chown=appuser:appuser alembic.ini ./
# Model weights (~40 MB) are baked in so the image runs anywhere (Fly has no bind mounts).
# docker-compose still overrides this path with a read-only mount.
COPY --chown=appuser:appuser ml/models ./ml/models
RUN mkdir -p media && chown appuser:appuser media
# Start as root only so the entrypoint can chown a freshly attached volume (Fly volumes
# mount root-owned), then it drops to appuser before running anything.
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod +x /usr/local/bin/docker-entrypoint.sh
ENTRYPOINT ["docker-entrypoint.sh"]

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD python -c "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=4)" || exit 1

# One worker per container; scale with replicas. Each worker loads its own
# copy of the ML models, so more workers = more RAM.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips=*"]
