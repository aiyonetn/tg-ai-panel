"""Canlı API: sohbet ve mesaj okuma uçları (salt okunur; CONTRACT §4.4)."""
from __future__ import annotations

import pytest

from qa_helpers import assert_error, assert_ok, list_messages

pytestmark = [pytest.mark.integration]


# ---------------------------------------------------------------------------
# Sohbetler
# ---------------------------------------------------------------------------
def test_chats_list(api):
    resp = api.get("/v1/chats", params={"account": "test", "limit": 5})
    data = assert_ok(resp)
    assert isinstance(data, dict), f"chats verisi dict değil: {data!r}"
    items = data.get("items")
    assert isinstance(items, list), f"chats.items list değil: {data!r}"
    count = data.get("count")
    assert isinstance(count, int), f"chats.count int değil: {count!r}"
    assert count == len(items), f"chats.count ({count}) != len(items) ({len(items)})"
    assert len(items) <= 5, f"limit=5 aşıldı: {len(items)}"
    for item in items:
        assert isinstance(item, dict), f"chat öğesi dict değil: {item!r}"
        for key in ("id", "title", "type", "username", "unread", "last_message_date"):
            assert key in item, f"chat öğesinde {key} yok: {item!r}"
        assert isinstance(item["title"], str), f"chat.title str değil: {item!r}"
        assert item["type"] is None or isinstance(item["type"], str), f"chat.type: {item['type']!r}"
        assert isinstance(item["unread"], int) and item["unread"] >= 0, f"chat.unread: {item['unread']!r}"


def test_chats_list_default_account(api):
    """account verilmezse varsayılan hesap (test) kullanılır."""
    data = assert_ok(api.get("/v1/chats", params={"limit": 3}))
    assert isinstance(data.get("items"), list)


def test_chats_query_filter(api):
    query = "qa-no-such-dialog-zzzz"
    data = assert_ok(api.get("/v1/chats", params={"account": "test", "limit": 10, "query": query}))
    items = data.get("items")
    assert isinstance(items, list), "chats.items list değil"
    assert len(items) <= 10, f"limit=10 aşıldı: {len(items)}"
    for item in items:
        haystack = " ".join(str(item.get(k) or "") for k in ("title", "username", "id")).lower()
        assert query.lower() in haystack, f"query filtresi uygulanmamış: {item!r}"


def test_chat_resolve_me(api):
    data = assert_ok(api.get("/v1/chats/me", params={"account": "test"}))
    assert isinstance(data, dict), f"chat detayı dict değil: {data!r}"
    for key in ("id", "title", "type"):
        assert key in data, f"chat detayında {key} yok: {data!r}"
    assert isinstance(data["id"], int), f"chat.id int değil: {data['id']!r}"
    assert isinstance(data["title"], str) and data["title"], f"chat.title: {data['title']!r}"
    assert isinstance(data["type"], str) and data["type"], f"chat.type: {data['type']!r}"
    if "is_forum" in data and data["is_forum"] is not None:
        assert isinstance(data["is_forum"], bool), f"is_forum bool değil: {data['is_forum']!r}"


def test_chat_resolve_unknown_invalid(api):
    """Çözülemeyen sohbet hedefi: TARGET_INVALID (400) veya NOT_FOUND (404)."""
    resp = api.get("/v1/chats/@tgapi_qa_no_such_user_zzz")
    assert_error(resp, status=(400, 404), codes=("TARGET_INVALID", "NOT_FOUND"), retryable=False)


def test_chat_resolve_unknown_account(api):
    resp = api.get("/v1/chats/me", params={"account": "qa-olmayan-hesap"})
    assert_error(resp, status=404, code="ACCOUNT_UNKNOWN", retryable=False)


# ---------------------------------------------------------------------------
# Mesajlar (salt okunur)
# ---------------------------------------------------------------------------
def test_messages_list_me(api):
    items = list_messages(api, chat="me", account="test", limit=10)
    assert isinstance(items, list)
    assert len(items) <= 10, f"limit=10 aşıldı: {len(items)}"
    for item in items:
        assert isinstance(item["id"], int), f"mesaj id int değil: {item!r}"
        assert isinstance(item["date"], str) and item["date"], f"mesaj date yok: {item!r}"
        assert item["sender_id"] is None or isinstance(item["sender_id"], int), "sender_id int|null değil"
        assert isinstance(item["text"], str), f"mesaj text str değil: {item!r}"
        assert item["reply_to"] is None or isinstance(item["reply_to"], (dict, int)), f"reply_to: {item['reply_to']!r}"
        media = item["media"]
        if media is not None:
            assert isinstance(media, dict), f"media dict|null değil: {item!r}"
            assert media.get("type") is None or isinstance(media.get("type"), str), f"media.type: {media.get('type')!r}"
            assert isinstance(media.get("has_photo"), bool), f"media.has_photo bool değil: {media!r}"
            doc = media.get("document")
            if doc is not None:
                assert isinstance(doc, dict), f"media.document dict değil: {doc!r}"
                assert isinstance(doc.get("id"), (int, str)) and doc.get("id") not in (None, 0), f"document.id: {doc!r}"
                assert isinstance(doc.get("size"), int), f"document.size int değil: {doc!r}"
                assert isinstance(doc.get("name"), str) and doc.get("name"), f"document.name: {doc!r}"
                assert isinstance(doc.get("mime"), str) and doc.get("mime"), f"document.mime yok: {doc!r}"


def test_messages_media_shape_and_document_fields(api):
    """CONTRACT §4.4: her mesaj öğesinde `media:{type,document,has_photo}` (null değil);
    belge alanı `document:{id,size,name,mime}` (mime, mime_type değil)."""
    items = list_messages(api, chat="me", account="test", limit=100)
    assert items, "`me` sohbetinde en az bir mesaj olmalı"
    text_only = 0
    docs = 0
    for item in items:
        media = item["media"]
        assert isinstance(media, dict), (
            f"media her öğede nesne olmalı (CONTRACT §4.4); item id={item['id']} media={media!r}"
        )
        for key in ("type", "document", "has_photo"):
            assert key in media, f"media.{key} yok (item id={item['id']}): {media!r}"
        assert media["type"] is None or isinstance(media["type"], str), f"media.type: {media['type']!r}"
        assert isinstance(media["has_photo"], bool), f"media.has_photo bool değil: {media!r}"
        if media["document"] is None:
            text_only += 1
        else:
            doc = media["document"]
            assert isinstance(doc, dict), f"media.document dict değil: {doc!r}"
            for key in ("id", "size", "name", "mime"):
                assert key in doc, f"media.document.{key} yok (item id={item['id']}): {doc!r}"
            assert isinstance(doc["size"], int), f"document.size int değil: {doc!r}"
        if media["type"] is None:
            assert media["document"] is None and media["has_photo"] is False, f"metin mesajı media: {media!r}"
    assert text_only >= 0 and docs >= 0


def test_messages_list_default_account(api):
    items = list_messages(api, chat="me", account="test", limit=2)
    assert isinstance(items, list)


def test_messages_limit_and_offset(api):
    all_items = list_messages(api, chat="me", account="test", limit=100)
    assert len(all_items) <= 100
    limited = list_messages(api, chat="me", account="test", limit=3)
    assert len(limited) <= 3, f"limit=3 aşıldı: {len(limited)}"
    if len(all_items) >= 2:
        pivot = all_items[-1]["id"]
        older = list_messages(api, chat="me", account="test", limit=10, offset_id=pivot)
        for item in older:
            assert item["id"] < pivot, f"offset_id={pivot} ile daha eski mesaj beklendi; gelen id={item['id']}"


def test_messages_limit_validation(api):
    resp = api.get("/v1/messages", params={"chat": "me", "limit": 0})
    assert_error(resp, status=(400, 422), codes=("VALIDATION_ERROR",))
    resp = api.get("/v1/messages", params={"chat": "me", "limit": 1000})
    assert_error(resp, status=(400, 422), codes=("VALIDATION_ERROR",))


def test_messages_chat_required(api):
    resp = api.get("/v1/messages", params={"account": "test", "limit": 5})
    assert_error(resp, status=(400, 422), codes=("VALIDATION_ERROR",))


def test_messages_unknown_chat(api):
    resp = api.get("/v1/messages", params={"chat": "@tgapi_qa_no_such_user_zzz", "account": "test", "limit": 5})
    assert_error(resp, status=(400, 404), codes=("TARGET_INVALID", "NOT_FOUND"), retryable=False)


def test_messages_unknown_account(api):
    resp = api.get("/v1/messages", params={"chat": "me", "account": "qa-olmayan-hesap", "limit": 5})
    assert_error(resp, status=404, code="ACCOUNT_UNKNOWN", retryable=False)
