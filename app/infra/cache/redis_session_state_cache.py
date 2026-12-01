"""SessionStateCache adapter: the open session's discovery state as one JSON value per chat.

A cache only: Postgres (`conversation_sessions.state`) is the truth, so a miss returns None and the caller
reloads from there."""

import json

from redis.asyncio import Redis

from app.domain.discovery import SessionState
from app.infra.session_state_codec import decode, encode


class RedisSessionStateCache:
    def __init__(self, client: Redis, ttl_seconds: int) -> None:
        self._client = client
        self._ttl_seconds = ttl_seconds

    @staticmethod
    def _key(chat_id: str) -> str:
        return f"chat:{chat_id}:session"

    async def get(self, chat_id: str) -> SessionState | None:
        raw = await self._client.get(self._key(chat_id))
        return None if raw is None else decode(json.loads(raw))

    async def put(self, chat_id: str, state: SessionState) -> None:
        payload = json.dumps(encode(state), ensure_ascii=False)
        await self._client.set(self._key(chat_id), payload, ex=self._ttl_seconds)

    async def clear(self, chat_id: str) -> None:
        await self._client.delete(self._key(chat_id))
