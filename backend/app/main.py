"""FastAPI application entry point.

Responsible only for wiring: creating the app, mounting middleware,
registering exception handlers, and including routers. No business logic
should live in this module.
"""

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.exceptions import (
    DealRoomError,
    dealroom_error_handler,
    unhandled_exception_handler,
    validation_exception_handler,
)
from app.core.rate_limit import limit_requests

settings = get_settings()

_prod = settings.environment.lower() == "production"
app = FastAPI(title=settings.app_name, debug=settings.debug and not _prod,
              docs_url=None if _prod else "/docs", redoc_url=None if _prod else "/redoc", openapi_url=None if _prod else "/openapi.json")

if _prod:
    app.middleware("http")(limit_requests)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_exception_handler(DealRoomError, dealroom_error_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(Exception, unhandled_exception_handler)

app.include_router(api_router, prefix=settings.api_v1_prefix)


@app.get("/")
def root() -> dict[str, str]:
    return {"service": settings.app_name, "status": "running"}
