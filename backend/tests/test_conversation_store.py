from pathlib import Path

from app.services.conversation_store import Conversation, ConversationStore


def test_conversation_store_persists_repository_scoped_message_history(tmp_path: Path) -> None:
    store = ConversationStore(tmp_path / "data" / "assistant.sqlite3")
    conversation = Conversation(
        conversation_id="session_12345678901234567890",
        repository_url="https://github.com/example/project",
        messages=[
            {"role": "user", "content": [{"text": "Explain this project."}]},
            {"role": "assistant", "content": [{"text": "It is a test."}]},
        ],
    )

    import asyncio

    async def exercise_store() -> None:
        await store.initialize()
        await store.save(conversation)
        loaded = await store.load(conversation.conversation_id)
        assert loaded == conversation
        assert await store.load("missing_session") is None
        assert await store.delete(conversation.conversation_id) is True
        assert await store.load(conversation.conversation_id) is None
        assert await store.delete(conversation.conversation_id) is False

    asyncio.run(exercise_store())
