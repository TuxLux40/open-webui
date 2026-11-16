"""
title: Honcho Memory
author: open-webui community
version: 0.1.0
required_open_webui_version: 0.5.0
requirements: honcho-ai
license: MIT
description: >
    Gives Open WebUI "Claude-web style" long-term memory backed by Honcho
    (https://honcho.dev). On every turn it (1) pulls what Honcho has learned
    about the user and injects it as system context (automatic recall) and
    (2) pushes the new user/assistant turn to Honcho, whose background Deriver
    decides what is worth remembering (automatic storage). Runs alongside
    Open WebUI's built-in memory without touching it.

    Install: paste into Admin Settings > Functions, set the Valves (at minimum
    `honcho_api_key`), then enable it as a Global filter so it applies to all
    models. Memory is keyed per Open WebUI user, so it persists across chats.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Optional

from pydantic import BaseModel, Field

log = logging.getLogger(__name__)

# The honcho-ai SDK is installed by Open WebUI from the `requirements:` header
# above. Guard the import so a missing/broken install disables the filter
# cleanly instead of crashing module load.
try:
    from honcho import Honcho  # type: ignore

    _HONCHO_IMPORT_ERROR: Optional[str] = None
except Exception as e:  # pragma: no cover - depends on runtime install
    Honcho = None  # type: ignore
    _HONCHO_IMPORT_ERROR = str(e)


def _extract_text(content) -> str:
    """Open WebUI message content may be a plain string or a list of parts
    (multimodal). Return the concatenated text, ignoring non-text parts."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text":
                parts.append(part.get("text", ""))
            elif isinstance(part, str):
                parts.append(part)
        return "\n".join(p for p in parts if p)
    return ""


def _last_message_text(messages: list, role: str) -> str:
    for message in reversed(messages or []):
        if message.get("role") == role:
            return _extract_text(message.get("content"))
    return ""


def _inject_system_context(messages: list, context: str) -> list:
    """Mirror Open WebUI's add_or_update_system_message(append=True): append to
    the existing system message if present, otherwise prepend a new one."""
    block = f"User Memory (from Honcho):\n{context.strip()}\n"
    for message in messages:
        if message.get("role") == "system":
            existing = _extract_text(message.get("content"))
            message["content"] = (existing + "\n\n" + block) if existing else block
            return messages
    messages.insert(0, {"role": "system", "content": block})
    return messages


def _coerce_to_text(value) -> str:
    """Honcho recall calls can return a str, an object with a `.content`/`.text`
    attribute, or a dict. Normalize defensively to a string."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    for attr in ("content", "text", "message", "representation"):
        inner = getattr(value, attr, None)
        if isinstance(inner, str) and inner.strip():
            return inner
    if isinstance(value, dict):
        for key in ("content", "text", "message", "representation"):
            if isinstance(value.get(key), str):
                return value[key]
    return str(value)


class Filter:
    class Valves(BaseModel):
        priority: int = Field(
            default=0,
            description="Filter execution order (lower runs first).",
        )
        enabled: bool = Field(
            default=True,
            description="Master switch for the whole filter.",
        )
        honcho_api_key: str = Field(
            default="",
            description="Honcho API key. Required for the managed service.",
        )
        honcho_base_url: str = Field(
            default="https://api.honcho.dev",
            description="Honcho API base URL. Point at your own host when self-hosting.",
        )
        environment: str = Field(
            default="production",
            description='Honcho environment: "production" or "local" (used when base URL is the hosted default).',
        )
        workspace_id: str = Field(
            default="open-webui",
            description="Honcho workspace that isolates this deployment's memory.",
        )
        assistant_peer_id: str = Field(
            default="assistant",
            description="Peer id used for assistant messages so Honcho can model the user.",
        )
        inject_context: bool = Field(
            default=True,
            description="Pull memory from Honcho and inject it before the LLM (recall).",
        )
        push_messages: bool = Field(
            default=True,
            description="Push each turn to Honcho so it can learn (storage).",
        )
        recall_mode: str = Field(
            default="representation",
            description='How to recall: "representation" (fast) or "dialectic" (peer.chat, richer but slower).',
        )
        context_tokens: int = Field(
            default=1500,
            description="Approximate token budget for injected memory context.",
        )

    def __init__(self):
        self.valves = self.Valves()
        # Surfaces a per-chat on/off toggle in the Open WebUI message bar.
        self.toggle = True

    # --- helpers ---------------------------------------------------------

    def _ready(self) -> bool:
        if not self.valves.enabled:
            return False
        if Honcho is None:
            log.warning(f"Honcho SDK unavailable, filter disabled: {_HONCHO_IMPORT_ERROR}")
            return False
        if not self.valves.honcho_api_key:
            log.debug("Honcho filter: no api_key set, skipping.")
            return False
        return True

    def _client(self):
        return Honcho(
            workspace_id=self.valves.workspace_id,
            api_key=self.valves.honcho_api_key,
            base_url=self.valves.honcho_base_url,
            environment=self.valves.environment,
        )

    def _recall_sync(self, user_id: str, query: str) -> str:
        """Synchronous Honcho recall, run inside a worker thread."""
        client = self._client()
        peer = client.peer(user_id)
        if self.valves.recall_mode == "dialectic":
            prompt = (
                "Summarize what you know about this user that is relevant to their "
                f"current message: {query}" if query
                else "Summarize the most important things you know about this user."
            )
            return _coerce_to_text(peer.chat(prompt))
        # default: the peer's representation (returns a string of what Honcho
        # has derived about the user, optionally focused by the query). No fresh
        # dialectic LLM call, so it's faster than recall_mode="dialectic".
        rep = peer.representation(search_query=query or None)
        return _coerce_to_text(rep)

    def _push_sync(self, user_id: str, session_id: str, user_text: str, assistant_text: str):
        """Synchronous Honcho write, run fire-and-forget in a worker thread."""
        client = self._client()
        user_peer = client.peer(user_id)
        assistant_peer = client.peer(self.valves.assistant_peer_id)
        session = client.session(session_id)
        try:
            session.add_peers([user_peer, assistant_peer])
        except Exception as e:
            log.debug(f"Honcho add_peers (non-fatal): {e}")
        new_messages = []
        if user_text:
            new_messages.append(user_peer.message(user_text))
        if assistant_text:
            new_messages.append(assistant_peer.message(assistant_text))
        if new_messages:
            session.add_messages(new_messages)

    # --- Open WebUI hooks ------------------------------------------------

    async def inlet(
        self,
        body: dict,
        __user__: Optional[dict] = None,
        __metadata__: Optional[dict] = None,
        __request__=None,
    ) -> dict:
        """Pull memory from Honcho and inject it as system context before the LLM.

        Never raises: any failure logs and returns the body unchanged so chat
        keeps working even if Honcho is down (filter.py re-raises handler errors).
        """
        try:
            if not self._ready() or not self.valves.inject_context:
                return body
            user_id = (__user__ or {}).get("id")
            if not user_id:
                return body

            messages = body.get("messages", [])
            query = _last_message_text(messages, "user")

            context = await asyncio.to_thread(self._recall_sync, user_id, query)
            if context and context.strip():
                body["messages"] = _inject_system_context(messages, context)
        except Exception as e:
            log.exception(f"Honcho inlet error (ignored): {e}")
        return body

    async def outlet(
        self,
        body: dict,
        __user__: Optional[dict] = None,
        __metadata__: Optional[dict] = None,
    ) -> dict:
        """Push the latest turn to Honcho so the Deriver can learn from it.

        Fire-and-forget so it adds no latency to the response. Never raises.
        """
        try:
            if not self._ready() or not self.valves.push_messages:
                return body
            user_id = (__user__ or {}).get("id")
            session_id = (__metadata__ or {}).get("chat_id")
            # A session id (the chat) is needed to store messages; temporary
            # chats have none, so skip the write for them.
            if not user_id or not session_id:
                return body

            messages = body.get("messages", [])
            user_text = _last_message_text(messages, "user")
            assistant_text = _last_message_text(messages, "assistant")
            if not user_text and not assistant_text:
                return body

            asyncio.create_task(
                asyncio.to_thread(
                    self._push_sync, user_id, session_id, user_text, assistant_text
                )
            )
        except Exception as e:
            log.exception(f"Honcho outlet error (ignored): {e}")
        return body
