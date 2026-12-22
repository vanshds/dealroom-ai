"""A small per-address request limit for the public demo: slows password guessing and protects API quotas.

In memory and per process, so it is a brake rather than a security boundary; the address comes from the proxy header,
which a determined caller can forge."""

import time
from collections import defaultdict, deque

from fastapi import Request
from fastapi.responses import JSONResponse

WINDOW_SECONDS = 60.0
AUTH_LIMIT = 10  # sign-in and sign-up attempts per minute
WRITE_LIMIT = 60  # every other request that changes something or does work, per minute
_hits: dict[tuple[str, str], deque] = defaultdict(deque)


def reset() -> None:
    _hits.clear()


def allow(address: str, bucket: str, limit: int, now: float) -> bool:
    if len(_hits) > 10_000:  # never let unknown addresses grow memory without bound
        _hits.clear()
    q = _hits[(address, bucket)]
    while q and now - q[0] >= WINDOW_SECONDS:
        q.popleft()
    if len(q) >= limit:
        return False
    q.append(now)
    return True


async def limit_requests(request: Request, call_next):
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        auth = request.url.path.endswith(("/auth/login", "/auth/register"))
        address = request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (request.client.host if request.client else "?")
        if not allow(address, "auth" if auth else "write", AUTH_LIMIT if auth else WRITE_LIMIT, time.monotonic()):
            return JSONResponse({"detail": "Too many requests. Wait a minute and try again."}, status_code=429, headers={"Retry-After": "60"})
    return await call_next(request)
