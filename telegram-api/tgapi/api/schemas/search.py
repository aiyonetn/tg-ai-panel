"""Arama (§13) şemaları."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .chat import ChatProfile, MessageItem


class SearchChatBrief(BaseModel):
    """Arama öğesindeki sohbet özeti."""

    id: int
    title: str
    type: Literal["user", "bot", "group", "supergroup", "channel"]
    username: str | None = None


class SearchScope(BaseModel):
    """Arama kapsamı."""

    model_config = ConfigDict(populate_by_name=True)
    global_: bool = Field(alias="global", description="`true` ise sohbet filtresi yok (tüm sohbetler).")
    chat: ChatProfile | None = None
    topic: int | None = None


class SearchItem(BaseModel):
    """Tek arama sonucu: sohbet özeti + `MessageItem`."""

    chat: SearchChatBrief
    message: MessageItem


class SearchData(BaseModel):
    query: str
    scope: SearchScope
    items: list[SearchItem]
    count: int


class SearchEnvelope(BaseModel):
    ok: bool = True
    data: SearchData
    request_id: str
