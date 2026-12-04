from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.repository import RepositoryInfo
from app.services.github_service import InvalidGitHubURL, parse_github_repository_url


class APIRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    @model_validator(mode="after")
    def validate_repository_url(self) -> Self:
        try:
            parse_github_repository_url(self.repository_url)
        except InvalidGitHubURL as exc:
            raise ValueError(str(exc)) from exc
        return self


class RepositoryAnalyzeRequest(APIRequest):
    repository_url: str = Field(min_length=1, max_length=2048)


class ChatRequest(APIRequest):
    repository_url: str = Field(min_length=1, max_length=2048)
    message: str = Field(min_length=1, max_length=4000)
    conversation_id: str | None = Field(
        default=None,
        min_length=20,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
    )


class RepositoryStructure(BaseModel):
    repository: str
    default_branch: str
    entry_count: int
    truncated: bool
    structure: str


class RepositoryAnalysisResponse(BaseModel):
    repository: RepositoryInfo
    structure: RepositoryStructure


class ChatResponse(BaseModel):
    conversation_id: str
    answer: str
    tools_used: list[str]


class HealthResponse(BaseModel):
    status: str


class ValidationIssue(BaseModel):
    location: list[Any]
    message: str
