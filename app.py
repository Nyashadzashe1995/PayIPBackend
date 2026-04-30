# app.py
import structlog
from fastapi import FastAPI, Request
from fastapi.concurrency import asynccontextmanager
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import ORJSONResponse
from mangum import Mangum

import home_page as home_page
import mastercard.page_endpoints as mastercard
import visa.page_endpoints as visa
from database import ENGINE, create_database_connection
from config.payip_logging.config import API_PORT
from config.payip_logging.config import init_logging
from config.payip_logging.middleware import logging_middleware

# Initialize structured logging
init_logging()
log = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # STARTUP
    log.info("Creating DB engine (startup)")
    create_database_connection()  # Initialize on startup

    yield  # Application runs here

    # SHUTDOWN - Critical for Lambda to prevent connection leaks
    log.info("Disposing DB engine (shutdown)")
    if ENGINE is not None:
        # Force close all connections in the pool
        ENGINE.dispose(close=True)


app = FastAPI(
    debug=True,
    lifespan=lifespan,
    # Configure for better concurrency
    default_response_class=ORJSONResponse,
)

# Add logging middleware first
app.middleware("http")(logging_middleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# HOME
app.include_router(home_page.home_page_endpoints.router, tags=["Home Page"])
# VISA
for router in visa.__all__:
    app.include_router(
        getattr(visa, router).router,
        tags=[f"Visa {router.replace('_', ' ').title()} Page"],
    )

# Mastercard
for router in mastercard.__all__:
    app.include_router(
        getattr(mastercard, router).router,
        tags=[f"Mastercard {router.replace('_', ' ').title()} Page"],
    )


@app.exception_handler(Exception)
async def universal_exception_handler(request: Request, exc: Exception):
    """
    Catch all unhandled exceptions in the app, log a detailed error (with traceback),
    and return a generic 500 error to the client.
    """
    log.error(
        "Unhandled exception caught",
        request_method=request.method,
        request_url=str(request.url),
        exception_type=type(exc).__name__,
        exc_info=exc,
    )

    # Return a generic 500, or customize as you wish
    return ORJSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
    )


if __name__ == "__main__":
    import uvicorn
    log.info("App Started")
    uvicorn.run(
        "app:app",
        host="0.0.0.0",
        port=API_PORT,
        log_level='critical'
    )

# Lambda handler - keep lifespan on to ensure proper cleanup
handler = Mangum(app)
