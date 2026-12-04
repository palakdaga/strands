from collections.abc import Callable
from typing import Any

from fastapi import Request

from app.services.conversation_store import ConversationStore
from app.services.github_service import GitHubService


def get_conversation_store(request: Request) -> ConversationStore:
    return request.app.state.conversation_store


def get_github_service(request: Request) -> GitHubService:
    return request.app.state.github_service_factory()


def get_agent_factory(request: Request) -> Callable[..., Any]:
    return request.app.state.agent_factory
