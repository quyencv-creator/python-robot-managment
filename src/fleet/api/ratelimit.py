"""Token-bucket limit on write endpoints (ARCHITECTURE §7.6): a task flood or a stuck client cannot swamp the DB."""

import time
from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

from fleet.observability.metrics import API_THROTTLED


class TokenBucket:
    def __init__(self, rate: float, burst: int) -> None:
        self.rate, self.burst = rate, float(burst)
        self.tokens, self.t = float(burst), time.monotonic()

    def take(self) -> float:
        """0 if allowed, else seconds until a token is available."""
        now = time.monotonic()
        self.tokens = min(self.burst, self.tokens + (now - self.t) * self.rate)
        self.t = now
        if self.tokens >= 1:
            self.tokens -= 1
            return 0.0
        return (1 - self.tokens) / self.rate


class WriteRateLimit(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp, rate: float, burst: int) -> None:
        super().__init__(app)
        self.bucket = TokenBucket(rate, burst)

    async def dispatch(self, request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        if request.method in ("POST", "PUT", "PATCH", "DELETE") and request.url.path.startswith("/api/"):
            wait = self.bucket.take()
            if wait > 0:
                API_THROTTLED.inc()
                return JSONResponse(
                    {"detail": "rate limited"}, status_code=429, headers={"Retry-After": str(max(1, round(wait)))}
                )
        return await call_next(request)
