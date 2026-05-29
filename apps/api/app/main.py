from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.routers.clusters import router as clusters_router
from app.routers.health import router as health_router

app = FastAPI(
    title="jobfitengine API",
    version="0.1.0",
    description="Backend API for jobfitengine.com",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allowed_origins,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Accept", "Authorization"],
)

app.include_router(health_router, prefix="/health", tags=["health"])
app.include_router(clusters_router, prefix="/api/v1/clusters", tags=["clusters"])
