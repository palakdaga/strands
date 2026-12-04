import asyncio

from strands import Agent
from strands.models.openai import OpenAIModel

from app.agents.prompts import SYSTEM_PROMPT
from app.config import get_settings
from app.tools.analysis_tools import analyze_dependencies, explain_file, search_repository
from app.tools.github_tools import (
    get_repository_info,
    get_repository_structure,
    read_repository_file,
)


class AgentConfigurationError(Exception):
    pass


def build_repository_agent(messages: list[dict] | None = None) -> Agent:
    settings = get_settings()
    api_key = settings.openrouter_api_key.get_secret_value()
    if not api_key or not settings.openrouter_model:
        raise AgentConfigurationError(
            "Set OPENROUTER_API_KEY and OPENROUTER_MODEL before starting a chat."
        )
    model = OpenAIModel(
        client_args={
            "api_key": api_key,
            "base_url": settings.openrouter_base_url,
            "timeout": settings.openrouter_timeout_seconds,
            "max_retries": 2,
        },
        model_id=settings.openrouter_model,
        params={
            "max_tokens": 4096,
            "temperature": 0.2,
            "extra_body": {"reasoning": {"exclude": True}},
        },
    )
    return Agent(
        model=model,
        tools=[
            get_repository_info,
            get_repository_structure,
            read_repository_file,
            search_repository,
            analyze_dependencies,
            explain_file,
        ],
        system_prompt=SYSTEM_PROMPT,
        messages=messages,
        name="github-repository-assistant",
    )


async def main() -> None:
    agent = build_repository_agent()
    response = await agent.invoke_async(
        "What does https://github.com/psf/requests do? Use its repository "
        "metadata and read README.md before answering. Keep the answer under "
        "120 words."
    )
    print(response)


if __name__ == "__main__":
    asyncio.run(main())
