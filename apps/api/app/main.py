from fastapi import FastAPI

from app.routers.health import router as health_router

app = FastAPI(
    title="jobfitengine API",
    version="0.1.0",
    description="Backend API for jobfitengine.com",
)

app.include_router(health_router, prefix="/health", tags=["health"])
