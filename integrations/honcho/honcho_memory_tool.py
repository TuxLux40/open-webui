"""
title: Honcho Memory Tools
author: open-webui community
version: 0.1.0
required_open_webui_version: 0.5.0
requirements: honcho-ai
license: MIT
description: >
    Explicit, model-callable memory backed by Honcho (https://honcho.dev).
    Exposes two tools the model can call when appropriate: `recall_memory`
    (look up what is known about the user) and `remember` (store a fact).
    Complements the Honcho Memory filter for "remember this" / "what do you
    know about me?" style requests, and works on models without the filter.

    Install: paste into Workspace > Tools, set the Valves (at minimum
    `honcho_api_key`), then enable the tool for the models/chats you want.
    Use the same Valve values as the Honcho Memory filter so both read and
    write the same workspace.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Optional

from pydantic import BaseModel, Field

log = logging.getLogger(__name__)

try:
    from honcho import Honcho  # type: ignore

    _HONCHO_IMPORT_ERROR: Optional[str] = None
except Exception as e:  # pragma: no cover - depends on runtime install
    Honcho = None  # type: ignore
    _HONCHO_IMPORT_ERROR = str(e)


def _coerce_to_text(value) -> str:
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


class Tools:
    class Valves(BaseModel):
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

    def __init__(self):
        self.valves = self.Valves()

    def _client(self):
        if Honcho is None:
            raise RuntimeError(f"Honcho SDK unavailable: {_HONCHO_IMPORT_ERROR}")
        if not self.valves.honcho_api_key:
            raise RuntimeError("Honcho api_key is not configured in the tool Valves.")
        return Honcho(
            workspace_id=self.valves.workspace_id,
            api_key=self.valves.honcho_api_key,
            base_url=self.valves.honcho_base_url,
            environment=self.valves.environment,
        )

    def _recall_sync(self, user_id: str, query: str) -> str:
        peer = self._client().peer(user_id)
        return _coerce_to_text(peer.chat(query))

    def _remember_sync(self, user_id: str, content: str) -> None:
        client = self._client()
        peer = client.peer(user_id)
        # Store the fact as a message from the user's own peer so the Deriver
        # incorporates it into the user's representation.
        session = client.session(f"explicit-memory-{user_id}")
        try:
            session.add_peers([peer])
        except Exception as e:
            log.debug(f"Honcho add_peers (non-fatal): {e}")
        session.add_messages([peer.message(content)])

    async def recall_memory(
        self,
        query: str,
        __user__: Optional[dict] = None,
        __request__=None,
    ) -> str:
        """
        Look up what is known about the current user from long-term memory.
        Call this when the user asks what you remember about them, or when
        past context would help answer.

        :param query: A natural-language question about the user, e.g. "what are the user's preferences?".
        :return: A JSON object with the recalled information, or an error message.
        """
        try:
            user_id = (__user__ or {}).get("id")
            if not user_id:
                return json.dumps({"error": "No user context available."})
            answer = await asyncio.to_thread(self._recall_sync, user_id, query)
            return json.dumps({"memory": answer}, ensure_ascii=False)
        except Exception as e:
            log.exception(f"recall_memory error: {e}")
            return json.dumps({"error": str(e)})

    async def remember(
        self,
        content: str,
        __user__: Optional[dict] = None,
        __request__=None,
    ) -> str:
        """
        Store a durable fact about the current user in long-term memory.
        Call this when the user shares something worth remembering for future
        conversations, or asks you to remember it.

        :param content: The fact to remember, phrased as a clear statement about the user.
        :return: A JSON object confirming the fact was stored, or an error message.
        """
        try:
            user_id = (__user__ or {}).get("id")
            if not user_id:
                return json.dumps({"error": "No user context available."})
            if not content or not content.strip():
                return json.dumps({"error": "Nothing to remember (empty content)."})
            await asyncio.to_thread(self._remember_sync, user_id, content)
            return json.dumps({"status": "success", "remembered": content}, ensure_ascii=False)
        except Exception as e:
            log.exception(f"remember error: {e}")
            return json.dumps({"error": str(e)})
