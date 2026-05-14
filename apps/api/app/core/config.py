from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    project_name: str = "jobfitengine"
    database_url: str = "postgresql+psycopg://jobfitengine:jobfitengine@postgres:5432/jobfitengine"
    redis_url: str = "redis://redis:6379/0"
    qdrant_url: str = "http://qdrant:6333"
    litellm_base_url: str = "http://litellm:4000"


settings = Settings()
