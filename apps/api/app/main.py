from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.core.correlation_middleware import CorrelationIdMiddleware
from app.core.logging_setup import setup_logging
from app.routers.admin import router as admin_router
from app.routers.auth import router as auth_router
from app.routers.clusters import router as clusters_router
from app.routers.health import router as health_router
from app.routers.matching import router as matching_router
from app.routers.profiles import router as profiles_router
from app.routers.resumes import router as resumes_router
from opencareerbazaar_shared.logging import get_logger

_log = get_logger("api", "general")

app = FastAPI(
    title="OpenCareerBazaar API",
    version="0.1.0",
    description="Backend API for OpenCareerBazaar",
)

setup_logging()

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allowed_origins,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Accept", "Authorization", "X-Correlation-ID", "X-Request-ID"],
    expose_headers=["X-Correlation-ID"],
)
app.add_middleware(CorrelationIdMiddleware)

app.include_router(health_router, prefix="/health", tags=["health"])
app.include_router(auth_router, prefix="/api/v1/auth", tags=["auth"])
app.include_router(clusters_router, prefix="/api/v1/clusters", tags=["clusters"])
app.include_router(resumes_router, prefix="/api/v1/resumes", tags=["resumes"])
app.include_router(profiles_router, prefix="/api/v1/profiles", tags=["profiles"])
app.include_router(matching_router, prefix="/api/v1/profiles", tags=["matching"])
app.include_router(admin_router, prefix="/api/v1/admin", tags=["admin"])


@app.exception_handler(Exception)
async def _unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    _log.error("unhandled exception", path=str(request.url.path), exc=exc)
    return JSONResponse(status_code=500, content={"detail": "Internal Server Error"})
