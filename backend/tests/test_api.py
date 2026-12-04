from pathlib import Path
from typing import Any

import httpx
from openai import APIError, APITimeoutError
from fastapi.testclient import TestClient

from app.agents.repository_agent import AgentConfigurationError
from app.config import Settings
from app.main import create_app
from app.schemas.repository import RepositoryInfo
from app.services.github_service import RepositoryNotFound


REPOSITORY_URL = "https://github.com/example/project"


class FakeGitHubService:
    def __init__(self, *, missing: bool = False) -> None:
        self.missing = missing

    async def get_repository_info(self, repository_url: str) -> RepositoryInfo:
        if self.missing:
            raise RepositoryNotFound("Repository was not found or is private.")
        return RepositoryInfo(
            name="project",
            owner="example",
            description="A test repository",
            primary_language="Python",
            stars=3,
            forks=1,
            default_branch="main",
        )

    async def get_repository_structure(self, repository_url: str) -> dict[str, Any]:
        if self.missing:
            raise RepositoryNotFound("Repository was not found or is private.")
        return {
            "repository": "example/project",
            "default_branch": "main",
            "entry_count": 1,
            "truncated": False,
            "structure": "README.md",
        }


class FakeResult:
    def __str__(self) -> str:
        return "Grounded test response."


class FakeAgent:
    def __init__(self, messages: list[dict[str, Any]] | None = None) -> None:
        self.messages = list(messages or [])

    async def invoke_async(self, prompt: str) -> FakeResult:
        self.messages.extend(
            [
                {"role": "user", "content": [{"text": prompt}]},
                {
                    "role": "assistant",
                    "content": [
                        {"toolUse": {"name": "get_repository_info"}},
                        {"text": "Grounded test response."},
                    ],
                },
            ]
        )
        return FakeResult()


def make_client(
    tmp_path: Path,
    *,
    service: FakeGitHubService | None = None,
    agent_factory: Any = FakeAgent,
    rate_limit: int = 30,
    max_request_bytes: int = 20_480,
) -> TestClient:
    settings = Settings(
        database_path=tmp_path / "assistant.sqlite3",
        cors_origins="http://localhost:3000",
        rate_limit_per_minute=rate_limit,
        max_request_bytes=max_request_bytes,
    )
    application = create_app(
        settings=settings,
        github_service_factory=lambda: service or FakeGitHubService(),
        agent_factory=agent_factory,
    )
    return TestClient(application)


def test_health_endpoint_does_not_require_model_credentials(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_cors_preflight_allows_loopback_dev_origin(tmp_path: Path) -> None:
    settings = Settings(database_path=tmp_path / "assistant.sqlite3")
    application = create_app(settings=settings)
    with TestClient(application) as client:
        response = client.options(
            "/api/repository/analyze",
            headers={
                "Origin": "http://127.0.0.1:3000",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://127.0.0.1:3000"


def test_repository_analyze_validates_url_and_returns_metadata_and_tree(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        invalid = client.post(
            "/api/repository/analyze",
            json={"repository_url": "https://example.com/not-a-repository"},
        )
        valid = client.post(
            "/api/repository/analyze",
            json={"repository_url": REPOSITORY_URL},
        )
    assert invalid.status_code == 422
    assert "example.com" not in invalid.text
    assert valid.status_code == 200
    assert valid.json()["repository"]["name"] == "project"
    assert valid.json()["structure"]["structure"] == "README.md"


def test_repository_not_found_is_mapped_to_404(tmp_path: Path) -> None:
    with make_client(tmp_path, service=FakeGitHubService(missing=True)) as client:
        response = client.post(
            "/api/repository/analyze",
            json={"repository_url": REPOSITORY_URL},
        )
    assert response.status_code == 404
    assert response.json()["detail"].startswith("Repository was not found")


def test_chat_saves_history_and_rejects_reuse_for_another_repository(tmp_path: Path) -> None:
    received_history_sizes: list[int] = []

    def agent_factory(*, messages: list[dict[str, Any]] | None = None) -> FakeAgent:
        received_history_sizes.append(len(messages or []))
        return FakeAgent(messages)

    with make_client(tmp_path, agent_factory=agent_factory) as client:
        first = client.post(
            "/api/chat",
            json={"repository_url": REPOSITORY_URL, "message": "What does this project do?"},
        )
        conversation_id = first.json()["conversation_id"]
        second = client.post(
            "/api/chat",
            json={
                "repository_url": REPOSITORY_URL,
                "message": "Explain the entry point.",
                "conversation_id": conversation_id,
            },
        )
        mismatched = client.post(
            "/api/chat",
            json={
                "repository_url": "https://github.com/other/project",
                "message": "Reuse this conversation?",
                "conversation_id": conversation_id,
            },
        )
        deleted = client.delete(f"/api/chat/{conversation_id}")
        deleted_conversation = client.post(
            "/api/chat",
            json={
                "repository_url": REPOSITORY_URL,
                "message": "Continue?",
                "conversation_id": conversation_id,
            },
        )

    assert first.status_code == 200
    assert first.json()["answer"] == "Grounded test response."
    assert first.json()["tools_used"] == ["get_repository_info"]
    assert second.status_code == 200
    assert received_history_sizes[0] == 0
    assert received_history_sizes[1] == 2
    assert mismatched.status_code == 409
    assert deleted.status_code == 204
    assert deleted_conversation.status_code == 404


def test_chat_rejects_invalid_request_and_unknown_conversation(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        invalid = client.post(
            "/api/chat",
            json={"repository_url": REPOSITORY_URL, "message": " "},
        )
        unknown = client.post(
            "/api/chat",
            json={
                "repository_url": REPOSITORY_URL,
                "message": "Question",
                "conversation_id": "a" * 24,
            },
        )
    assert invalid.status_code == 422
    assert unknown.status_code == 404


def test_chat_surfaces_missing_model_configuration(tmp_path: Path) -> None:
    def unconfigured_agent_factory(**_: Any) -> FakeAgent:
        raise AgentConfigurationError("Set OPENROUTER_API_KEY and OPENROUTER_MODEL before starting a chat.")

    with make_client(tmp_path, agent_factory=unconfigured_agent_factory) as client:
        response = client.post(
            "/api/chat",
            json={"repository_url": REPOSITORY_URL, "message": "Question"},
        )
    assert response.status_code == 503
    assert response.json()["detail"].startswith("Set OPENROUTER_API_KEY")


def test_chat_maps_openrouter_timeout_to_gateway_timeout(tmp_path: Path) -> None:
    class TimedOutAgent(FakeAgent):
        async def invoke_async(self, prompt: str) -> FakeResult:
            raise APITimeoutError(
                request=httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
            )

    with make_client(tmp_path, agent_factory=TimedOutAgent) as client:
        response = client.post(
            "/api/chat",
            json={"repository_url": REPOSITORY_URL, "message": "Question"},
        )
    assert response.status_code == 504
    assert response.json()["detail"] == "The model request timed out."


def test_chat_logs_openrouter_api_error_details_without_exposing_them_to_client(
    tmp_path: Path,
    caplog: Any,
) -> None:
    class FailedAgent(FakeAgent):
        async def invoke_async(self, prompt: str) -> FakeResult:
            raise APIError(
                "The requested model is unavailable.",
                request=httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions"),
                body=None,
            )

    with make_client(tmp_path, agent_factory=FailedAgent) as client:
        response = client.post(
            "/api/chat",
            json={"repository_url": REPOSITORY_URL, "message": "Question"},
        )

    assert response.status_code == 502
    assert response.json()["detail"] == "The model provider could not complete this request."
    assert "The requested model is unavailable." in caplog.text


def test_chat_rate_limit_and_post_body_limit(tmp_path: Path) -> None:
    with make_client(
        tmp_path,
        rate_limit=1,
        max_request_bytes=128,
    ) as client:
        first = client.post(
            "/api/chat",
            json={"repository_url": REPOSITORY_URL, "message": "First question"},
        )
        limited = client.post(
            "/api/chat",
            json={"repository_url": REPOSITORY_URL, "message": "Second question"},
        )
        too_large = client.post("/api/repository/analyze", content="x" * 129)
    assert first.status_code == 200
    assert limited.status_code == 429
    assert limited.headers["retry-after"]
    assert too_large.status_code == 413


def test_repository_structure_is_rate_limited(tmp_path: Path) -> None:
    with make_client(tmp_path, rate_limit=1) as client:
        first = client.get("/api/repository/example/project/structure")
        limited = client.get("/api/repository/example/project/structure")
    assert first.status_code == 200
    assert limited.status_code == 429
