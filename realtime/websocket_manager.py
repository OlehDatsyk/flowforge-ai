"""
FlowForge AI - WebSocket connection manager.

Tracks one set of connected clients per execution_id. A disconnected or
misbehaving browser is dropped safely and never breaks the underlying
workflow execution or leaks memory -- connections are cleaned up on
disconnect and executions with no listeners simply broadcast to nobody.
"""
from __future__ import annotations

import asyncio
import json
import logging
from collections import defaultdict

from fastapi import WebSocket

logger = logging.getLogger("flowforge.websocket")


class ConnectionManager:
    def __init__(self) -> None:
        self._connections: dict[str, set[WebSocket]] = defaultdict(set)
        self._lock = asyncio.Lock()

    async def connect(self, execution_id: str, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            self._connections[execution_id].add(websocket)

    async def disconnect(self, execution_id: str, websocket: WebSocket) -> None:
        async with self._lock:
            conns = self._connections.get(execution_id)
            if conns and websocket in conns:
                conns.discard(websocket)
            if conns is not None and not conns:
                self._connections.pop(execution_id, None)

    async def broadcast(self, execution_id: str, event_type: str, payload: dict) -> None:
        conns = list(self._connections.get(execution_id, set()))
        if not conns:
            return
        message = json.dumps({"event": event_type, "execution_id": execution_id, "data": payload}, default=str)
        dead: list[WebSocket] = []
        for ws in conns:
            try:
                await ws.send_text(message)
            except Exception:
                dead.append(ws)
        if dead:
            async with self._lock:
                for ws in dead:
                    self._connections.get(execution_id, set()).discard(ws)

    def connection_count(self, execution_id: str) -> int:
        return len(self._connections.get(execution_id, set()))


connection_manager = ConnectionManager()
