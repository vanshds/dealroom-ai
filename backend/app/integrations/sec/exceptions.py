"""Exceptions raised by the SEC EDGAR client.

Kept separate from app.core.exceptions (which is API/HTTP-response
oriented) - these represent failures talking to an external data source,
handled by the ingestion service, not surfaced directly to API consumers.
"""


class SecError(Exception):
    """Base class for all SEC-integration errors."""


class SecConfigurationError(SecError):
    """Raised when required configuration (e.g. SEC_USER_AGENT) is missing.

    Raised before any HTTP request is made - the client must never send SEC
    a request with a missing/invalid User-Agent.
    """


class SecNotFoundError(SecError):
    """The requested CIK/resource does not exist at SEC (HTTP 404)."""


class SecRateLimitError(SecError):
    """SEC responded 429 and retries were exhausted."""


class SecServerError(SecError):
    """SEC responded 5xx and retries were exhausted."""


class SecConnectionError(SecError):
    """A network-level failure (timeout, connection refused, etc.)."""


class SecMalformedResponseError(SecError):
    """SEC responded 2xx but the body wasn't valid/expected JSON."""


class SecUnexpectedStatusError(SecError):
    """SEC responded with a status code this client doesn't specifically handle."""
