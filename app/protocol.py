from __future__ import annotations

from typing import Any, TypeVar

from pydantic import TypeAdapter, ValidationError

from .models import MasterInbound, NodeInbound, ViewerInbound

T = TypeVar("T")

MASTER_ADAPTER = TypeAdapter(MasterInbound)
NODE_ADAPTER = TypeAdapter(NodeInbound)
VIEWER_ADAPTER = TypeAdapter(ViewerInbound)


class ProtocolError(ValueError):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


def _parse(adapter: TypeAdapter[T], payload: Any) -> T:
    try:
        return adapter.validate_python(payload)
    except ValidationError as exc:
        raise ProtocolError("INVALID_MESSAGE", str(exc)) from exc


def parse_master_message(payload: Any) -> MasterInbound:
    return _parse(MASTER_ADAPTER, payload)


def parse_node_message(payload: Any) -> NodeInbound:
    return _parse(NODE_ADAPTER, payload)


def parse_viewer_message(payload: Any) -> ViewerInbound:
    return _parse(VIEWER_ADAPTER, payload)
