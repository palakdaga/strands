from typing import Any

from strands import tool

from app.services.github_service import GitHubService, GitHubServiceError


def tool_success(data: dict[str, Any]) -> dict[str, Any]:
    return {"status": "success", "content": [{"json": data}]}


def tool_failure(error: GitHubServiceError) -> dict[str, Any]:
    return {"status": "error", "content": [{"text": str(error)}]}


@tool
async def get_repository_info(repository_url: str) -> dict[str, Any]:
    """Get public repository name, owner, description, language, stars, forks, and default branch.

    Args:
        repository_url: HTTPS URL of a public GitHub repository.
    """
    try:
        result = await GitHubService().get_repository_info(repository_url)
    except GitHubServiceError as exc:
        return tool_failure(exc)
    return tool_success(result.model_dump())


@tool
async def get_repository_structure(repository_url: str) -> dict[str, Any]:
    """Get a bounded, readable file and directory tree for a public GitHub repository.

    Args:
        repository_url: HTTPS URL of a public GitHub repository.
    """
    try:
        result = await GitHubService().get_repository_structure(repository_url)
    except GitHubServiceError as exc:
        return tool_failure(exc)
    return tool_success(result)


@tool
async def read_repository_file(repository_url: str, file_path: str) -> dict[str, Any]:
    """Read a small, non-binary, non-secret text file from a public GitHub repository.

    Args:
        repository_url: HTTPS URL of a public GitHub repository.
        file_path: Relative path copied from that repository's file tree.
    """
    try:
        result = await GitHubService().read_repository_file(repository_url, file_path)
    except GitHubServiceError as exc:
        return tool_failure(exc)
    return tool_success(result)
