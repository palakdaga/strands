from app.agents.repository_agent import build_repository_agent
from app.config import get_settings


def test_repository_agent_registers_three_github_tools(monkeypatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "local-test-key")
    monkeypatch.setenv("OPENROUTER_MODEL", "nvidia/nemotron-3.5-lightning:free")
    get_settings.cache_clear()

    try:
        agent = build_repository_agent()
        tools = agent.tool_registry.get_all_tools_config()
    finally:
        get_settings.cache_clear()

    assert set(tools) == {
        "get_repository_info",
        "get_repository_structure",
        "read_repository_file",
        "search_repository",
        "analyze_dependencies",
        "explain_file",
    }
