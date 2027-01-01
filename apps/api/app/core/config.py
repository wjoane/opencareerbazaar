import json
from typing import Annotated
from urllib.parse import quote

from pydantic import Field, computed_field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    cors_allowed_origins: Annotated[list[str], NoDecode] = ["http://localhost:3000"]

    @field_validator("cors_allowed_origins", mode="before")
    @classmethod
    def _parse_cors_origins(cls, v: object) -> object:
        """Accept a comma-separated list as well as a JSON list."""
        if not isinstance(v, str):
            return v
        if v.lstrip().startswith("["):
            return json.loads(v)
        return [o.strip() for o in v.split(",") if o.strip()]

    # Logging
    log_level: str = "INFO"
    log_dir: str = "/var/log/opencareerbazaar"

    # PostgreSQL
    postgres_host: str = "postgres"
    postgres_port: int = 5432
    postgres_db: str = "opencareerbazaar"
    postgres_user: str = "opencareerbazaar"
    postgres_password: str = "opencareerbazaar"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def database_url(self) -> str:
        user = quote(self.postgres_user, safe="")
        password = quote(self.postgres_password, safe="")
        return f"postgresql+psycopg://{user}:{password}@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"

    # Redis
    redis_host: str = "redis"
    redis_port: int = 6379

    @computed_field  # type: ignore[prop-decorator]
    @property
    def redis_url(self) -> str:
        return f"redis://{self.redis_host}:{self.redis_port}/0"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def celery_broker_url(self) -> str:
        return f"redis://{self.redis_host}:{self.redis_port}/1"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def celery_result_backend(self) -> str:
        return f"redis://{self.redis_host}:{self.redis_port}/2"

    # Qdrant
    qdrant_host: str = "qdrant"
    qdrant_port: int = 6333

    @computed_field  # type: ignore[prop-decorator]
    @property
    def qdrant_url(self) -> str:
        return f"http://{self.qdrant_host}:{self.qdrant_port}"

    litellm_base_url: str = "http://litellm:4000"
    litellm_master_key: str | None = None
    default_chat_model: str = "free-llm-pool"
    llm_completion_timeout_seconds: float = 30.0

    # Default points at a gitignored file that does NOT exist out of
    # the box: otherwise a worker started without a copied .env would
    # crawl every live portal in ``config/portals.example.yml`` on the
    # first beat tick. The dispatcher no-ops on the missing file.
    portals_config_path: str = "config/portals.yml"

    # MinIO / S3 raw-artifact storage (used by the worker pipeline).
    s3_bucket_raw: str = "opencareerbazaar-raw"
    s3_endpoint_url: str | None = None
    s3_region: str = "local"
    s3_access_key_id: str = "minioadmin"
    s3_secret_access_key: str = "minioadmin"
    s3_use_ssl: bool = False
    # Key prefix inside ``s3_bucket_raw`` where ingestion artifacts live.
    ingestion_artifact_prefix: str = "ingestion"
    # Filesystem root that mirrors the raw-artifact layout for local demos.
    # The worker stack reads raw envelopes through the configured artifact store.
    raw_artifact_root: str = "data/raw/ingestion"

    # Resume upload (documents feature). Originals live in a private bucket;
    # only parsed text is stored in Postgres.
    s3_bucket_documents: str = "opencareerbazaar-documents"
    resume_max_size_mb: int = Field(default=10, ge=1)

    # Fuzzy matching — global; applies to enum normalization and title dedup.
    fuzzy_title_threshold: int = Field(default=90, ge=0, le=100)
    fuzzy_enum_max_dist: int = Field(default=1, ge=0)
    fuzzy_min_length: int = Field(default=5, ge=0)
    # Stricter than title dedup: a company false-merge mislabels every job
    # under that employer, so the default cutoff is intentionally higher.
    fuzzy_company_threshold: int = Field(default=95, ge=0, le=100)

    # Scrape spool (ephemeral per-listing input blobs for feed_split portals).
    scrape_spool_bucket: str = "opencareerbazaar-spool"
    scrape_spool_prefix: str = "spool"
    scrape_spool_ttl_seconds: int = 86_400
    # Filesystem spool root for demos/tests (mirrors the bucket layout).
    scrape_spool_root: str = "data/raw/spool"

    # Scrape dispatcher + worker.
    scrape_dispatch_interval_seconds: float = 10.0
    scrape_dispatch_batch_size: int = 50
    scrape_job_max_attempts: int = 5
    scrape_lease_seconds: int = 600
    scrape_retry_backoff_base_seconds: int = 60
    scrape_retry_backoff_cap_seconds: int = 3600

    # Outbox drain — periodic safety net that re-enqueues stalled
    # normalizer_jobs / enhancer_jobs / dedup_jobs (a lost enqueue or a dead
    # worker leaves a row in a non-terminal state with no in-flight task).
    outbox_drain_interval_seconds: float = 60.0
    # A row is "stalled" only after its last state change is older than this, so
    # the drain never races healthy in-flight work (normal hops finish in seconds).
    outbox_stale_after_seconds: float = 300.0
    # FAILED rows are redriven only while under this attempt cap, so a genuine
    # poison message stops looping instead of being re-enqueued forever.
    outbox_drain_max_attempts: int = Field(default=5, ge=1)
    outbox_drain_batch_size: int = Field(default=200, ge=1)

    # Discovery scheduling — controls how often beat dispatches full and
    # incremental discovery across all portals. Intervals are global; per-portal
    # interval_minutes values in portals.yml are ignored.
    discovery_full_interval_minutes: int = 1440
    discovery_incremental_interval_minutes: int = 60

    # Authentication (M25)
    session_ttl_days: int = 14
    auth_rate_limit_attempts: int = 10
    auth_rate_limit_window_seconds: int = 60

    # Matching (M27) — LLM scoring. ``matching_llm_model`` empty falls back to
    # ``default_chat_model`` (the ``free-llm-pool`` alias). The six weights feed
    # the deterministic ``compute_overall``; null dimensions are dropped and the
    # remaining weights renormalized, so the weights need not sum to 1.
    matching_llm_model: str = ""
    matching_weight_skills: float = 0.30
    matching_weight_experience: float = 0.20
    matching_weight_languages: float = 0.15
    matching_weight_location_remote: float = 0.15
    matching_weight_education: float = 0.10
    matching_weight_salary_fit: float = 0.10
    matching_job_description_max_chars: int = 8000
    # Backfill cap: a filter save on a finalized profile enqueues at most this
    # many of the newest matching clusters. The continuous dispatch tick (M27-T6)
    # is uncapped; only the one-shot backfill is bounded.
    matching_profile_scoring_cap: int = 500
    # Beat interval for the continuous dispatch tick (M27-T6): each run scores
    # newly enhanced clusters against every finalized profile's stored filter.
    matching_dispatch_interval_seconds: int = 300
    # Matches-page cutoff (M28): scores at or above this value are the "above the
    # line" matches. Returned in the list response so the UI defaults to it; it
    # never filters rows out server-side (below-threshold rows are still listed).
    matching_display_threshold: float = 0.60

    # Matching (M29) — per-profile model training. A profile's first training
    # run is triggered once it has accumulated ``matching_min_training_labels``
    # match scores; feedback-bearing labels weigh
    # ``matching_feedback_sample_weight`` times a bootstrap LLM label in the
    # ridge fit. The quality gate lets a candidate replace the incumbent iff
    # ``candidate_mae <= incumbent_mae + matching_retrain_mae_tolerance`` on the
    # candidate's holdout. ``mlflow_tracking_uri`` is where training runs and
    # model artifacts are logged (the M29-T1 MLflow service).
    matching_min_training_labels: int = 100
    matching_feedback_sample_weight: float = 5.0
    matching_retrain_mae_tolerance: float = 0.0
    # No model below this holdout R² is ever activated (0 = no better than always
    # predicting the average score); the LLM keeps scoring instead.
    matching_min_holdout_r2: float = 0.2
    mlflow_tracking_uri: str = "http://mlflow:5000"
    # Bucket behind ``MLFLOW_ARTIFACT_ROOT``; created on demand before a training
    # run is logged, because MLflow itself never creates it.
    s3_bucket_models: str = "opencareerbazaar-models"
    # Inference (M29-T5): loaded predictors are kept in a bounded per-process
    # LRU keyed by model row id. The worker image is shared across all queues,
    # so the cache must stay small; ridge/TF-IDF artifacts are a few MB each.
    matching_model_cache_size: int = 8

    # Matching (M30) — loop hardening. The hourly maintenance beat retrains a
    # profile when at least ``matching_drift_min_labels`` fresh labels each
    # diverge from the model's own prediction by more than ``matching_drift_delta``.
    # "Fresh" means newer than the last train attempt (accepted or rejected), so a
    # batch a rejected retrain already consumed never re-triggers (anti-hot-loop);
    # the M29 quality gate still decides whether the retrain is accepted.
    matching_drift_delta: float = 0.15
    matching_drift_min_labels: int = 25
    matching_maintenance_interval_seconds: int = 3600
    # Daily LLM trickle: after a model takes over, re-judge at most this many of a
    # profile's least-confident model scores with the LLM once per 24h, so training
    # labels keep growing (the model no longer produces labels on its own).
    matching_trickle_daily_budget: int = 10


settings = Settings()
