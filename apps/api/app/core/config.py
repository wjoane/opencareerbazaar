from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    project_name: str = "jobfitengine"
    cors_allowed_origins: list[str] = ["http://localhost:3000"]

    @field_validator("cors_allowed_origins", mode="before")
    @classmethod
    def _parse_cors_origins(cls, v: object) -> list[str]:
        if isinstance(v, str):
            return [o.strip() for o in v.split(",") if o.strip()]
        return v  # type: ignore[return-value]

    # Logging
    log_level: str = "INFO"
    log_dir: str = "/var/log/jobfitengine"

    database_url: str = "postgresql+psycopg://jobfitengine:jobfitengine@postgres:5432/jobfitengine"
    redis_url: str = "redis://redis:6379/0"
    qdrant_url: str = "http://qdrant:6333"
    litellm_base_url: str = "http://litellm:4000"
    litellm_master_key: str | None = None
    default_chat_model: str = "ollama/llama3.1"
    llm_completion_timeout_seconds: float = 30.0

    # Default points at a gitignored file that does NOT exist out of
    # the box: otherwise a worker started without a copied .env would
    # crawl every live portal in ``config/portals.example.yml`` on the
    # first beat tick. The dispatcher no-ops on the missing file.
    portals_config_path: str = "config/portals.yml"

    # MinIO / S3 raw-artifact storage (used by the worker pipeline).
    s3_bucket_raw: str = "jobfitengine-raw"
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

    # Fuzzy matching — global; applies to enum normalization and title dedup.
    fuzzy_title_threshold: int = Field(default=90, ge=0, le=100)
    fuzzy_enum_max_dist: int = Field(default=1, ge=0)
    fuzzy_min_length: int = Field(default=5, ge=0)

    # Scrape spool (ephemeral per-listing input blobs for feed_split portals).
    scrape_spool_bucket: str = "jobfitengine-spool"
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

    # Celery
    celery_broker_url: str | None = None
    celery_result_backend: str | None = None


settings = Settings()
