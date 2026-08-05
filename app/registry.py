from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket

from .models import (
    ClockAnchor,
    ClockState,
    OutputState,
    PrepareRun,
    SessionState,
)


@dataclass(slots=True)
class NodeRuntime:
    node_id: str
    connected: bool = False
    ready: bool = False
    clock_state: ClockState = ClockState.UNLOCKED
    output_state: OutputState = OutputState.NOT_READY
    local_frame: int | None = None
    measured_drift_frames: float | None = None
    last_seen_unix_ms: int | None = None
    detail: str = ""

    def snapshot(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "connected": self.connected,
            "ready": self.ready,
            "clock_state": self.clock_state,
            "output_state": self.output_state,
            "local_frame": self.local_frame,
            "measured_drift_frames": self.measured_drift_frames,
            "last_seen_unix_ms": self.last_seen_unix_ms,
            "detail": self.detail,
        }


@dataclass(slots=True)
class ShowSession:
    show_id: str
    state: SessionState = SessionState.IDLE
    config: PrepareRun | None = None
    music_t0_unix_ms: int | None = None
    start_expires_at_unix_ms: int | None = None
    last_master_sequence: int = 0
    last_master_seen_unix_ms: int | None = None
    last_anchor: ClockAnchor | None = None
    master_device_id: str | None = None
    nodes: dict[str, NodeRuntime] = field(default_factory=dict)
    created_unix_ms: int = field(default_factory=lambda: int(time.time() * 1000))
    updated_unix_ms: int = field(default_factory=lambda: int(time.time() * 1000))

    def required_nodes_ready(self) -> tuple[bool, list[str]]:
        if self.config is None:
            return False, ["NO_CONFIG"]
        missing: list[str] = []
        for node_id in self.config.required_nodes:
            node = self.nodes.get(node_id)
            if not node or not node.connected or not node.ready:
                missing.append(node_id)
        return not missing, missing

    def snapshot(self, viewer_count: int) -> dict[str, Any]:
        return {
            "type": "snapshot",
            "server_unix_ms": int(time.time() * 1000),
            "show_id": self.show_id,
            "state": self.state,
            "config": self.config.model_dump(mode="json") if self.config else None,
            "music_t0_unix_ms": self.music_t0_unix_ms,
            "start_expires_at_unix_ms": self.start_expires_at_unix_ms,
            "last_anchor": (
                self.last_anchor.model_dump(mode="json")
                if self.last_anchor
                else None
            ),
            "master": {
                "device_id": self.master_device_id,
                "connected": self.master_device_id is not None,
                "last_seen_unix_ms": self.last_master_seen_unix_ms,
            },
            "nodes": [node.snapshot() for node in self.nodes.values()],
            "viewer_count": viewer_count,
            "updated_unix_ms": self.updated_unix_ms,
        }


class SessionRegistry:
    def __init__(self) -> None:
        self._sessions: dict[str, ShowSession] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._master_connections: dict[str, WebSocket] = {}
        self._node_connections: dict[str, dict[str, WebSocket]] = {}
        self._viewer_connections: dict[str, set[WebSocket]] = {}
        self._registry_lock = asyncio.Lock()

    async def get_or_create(self, show_id: str) -> ShowSession:
        async with self._registry_lock:
            session = self._sessions.get(show_id)
            if session is None:
                session = ShowSession(show_id=show_id)
                self._sessions[show_id] = session
                self._locks[show_id] = asyncio.Lock()
                self._node_connections[show_id] = {}
                self._viewer_connections[show_id] = set()
            return session

    async def lock_for(self, show_id: str) -> asyncio.Lock:
        await self.get_or_create(show_id)
        return self._locks[show_id]

    async def connect_master(
        self,
        show_id: str,
        device_id: str,
        websocket: WebSocket,
    ) -> ShowSession:
        session = await self.get_or_create(show_id)
        lock = await self.lock_for(show_id)
        async with lock:
            previous = self._master_connections.get(show_id)
            if previous is not None and previous is not websocket:
                try:
                    await previous.close(code=4009, reason="Master replaced")
                except Exception:
                    pass
            self._master_connections[show_id] = websocket
            session.master_device_id = device_id
            session.last_master_seen_unix_ms = int(time.time() * 1000)
            session.updated_unix_ms = int(time.time() * 1000)
            return session

    async def disconnect_master(self, show_id: str, websocket: WebSocket) -> None:
        session = await self.get_or_create(show_id)
        lock = await self.lock_for(show_id)
        async with lock:
            if self._master_connections.get(show_id) is websocket:
                self._master_connections.pop(show_id, None)
                session.master_device_id = None
                session.updated_unix_ms = int(time.time() * 1000)

    async def connect_node(
        self,
        show_id: str,
        node_id: str,
        websocket: WebSocket,
    ) -> ShowSession:
        session = await self.get_or_create(show_id)
        lock = await self.lock_for(show_id)
        async with lock:
            prior = self._node_connections[show_id].get(node_id)
            if prior is not None and prior is not websocket:
                try:
                    await prior.close(code=4009, reason="Node replaced")
                except Exception:
                    pass
            self._node_connections[show_id][node_id] = websocket
            node = session.nodes.setdefault(node_id, NodeRuntime(node_id=node_id))
            node.connected = True
            node.ready = False
            node.last_seen_unix_ms = int(time.time() * 1000)
            session.updated_unix_ms = int(time.time() * 1000)
            return session

    async def disconnect_node(
        self,
        show_id: str,
        node_id: str,
        websocket: WebSocket,
    ) -> None:
        session = await self.get_or_create(show_id)
        lock = await self.lock_for(show_id)
        async with lock:
            if self._node_connections[show_id].get(node_id) is websocket:
                self._node_connections[show_id].pop(node_id, None)
                node = session.nodes.setdefault(node_id, NodeRuntime(node_id=node_id))
                node.connected = False
                node.ready = False
                node.last_seen_unix_ms = int(time.time() * 1000)
                session.updated_unix_ms = int(time.time() * 1000)

    async def connect_viewer(self, show_id: str, websocket: WebSocket) -> ShowSession:
        session = await self.get_or_create(show_id)
        self._viewer_connections[show_id].add(websocket)
        return session

    async def disconnect_viewer(self, show_id: str, websocket: WebSocket) -> None:
        await self.get_or_create(show_id)
        self._viewer_connections[show_id].discard(websocket)

    def viewer_count(self, show_id: str) -> int:
        return len(self._viewer_connections.get(show_id, set()))

    async def send_master(self, show_id: str, payload: dict[str, Any]) -> None:
        websocket = self._master_connections.get(show_id)
        if websocket is not None:
            await self._safe_send(websocket, payload)

    async def send_nodes(self, show_id: str, payload: dict[str, Any]) -> None:
        connections = list(self._node_connections.get(show_id, {}).values())
        await asyncio.gather(
            *(self._safe_send(ws, payload) for ws in connections),
            return_exceptions=True,
        )

    async def send_viewers(self, show_id: str, payload: dict[str, Any]) -> None:
        connections = list(self._viewer_connections.get(show_id, set()))
        await asyncio.gather(
            *(self._safe_send(ws, payload) for ws in connections),
            return_exceptions=True,
        )

    async def broadcast_status(self, show_id: str) -> None:
        session = await self.get_or_create(show_id)
        payload = session.snapshot(self.viewer_count(show_id))
        await asyncio.gather(
            self.send_master(show_id, payload),
            self.send_nodes(show_id, payload),
            self.send_viewers(show_id, payload),
            return_exceptions=True,
        )

    @staticmethod
    async def _safe_send(websocket: WebSocket, payload: dict[str, Any]) -> None:
        try:
            await websocket.send_json(payload)
        except Exception:
            return

    async def all_snapshots(self) -> list[dict[str, Any]]:
        return [
            session.snapshot(self.viewer_count(show_id))
            for show_id, session in self._sessions.items()
        ]
