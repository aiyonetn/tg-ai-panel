"""Sohbet, forum konusu ve mesaj listesi şemaları."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ChatItem(BaseModel):
    id: int
    title: str
    type: Literal["user", "bot", "group", "supergroup", "channel"]
    username: str | None = None
    unread: int = 0
    last_message_date: str | None = None


class ChatsData(BaseModel):
    items: list[ChatItem]
    count: int


class ChatsEnvelope(BaseModel):
    ok: bool = True
    data: ChatsData
    request_id: str


class ChatProfile(BaseModel):
    id: int
    title: str
    type: Literal["user", "bot", "group", "supergroup", "channel"]
    username: str | None = None
    is_forum: bool = False


class ChatProfileEnvelope(BaseModel):
    ok: bool = True
    data: ChatProfile
    request_id: str


# --------------------------------------------------------------------------- forum konuları (topic)
class TopicItem(BaseModel):
    """Forum grubundaki tek konu (`messages.ForumTopic`; `ForumTopicDeleted` atlanır)."""

    id: int
    title: str
    top_message: int = Field(description="Konunun en üst/ilk mesaj ID'si.")
    unread_count: int = 0
    closed: bool = False
    pinned: bool = False
    hidden: bool = False
    date: str | None = Field(default=None, description="ISO-8601 UTC; yoksa `null`.")
    icon_color: int = 0


class TopicsData(BaseModel):
    chat: ChatProfile
    items: list[TopicItem]
    count: int = Field(
        description="Telegram'ın toplam konu sayısı; `items` General (id=1) dahil olabildiği için `len(items)` ile farklı olabilir."
    )


class TopicsEnvelope(BaseModel):
    ok: bool = True
    data: TopicsData
    request_id: str


class TopicDetailData(BaseModel):
    chat: ChatProfile
    topic: TopicItem


class TopicDetailEnvelope(BaseModel):
    ok: bool = True
    data: TopicDetailData
    request_id: str


class MessageReply(BaseModel):
    reply_to_msg_id: int | None = None
    reply_to_top_id: int | None = None


class MediaDocument(BaseModel):
    id: int
    size: int
    name: str
    mime: str = Field(description="MIME türü (sözleşme alanı).")
    mime_type: str | None = Field(default=None, description="Geriye dönük uyumluluk için aynı değer.")
    duration: float | None = Field(default=None, description="Medya süresi (saniye; video/audio; yoksa null).")
    width: int | None = Field(default=None, description="Video genişliği (piksel; yoksa null).")
    height: int | None = Field(default=None, description="Video yüksekliği (piksel; yoksa null).")
    has_video_attribute: bool = Field(default=False, description="`DocumentAttributeVideo` var mı?")


class MessageMedia(BaseModel):
    type: str | None = Field(description="`document`, `video`, `photo`, `webpage` veya medya yoksa `null`.")
    document: MediaDocument | None = None
    has_photo: bool = False


class MessageItem(BaseModel):
    id: int
    date: str | None = None
    sender_id: int | None = None
    text: str = ""
    reply_to: MessageReply | None = None
    media: MessageMedia | None = None


class MessagesData(BaseModel):
    items: list[MessageItem]
    count: int


class MessagesEnvelope(BaseModel):
    ok: bool = True
    data: MessagesData
    request_id: str
