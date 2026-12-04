import asyncio
import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class ConversationStoreError(Exception):
    """A safe, user-facing conversation persistence error."""


@dataclass(frozen=True)
class Conversation:
    conversation_id: str
    repository_url: str
    messages: list[dict[str, Any]]


class ConversationStore:
    def __init__(self, database_path: Path) -> None:
        self._database_path = database_path

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self._database_path, timeout=5)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 5000")
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    async def initialize(self) -> None:
        await asyncio.to_thread(self._initialize)

    def _initialize(self) -> None:
        self._database_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS conversations (
                    conversation_id TEXT PRIMARY KEY,
                    repository_url TEXT NOT NULL,
                    messages_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            connection.commit()

    async def load(self, conversation_id: str) -> Conversation | None:
        return await asyncio.to_thread(self._load, conversation_id)

    def _load(self, conversation_id: str) -> Conversation | None:
        try:
            with closing(self._connect()) as connection:
                row = connection.execute(
                    """
                    SELECT conversation_id, repository_url, messages_json
                    FROM conversations
                    WHERE conversation_id = ?
                    """,
                    (conversation_id,),
                ).fetchone()
        except sqlite3.Error as exc:
            raise ConversationStoreError("Conversation storage is unavailable.") from exc
        if row is None:
            return None

        try:
            messages = json.loads(row["messages_json"])
        except json.JSONDecodeError as exc:
            raise ConversationStoreError("Stored conversation data is invalid.") from exc
        if not isinstance(messages, list) or any(not isinstance(item, dict) for item in messages):
            raise ConversationStoreError("Stored conversation data has an invalid shape.")
        return Conversation(
            conversation_id=row["conversation_id"],
            repository_url=row["repository_url"],
            messages=messages,
        )

    async def save(self, conversation: Conversation) -> None:
        await asyncio.to_thread(self._save, conversation)

    def _save(self, conversation: Conversation) -> None:
        try:
            messages_json = json.dumps(conversation.messages, ensure_ascii=True)
        except (TypeError, ValueError) as exc:
            raise ConversationStoreError("Conversation could not be saved.") from exc

        try:
            with closing(self._connect()) as connection:
                connection.execute(
                    """
                    INSERT INTO conversations (conversation_id, repository_url, messages_json)
                    VALUES (?, ?, ?)
                    ON CONFLICT(conversation_id) DO UPDATE SET
                        repository_url = excluded.repository_url,
                        messages_json = excluded.messages_json,
                        updated_at = CURRENT_TIMESTAMP
                    """,
                    (
                        conversation.conversation_id,
                        conversation.repository_url,
                        messages_json,
                    ),
                )
                connection.commit()
        except sqlite3.Error as exc:
            raise ConversationStoreError("Conversation could not be saved.") from exc

    async def delete(self, conversation_id: str) -> bool:
        return await asyncio.to_thread(self._delete, conversation_id)

    def _delete(self, conversation_id: str) -> bool:
        try:
            with closing(self._connect()) as connection:
                cursor = connection.execute(
                    "DELETE FROM conversations WHERE conversation_id = ?",
                    (conversation_id,),
                )
                connection.commit()
                return cursor.rowcount > 0
        except sqlite3.Error as exc:
            raise ConversationStoreError("Conversation could not be deleted.") from exc
