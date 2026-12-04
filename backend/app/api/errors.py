from fastapi import HTTPException

from app.services.github_service import (
    GitHubAPIError,
    GitHubRateLimitExceeded,
    InvalidGitHubURL,
    InvalidRepositoryQuery,
    RepositoryFileNotFound,
    RepositoryFileTooLarge,
    RepositoryNotFound,
    UnsupportedRepositoryFile,
)


def github_http_exception(error: Exception) -> HTTPException:
    if isinstance(error, GitHubRateLimitExceeded):
        return HTTPException(status_code=429, detail=str(error), headers={"Retry-After": "60"})
    if isinstance(error, RepositoryNotFound | RepositoryFileNotFound):
        return HTTPException(status_code=404, detail=str(error))
    if isinstance(error, RepositoryFileTooLarge):
        return HTTPException(status_code=413, detail=str(error))
    if isinstance(error, InvalidGitHubURL | InvalidRepositoryQuery | UnsupportedRepositoryFile):
        return HTTPException(status_code=400, detail=str(error))
    if isinstance(error, GitHubAPIError):
        return HTTPException(status_code=502, detail=str(error))
    return HTTPException(status_code=502, detail="GitHub request failed.")
