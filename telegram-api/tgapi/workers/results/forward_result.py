"""`done` forward job'ı sonuç nesnesi ve forward özeti yardımcıları (CONTRACT §18)."""
from __future__ import annotations

from typing import Any

from telethon import utils

from ...domain.time import iso_utc
from ...telegram.mapping import chat_profile


def _fwd_peer_id(peer: Any) -> int | None:
    """`Peer*` nesnesini güvenli sayısal peer ID'sine çevirir; yoksa `None`."""
    if peer is None:
        return None
    try:
        return int(utils.get_peer_id(peer))
    except Exception:  # noqa: BLE001
        for attr in ("user_id", "channel_id", "chat_id"):
            value = getattr(peer, attr, None)
            if value is not None:
                try:
                    return int(value)
                except (TypeError, ValueError):
                    return None
        return None


def forwarded_from_summary(message: Any) -> dict[str, Any] | None:
    """Sonuç mesajının `fwd_from` başlığından güvenli özet; başlık yoksa `None`."""
    fwd = getattr(message, "fwd_from", None)
    if fwd is None:
        return None
    return {
        "from_id": _fwd_peer_id(getattr(fwd, "from_id", None)),
        "from_name": getattr(fwd, "from_name", None),
        "date": iso_utc(getattr(fwd, "date", None)),
        "channel_post": getattr(fwd, "channel_post", None),
        "post_author": getattr(fwd, "post_author", None),
    }


def build_forward_result(
    *,
    msg: Any,
    source_entity: Any,
    source_message_id: int,
    source_message_link: str | None,
    source_topic: int | None,
    topic: int | None,
    hide_author: bool,
    drop_media_captions: bool,
) -> dict[str, Any]:
    """`done` forward job'ı için `result` nesnesini üretir (§18).

    `forwarded_from`: `fwd_from` başlığı varsa güvenli özet, yoksa `null`.
    `verification.author_hidden`: `hide_author=true` ise `fwd_from` yoksa veya
    `from_id`/`from_name`/`channel_post`/`post_author` alanlarının hiçbiri dolu
    değilse `true`; aksi halde `false`; `hide_author=false` ise `null`.
    `verification.caption_dropped`: `drop_media_captions=true` ise sonuç mesajının
    caption/metni boşsa `true`; aksi halde `null`.
    """
    chat_id = getattr(msg, "chat_id", None)
    if chat_id is None:
        peer_id = getattr(msg, "peer_id", None)
        if peer_id is not None:
            try:
                chat_id = utils.get_peer_id(peer_id)
            except Exception:  # noqa: BLE001
                chat_id = None
    forwarded_from = forwarded_from_summary(msg)
    author_hidden: bool | None = None
    if hide_author:
        if forwarded_from is None:
            author_hidden = True
        else:
            author_hidden = not any(
                forwarded_from.get(key) is not None
                for key in ("from_id", "from_name", "channel_post", "post_author")
            )
    caption_dropped: bool | None = None
    if drop_media_captions:
        raw_text = getattr(msg, "raw_text", None)
        if raw_text is None:
            raw_text = getattr(msg, "message", None)
        caption_dropped = not bool(str(raw_text or "").strip())
    return {
        "message_id": int(getattr(msg, "id", 0) or 0),
        "chat_id": int(chat_id) if chat_id is not None else None,
        "topic": topic,
        "date": iso_utc(getattr(msg, "date", None)),
        "source": {
            "chat": chat_profile(source_entity),
            "message_id": int(source_message_id),
            "message_link": source_message_link,
            "topic": source_topic,
        },
        "hide_author": bool(hide_author),
        "drop_media_captions": bool(drop_media_captions),
        "forwarded_from": forwarded_from,
        "verification": {
            "author_hidden": author_hidden,
            "caption_dropped": caption_dropped,
        },
    }
