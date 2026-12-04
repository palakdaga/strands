import asyncio
import logging
import secrets
from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response
from openai import APIConnectionError, APIError, APIStatusError, APITimeoutError, RateLimitError
from strands.types.exceptions import (
    ContextWindowOverflowException,
    MaxTokensReachedException,
    ModelThrottledException,
)

from app.agents.repository_agent import AgentConfigurationError
from app.api.dependencies import get_agent_factory, get_conversation_store
from app.schemas.api import ChatRequest, ChatResponse
from app.services.conversation_store import Conversation, ConversationStore, ConversationStoreError


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/chat", tags=["chat"])
MAX_HISTORY_MESSAGES = 60


def _trim_history(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if len(messages) <= MAX_HISTORY_MESSAGES:
        return messages

    start = len(messages) - MAX_HISTORY_MESSAGES
    for index in range(start, len(messages)):
        message = messages[index]
        content = message.get("content")
        if (
            message.get("role") == "user"
            and isinstance(content, list)
            and any(isinstance(block, dict) and "text" in block for block in content)
        ):
            return messages[index:]
    return []


def _used_tools(messages: list[dict[str, Any]]) -> list[str]:
    tool_names: list[str] = []
    for message in messages:
        content = message.get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict):
                continue
            tool_use = block.get("toolUse")
            if isinstance(tool_use, dict):
                name = tool_use.get("name")
                if isinstance(name, str) and name not in tool_names:
                    tool_names.append(name)
    return tool_names


def _log_openrouter_error(error: APIError) -> None:
    logger.warning(
        "OpenRouter API request failed "
        "(exception=%s, status=%s, code=%s, provider_type=%s, message=%r)",
        type(error).__name__,
        getattr(error, "status_code", None),
        getattr(error, "code", None),
        getattr(error, "type", None),
        error.message[:500],
    )


@router.post("", response_model=ChatResponse)
async def chat(
    payload: ChatRequest,
    request: Request,
    store: ConversationStore = Depends(get_conversation_store),
    agent_factory: Callable[..., Any] = Depends(get_agent_factory),
) -> ChatResponse:
    conversation_id = payload.conversation_id or secrets.token_urlsafe(24)
    locks: dict[str, asyncio.Lock] = request.app.state.session_locks
    lock = locks.setdefault(conversation_id, asyncio.Lock())

    async with lock:
        try:
            conversation = await store.load(conversation_id) if payload.conversation_id else None
        except ConversationStoreError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        if payload.conversation_id and conversation is None:
            raise HTTPException(status_code=404, detail="Conversation was not found.")
        if conversation and conversation.repository_url != payload.repository_url:
            raise HTTPException(
                status_code=409,
                detail="A conversation cannot be used with a different repository.",
            )

        previous_messages = _trim_history(conversation.messages) if conversation else []
        try:
            agent = agent_factory(messages=previous_messages)
        except AgentConfigurationError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        initial_message_count = len(agent.messages)
        prompt = (
            f"Repository URL: {payload.repository_url}\n"
            f"User question: {payload.message}"
        )
        try:
            result = await agent.invoke_async(prompt)
        except (MaxTokensReachedException, ContextWindowOverflowException) as exc:
            raise HTTPException(
                status_code=413,
                detail="Conversation context is too large. Start a new conversation and ask a shorter question.",
            ) from exc
        except (ModelThrottledException, RateLimitError) as exc:
            logger.warning("OpenRouter rate limit reached (%s).", type(exc).__name__)
            raise HTTPException(
                status_code=429,
                detail="The configured OpenRouter model is rate-limited or its free quota is exhausted.",
                headers={"Retry-After": "30"},
            ) from exc
        except APITimeoutError as exc:
            logger.warning("OpenRouter request timed out.")
            raise HTTPException(status_code=504, detail="The model request timed out.") from exc
        except APIConnectionError as exc:
            logger.warning("OpenRouter connection failed (%s).", type(exc).__name__)
            raise HTTPException(status_code=503, detail="Could not connect to the configured model provider.") from exc
        except APIStatusError as exc:
            _log_openrouter_error(exc)
            status_code = 429 if exc.status_code == 429 else 503 if exc.status_code >= 500 else 502
            raise HTTPException(
                status_code=status_code,
                detail="The model provider could not complete this request.",
            ) from exc
        except APIError as exc:
            _log_openrouter_error(exc)
            raise HTTPException(status_code=502, detail="The model provider could not complete this request.") from exc

        answer = str(result).strip()
        if not answer:
            raise HTTPException(status_code=502, detail="The model returned an empty response.")

        messages = list(agent.messages)
        tools_used = _used_tools(messages[initial_message_count:])
        try:
            await store.save(
                Conversation(
                    conversation_id=conversation_id,
                    repository_url=payload.repository_url,
                    messages=messages,
                )
            )
        except ConversationStoreError as exc:
            logger.error("Could not save conversation (%s).", type(exc).__name__)
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        return ChatResponse(
            conversation_id=conversation_id,
            answer=answer,
            tools_used=tools_used,
        )


@router.delete("/{conversation_id}", status_code=204)
async def delete_chat(
    conversation_id: Annotated[
        str,
        Path(min_length=20, max_length=64, pattern=r"^[A-Za-z0-9_-]+$"),
    ],
    request: Request,
    store: ConversationStore = Depends(get_conversation_store),
) -> Response:
    lock: asyncio.Lock = request.app.state.session_locks.setdefault(
        conversation_id,
        asyncio.Lock(),
    )
    async with lock:
        try:
            await store.delete(conversation_id)
        except ConversationStoreError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
    return Response(status_code=204)
