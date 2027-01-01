"""FastAPI application entry point."""

from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.core.logging import setup_logging, get_logger
from app.db.session import init_db, close_db

setup_logging()
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager."""
    logger.info("Starting application...")
    await init_db()
    logger.info("Application started")
    yield
    logger.info("Shutting down application...")
    await close_db()
    logger.info("Application stopped")


app = FastAPI(
    title=settings.APP_NAME,
    description="Finance Automation API for contract and installment management",
    version="0.1.0",
    debug=settings.DEBUG,
    lifespan=lifespan,
    redirect_slashes=False,
    # Disable interactive docs in production (still available at /docs in dev)
    docs_url="/docs" if settings.DEBUG else None,
    redoc_url="/redoc" if settings.DEBUG else None,
    openapi_url="/openapi.json" if settings.DEBUG else None,
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """Return JSON for unhandled errors so clients do not show a bare
    "Request failed" when the server/proxy returns a plain-text 500."""
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error. Check the server logs."},
    )


@app.get("/health")
async def health_check():
    """Health check endpoint."""
    return {
        "status": "healthy",
        "app": settings.APP_NAME,
        "env": settings.APP_ENV,
    }


@app.get("/")
async def root():
    """Root endpoint."""
    return {
        "message": f"Welcome to {settings.APP_NAME}",
        "docs": "/docs",
        "health": "/health",
    }


# Import and include routers
from app.api import (
    auth,
    contracts,
    credit_check,
    dashboard,
    notifications,
    sales_stock_reports,
    sales_stock_uploads,
    uploads,
)
app.include_router(auth.router, prefix="/api/v1", tags=["auth"])
app.include_router(dashboard.router, prefix="/api/v1", tags=["dashboard"])
app.include_router(uploads.router, prefix="/api/v1/uploads", tags=["uploads"])
app.include_router(sales_stock_uploads.router, prefix="/api/v1", tags=["sales-stock-uploads"])
app.include_router(sales_stock_reports.router, prefix="/api/v1", tags=["sales-stock-reports"])
app.include_router(contracts.router, prefix="/api/v1/contracts", tags=["contracts"])
app.include_router(credit_check.router, prefix="/api/v1/credit-check", tags=["credit-check"])
app.include_router(notifications.router, prefix="/api/v1/notifications", tags=["notifications"])
