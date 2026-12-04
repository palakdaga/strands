import asyncio
import time
from collections import defaultdict, deque
from typing import Any

from starlette.responses import JSONResponse


class RequestSizeLimitMiddleware:
    def __init__(self, app: Any, *, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http" or scope["method"] != "POST" or not scope["path"].startswith("/api/"):
            await self.app(scope, receive, send)
            return

        headers = {key.lower(): value for key, value in scope.get("headers", [])}
        content_length = headers.get(b"content-length")
        if content_length:
            try:
                if int(content_length) > self.max_bytes:
                    await JSONResponse(
                        status_code=413,
                        content={"detail": f"Request body exceeds the {self.max_bytes}-byte limit."},
                    )(scope, receive, send)
                    return
            except ValueError:
                await JSONResponse(
                    status_code=400,
                    content={"detail": "Invalid Content-Length header."},
                )(scope, receive, send)
                return

        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            if message["type"] != "http.request":
                continue
            body.extend(message.get("body", b""))
            if len(body) > self.max_bytes:
                await JSONResponse(
                    status_code=413,
                    content={"detail": f"Request body exceeds the {self.max_bytes}-byte limit."},
                )(scope, receive, send)
                return
            if not message.get("more_body", False):
                break

        replayed = False

        async def replay_body() -> dict[str, Any]:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return {"type": "http.disconnect"}

        await self.app(scope, replay_body, send)


class RateLimitMiddleware:
    def __init__(
        self,
        app: Any,
        *,
        requests_per_minute: int,
        window_seconds: int = 60,
    ) -> None:
        self.app = app
        self.requests_per_minute = requests_per_minute
        self.window_seconds = window_seconds
        self._requests: dict[str, deque[float]] = defaultdict(deque)
        self._lock = asyncio.Lock()

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        limited_paths = (
            scope.get("path") == "/api/chat" and scope.get("method") == "POST"
        ) or (
            scope.get("path", "").startswith("/api/chat/")
            and scope.get("method") == "DELETE"
        ) or (
            scope.get("path") == "/api/repository/analyze"
            and scope.get("method") == "POST"
        ) or (
            scope.get("path", "").startswith("/api/repository/")
            and scope.get("path", "").endswith("/structure")
            and scope.get("method") == "GET"
        )
        if scope["type"] != "http" or not limited_paths:
            await self.app(scope, receive, send)
            return

        client = scope.get("client")
        client_ip = client[0] if client else "unknown"
        now = time.monotonic()
        async with self._lock:
            requests = self._requests[client_ip]
            while requests and now - requests[0] >= self.window_seconds:
                requests.popleft()
            if len(requests) >= self.requests_per_minute:
                retry_after = max(1, int(self.window_seconds - (now - requests[0])) + 1)
                limited = True
            else:
                requests.append(now)
                limited = False
            if len(self._requests) > 5000:
                expired_before = now - self.window_seconds
                self._requests = defaultdict(
                    deque,
                    {
                        ip: events
                        for ip, events in self._requests.items()
                        if events and events[-1] >= expired_before
                    },
                )

        if limited:
            await JSONResponse(
                status_code=429,
                content={"detail": "Request rate limit exceeded. Try again shortly."},
                headers={"Retry-After": str(retry_after)},
            )(scope, receive, send)
            return

        await self.app(scope, receive, send)
