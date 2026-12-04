import asyncio
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.agents.repository_agent import build_repository_agent
from app.api.middleware import RateLimitMiddleware, RequestSizeLimitMiddleware
from app.api.routes.chat import router as chat_router
from app.api.routes.repository import router as repository_router
from app.config import Settings, get_settings
from app.schemas.api import HealthResponse
from app.services.conversation_store import ConversationStore
from app.services.github_service import GitHubService


def create_app(
    *,
    settings: Settings | None = None,
    agent_factory: Any = build_repository_agent,
    github_service_factory: Any = GitHubService,
    conversation_store: ConversationStore | None = None,
) -> FastAPI:
    active_settings = settings or get_settings()
    store = conversation_store or ConversationStore(active_settings.database_path)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await store.initialize()
        yield

    application = FastAPI(
        title="GitHub Repository Assistant API",
        description="A read-only, tool-grounded assistant for public GitHub repositories.",
        version="0.1.0",
        lifespan=lifespan,
    )
    application.state.conversation_store = store
    application.state.agent_factory = agent_factory
    application.state.github_service_factory = github_service_factory
    application.state.session_locks: dict[str, asyncio.Lock] = {}

    application.add_middleware(
        RateLimitMiddleware,
        requests_per_minute=active_settings.rate_limit_per_minute,
    )
    application.add_middleware(
        RequestSizeLimitMiddleware,
        max_bytes=active_settings.max_request_bytes,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=active_settings.allowed_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Content-Type"],
    )

    @application.exception_handler(RequestValidationError)
    async def validation_error_handler(
        _: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        errors = [
            {
                "location": list(error.get("loc", ())),
                "message": error.get("msg", "Invalid request."),
            }
            for error in exc.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": "Request validation failed.", "errors": errors})

    @application.get("/api/health", response_model=HealthResponse, tags=["health"])
    async def health() -> HealthResponse:
        return HealthResponse(status="ok")

    application.include_router(repository_router)
    application.include_router(chat_router)
    return application


app = create_app()
