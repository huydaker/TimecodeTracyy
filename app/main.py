from __future__ import annotations

import asyncio
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import (
    FastAPI,
    Header,
    HTTPException,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .auth import (
    AuthenticationError,
    authenticate_websocket,
    validate_admin_token,
)
from .config import Settings
from .models import (
    ArmRun,
    ClientPing,
    ClockAnchor,
    FinishRun,
    MasterHeartbeat,
    NodeAck,
    NodeReady,
    NodeStatus,
    PauseRun,
    PrepareRun,
    ResumeRun,
    SessionState,
    StartRun,
    StopRun,
)
from .protocol import (
    ProtocolError,
    parse_master_message,
    parse_node_message,
    parse_viewer_message,
)
from .registry import SessionRegistry
from .storage import AuditStore

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

settings = Settings.from_env()
registry = SessionRegistry()
audit = AuditStore(settings.database_path)


@asynccontextmanager
async def lifespan(_: FastAPI):
    await audit.initialize()
    yield


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.allowed_origins),
    allow_credentials=False,
    allow_methods=["GET"],
    allow_headers=["*"],
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/health")
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": settings.app_name,
        "server_unix_ms": int(time.time() * 1000),
        "version": "0.1.0",
    }


@app.get("/show/{show_id}")
async def viewer_page(show_id: str) -> FileResponse:
    if not show_id or len(show_id) > 64:
        raise HTTPException(status_code=400, detail="Invalid show id")
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/admin/sessions")
async def admin_sessions(
    x_admin_token: str | None = Header(default=None),
) -> list[dict[str, Any]]:
    if not validate_admin_token(x_admin_token, settings.admin_token):
        raise HTTPException(status_code=401, detail="Unauthorized")
    return await registry.all_snapshots()


@app.get("/api/admin/audit/{show_id}")
async def admin_audit(
    show_id: str,
    limit: int = 100,
    x_admin_token: str | None = Header(default=None),
) -> list[dict[str, Any]]:
    if not validate_admin_token(x_admin_token, settings.admin_token):
        raise HTTPException(status_code=401, detail="Unauthorized")
    return await audit.recent(show_id, limit)


@app.exception_handler(RuntimeError)
async def runtime_error_handler(_: Request, exc: RuntimeError) -> JSONResponse:
    return JSONResponse(status_code=500, content={"detail": str(exc)})


async def send_error(
    websocket: WebSocket,
    code: str,
    detail: str,
    *,
    close_code: int | None = None,
) -> None:
    try:
        await websocket.send_json(
            {
                "type": "error",
                "code": code,
                "detail": detail,
                "server_unix_ms": int(time.time() * 1000),
            }
        )
    finally:
        if close_code is not None:
            await websocket.close(code=close_code, reason=detail[:120])


async def send_clock_pong(websocket: WebSocket, message: ClientPing) -> None:
    receive_unix_ms = int(time.time() * 1000)
    await websocket.send_json(
        {
            "type": "clock_pong",
            "request_id": message.request_id,
            "client_unix_ms": message.client_unix_ms,
            "server_receive_unix_ms": receive_unix_ms,
            "server_send_unix_ms": int(time.time() * 1000),
        }
    )


def now_ms() -> int:
    return int(time.time() * 1000)


async def audit_message(
    *,
    show_id: str,
    role: str,
    device_id: str,
    message: Any,
) -> None:
    payload = message.model_dump(mode="json")
    await audit.append(
        show_id=show_id,
        role=role,
        device_id=device_id,
        event_type=payload.get("type", "unknown"),
        sequence=payload.get("sequence"),
        payload=payload,
    )


async def ensure_new_sequence(show_id: str, sequence: int) -> None:
    session = await registry.get_or_create(show_id)
    if sequence <= session.last_master_sequence:
        raise ProtocolError(
            "STALE_SEQUENCE",
            f"Sequence {sequence} is not newer than {session.last_master_sequence}",
        )
    session.last_master_sequence = sequence
    session.last_master_seen_unix_ms = now_ms()
    session.updated_unix_ms = now_ms()


async def handle_master_message(
    websocket: WebSocket,
    show_id: str,
    device_id: str,
    payload: Any,
) -> None:
    message = parse_master_message(payload)
    if isinstance(message, ClientPing):
        await send_clock_pong(websocket, message)
        return

    lock = await registry.lock_for(show_id)
    async with lock:
        await ensure_new_sequence(show_id, message.sequence)
        session = await registry.get_or_create(show_id)
        await audit_message(
            show_id=show_id,
            role="master",
            device_id=device_id,
            message=message,
        )

        if isinstance(message, PrepareRun):
            if message.run_id != show_id:
                raise ProtocolError("RUN_ID_MISMATCH", "run_id must equal show_id")
            session.config = message
            session.state = SessionState.PREPARED
            session.music_t0_unix_ms = None
            session.start_expires_at_unix_ms = None
            session.last_anchor = None
            for node in session.nodes.values():
                node.ready = False
            outbound = {
                "type": "prepare_run",
                **message.model_dump(mode="json", exclude={"type"}),
            }
            await registry.send_nodes(show_id, outbound)
            await registry.send_viewers(show_id, outbound)

        elif isinstance(message, ArmRun):
            if session.config is None or session.config.run_id != message.run_id:
                raise ProtocolError("NOT_PREPARED", "Prepare the run before ARM")
            ready, missing = session.required_nodes_ready()
            if not ready:
                raise ProtocolError(
                    "NODES_NOT_READY",
                    "Required nodes not ready: " + ", ".join(missing),
                )
            session.state = SessionState.ARMED
            await registry.send_nodes(
                show_id,
                {
                    "type": "arm",
                    "run_id": message.run_id,
                    "sequence": message.sequence,
                },
            )
            await registry.send_viewers(
                show_id,
                {
                    "type": "state",
                    "state": session.state,
                    "run_id": message.run_id,
                    "sequence": message.sequence,
                },
            )

        elif isinstance(message, StartRun):
            if session.state != SessionState.ARMED or session.config is None:
                raise ProtocolError("NOT_ARMED", "Run must be ARMED before start")
            if message.run_id != session.config.run_id:
                raise ProtocolError("RUN_ID_MISMATCH", "Wrong run_id")
            current = now_ms()
            if message.music_t0_unix_ms <= current + 1000:
                raise ProtocolError(
                    "T0_TOO_SOON",
                    "music_t0_unix_ms must be at least 1 second in the future",
                )
            if message.expires_at_unix_ms <= current:
                raise ProtocolError("EXPIRED_COMMAND", "Start command has expired")
            session.music_t0_unix_ms = message.music_t0_unix_ms
            session.start_expires_at_unix_ms = message.expires_at_unix_ms
            session.state = SessionState.PREROLL
            outbound = {
                "type": "run_schedule",
                "run_id": message.run_id,
                "sequence": message.sequence,
                "fps": session.config.fps,
                "drop_frame": session.config.drop_frame,
                "music_offset_frames": session.config.music_offset_frames,
                "preroll_frames": session.config.preroll_frames,
                "duration_frames": session.config.duration_frames,
                "music_t0_unix_ms": message.music_t0_unix_ms,
                "expires_at_unix_ms": message.expires_at_unix_ms,
                "server_forwarded_unix_ms": now_ms(),
            }
            await registry.send_nodes(show_id, outbound)
            await registry.send_viewers(show_id, outbound)

        elif isinstance(message, ClockAnchor):
            if session.config is None or message.run_id != session.config.run_id:
                raise ProtocolError("RUN_ID_MISMATCH", "Unknown run_id")
            session.last_anchor = message
            session.state = message.state
            outbound = {
                "type": "clock_anchor",
                **message.model_dump(mode="json", exclude={"type"}),
                "server_forwarded_unix_ms": now_ms(),
            }
            await registry.send_viewers(show_id, outbound)
            await registry.send_nodes(show_id, outbound)

        elif isinstance(message, PauseRun):
            session.state = SessionState.PAUSED
            outbound = message.model_dump(mode="json")
            await registry.send_nodes(show_id, outbound)
            await registry.send_viewers(show_id, outbound)

        elif isinstance(message, ResumeRun):
            session.state = SessionState.RUNNING
            outbound = message.model_dump(mode="json")
            await registry.send_nodes(show_id, outbound)
            await registry.send_viewers(show_id, outbound)

        elif isinstance(message, StopRun):
            session.state = SessionState.STOPPED
            outbound = message.model_dump(mode="json")
            await registry.send_nodes(show_id, outbound)
            await registry.send_viewers(show_id, outbound)

        elif isinstance(message, FinishRun):
            session.state = SessionState.FINISHED
            outbound = message.model_dump(mode="json")
            await registry.send_nodes(show_id, outbound)
            await registry.send_viewers(show_id, outbound)

        elif isinstance(message, MasterHeartbeat):
            session.last_master_seen_unix_ms = now_ms()
            session.state = message.state
            await registry.send_viewers(
                show_id,
                {
                    "type": "master_heartbeat",
                    **message.model_dump(mode="json", exclude={"type"}),
                    "server_forwarded_unix_ms": now_ms(),
                },
            )

        session.updated_unix_ms = now_ms()

    await registry.broadcast_status(show_id)


async def handle_node_message(
    websocket: WebSocket,
    show_id: str,
    node_id: str,
    payload: Any,
) -> None:
    message = parse_node_message(payload)
    if isinstance(message, ClientPing):
        await send_clock_pong(websocket, message)
        return

    lock = await registry.lock_for(show_id)
    async with lock:
        session = await registry.get_or_create(show_id)
        node = session.nodes[node_id]
        if message.run_id != show_id:
            raise ProtocolError("RUN_ID_MISMATCH", "run_id must equal show_id")
        await audit_message(
            show_id=show_id,
            role="node",
            device_id=node_id,
            message=message,
        )
        node.last_seen_unix_ms = now_ms()

        if isinstance(message, NodeReady):
            if session.config is None:
                raise ProtocolError("NOT_PREPARED", "No run configuration available")
            if message.fps != session.config.fps:
                raise ProtocolError("FPS_MISMATCH", "Node FPS does not match run")
            node.clock_state = message.clock_state
            node.output_state = message.output_state
            node.ready = (
                message.clock_state.value == "LOCKED"
                and message.output_state.value == "READY"
            )
            node.detail = message.details

        elif isinstance(message, NodeStatus):
            node.local_frame = message.local_frame
            node.clock_state = message.clock_state
            node.output_state = message.output_state
            node.measured_drift_frames = message.measured_drift_frames

        elif isinstance(message, NodeAck):
            node.detail = message.detail

        session.updated_unix_ms = now_ms()

    await registry.send_master(
        show_id,
        {
            "type": "node_event",
            "node_id": node_id,
            "message": message.model_dump(mode="json"),
            "server_received_unix_ms": now_ms(),
        },
    )
    await registry.broadcast_status(show_id)


@app.websocket("/ws/master/{show_id}")
async def master_socket(websocket: WebSocket, show_id: str) -> None:
    await websocket.accept()
    try:
        auth = await authenticate_websocket(websocket, settings, "master")
    except AuthenticationError as exc:
        await send_error(websocket, "AUTH_FAILED", str(exc), close_code=4001)
        return

    session = await registry.connect_master(show_id, auth.device_id, websocket)
    await websocket.send_json(
        {
            "type": "auth_ok",
            "role": "master",
            "device_id": auth.device_id,
            "show_id": show_id,
            "server_unix_ms": now_ms(),
        }
    )
    await websocket.send_json(session.snapshot(registry.viewer_count(show_id)))
    await registry.broadcast_status(show_id)

    try:
        while True:
            payload = await websocket.receive_json()
            try:
                await handle_master_message(
                    websocket,
                    show_id,
                    auth.device_id,
                    payload,
                )
            except ProtocolError as exc:
                await send_error(websocket, exc.code, exc.detail)
    except (WebSocketDisconnect, ValueError):
        pass
    finally:
        await registry.disconnect_master(show_id, websocket)
        await registry.broadcast_status(show_id)


@app.websocket("/ws/node/{show_id}/{node_id}")
async def node_socket(websocket: WebSocket, show_id: str, node_id: str) -> None:
    await websocket.accept()
    try:
        auth = await authenticate_websocket(websocket, settings, "node")
    except AuthenticationError as exc:
        await send_error(websocket, "AUTH_FAILED", str(exc), close_code=4001)
        return

    if auth.device_id != node_id:
        await send_error(
            websocket,
            "DEVICE_ID_MISMATCH",
            "Authenticated device_id must match URL node_id",
            close_code=4003,
        )
        return

    session = await registry.connect_node(show_id, node_id, websocket)
    await websocket.send_json(
        {
            "type": "auth_ok",
            "role": "node",
            "device_id": node_id,
            "show_id": show_id,
            "server_unix_ms": now_ms(),
        }
    )
    await websocket.send_json(session.snapshot(registry.viewer_count(show_id)))
    await registry.broadcast_status(show_id)

    try:
        while True:
            payload = await websocket.receive_json()
            try:
                await handle_node_message(
                    websocket,
                    show_id,
                    node_id,
                    payload,
                )
            except ProtocolError as exc:
                await send_error(websocket, exc.code, exc.detail)
    except (WebSocketDisconnect, ValueError):
        pass
    finally:
        await registry.disconnect_node(show_id, node_id, websocket)
        await registry.broadcast_status(show_id)


@app.websocket("/ws/view/{show_id}")
async def viewer_socket(websocket: WebSocket, show_id: str) -> None:
    await websocket.accept()
    try:
        auth = await authenticate_websocket(websocket, settings, "viewer")
    except AuthenticationError as exc:
        await send_error(websocket, "AUTH_FAILED", str(exc), close_code=4001)
        return

    session = await registry.connect_viewer(show_id, websocket)
    await websocket.send_json(
        {
            "type": "auth_ok",
            "role": "viewer",
            "device_id": auth.device_id,
            "show_id": show_id,
            "server_unix_ms": now_ms(),
        }
    )
    await websocket.send_json(session.snapshot(registry.viewer_count(show_id)))
    await registry.broadcast_status(show_id)

    try:
        while True:
            payload = await websocket.receive_json()
            try:
                message = parse_viewer_message(payload)
                await send_clock_pong(websocket, message)
            except ProtocolError as exc:
                await send_error(websocket, exc.code, exc.detail)
    except (WebSocketDisconnect, ValueError):
        pass
    finally:
        await registry.disconnect_viewer(show_id, websocket)
        await registry.broadcast_status(show_id)
