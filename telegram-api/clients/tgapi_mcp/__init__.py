"""TG AI Panel — stdlib MCP stdio sunucusu paketi (`python -m clients.tgapi_mcp`)."""

from __future__ import annotations

from .hints import (
    HINTS,
    MAX_ALBUM_ITEMS,
    MAX_LIMIT,
    MAX_WAIT_SECONDS,
    ToolValidationError,
)
from .server import (
    DEFAULT_PROTOCOL_VERSION,
    SERVER_NAME,
    SERVER_VERSION,
    JsonRpcError,
    MCPServer,
    main,
)
from .tools.common import WAIT_CHUNK_S
from .tools.registry import TOOL_HANDLERS
from .tools.schemas import TOOLS
from .transport_stdio import (
    MessageParseError,
    MessageReader,
    serve_stdio,
    write_message,
)

__all__ = [
    "DEFAULT_PROTOCOL_VERSION",
    "HINTS",
    "MAX_ALBUM_ITEMS",
    "MAX_LIMIT",
    "MAX_WAIT_SECONDS",
    "JsonRpcError",
    "MCPServer",
    "MessageParseError",
    "MessageReader",
    "SERVER_NAME",
    "SERVER_VERSION",
    "TOOL_HANDLERS",
    "TOOLS",
    "ToolValidationError",
    "WAIT_CHUNK_S",
    "main",
    "serve_stdio",
    "write_message",
]
