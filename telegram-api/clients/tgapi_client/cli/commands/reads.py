"""CLI: salt okunur sohbet/mesaj/forum konusu komutları."""

from __future__ import annotations

import argparse

from ...http import TGAPIClient
from ...settings import EXIT_OK
from ..output import _emit_success, _print_topic_detail, _print_topics_list


def cmd_chats(args: argparse.Namespace, client: TGAPIClient) -> int:
    if args.chat:
        data = client.chat(args.chat, account=args.account)
    else:
        data = client.chats(account=args.account, limit=args.limit, query=args.query)
    _emit_success(args, client, data)
    return EXIT_OK


def cmd_messages(args: argparse.Namespace, client: TGAPIClient) -> int:
    data = client.messages(
        account=args.account,
        chat=args.chat,
        limit=args.limit,
        offset_id=args.offset_id,
        topic=args.topic,
    )
    _emit_success(args, client, data)
    return EXIT_OK


def cmd_topics(args: argparse.Namespace, client: TGAPIClient) -> int:
    """`topics` — forum konu listesi veya `--topic-id` ile tek konu (salt okunur)."""
    if args.topic_id is not None:
        data = client.topic(args.chat, args.topic_id, account=args.account)
        if args.json:
            _emit_success(args, client, data)
        else:
            _print_topic_detail(data)
        return EXIT_OK
    data = client.topics(
        args.chat, account=args.account, limit=args.limit, q=args.q
    )
    if args.json:
        _emit_success(args, client, data)
    else:
        _print_topics_list(data)
    return EXIT_OK
