from typing import Any

from strands import tool

from app.services.github_service import GitHubService, GitHubServiceError
from app.tools.github_tools import tool_failure, tool_success


@tool
async def search_repository(repository_url: str, query: str) -> dict[str, Any]:
    """Search a bounded set of small source and configuration files for a literal term.

    Args:
        repository_url: HTTPS URL of a public GitHub repository.
        query: Case-insensitive text to locate in repository files.
    """
    try:
        result = await GitHubService().search_repository(repository_url, query)
    except GitHubServiceError as exc:
        return tool_failure(exc)
    return tool_success(result)


@tool
async def analyze_dependencies(repository_url: str) -> dict[str, Any]:
    """Read common dependency manifests and report their declared packages.

    Args:
        repository_url: HTTPS URL of a public GitHub repository.
    """
    try:
        result = await GitHubService().analyze_dependencies(repository_url)
    except GitHubServiceError as exc:
        return tool_failure(exc)
    return tool_success(result)


@tool
async def explain_file(repository_url: str, file_path: str) -> dict[str, Any]:
    """Retrieve a guarded text file so it can be explained using its actual contents.

    Args:
        repository_url: HTTPS URL of a public GitHub repository.
        file_path: Relative path copied from that repository's file tree.
    """
    try:
        result = await GitHubService().read_repository_file(repository_url, file_path)
    except GitHubServiceError as exc:
        return tool_failure(exc)
    return tool_success(result)
