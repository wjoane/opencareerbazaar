FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential curl git \
    && rm -rf /var/lib/apt/lists/*

# Dependencies come before the code, so that a code change does not reinstall
# them. ``playwright install`` downloads Chromium and the system libraries it
# needs; browser-driven portals fail without it.
COPY constraints.txt constraints-dev.txt /
RUN pip install --upgrade pip \
    && pip install --resume-retries 5 --no-deps -r /constraints.txt \
    && playwright install --with-deps chromium

COPY apps/api /app
COPY packages /packages
# Ship ONLY the example portals config — never the admin-supplied
# ``config/portals.yml``. .gitignore excludes the live file from VCS,
# but Docker has no equivalent fallback, so we copy a single file by
# name rather than the whole directory (and back it up with a top-level
# .dockerignore). Baking a tenant-specific portals.yml into an image
# would (a) leak tenant config across deployments and (b) re-enable
# first-beat crawling in environments that never mounted a real file.
# Real deployments either mount a portals.yml over /app/config or
# override PORTALS_CONFIG_PATH to a path provisioned at deploy time.
COPY config/portals.example.yml /app/config/portals.example.yml

# One command, so that pip finds the in-repo packages locally instead of on
# PyPI. A dependency that is missing in constraints.txt is installed here.
ENV PIP_CONSTRAINT="/constraints.txt /constraints-dev.txt"
RUN pip install \
    -e /packages/shared \
    -e /packages/llm_gateway \
    -e /packages/ai \
    -e /packages/ingestion[s3,playwright] \
    -e /packages/normalization \
    -e /packages/deduplication \
    -e /packages/enhancement \
    -e /packages/documents \
    -e /packages/matching \
    -e .

FROM base AS development
RUN pip install -e .[dev]
COPY tests /tests
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]

FROM base AS production
CMD ["gunicorn", "app.main:app", "-k", "uvicorn.workers.UvicornWorker", "--bind", "0.0.0.0:8000", "--workers", "2"]
