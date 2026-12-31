"""Reusable ingestion package: portal config, discovery, scraping, raw artifacts."""

from jobfitengine_ingestion.config import (
    AtsTemplateConfig,
    PortalConfig,
    PortalConfigDocument,
    load_portal_config,
    materialize_ats_portal,
)
from jobfitengine_ingestion.contracts import (
    DiscoveredListing,
    HttpEnvelope,
    RawScrapeResult,
    RawSnapshot,
    ScrapeListingJob,
    SourceTrace,
)
from jobfitengine_ingestion.crawler_policy import PolicyHttpClient, RobotsDisallowed
from jobfitengine_ingestion.discovery.service import DiscoveryFetchError, DiscoveryService
from jobfitengine_ingestion.request_headers import build_request_headers
from jobfitengine_ingestion.http import FakeHttpClient, HttpClient, HttpResponse, HttpxClient
from jobfitengine_ingestion.pipeline import (
    IngestionPipeline,
    PipelineResult,
    PipelineUnchanged,
)
from jobfitengine_ingestion.scrapers.html import HtmlScraperDriver
from jobfitengine_ingestion.scrapers.parts import (
    PartSelectionError,
    map_part,
    select_part,
)
from jobfitengine_ingestion.scrapers.json_api import JsonApiScraperDriver
from jobfitengine_ingestion.scrapers.page_fetcher import PageFetcher, PlaywrightPageFetcher
from jobfitengine_ingestion.scrapers.playwright_driver import PlaywrightScraperDriver
from jobfitengine_ingestion.scrapers.registry import DriverRegistry, default_registry
from jobfitengine_ingestion.scrapers.rss_feed import RssFeedScraperDriver
from jobfitengine_ingestion.storage.artifacts import RawArtifactStore
from jobfitengine_ingestion.storage.filesystem import FilesystemArtifactStore
from jobfitengine_ingestion.storage.s3 import (
    S3ArtifactStore,
    S3Client,
    boto3_client_from_env,
)
from jobfitengine_ingestion.storage.spool import (
    FilesystemSpoolStore,
    S3SpoolStore,
    SpoolPartNotFound,
    SpoolStore,
)

__all__ = [
    "AtsTemplateConfig",
    "DiscoveredListing",
    "HttpEnvelope",
    "build_request_headers",
    "DiscoveryFetchError",
    "DiscoveryService",
    "DriverRegistry",
    "FakeHttpClient",
    "FilesystemArtifactStore",
    "FilesystemSpoolStore",
    "HtmlScraperDriver",
    "HttpClient",
    "HttpResponse",
    "HttpxClient",
    "IngestionPipeline",
    "JsonApiScraperDriver",
    "PageFetcher",
    "PartSelectionError",
    "PipelineResult",
    "PipelineUnchanged",
    "PlaywrightPageFetcher",
    "PlaywrightScraperDriver",
    "PolicyHttpClient",
    "PortalConfig",
    "PortalConfigDocument",
    "RawArtifactStore",
    "RawScrapeResult",
    "RawSnapshot",
    "RobotsDisallowed",
    "RssFeedScraperDriver",
    "S3ArtifactStore",
    "S3Client",
    "S3SpoolStore",
    "SourceTrace",
    "ScrapeListingJob",
    "SpoolPartNotFound",
    "SpoolStore",
    "boto3_client_from_env",
    "default_registry",
    "load_portal_config",
    "map_part",
    "materialize_ats_portal",
    "select_part",
]
