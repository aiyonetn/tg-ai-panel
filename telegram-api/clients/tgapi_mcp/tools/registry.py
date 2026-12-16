"""Araç adı → handler kaydı."""

from __future__ import annotations

from typing import Any, Callable, Dict, Mapping

from clients.tgapi_client import TGAPIClient

from .album import tool_send_album
from .jobs import tool_get_job, tool_wait_job
from .media import tool_download
from .messaging import tool_forward, tool_send_message
from .reading import (
    tool_get_messages,
    tool_health,
    tool_list_accounts,
    tool_list_chats,
    tool_list_topics,
    tool_search,
)
from .upload import tool_precheck_upload, tool_upload_file

ToolHandler = Callable[[TGAPIClient, Mapping[str, Any]], Any]

TOOL_HANDLERS: Dict[str, ToolHandler] = {
    "tg_health": tool_health,
    "tg_list_accounts": tool_list_accounts,
    "tg_upload_file": tool_upload_file,
    "tg_send_message": tool_send_message,
    "tg_get_job": tool_get_job,
    "tg_wait_job": tool_wait_job,
    "tg_list_chats": tool_list_chats,
    "tg_get_messages": tool_get_messages,
    "tg_list_topics": tool_list_topics,
    "tg_search": tool_search,
    "tg_precheck_upload": tool_precheck_upload,
    "tg_download": tool_download,
    "tg_forward": tool_forward,
    "tg_send_album": tool_send_album,
}
