import asyncio
import base64
import binascii
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import PurePosixPath
from tomllib import TOMLDecodeError, loads as toml_loads
from typing import Any
from urllib.parse import quote, unquote, urlsplit

import httpx
from pydantic import ValidationError

from app.schemas.repository import RepositoryInfo


GITHUB_API_URL = "https://api.github.com"
GITHUB_API_VERSION = "2026-03-10"
REQUEST_TIMEOUT_SECONDS = 15.0
MAX_HTTP_RETRIES = 2
RETRY_BACKOFF_SECONDS = 0.1
_RETRYABLE_STATUS_CODES = {500, 502, 503, 504}
MAX_TREE_ENTRIES = 500
MAX_TREE_CHARS = 8_000
MAX_FILE_BYTES = 64 * 1024
MAX_FILE_CONTENT_CHARS = 12_000
MAX_SEARCH_FILES = 12
MAX_SEARCH_MATCHES = 40
MAX_SEARCH_QUERY_CHARS = 128
MAX_DEPENDENCIES = 250

_COMPONENT_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
_SHA_RE = re.compile(r"^[0-9a-fA-F]{40,64}$")
_IGNORED_DIRECTORIES = {
    ".git",
    ".next",
    ".terraform",
    ".venv",
    "__pycache__",
    "build",
    "coverage",
    "dist",
    "node_modules",
    "vendor",
    "venv",
}
_IGNORED_FILES = {
    "bun.lock",
    "cargo.lock",
    "go.sum",
    "package-lock.json",
    "pnpm-lock.yaml",
    "poetry.lock",
    "yarn.lock",
}
_PROTECTED_BASENAMES = {
    ".env",
    ".env.local",
    ".env.production",
    ".npmrc",
    ".pypirc",
    "credentials",
    "credentials.json",
    "id_ed25519",
    "id_rsa",
}
_PROTECTED_SUFFIXES = {".key", ".keystore", ".p12", ".pem", ".pfx"}
_TOKEN_PATTERNS = (
    re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
)
_SECRET_ASSIGNMENT_RE = re.compile(
    r"""^\s*(?:api[_-]?key|access[_-]?key|client[_-]?secret|password|secret|token)
    \s*[:=]\s*["']?([A-Za-z0-9/+=._-]{8,})""",
    re.IGNORECASE | re.MULTILINE | re.VERBOSE,
)
_PLACEHOLDER_PREFIXES = ("your_", "example", "change", "replace", "placeholder", "dummy", "xxx")
_SEARCHABLE_SUFFIXES = {
    ".cfg",
    ".cjs",
    ".css",
    ".go",
    ".html",
    ".ini",
    ".java",
    ".js",
    ".jsx",
    ".json",
    ".kt",
    ".md",
    ".mod",
    ".php",
    ".py",
    ".rb",
    ".rs",
    ".sh",
    ".sql",
    ".toml",
    ".ts",
    ".tsx",
    ".txt",
    ".yaml",
    ".yml",
}


@dataclass(frozen=True)
class RepositoryCoordinates:
    owner: str
    repo: str


class GitHubServiceError(Exception):
    """A safe, user-facing GitHub integration error."""


class InvalidGitHubURL(GitHubServiceError):
    pass


class InvalidRepositoryQuery(GitHubServiceError):
    pass


class RepositoryNotFound(GitHubServiceError):
    pass


class RepositoryFileNotFound(GitHubServiceError):
    pass


class RepositoryFileTooLarge(GitHubServiceError):
    pass


class UnsupportedRepositoryFile(GitHubServiceError):
    pass


class GitHubRateLimitExceeded(GitHubServiceError):
    pass


class GitHubAPIError(GitHubServiceError):
    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def parse_github_repository_url(repository_url: str) -> RepositoryCoordinates:
    if not isinstance(repository_url, str) or len(repository_url) > 2048:
        raise InvalidGitHubURL("Enter a valid HTTPS GitHub repository URL.")

    try:
        parsed = urlsplit(repository_url.strip())
        host = parsed.hostname.lower() if parsed.hostname else None
        port = parsed.port
        path_parts = [unquote(part) for part in parsed.path.strip("/").split("/")]
    except ValueError as exc:
        raise InvalidGitHubURL("Enter a valid HTTPS GitHub repository URL.") from exc

    if (
        parsed.scheme != "https"
        or host not in {"github.com", "www.github.com"}
        or parsed.username
        or parsed.password
        or port is not None
        or parsed.query
        or parsed.fragment
    ):
        raise InvalidGitHubURL("Enter a public repository URL such as https://github.com/owner/repository.")

    if len(path_parts) == 2 and path_parts[1].endswith(".git"):
        path_parts[1] = path_parts[1][:-4]

    if (
        len(path_parts) != 2
        or any(not _COMPONENT_RE.fullmatch(part) or part in {".", ".."} for part in path_parts)
    ):
        raise InvalidGitHubURL("URL must point directly to a repository: https://github.com/owner/repository.")

    return RepositoryCoordinates(owner=path_parts[0], repo=path_parts[1])


def validate_repository_path(file_path: str) -> str:
    if (
        not isinstance(file_path, str)
        or not file_path
        or len(file_path) > 1024
        or file_path.startswith("/")
        or "\\" in file_path
        or any(part in {"", ".", ".."} for part in file_path.split("/"))
    ):
        raise UnsupportedRepositoryFile("File path must be a relative path from the repository tree.")

    normalized = str(PurePosixPath(file_path))
    if normalized != file_path:
        raise UnsupportedRepositoryFile("File path is not a normalized repository path.")
    return normalized


def _is_ignored_path(path: str) -> bool:
    parts = path.split("/")
    basename = parts[-1].lower()
    return (
        any(part.lower() in _IGNORED_DIRECTORIES for part in parts)
        or basename in _IGNORED_FILES
        or basename.startswith(".env.")
        or basename.endswith(".min.js")
    )


def _is_protected_path(path: str) -> bool:
    basename = PurePosixPath(path).name.lower()
    return (
        basename in _PROTECTED_BASENAMES
        or basename.startswith(".env.")
        or PurePosixPath(basename).suffix in _PROTECTED_SUFFIXES
        or any(part.lower() in {"credentials", "private", "secrets"} for part in path.split("/"))
    )


def _contains_secret(content: str) -> bool:
    if any(pattern.search(content) for pattern in _TOKEN_PATTERNS):
        return True
    for match in _SECRET_ASSIGNMENT_RE.finditer(content):
        value = match.group(1).lower()
        if not value.startswith(_PLACEHOLDER_PREFIXES):
            return True
    return False


def _pep_requirement(requirement: str, group: str) -> dict[str, str]:
    match = re.match(r"^\s*([A-Za-z0-9][A-Za-z0-9_.-]*(?:\[[^\]]+\])?)\s*(.*)$", requirement)
    if not match:
        return {"name": requirement, "constraint": "", "group": group}
    return {"name": match.group(1), "constraint": match.group(2).strip(), "group": group}


def _manifest_dependencies(path: str, content: str) -> tuple[list[dict[str, str]], str | None]:
    basename = PurePosixPath(path).name.lower()
    dependencies: list[dict[str, str]] = []

    if basename == "package.json":
        try:
            data = json.loads(content)
        except json.JSONDecodeError:
            return [], "Invalid JSON manifest."
        if not isinstance(data, dict):
            return [], "Invalid JSON manifest."
        groups = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")
        for group in groups:
            values = data.get(group, {})
            if isinstance(values, dict):
                dependencies.extend(
                    {"name": name, "constraint": str(version), "group": group}
                    for name, version in values.items()
                )
        return dependencies, None

    if basename == "pyproject.toml":
        try:
            data = toml_loads(content)
        except TOMLDecodeError:
            return [], "Invalid TOML manifest."

        project = data.get("project", {})
        if isinstance(project, dict):
            for requirement in project.get("dependencies", []):
                if isinstance(requirement, str):
                    dependencies.append(_pep_requirement(requirement, "project"))
            optional = project.get("optional-dependencies", {})
            if isinstance(optional, dict):
                for group, requirements in optional.items():
                    if isinstance(requirements, list):
                        dependencies.extend(
                            _pep_requirement(requirement, str(group))
                            for requirement in requirements
                            if isinstance(requirement, str)
                        )

        tool_section = data.get("tool", {})
        poetry = tool_section.get("poetry", {}) if isinstance(tool_section, dict) else {}
        if isinstance(poetry, dict):
            for group in ("dependencies", "dev-dependencies"):
                values = poetry.get(group, {})
                if isinstance(values, dict):
                    dependencies.extend(
                        {
                            "name": name,
                            "constraint": value if isinstance(value, str) else str(value.get("version", "")),
                            "group": f"poetry.{group}",
                        }
                        for name, value in values.items()
                        if name.lower() != "python" and isinstance(value, (str, dict))
                    )
        return dependencies, None

    if basename == "go.mod":
        in_require_block = False
        for raw_line in content.splitlines():
            line = raw_line.split("//", 1)[0].strip()
            if not line:
                continue
            if line == "require (":
                in_require_block = True
                continue
            if in_require_block and line == ")":
                in_require_block = False
                continue
            if line.startswith("require "):
                line = line[len("require ") :]
            elif not in_require_block:
                continue
            parts = line.split()
            if len(parts) >= 2:
                dependencies.append({"name": parts[0], "constraint": parts[1], "group": "require"})
        return dependencies, None

    if basename == "requirements.txt" or (
        basename.startswith("requirements-") and basename.endswith(".txt")
    ):
        for raw_line in content.splitlines():
            line = raw_line.split("#", 1)[0].strip()
            if not line or line.startswith(("-", "http://", "https://")):
                continue
            match = re.match(r"^([A-Za-z0-9][A-Za-z0-9_.-]*)(?:\[[^\]]+\])?\s*(.*)$", line)
            if match:
                dependencies.append(
                    {"name": match.group(1), "constraint": match.group(2).strip(), "group": "requirements"}
                )
        return dependencies, None

    return [], "Unsupported dependency manifest."


class GitHubService:
    def __init__(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_seconds: float = REQUEST_TIMEOUT_SECONDS,
    ) -> None:
        self._transport = transport
        self._timeout_seconds = timeout_seconds

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=GITHUB_API_URL,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": "github-repository-assistant",
                "X-GitHub-Api-Version": GITHUB_API_VERSION,
            },
            timeout=self._timeout_seconds,
            transport=self._transport,
        )

    async def _get_json(self, client: httpx.AsyncClient, path: str) -> dict[str, Any]:
        response: httpx.Response | None = None
        for attempt in range(MAX_HTTP_RETRIES + 1):
            try:
                response = await client.get(path)
            except httpx.TimeoutException as exc:
                if attempt < MAX_HTTP_RETRIES:
                    await asyncio.sleep(RETRY_BACKOFF_SECONDS * (2**attempt))
                    continue
                raise GitHubAPIError("GitHub did not respond before the request timed out.") from exc
            except httpx.RequestError as exc:
                if attempt < MAX_HTTP_RETRIES:
                    await asyncio.sleep(RETRY_BACKOFF_SECONDS * (2**attempt))
                    continue
                raise GitHubAPIError("Could not connect to GitHub. Try again later.") from exc

            if response.status_code in _RETRYABLE_STATUS_CODES and attempt < MAX_HTTP_RETRIES:
                await asyncio.sleep(RETRY_BACKOFF_SECONDS * (2**attempt))
                continue
            break

        if response is None:
            raise GitHubAPIError("Could not connect to GitHub. Try again later.")

        if response.status_code == 404:
            raise GitHubAPIError("GitHub resource was not found.", status_code=404)
        if response.status_code in {403, 429}:
            message = response.text.lower()
            remaining = response.headers.get("X-RateLimit-Remaining")
            if response.status_code == 429 or remaining == "0" or "rate limit" in message:
                reset = response.headers.get("X-RateLimit-Reset")
                retry_message = ""
                if reset and reset.isdigit():
                    reset_at = datetime.fromtimestamp(int(reset), tz=timezone.utc)
                    retry_message = f" Try again after {reset_at.isoformat()}."
                raise GitHubRateLimitExceeded(f"GitHub API rate limit reached.{retry_message}")
            raise GitHubAPIError("GitHub denied this request.")
        if response.is_error:
            raise GitHubAPIError(f"GitHub API request failed with status {response.status_code}.")

        try:
            data = response.json()
        except json.JSONDecodeError as exc:
            raise GitHubAPIError("GitHub returned an invalid response.") from exc
        if not isinstance(data, dict):
            raise GitHubAPIError("GitHub returned an unexpected response shape.")
        return data

    async def _get_repository_payload(
        self, client: httpx.AsyncClient, coordinates: RepositoryCoordinates
    ) -> dict[str, Any]:
        try:
            return await self._get_json(client, f"/repos/{coordinates.owner}/{coordinates.repo}")
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                raise RepositoryNotFound(
                    "Repository was not found or is private. Only public repositories are supported."
                ) from exc
            raise

    async def _get_tree_payload(
        self,
        client: httpx.AsyncClient,
        coordinates: RepositoryCoordinates,
        default_branch: str,
    ) -> dict[str, Any]:
        encoded_branch = quote(default_branch, safe="")
        return await self._get_json(
            client,
            f"/repos/{coordinates.owner}/{coordinates.repo}/git/trees/"
            f"{encoded_branch}?recursive=1",
        )

    async def _get_repository_tree(
        self, client: httpx.AsyncClient, coordinates: RepositoryCoordinates
    ) -> tuple[dict[str, Any], str, dict[str, Any]]:
        repository = await self._get_repository_payload(client, coordinates)
        default_branch = repository.get("default_branch")
        if not isinstance(default_branch, str) or not default_branch:
            raise GitHubAPIError("GitHub did not provide a default branch.")
        tree = await self._get_tree_payload(client, coordinates, default_branch)
        if not isinstance(tree.get("tree"), list):
            raise GitHubAPIError("GitHub returned an invalid repository tree.")
        return repository, default_branch, tree

    def _tree_entry(self, tree: dict[str, Any], file_path: str) -> dict[str, Any]:
        entries = tree["tree"]
        entry = next(
            (
                item
                for item in entries
                if isinstance(item, dict)
                and item.get("path") == file_path
                and item.get("type") == "blob"
            ),
            None,
        )
        if entry is None:
            if tree.get("truncated"):
                raise GitHubAPIError(
                    "GitHub truncated this large repository tree, so the requested file could not be verified."
                )
            raise RepositoryFileNotFound(f"File '{file_path}' was not found in the repository.")
        if entry.get("mode") == "120000":
            raise UnsupportedRepositoryFile("Symbolic links are not read by this tool.")
        return entry

    async def _read_text_blob(
        self,
        client: httpx.AsyncClient,
        coordinates: RepositoryCoordinates,
        file_path: str,
        entry: dict[str, Any],
    ) -> dict[str, Any]:
        size = entry.get("size")
        sha = entry.get("sha")
        if not isinstance(size, int) or size < 0:
            raise GitHubAPIError("GitHub returned invalid file metadata.")
        if size > MAX_FILE_BYTES:
            raise RepositoryFileTooLarge(f"File exceeds the {MAX_FILE_BYTES // 1024} KiB read limit.")
        if not isinstance(sha, str) or not _SHA_RE.fullmatch(sha):
            raise GitHubAPIError("GitHub returned an invalid file identifier.")

        blob = await self._get_json(client, f"/repos/{coordinates.owner}/{coordinates.repo}/git/blobs/{sha}")
        if blob.get("encoding") != "base64" or not isinstance(blob.get("content"), str):
            raise UnsupportedRepositoryFile("GitHub did not return this file as text.")
        try:
            raw_content = base64.b64decode("".join(blob["content"].split()), validate=True)
            content = raw_content.decode("utf-8")
        except (binascii.Error, UnicodeDecodeError) as exc:
            raise UnsupportedRepositoryFile("Binary or non-UTF-8 files cannot be read.") from exc

        if len(raw_content) > MAX_FILE_BYTES or "\x00" in content:
            raise UnsupportedRepositoryFile("Binary or oversized files cannot be read.")
        if _contains_secret(content):
            raise UnsupportedRepositoryFile("File contents were withheld because they may contain a secret.")

        content_truncated = len(content) > MAX_FILE_CONTENT_CHARS
        if content_truncated:
            content = content[:MAX_FILE_CONTENT_CHARS] + "\n[File excerpt truncated to fit the model context.]"

        return {
            "path": file_path,
            "size_bytes": len(raw_content),
            "content_truncated": content_truncated,
            "content": content,
        }

    async def get_repository_info(self, repository_url: str) -> RepositoryInfo:
        coordinates = parse_github_repository_url(repository_url)
        async with self._client() as client:
            data = await self._get_repository_payload(client, coordinates)

        try:
            return RepositoryInfo(
                name=data["name"],
                owner=data["owner"]["login"],
                description=data.get("description"),
                primary_language=data.get("language"),
                stars=data["stargazers_count"],
                forks=data["forks_count"],
                default_branch=data["default_branch"],
            )
        except (KeyError, TypeError, ValidationError) as exc:
            raise GitHubAPIError("GitHub returned incomplete repository metadata.") from exc

    async def get_repository_structure(self, repository_url: str) -> dict[str, Any]:
        coordinates = parse_github_repository_url(repository_url)
        async with self._client() as client:
            _, default_branch, tree = await self._get_repository_tree(client, coordinates)

        raw_entries = tree["tree"]
        entries = [
            item
            for item in raw_entries
            if isinstance(item, dict)
            and isinstance(item.get("path"), str)
            and isinstance(item.get("type"), str)
            and not _is_ignored_path(item["path"])
        ]
        entries.sort(key=lambda item: (item["path"].lower(), item["type"]))
        truncated = bool(tree.get("truncated")) or len(entries) > MAX_TREE_ENTRIES
        entries = entries[:MAX_TREE_ENTRIES]

        lines = [
            "  " * item["path"].count("/")
            + PurePosixPath(item["path"]).name
            + ("/" if item["type"] == "tree" else "")
            for item in entries
        ]
        if truncated:
            lines.append("... tree output truncated; request a narrower directory in a later version")

        structure = "\n".join(lines)
        if len(structure) > MAX_TREE_CHARS:
            structure = structure[:MAX_TREE_CHARS].rsplit("\n", 1)[0]
            structure += "\n... tree output truncated to fit the context limit"
            truncated = True

        return {
            "repository": f"{coordinates.owner}/{coordinates.repo}",
            "default_branch": default_branch,
            "entry_count": len(entries),
            "truncated": truncated,
            "structure": structure,
        }

    async def read_repository_file(self, repository_url: str, file_path: str) -> dict[str, Any]:
        coordinates = parse_github_repository_url(repository_url)
        normalized_path = validate_repository_path(file_path)
        if _is_protected_path(normalized_path) or _is_ignored_path(normalized_path):
            raise UnsupportedRepositoryFile("This file is excluded from repository reading.")

        async with self._client() as client:
            _, _, tree = await self._get_repository_tree(client, coordinates)
            entry = self._tree_entry(tree, normalized_path)
            file_result = await self._read_text_blob(client, coordinates, normalized_path, entry)

        return {
            "repository": f"{coordinates.owner}/{coordinates.repo}",
            **file_result,
        }

    async def search_repository(self, repository_url: str, query: str) -> dict[str, Any]:
        if not isinstance(query, str) or not query.strip() or len(query) > MAX_SEARCH_QUERY_CHARS:
            raise InvalidRepositoryQuery(f"Search query must contain 1 to {MAX_SEARCH_QUERY_CHARS} characters.")
        normalized_query = query.strip()
        coordinates = parse_github_repository_url(repository_url)

        async with self._client() as client:
            _, _, tree = await self._get_repository_tree(client, coordinates)
            candidates = [
                item
                for item in tree["tree"]
                if isinstance(item, dict)
                and item.get("type") == "blob"
                and isinstance(item.get("path"), str)
                and isinstance(item.get("size"), int)
                and item["size"] <= MAX_FILE_BYTES
                and not _is_ignored_path(item["path"])
                and not _is_protected_path(item["path"])
                and (
                    PurePosixPath(item["path"]).suffix.lower() in _SEARCHABLE_SUFFIXES
                    or PurePosixPath(item["path"]).name.lower()
                    in {"dockerfile", "makefile", "go.mod"}
                )
            ]
            query_lower = normalized_query.casefold()
            candidates.sort(
                key=lambda item: (
                    query_lower not in item["path"].casefold(),
                    item["path"].count("/"),
                    item["path"].casefold(),
                )
            )
            was_limited = len(candidates) > MAX_SEARCH_FILES or bool(tree.get("truncated"))
            candidates = candidates[:MAX_SEARCH_FILES]

            matches = []
            scanned_files = 0
            for entry in candidates:
                scanned_files += 1
                try:
                    file_result = await self._read_text_blob(
                        client, coordinates, entry["path"], entry
                    )
                except (RepositoryFileTooLarge, UnsupportedRepositoryFile):
                    continue
                was_limited = was_limited or file_result["content_truncated"]
                for line_number, line in enumerate(file_result["content"].splitlines(), start=1):
                    if query_lower in line.casefold():
                        matches.append(
                            {
                                "path": entry["path"],
                                "line": line_number,
                                "snippet": line.strip()[:240],
                            }
                        )
                        if len(matches) >= MAX_SEARCH_MATCHES:
                            was_limited = True
                            break
                if len(matches) >= MAX_SEARCH_MATCHES:
                    break

        return {
            "repository": f"{coordinates.owner}/{coordinates.repo}",
            "query": normalized_query,
            "files_scanned": scanned_files,
            "truncated": was_limited,
            "matches": matches,
        }

    async def analyze_dependencies(self, repository_url: str) -> dict[str, Any]:
        coordinates = parse_github_repository_url(repository_url)
        manifest_names = {"package.json", "pyproject.toml", "go.mod"}

        async with self._client() as client:
            _, _, tree = await self._get_repository_tree(client, coordinates)
            manifests = [
                item
                for item in tree["tree"]
                if isinstance(item, dict)
                and item.get("type") == "blob"
                and isinstance(item.get("path"), str)
                and (
                    PurePosixPath(item["path"]).name.lower() in manifest_names
                    or (
                        PurePosixPath(item["path"]).name.lower().startswith("requirements")
                        and PurePosixPath(item["path"]).suffix.lower() == ".txt"
                    )
                )
                and not _is_protected_path(item["path"])
                and not _is_ignored_path(item["path"])
            ]
            manifests.sort(key=lambda item: (item["path"].count("/"), item["path"].casefold()))
            was_limited = len(manifests) > 20 or bool(tree.get("truncated"))
            manifests = manifests[:20]

            results = []
            dependency_count = 0
            dependency_limit_reached = False
            for entry in manifests:
                try:
                    file_result = await self._read_text_blob(client, coordinates, entry["path"], entry)
                except (RepositoryFileTooLarge, UnsupportedRepositoryFile) as exc:
                    results.append({"path": entry["path"], "error": str(exc), "dependencies": []})
                    continue

                dependencies, error = _manifest_dependencies(entry["path"], file_result["content"])
                remaining = max(0, MAX_DEPENDENCIES - dependency_count)
                if len(dependencies) > remaining:
                    dependencies = dependencies[:remaining]
                    dependency_limit_reached = True
                dependency_count += len(dependencies)
                results.append(
                    {
                        "path": entry["path"],
                        "dependencies": dependencies,
                        **({"error": error} if error else {}),
                    }
                )

            was_limited = was_limited or dependency_limit_reached
            return {
                "repository": f"{coordinates.owner}/{coordinates.repo}",
                "manifests": results,
                "truncated": was_limited,
            }
