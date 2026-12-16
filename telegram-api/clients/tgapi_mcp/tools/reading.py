"""Salt okunur araçlar: sağlık/hesap, sohbet, konu, mesaj ve arama."""

from __future__ import annotations

from typing import Any, Dict, Mapping

from clients.tgapi_client import TGAPIClient

from ..hints import (
    MAX_LIMIT,
    ToolValidationError,
    get_int,
    opt_str,
    require_str,
)


def tool_health(client: TGAPIClient, args: Mapping[str, Any]) -> Dict[str, Any]:
    return client.health()


def tool_list_accounts(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    account = opt_str(args, "account")
    if account:
        return client.account(account)
    return client.accounts()


def tool_get_account(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    account = require_str(args, "account")
    return client.account(account)


def tool_get_chat(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    chat = require_str(args, "chat")
    account = opt_str(args, "account")
    return client.chat(chat, account=account)


def tool_get_topic(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    chat = require_str(args, "chat")
    topic_id = get_int(args, "topic_id", required=True, minimum=1)
    account = opt_str(args, "account")
    return client.topic(chat, int(topic_id), account=account)


def tool_list_chats(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    account = opt_str(args, "account")
    limit = get_int(args, "limit", minimum=1, maximum=MAX_LIMIT)
    query = opt_str(args, "query", allow_empty=True)
    return client.chats(account=account, limit=limit, query=query)


def tool_get_messages(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    chat = require_str(args, "chat")
    account = opt_str(args, "account")
    limit = get_int(args, "limit", minimum=1, maximum=MAX_LIMIT)
    offset_id = get_int(args, "offset_id", minimum=1)
    topic = get_int(args, "topic", minimum=1)
    return client.messages(
        account=account, chat=chat, limit=limit, offset_id=offset_id, topic=topic
    )


def tool_list_topics(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    chat = require_str(args, "chat")
    account = opt_str(args, "account")
    limit = get_int(args, "limit", minimum=1, maximum=MAX_LIMIT)
    q = opt_str(args, "q", allow_empty=True)
    return client.topics(
        chat, account=account, limit=limit, q=q
    )


def tool_search(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    q = require_str(args, "q")
    if len(q) > 200:
        raise ToolValidationError("'q' en fazla 200 karakter olabilir")
    chat = opt_str(args, "chat")
    topic = get_int(args, "topic", minimum=1)
    if topic is not None and not chat:
        raise ToolValidationError("'topic' yalnızca 'chat' ile kullanılabilir")
    limit = get_int(args, "limit", minimum=1, maximum=MAX_LIMIT)
    offset_id = get_int(args, "offset_id", minimum=0)
    account = opt_str(args, "account")
    return client.search(
        q,
        account=account,
        chat=chat,
        topic=topic,
        limit=limit,
        offset_id=offset_id,
    )
