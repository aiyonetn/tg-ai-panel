"""Telethon nesnelerini güvenli API sözlüklerine çeviren yardımcılar."""
from __future__ import annotations

from typing import Any

from telethon import types, utils

from ..domain.time import iso_utc

_VIDEO_ATTR_TYPES = (types.DocumentAttributeVideo,)
_FILENAME_ATTR_TYPES = (types.DocumentAttributeFilename,)
_AUDIO_ATTR_TYPES = (types.DocumentAttributeAudio,)


def chat_type(entity: Any) -> str:
    """Telegram entity'sini `user|bot|group|supergroup|channel` türüne çevirir."""
    if isinstance(entity, types.User):
        return "bot" if bool(getattr(entity, "bot", False)) else "user"
    if isinstance(entity, types.Chat):
        return "group"
    if isinstance(entity, types.Channel):
        return "supergroup" if bool(getattr(entity, "megagroup", False)) else "channel"
    return "user"


def reply_to_fields(message: Any) -> dict[str, int | None] | None:
    """Mesajın `reply_to` bilgisini güvenli sözlüğe çevirir (`yoksa None`)."""
    reply = getattr(message, "reply_to", None)
    if reply is None:
        return None
    return {
        "reply_to_msg_id": getattr(reply, "reply_to_msg_id", None),
        "reply_to_top_id": getattr(reply, "reply_to_top_id", None),
    }


def build_reply_to(topic: int | None, reply_to_message_id: int | None) -> Any:
    """`reply_to` parametresini kurar (§12): yalnız topic → int; reply varsa `InputReplyToMessage`.

    - `reply_to_message_id` + `topic`: `InputReplyToMessage(reply_to_msg_id=..., top_msg_id=topic)`
    - yalnız `reply_to_message_id`: `InputReplyToMessage(reply_to_msg_id=..., top_msg_id=None)`
    - yalnız `topic`: mevcut davranış (`reply_to=topic` int)
    - ikisi de yoksa `None`.
    """
    if reply_to_message_id is not None:
        return types.InputReplyToMessage(
            reply_to_msg_id=int(reply_to_message_id),
            top_msg_id=int(topic) if topic is not None else None,
        )
    if topic is not None:
        return int(topic)
    return None


def document_name(document: Any) -> str:
    """Dokümanın dosya adını (`DocumentAttributeFilename`) döner; yoksa boş string."""
    for attr in getattr(document, "attributes", None) or []:
        if isinstance(attr, _FILENAME_ATTR_TYPES):
            name = getattr(attr, "file_name", None)
            if name:
                return str(name)
    return ""


def media_document_of(message: Any) -> Any | None:
    """Mesajın `Document` nesnesini döner (medya doküman değilse `None`)."""
    media = getattr(message, "media", None)
    if isinstance(media, types.MessageMediaDocument):
        document = getattr(media, "document", None)
        if isinstance(document, types.Document):
            return document
    return None


def document_media_fields(document: Any) -> dict[str, Any]:
    """Belge attribute'larından `{duration, width, height}` çıkarır (yoksa null).

    Video: `DocumentAttributeVideo` (duration saniye, w/h); ses: `DocumentAttributeAudio.duration`.
    """
    duration: float | None = None
    width: int | None = None
    height: int | None = None
    if document is None:
        return {"duration": None, "width": None, "height": None}
    attributes = getattr(document, "attributes", None) or []
    for attr in attributes:
        if isinstance(attr, _VIDEO_ATTR_TYPES):
            raw_d = getattr(attr, "duration", None)
            if raw_d is not None:
                try:
                    duration = float(raw_d)
                except (TypeError, ValueError):
                    duration = None
            raw_w = getattr(attr, "w", None)
            raw_h = getattr(attr, "h", None)
            try:
                if raw_w is not None:
                    width = int(raw_w)
                if raw_h is not None:
                    height = int(raw_h)
            except (TypeError, ValueError):
                pass
            break
    if duration is None:
        for attr in attributes:
            if isinstance(attr, _AUDIO_ATTR_TYPES):
                raw_d = getattr(attr, "duration", None)
                if raw_d is not None:
                    try:
                        duration = float(raw_d)
                    except (TypeError, ValueError):
                        duration = None
                break
    return {"duration": duration, "width": width, "height": height}


def document_info(document: Any) -> dict[str, Any] | None:
    """`result.document` alanı için güvenli doküman özeti."""
    if document is None:
        return None
    attributes = getattr(document, "attributes", None) or []
    media_fields = document_media_fields(document)
    return {
        "id": int(getattr(document, "id", 0) or 0),
        "size": int(getattr(document, "size", 0) or 0),
        "mime_type": getattr(document, "mime_type", None) or "application/octet-stream",
        "mime": getattr(document, "mime_type", None) or "application/octet-stream",
        "name": document_name(document),
        "has_video_attribute": any(isinstance(a, _VIDEO_ATTR_TYPES) for a in attributes),
        "has_thumbnail": bool(getattr(document, "thumbs", None)),
        "duration": media_fields["duration"],
        "width": media_fields["width"],
        "height": media_fields["height"],
    }


def media_info(message: Any) -> dict[str, Any]:
    """`GET /v1/messages` öğesindeki `media` alanını üretir.

    Sözleşme gereği her öğede `media` bir nesnedir: `{type, document, has_photo}`;
    medya yoksa `{"type": null, "document": null, "has_photo": false}`.
    Doküman alanları: `{id, size, name, mime}` (+ geriye dönük `mime_type`).
    """
    media = getattr(message, "media", None)
    if media is None:
        return {"type": None, "document": None, "has_photo": False}
    if isinstance(media, types.MessageMediaPhoto):
        return {"type": "photo", "document": None, "has_photo": True}
    if isinstance(media, types.MessageMediaDocument):
        document = getattr(media, "document", None)
        if isinstance(document, types.Document):
            is_video = any(isinstance(a, _VIDEO_ATTR_TYPES) for a in (getattr(document, "attributes", None) or []))
            mime = getattr(document, "mime_type", None) or "application/octet-stream"
            media_fields = document_media_fields(document)
            return {
                "type": "video" if is_video else "document",
                "document": {
                    "id": int(getattr(document, "id", 0) or 0),
                    "size": int(getattr(document, "size", 0) or 0),
                    "name": document_name(document),
                    "mime": mime,
                    "mime_type": mime,
                    "duration": media_fields["duration"],
                    "width": media_fields["width"],
                    "height": media_fields["height"],
                    "has_video_attribute": bool(is_video),
                },
                "has_photo": False,
            }
        return {"type": "document", "document": None, "has_photo": False}
    if isinstance(media, types.MessageMediaWebPage):
        return {"type": "webpage", "document": None, "has_photo": False}
    raw = type(media).__name__.replace("MessageMedia", "").lower() or "other"
    return {"type": raw, "document": None, "has_photo": False}


def message_item(message: Any) -> dict[str, Any]:
    """`GET /v1/messages` öğesini güvenli sözlüğe çevirir."""
    date = getattr(message, "date", None)
    return {
        "id": int(getattr(message, "id", 0) or 0),
        "date": iso_utc(date),
        "sender_id": getattr(message, "sender_id", None),
        "text": getattr(message, "message", None) or "",
        "reply_to": reply_to_fields(message),
        "media": media_info(message),
    }


def is_forum_entity(entity: Any) -> bool:
    """Sohbet forum grubu mu? (`entity.forum`; kanal/kullanıcıda alan yoksa `False`)."""
    return bool(getattr(entity, "forum", False))


def chat_profile(entity: Any) -> dict[str, Any]:
    """Entity'yi `ChatProfile` sözlüğüne çevirir: `{id,title,type,username,is_forum}`."""
    title = utils.get_display_name(entity) or getattr(entity, "title", None) or ""
    return {
        "id": int(utils.get_peer_id(entity)),
        "title": str(title),
        "type": chat_type(entity),
        "username": getattr(entity, "username", None),
        "is_forum": is_forum_entity(entity),
    }


def chat_brief(profile: dict[str, Any]) -> dict[str, Any]:
    """Arama öğelerindeki sohbet özeti (`{id, title, type, username}`)."""
    return {
        "id": int(profile["id"]),
        "title": str(profile.get("title") or ""),
        "type": str(profile.get("type") or "user"),
        "username": profile.get("username"),
    }


def topic_item(topic: Any) -> dict[str, Any]:
    """`ForumTopic` nesnesini güvenli `TopicItem` sözlüğüne çevirir (`ForumTopicDeleted` için çağrılmaz)."""
    return {
        "id": int(getattr(topic, "id", 0) or 0),
        "title": str(getattr(topic, "title", None) or ""),
        "top_message": int(getattr(topic, "top_message", 0) or 0),
        "unread_count": int(getattr(topic, "unread_count", 0) or 0),
        "closed": bool(getattr(topic, "closed", False)),
        "pinned": bool(getattr(topic, "pinned", False)),
        "hidden": bool(getattr(topic, "hidden", False)),
        "date": iso_utc(getattr(topic, "date", None)),
        "icon_color": int(getattr(topic, "icon_color", 0) or 0),
    }


def downloadable_media(message: Any) -> dict[str, Any] | None:
    """İndirilebilir medya bilgisini çıkarır; medya yoksa `None` (→ `NO_MEDIA`).

    Dönen sözlük: `{media, media_type, expected_size, duration, width, height, doc_name, mime}`.
    """
    media = getattr(message, "media", None)
    if isinstance(media, types.MessageMediaDocument):
        document = getattr(media, "document", None)
        if isinstance(document, types.Document):
            attributes = getattr(document, "attributes", None) or []
            is_video = any(isinstance(a, _VIDEO_ATTR_TYPES) for a in attributes)
            fields = document_media_fields(document)
            raw_size = int(getattr(document, "size", 0) or 0)
            return {
                "media": document,
                "media_type": "video" if is_video else "document",
                "expected_size": raw_size if raw_size > 0 else None,
                "duration": fields["duration"],
                "width": fields["width"],
                "height": fields["height"],
                "doc_name": document_name(document) or None,
                "mime": getattr(document, "mime_type", None),
            }
    if isinstance(media, types.MessageMediaPhoto):
        photo = getattr(media, "photo", None)
        if isinstance(photo, types.Photo):
            best: Any | None = None
            best_area = -1
            for size in getattr(photo, "sizes", None) or []:
                w = int(getattr(size, "w", 0) or 0)
                h = int(getattr(size, "h", 0) or 0)
                if w > 0 and h > 0 and w * h > best_area:
                    best = size
                    best_area = w * h
            raw_size = getattr(best, "size", None) if best is not None else None
            try:
                expected = int(raw_size) if raw_size is not None else None
            except (TypeError, ValueError):
                expected = None
            if expected is not None and expected <= 0:
                expected = None
            return {
                "media": photo,
                "media_type": "photo",
                "expected_size": expected,
                "duration": None,
                "width": int(getattr(best, "w", 0) or 0) if best is not None and getattr(best, "w", None) else None,
                "height": int(getattr(best, "h", 0) or 0) if best is not None and getattr(best, "h", None) else None,
                "doc_name": None,
                "mime": "image/jpeg",
            }
    return None
