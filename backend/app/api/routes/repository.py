import asyncio

from fastapi import APIRouter, Depends

from app.api.dependencies import get_github_service
from app.api.errors import github_http_exception
from app.schemas.api import (
    RepositoryAnalysisResponse,
    RepositoryAnalyzeRequest,
    RepositoryStructure,
)
from app.schemas.repository import RepositoryInfo
from app.services.github_service import (
    GitHubService,
    GitHubServiceError,
    parse_github_repository_url,
)


router = APIRouter(prefix="/api/repository", tags=["repository"])


@router.post("/analyze", response_model=RepositoryAnalysisResponse)
async def analyze_repository(
    request: RepositoryAnalyzeRequest,
    service: GitHubService = Depends(get_github_service),
) -> RepositoryAnalysisResponse:
    try:
        info, structure = await asyncio.gather(
            service.get_repository_info(request.repository_url),
            service.get_repository_structure(request.repository_url),
        )
    except GitHubServiceError as exc:
        raise github_http_exception(exc) from exc
    return RepositoryAnalysisResponse(
        repository=info,
        structure=RepositoryStructure.model_validate(structure),
    )


@router.get("/{owner}/{repo}/structure", response_model=RepositoryStructure)
async def get_repository_structure(
    owner: str,
    repo: str,
    service: GitHubService = Depends(get_github_service),
) -> RepositoryStructure:
    try:
        coordinates = parse_github_repository_url(f"https://github.com/{owner}/{repo}")
        structure = await service.get_repository_structure(
            f"https://github.com/{coordinates.owner}/{coordinates.repo}"
        )
    except GitHubServiceError as exc:
        raise github_http_exception(exc) from exc
    return RepositoryStructure.model_validate(structure)
