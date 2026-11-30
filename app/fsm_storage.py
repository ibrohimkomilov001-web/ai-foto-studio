"""aiogram FSM storage backed by Upstash Redis REST (serverless-safe)."""
import json
from typing import Any, Mapping
from aiogram.fsm.state import State
from aiogram.fsm.storage.base import BaseStorage, StorageKey, StateType
from app.redis_store import RedisStore, current_client, make_store

TTL = 24 * 3600


class UpstashStorage(BaseStorage):
    def _store(self) -> RedisStore:
        client = current_client.get()
        if client is None:
            raise RuntimeError("No HTTP client bound to the current update")
        return make_store(client)

    @staticmethod
    def _key(key: StorageKey) -> str:
        return f"fsm:{key.bot_id}:{key.chat_id}:{key.user_id}"

    async def _get(self, key: StorageKey) -> dict:
        return await self._store().get_json(self._key(key)) or {"state": None, "data": {}}

    async def _put(self, key: StorageKey, value: dict) -> None:
        store = self._store()
        if value.get("state") is None and not value.get("data"):
            await store.delete(self._key(key))
        else:
            await store.set_json(self._key(key), value, TTL)

    async def set_state(self, key: StorageKey, state: StateType = None) -> None:
        value = await self._get(key)
        value["state"] = state.state if isinstance(state, State) else state
        await self._put(key, value)

    async def get_state(self, key: StorageKey) -> str | None:
        return (await self._get(key)).get("state")

    async def set_data(self, key: StorageKey, data: Mapping[str, Any]) -> None:
        value = await self._get(key)
        value["data"] = json.loads(json.dumps(dict(data)))
        await self._put(key, value)

    async def get_data(self, key: StorageKey) -> dict[str, Any]:
        return dict((await self._get(key)).get("data") or {})

    async def close(self) -> None:
        return None
