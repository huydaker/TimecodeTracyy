from __future__ import annotations

import asyncio
import hmac

from fastapi import WebSocket
from pydantic import ValidationError

from .config import Settings
from .models import AuthMessage


class AuthenticationError(RuntimeError):
    pass


def expected_token(settings: Settings, role: str) -> str:
    if role == "master":
        return settings.master_token
    if role == "node":
        return settings.node_token
    if role == "viewer":
        return settings.viewer_token
    raise AuthenticationError("Unknown role")


async def authenticate_websocket(
    websocket: WebSocket,
    settings: Settings,
    role: str,
) -> AuthMessage:
    try:
        payload = await asyncio.wait_for(
            websocket.receive_json(),
            timeout=settings.auth_timeout_seconds,
        )
    except (asyncio.TimeoutError, ValueError) as exc:
        raise AuthenticationError("Authentication timeout or invalid JSON") from exc

    try:
        auth = AuthMessage.model_validate(payload)
    except ValidationError as exc:
        raise AuthenticationError("Invalid authentication message") from exc

    if not hmac.compare_digest(auth.token, expected_token(settings, role)):
        raise AuthenticationError("Invalid token")
    return auth


def validate_admin_token(received: str | None, expected: str) -> bool:
    return bool(received) and hmac.compare_digest(received, expected)
