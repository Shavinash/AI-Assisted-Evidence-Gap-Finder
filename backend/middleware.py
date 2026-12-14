"""Phase 10: security headers and a login rate limiter."""
import threading
import time
from collections import defaultdict, deque

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

# The pages load Bootstrap from a CDN; report downloads set their own stricter policy and are left alone.
PAGE_CSP = ("default-src 'self'; script-src 'self' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; img-src 'self' data: blob:; "
            "font-src 'self' https://cdn.jsdelivr.net data:; media-src 'self' blob:; connect-src 'self'; "
            "frame-src 'self'; frame-ancestors 'self'; base-uri 'self'; form-action 'self'; object-src 'none'")
BASE_HEADERS = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin",
                "X-Frame-Options": "SAMEORIGIN", "Permissions-Policy": "camera=(), microphone=(), geolocation=()"}


class SecurityHeaders(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        for k, v in BASE_HEADERS.items():
            response.headers.setdefault(k, v)
        is_html = response.headers.get("content-type", "").startswith("text/html")
        if is_html and "content-security-policy" not in response.headers:
            response.headers["Content-Security-Policy"] = PAGE_CSP
        if request.url.path.startswith("/api/") and "cache-control" not in response.headers:
            response.headers["Cache-Control"] = "no-store"
        return response


class RateLimiter:
    """Sliding-window limiter per (key); in memory, which is enough for a single-process deployment."""

    def __init__(self, limit: int, window_seconds: int):
        self.limit, self.window = limit, window_seconds
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                return False
            q.append(now)
            return True


AUTH_LIMITER = RateLimiter(limit=20, window_seconds=300)  # sign-in and registration attempts per client


class AuthRateLimit(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.method == "POST" and request.url.path in ("/api/auth/login", "/api/auth/register"):
            client = request.client.host if request.client else "unknown"
            if not AUTH_LIMITER.allow(f"{client}:{request.url.path}"):
                return JSONResponse({"detail": "Too many attempts. Please wait a few minutes and try again."},
                                    status_code=429, headers={"Retry-After": "300"})
        return await call_next(request)
