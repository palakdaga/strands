import asyncio
import base64
import hashlib
import json
from typing import Any

import httpx
import pytest

from app.services.github_service import (
    GitHubRateLimitExceeded,
    GitHubService,
    InvalidRepositoryQuery,
    InvalidGitHubURL,
    MAX_TREE_CHARS,
    RepositoryFileNotFound,
    RepositoryFileTooLarge,
    RepositoryNotFound,
    UnsupportedRepositoryFile,
    parse_github_repository_url,
    validate_repository_path,
)


REPOSITORY_URL = "https://github.com/example/project"
FILE_SHA = "a" * 40


def response_for(request: httpx.Request, payload: Any, status_code: int = 200) -> httpx.Response:
    return httpx.Response(status_code, json=payload, request=request)


def repository_payload() -> dict[str, Any]:
    return {
        "name": "project",
        "owner": {"login": "example"},
        "description": "A test project",
        "language": "Python",
        "stargazers_count": 12,
        "forks_count": 3,
        "default_branch": "main",
    }


def service_for(handler: Any) -> GitHubService:
    return GitHubService(transport=httpx.MockTransport(handler))


def run(awaitable: Any) -> Any:
    return asyncio.run(awaitable)


def test_parse_github_repository_url_accepts_https_and_git_suffix() -> None:
    result = parse_github_repository_url("https://www.github.com/Example/Project.git/")
    assert (result.owner, result.repo) == ("Example", "Project")


@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/example/project",
        "https://evil.example/example/project",
        "https://github.com/example/project/tree/main",
        "https://user@github.com/example/project",
        "https://github.com/example/project?tab=readme",
        "https://github.com/example/%2e%2e",
    ],
)
def test_parse_github_repository_url_rejects_non_repository_urls(url: str) -> None:
    with pytest.raises(InvalidGitHubURL):
        parse_github_repository_url(url)


@pytest.mark.parametrize("path", ["../secret", "/etc/passwd", "src\\main.py", "src//main.py"])
def test_validate_repository_path_rejects_unsafe_paths(path: str) -> None:
    with pytest.raises(UnsupportedRepositoryFile):
        validate_repository_path(path)


def test_get_repository_info_maps_github_metadata() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/repos/example/project"
        assert request.headers["Accept"] == "application/vnd.github+json"
        return response_for(request, repository_payload())

    result = run(service_for(handler).get_repository_info(REPOSITORY_URL))
    assert result.model_dump() == {
        "name": "project",
        "owner": "example",
        "description": "A test project",
        "primary_language": "Python",
        "stars": 12,
        "forks": 3,
        "default_branch": "main",
    }


def test_private_or_missing_repository_is_reported() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return response_for(request, {"message": "Not Found"}, 404)

    with pytest.raises(RepositoryNotFound, match="not found or is private"):
        run(service_for(handler).get_repository_info(REPOSITORY_URL))


def test_github_rate_limit_is_reported() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            json={"message": "API rate limit exceeded"},
            headers={"X-RateLimit-Remaining": "0"},
            request=request,
        )

    with pytest.raises(GitHubRateLimitExceeded, match="rate limit"):
        run(service_for(handler).get_repository_info(REPOSITORY_URL))


def test_github_transient_server_error_is_retried() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return response_for(request, {"message": "Temporary failure"}, 503)
        return response_for(request, repository_payload())

    result = run(service_for(handler).get_repository_info(REPOSITORY_URL))
    assert result.name == "project"
    assert attempts == 2


def test_repository_structure_filters_generated_files() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/example/project":
            return response_for(request, repository_payload())
        return response_for(
            request,
            {
                "truncated": False,
                "tree": [
                    {"path": "app", "type": "tree"},
                    {"path": "app/main.py", "type": "blob"},
                    {"path": "node_modules/pkg/index.js", "type": "blob"},
                    {"path": "package-lock.json", "type": "blob"},
                ],
            },
        )

    result = run(service_for(handler).get_repository_structure(REPOSITORY_URL))
    assert result["structure"] == "app/\n  main.py"
    assert result["entry_count"] == 2
    assert result["truncated"] is False


def test_repository_structure_caps_tree_context_size() -> None:
    entries = [
        {"path": f"src/{'x' * 120}_{index}.py", "type": "blob"}
        for index in range(100)
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/example/project":
            return response_for(request, repository_payload())
        return response_for(request, {"truncated": False, "tree": entries})

    result = run(service_for(handler).get_repository_structure(REPOSITORY_URL))
    assert result["truncated"] is True
    assert len(result["structure"]) <= MAX_TREE_CHARS + 64


def make_file_handler(content: bytes, *, size: int | None = None):
    encoded = base64.b64encode(content).decode()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/example/project":
            return response_for(request, repository_payload())
        if request.url.path.endswith("/git/trees/main"):
            return response_for(
                request,
                {
                    "truncated": False,
                    "tree": [
                        {
                            "path": "README.md",
                            "type": "blob",
                            "mode": "100644",
                            "sha": FILE_SHA,
                            "size": len(content) if size is None else size,
                        }
                    ],
                },
            )
        return response_for(
            request,
            {"encoding": "base64", "content": encoded, "size": len(content)},
        )

    return handler


def make_files_handler(files: dict[str, bytes]):
    sha_by_path = {
        path: hashlib.sha1(content).hexdigest()
        for path, content in files.items()
    }
    entry_by_sha = {sha: files[path] for path, sha in sha_by_path.items()}
    tree = [
        {
            "path": path,
            "type": "blob",
            "mode": "100644",
            "sha": sha_by_path[path],
            "size": len(content),
        }
        for path, content in files.items()
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/example/project":
            return response_for(request, repository_payload())
        if request.url.path.endswith("/git/trees/main"):
            return response_for(request, {"truncated": False, "tree": tree})
        sha = request.url.path.rsplit("/", 1)[-1]
        content = entry_by_sha[sha]
        return response_for(
            request,
            {
                "encoding": "base64",
                "content": base64.b64encode(content).decode(),
                "size": len(content),
            },
        )

    return handler


def test_search_repository_returns_bounded_matching_lines() -> None:
    files = {
        "README.md": b"Project overview\n",
        "src/agent.py": b"class RepositoryAgent:\n    pass\n",
    }
    result = run(service_for(make_files_handler(files)).search_repository(REPOSITORY_URL, "RepositoryAgent"))
    assert result["query"] == "RepositoryAgent"
    assert result["files_scanned"] == 2
    assert result["matches"] == [
        {"path": "src/agent.py", "line": 1, "snippet": "class RepositoryAgent:"}
    ]


def test_search_repository_rejects_empty_query() -> None:
    with pytest.raises(InvalidRepositoryQuery):
        run(service_for(make_files_handler({})).search_repository(REPOSITORY_URL, "  "))


def test_analyze_dependencies_supports_common_manifest_formats() -> None:
    files = {
        "requirements.txt": b"fastapi>=0.1\nhttpx==0.2\n",
        "pyproject.toml": b"[project]\ndependencies = ['strands-agents>=1.65']\n",
        "package.json": json.dumps(
            {"dependencies": {"next": "^16.0.0"}, "devDependencies": {"typescript": "^5.0.0"}}
        ).encode(),
        "go.mod": b"module example.com/project\n\nrequire (\n example.com/lib v1.2.3\n)\n",
    }
    result = run(service_for(make_files_handler(files)).analyze_dependencies(REPOSITORY_URL))
    manifests = {manifest["path"]: manifest for manifest in result["manifests"]}
    assert result["truncated"] is False
    assert {item["name"] for item in manifests["requirements.txt"]["dependencies"]} == {"fastapi", "httpx"}
    assert manifests["pyproject.toml"]["dependencies"][0]["name"] == "strands-agents"
    assert {item["name"] for item in manifests["package.json"]["dependencies"]} == {"next", "typescript"}
    assert manifests["go.mod"]["dependencies"][0]["name"] == "example.com/lib"


def test_read_repository_file_decodes_utf8_content() -> None:
    handler = make_file_handler("hello\n".encode())
    result = run(service_for(handler).read_repository_file(REPOSITORY_URL, "README.md"))
    assert result == {
        "repository": "example/project",
        "path": "README.md",
        "size_bytes": 6,
        "content_truncated": False,
        "content": "hello\n",
    }


def test_read_repository_file_rejects_missing_files() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/example/project":
            return response_for(request, repository_payload())
        return response_for(request, {"truncated": False, "tree": []})

    with pytest.raises(RepositoryFileNotFound):
        run(service_for(handler).read_repository_file(REPOSITORY_URL, "missing.py"))


def test_read_repository_file_rejects_large_files_before_fetching_blob() -> None:
    content = b"x"
    handler = make_file_handler(content, size=64 * 1024 + 1)
    with pytest.raises(RepositoryFileTooLarge):
        run(service_for(handler).read_repository_file(REPOSITORY_URL, "README.md"))


def test_read_repository_file_caps_model_context_excerpt() -> None:
    handler = make_file_handler(b"x" * 13_000)
    result = run(service_for(handler).read_repository_file(REPOSITORY_URL, "README.md"))
    assert result["content_truncated"] is True
    assert result["size_bytes"] == 13_000
    assert result["content"].endswith("[File excerpt truncated to fit the model context.]")


def test_read_repository_file_rejects_binary_content() -> None:
    handler = make_file_handler(b"\x00\x01")
    with pytest.raises(UnsupportedRepositoryFile, match="Binary"):
        run(service_for(handler).read_repository_file(REPOSITORY_URL, "README.md"))


def test_read_repository_file_withholds_detected_secrets() -> None:
    handler = make_file_handler(b"API_KEY=super-secret-value-123")
    with pytest.raises(UnsupportedRepositoryFile, match="may contain a secret"):
        run(service_for(handler).read_repository_file(REPOSITORY_URL, "README.md"))
