FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential curl git \
    && rm -rf /var/lib/apt/lists/*

COPY constraints.txt /constraints.txt
ENV PIP_CONSTRAINT=/constraints.txt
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
COPY tests /tests

# Install the in-repo packages, then the API project. Order matters: the
# API depends on shared, llm_gateway, ingestion, normalization, and
# deduplication, so every package must already be installed when
# ``pip install -e .[dev]`` resolves them — otherwise pip tries to fetch
# non-existent published versions from PyPI.
# The ``[s3,playwright]`` extras on ingestion pull in boto3 (for the S3
# artifact store) and the Playwright Python package (required by
# browser-driven discovery and the playwright scraper).
# ``playwright install --with-deps chromium`` then downloads the Chromium
# binary + apt-installs the shared libraries it links against; without
# this step, any portal whose discovery or scraping driver hits Playwright
# errors out at first run.
RUN pip install --upgrade pip \
    && pip install -e /packages/shared \
    && pip install -e /packages/llm_gateway \
    && pip install -e /packages/ai \
    && pip install -e /packages/ingestion[s3,playwright] \
    && pip install -e /packages/normalization \
    && pip install -e /packages/deduplication \
    && pip install -e /packages/enhancement \
    && pip install -e /packages/documents \
    && pip install -e /packages/matching \
    && pip install -e .[dev] \
    && playwright install --with-deps chromium

FROM base AS development
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]

FROM base AS production
RUN pip install gunicorn
CMD ["gunicorn", "app.main:app", "-k", "uvicorn.workers.UvicornWorker", "--bind", "0.0.0.0:8000", "--workers", "2"]
