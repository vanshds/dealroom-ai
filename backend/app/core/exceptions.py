"""Application-level exceptions and their FastAPI handlers.

Business/service code should raise these exceptions rather than raising
HTTPException directly, so that API error shape is decided in one place
(here) and stays decoupled from where an error actually originates.
"""

from fastapi import Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class DealRoomError(Exception):
    """Base class for all application-raised errors."""

    status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    detail: str = "An unexpected error occurred."

    def __init__(self, detail: str | None = None) -> None:
        if detail:
            self.detail = detail
        super().__init__(self.detail)


class NotFoundError(DealRoomError):
    status_code = status.HTTP_404_NOT_FOUND
    detail = "Resource not found."


class ValidationFailedError(DealRoomError):
    status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
    detail = "Validation failed."


class ConflictError(DealRoomError):
    status_code = status.HTTP_409_CONFLICT
    detail = "Resource already exists."


class UnsupportedMediaTypeError(DealRoomError):
    status_code = status.HTTP_415_UNSUPPORTED_MEDIA_TYPE
    detail = "Unsupported file type."


class PayloadTooLargeError(DealRoomError):
    status_code = status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
    detail = "File exceeds the maximum allowed size."


class ProcessingFailedError(DealRoomError):
    status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
    detail = "Document processing failed."


class InvalidStoragePathError(DealRoomError):
    status_code = status.HTTP_400_BAD_REQUEST
    detail = "Invalid file storage path."


class LLMProviderError(DealRoomError):
    status_code = status.HTTP_502_BAD_GATEWAY
    detail = "LLM provider error."


class LLMParsingError(DealRoomError):
    status_code = status.HTTP_502_BAD_GATEWAY
    detail = "LLM returned output that could not be parsed into the expected structure."


async def dealroom_error_handler(request: Request, exc: DealRoomError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": exc.__class__.__name__, "detail": exc.detail},
    )


async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Keeps FastAPI's default validation-error info but under the same
    {"error", "detail"} envelope as every other error response."""
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={"error": "ValidationError", "detail": jsonable_encoder(exc.errors())},
    )


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"error": "InternalServerError", "detail": "An unexpected error occurred."},
    )
