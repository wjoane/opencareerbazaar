"""Ingestion service layer: persistence around ``IngestionPipeline``."""

from app.services.ingestion.factories import build_ingestion_service
from app.services.ingestion.service import IngestionService, RunSummary

__all__ = ["IngestionService", "RunSummary", "build_ingestion_service"]
