from pydantic import BaseModel


class RepositoryInfo(BaseModel):
    name: str
    owner: str
    description: str | None
    primary_language: str | None
    stars: int
    forks: int
    default_branch: str
