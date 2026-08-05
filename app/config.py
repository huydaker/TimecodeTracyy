from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _required_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def _int_env(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = os.getenv(name, str(default)).strip()
    try:
        value = int(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be an integer") from exc
    if not minimum <= value <= maximum:
        raise RuntimeError(f"{name} must be between {minimum} and {maximum}")
    return value


@dataclass(frozen=True, slots=True)
class Settings:
    app_name: str
    host: str
    port: int
    master_token: str
    node_token: str
    viewer_token: str
    admin_token: str
    auth_timeout_seconds: int
    heartbeat_timeout_seconds: int
    database_path: Path
    allowed_origins: tuple[str, ...]

    @classmethod
    def from_env(cls) -> "Settings":
        origins = tuple(
            item.strip()
            for item in os.getenv("ALLOWED_ORIGINS", "*").split(",")
            if item.strip()
        ) or ("*",)
        return cls(
            app_name="PyroTimecode Server",
            host=os.getenv("HOST", "0.0.0.0").strip() or "0.0.0.0",
            port=_int_env("PORT", 8091, 1, 65535),
            master_token=_required_env("MASTER_TOKEN"),
            node_token=_required_env("NODE_TOKEN"),
            viewer_token=_required_env("VIEWER_TOKEN"),
            admin_token=_required_env("ADMIN_TOKEN"),
            auth_timeout_seconds=_int_env("AUTH_TIMEOUT_SECONDS", 10, 2, 60),
            heartbeat_timeout_seconds=_int_env(
                "HEARTBEAT_TIMEOUT_SECONDS", 5, 2, 120
            ),
            database_path=Path(
                os.getenv("DATABASE_PATH", "data/pyrotimecode.sqlite3")
            ),
            allowed_origins=origins,
        )
