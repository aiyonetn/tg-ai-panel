"""Araç adı → handler kaydı."""

from __future__ import annotations

from typing import Any, Callable, Dict, Mapping

from clients.tgapi_client import TGAPIClient

from .accounts import (
    tool_account_status,
    tool_add_account,
    tool_login_qr_start,
    tool_login_qr_status,
    tool_login_send_code,
    tool_login_verify,
    tool_logout,
    tool_remove_account,
)
from .album import tool_send_album
from .chat_admin import (
    tool_create_invite,
    tool_create_topic,
    tool_join_chat,
    tool_leave_chat,
    tool_list_participants,
    tool_pin_message,
    tool_update_topic,
)
from .forward import tool_bulk_forward
from .jobs import (
    tool_cancel_job,
    tool_get_job,
    tool_job_events,
    tool_list_jobs,
    tool_retry_job,
    tool_wait_job,
)
from .media import tool_download
from .message_actions import (
    tool_delete_message,
    tool_edit_message,
    tool_react_message,
)
from .messaging import tool_forward, tool_send_message
from .reading import (
    tool_get_account,
    tool_get_chat,
    tool_get_messages,
    tool_get_topic,
    tool_health,
    tool_list_accounts,
    tool_list_chats,
    tool_list_topics,
    tool_search,
)
from .upload import tool_precheck_upload, tool_upload_file
from .webhooks import (
    tool_create_webhook,
    tool_get_webhook,
    tool_list_webhook_deliveries,
    tool_list_webhooks,
    tool_test_webhook,
    tool_update_webhook,
)

ToolHandler = Callable[[TGAPIClient, Mapping[str, Any]], Any]

TOOL_HANDLERS: Dict[str, ToolHandler] = {
    # Mevcut 14 araç (davranış/isim korunur)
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
    # Hesap (9)
    "tg_get_account": tool_get_account,
    "tg_add_account": tool_add_account,
    "tg_remove_account": tool_remove_account,
    "tg_account_status": tool_account_status,
    "tg_login_send_code": tool_login_send_code,
    "tg_login_verify": tool_login_verify,
    "tg_login_qr_start": tool_login_qr_start,
    "tg_login_qr_status": tool_login_qr_status,
    "tg_logout": tool_logout,
    # Mesaj eylemleri (3)
    "tg_edit_message": tool_edit_message,
    "tg_delete_message": tool_delete_message,
    "tg_react_message": tool_react_message,
    # Toplu iletme (1)
    "tg_bulk_forward": tool_bulk_forward,
    # Sohbet yönetimi (9)
    "tg_get_chat": tool_get_chat,
    "tg_join_chat": tool_join_chat,
    "tg_leave_chat": tool_leave_chat,
    "tg_list_participants": tool_list_participants,
    "tg_create_invite": tool_create_invite,
    "tg_create_topic": tool_create_topic,
    "tg_get_topic": tool_get_topic,
    "tg_update_topic": tool_update_topic,
    "tg_pin_message": tool_pin_message,
    # Job (4)
    "tg_list_jobs": tool_list_jobs,
    "tg_cancel_job": tool_cancel_job,
    "tg_retry_job": tool_retry_job,
    "tg_job_events": tool_job_events,
    # Webhook (6)
    "tg_list_webhooks": tool_list_webhooks,
    "tg_create_webhook": tool_create_webhook,
    "tg_get_webhook": tool_get_webhook,
    "tg_update_webhook": tool_update_webhook,
    "tg_test_webhook": tool_test_webhook,
    "tg_list_webhook_deliveries": tool_list_webhook_deliveries,
}
