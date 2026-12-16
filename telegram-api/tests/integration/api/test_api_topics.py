"""Canlı API: forum topic (konu) okuma uçları + OpenAPI şema/path envanteri (CONTRACT §10).

Kapsam:
- `GET /v1/chats/{chat}/topics`: Regular Show (`-1003930719892`) 9 öğe / `count=8`,
  Adventure Time (`-1004499591562`) 13 öğe / `count=12`; `q` araması, `limit`,
  doğrulama, hesap hatası.
- `GET /v1/chats/{chat}/topics/{topic_id}`: 180 (`"🎬 Sezon 07"`, `top_message=256`),
  154 (`"🎬 Sezon 06"`, `top_message=255`), 404 `TOPIC_NOT_FOUND`, 422 doğrulama.
- `GET /v1/messages?...&topic=`: `topic=154` → [255, 254, 179]; `topic=180` →
  [256, 216, 215]; `topic=2` → [247, 13, 12]; `topic` yok → eski normal liste.
- Forum olmayan sohbet (`-1004394009245`) ve `me` → 400 `NOT_A_FORUM`; bilinmeyen
  sohbet → 400/404 zarfı; anahtarsız → 401; `account=yok` → 404 `ACCOUNT_UNKNOWN`.
- OpenAPI: 40 path / 46 işlem (topic + feature + accounts/session + message actions +
  chat admin + bulk forward dahil), 5 topic şeması, `/v1/messages` `topic` parametresi.
- Regresyon: health (`name="TG AI Panel"`), chats, `messages?chat=me`, openapi, auth 401.

Kurallar (CONTRACT §10.6): Bu dosyadaki canlı okuma istekleri GET'tir; gruplara mesaj
GÖNDERİLMEZ, HTTP DELETE metodu yoktur (mesaj silme ancak bilinçli
`POST /v1/messages/delete` çağrısıyla yapılır), `a` hesabı kullanılmaz, yalnızca `test`
hesabı. Test grupları statiktir; mesaj gönderilmediği için beklenen ID/sıralar sabittir.
"""
from __future__ import annotations

import re
from datetime import datetime

import pytest

from qa_helpers import assert_error, assert_ok

pytestmark = [pytest.mark.integration]

RS_CHAT = "-1003930719892"       # Regular Show (forum)
AT_CHAT = "-1004499591562"       # Adventure Time (forum)
NON_FORUM_CHAT = "-1004394009245"  # forum olmayan sohbet
UNKNOWN_CHAT = "-1009999999999"
UNKNOWN_USERNAME = "@yok_boyle_kullanici_xyz"

TOPIC_FIELDS = (
    "id",
    "title",
    "top_message",
    "unread_count",
    "closed",
    "pinned",
    "hidden",
    "date",
    "icon_color",
)
CHAT_FIELDS = ("id", "title", "type", "username", "is_forum")
MESSAGE_FIELDS = ("id", "date", "sender_id", "text", "reply_to", "media")
CHAT_TYPES = ("user", "bot", "group", "supergroup", "channel")
ISO_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|\+00:00)$")

# Telegram'ın döndürdüğü sıra: top_message azalan (General dahil; General items'ın
# sonunda veya başında olabilir — burada canlı verideki sabit sıra doğrulanır).
RS_TOPIC_ORDER = [180, 154, 117, 43, 14, 2, 217, 81, 1]
RS_TOPIC_TITLES = {
    180: "🎬 Sezon 07",
    154: "🎬 Sezon 06",
    117: "🎬 Sezon 05",
    43: "🎬 Sezon 03",
    14: "🎬 Sezon 02",
    2: "🎬 Sezon 01",
    217: "🎬 Sezon 08",
    81: "🎬 Sezon 04",
    1: "General",
}
RS_TOP_MESSAGES = {
    180: 256,
    154: 255,
    117: 253,
    43: 251,
    14: 248,
    2: 247,
    217: 245,
    81: 116,
    1: 1,
}

AT_TOPIC_ORDER = [1, 316, 300, 285, 269, 240, 213, 168, 114, 86, 58, 30, 2]
AT_TOPIC_TITLES = {
    1: "General",
    316: "🎬 Ekstralar (Extras)",
    300: "🎬 Sezon 00 (Kısa Bölümler)",
    285: "🎬 Sezon 10",
    269: "🎬 Sezon 09",
    240: "🎬 Sezon 08",
    213: "🎬 Sezon 07",
    168: "🎬 Sezon 06",
    114: "🎬 Sezon 05",
    86: "🎬 Sezon 04",
    58: "🎬 Sezon 03",
    30: "🎬 Sezon 02",
    2: "🎬 Sezon 01",
}


# ---------------------------------------------------------------------------
# Şekil doğrulayıcılar
# ---------------------------------------------------------------------------
def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def assert_chat_profile(chat, *, chat_id: int, is_forum: bool = True) -> dict:
    """CONTRACT §10.1 `data.chat`: id, title, type, username, is_forum."""
    assert isinstance(chat, dict), f"chat dict değil: {chat!r}"
    for key in CHAT_FIELDS:
        assert key in chat, f"chat.{key} alanı yok: {chat!r}"
    assert _is_int(chat["id"]) and chat["id"] == chat_id, f"chat.id {chat_id} beklendi: {chat['id']!r}"
    assert isinstance(chat["title"], str) and chat["title"], f"chat.title geçersiz: {chat['title']!r}"
    assert chat["type"] in CHAT_TYPES, f"chat.type beklenmedik: {chat['type']!r}"
    assert chat["username"] is None or isinstance(chat["username"], str), f"chat.username: {chat['username']!r}"
    assert isinstance(chat["is_forum"], bool), f"chat.is_forum bool değil: {chat['is_forum']!r}"
    assert chat["is_forum"] is is_forum, f"chat.is_forum {is_forum} beklendi: {chat['is_forum']!r}"
    return chat


def assert_topic_item(topic, *, where: str = "") -> dict:
    """CONTRACT §10.1 `TopicItem` alanları ve tipleri."""
    assert isinstance(topic, dict), f"{where}: topic dict değil: {topic!r}"
    for key in TOPIC_FIELDS:
        assert key in topic, f"{where}: topic.{key} alanı yok: {topic!r}"
    assert _is_int(topic["id"]) and topic["id"] >= 1, f"{where}: topic.id: {topic['id']!r}"
    assert isinstance(topic["title"], str) and topic["title"], f"{where}: topic.title: {topic['title']!r}"
    assert _is_int(topic["top_message"]) and topic["top_message"] >= 0, (
        f"{where}: topic.top_message int değil: {topic['top_message']!r}"
    )
    assert _is_int(topic["unread_count"]) and topic["unread_count"] >= 0, (
        f"{where}: topic.unread_count int>=0 değil: {topic['unread_count']!r}"
    )
    for key in ("closed", "pinned", "hidden"):
        assert isinstance(topic[key], bool), f"{where}: topic.{key} bool değil: {topic[key]!r}"
    date = topic["date"]
    if date is not None:
        assert isinstance(date, str), f"{where}: topic.date str|null değil: {date!r}"
        assert ISO_UTC_RE.match(date), f"{where}: topic.date ISO-8601 UTC değil: {date!r}"
        datetime.fromisoformat(date.replace("Z", "+00:00"))
    assert _is_int(topic["icon_color"]), f"{where}: topic.icon_color int değil: {topic['icon_color']!r}"
    return topic


def assert_topics_data(data, *, chat_id: int, count: int, length: int) -> dict:
    """`data`: {chat, items, count}; count Telegram toplamı, items General dahil olabilir."""
    assert isinstance(data, dict), f"topics data dict değil: {data!r}"
    for key in ("chat", "items", "count"):
        assert key in data, f"topics data.{key} yok: {data!r}"
    assert_chat_profile(data["chat"], chat_id=chat_id, is_forum=True)
    assert isinstance(data["items"], list), f"topics items list değil: {data['items']!r}"
    for idx, item in enumerate(data["items"]):
        assert_topic_item(item, where=f"items[{idx}]")
    assert _is_int(data["count"]), f"topics count int değil: {data['count']!r}"
    assert data["count"] == count, f"topics count {count} beklendi, gelen {data['count']}"
    assert len(data["items"]) == length, f"topics items {length} öğe beklendi, gelen {len(data['items'])}"
    return data


def reply_targets(item: dict) -> set[int]:
    """Mesajın `reply_to` alanındaki konu/mesaj ID'leri (`reply_to_msg_id` / `reply_to_top_id`)."""
    reply_to = item.get("reply_to")
    if isinstance(reply_to, dict):
        targets: set[int] = set()
        for key in ("reply_to_msg_id", "reply_to_top_id"):
            value = reply_to.get(key)
            if _is_int(value):
                targets.add(value)
        return targets
    if _is_int(reply_to):
        return {reply_to}
    return set()


def assert_message_item(item) -> dict:
    """CONTRACT §4.4 mesaj öğesi (topic filtreli listede de aynı şekil)."""
    assert isinstance(item, dict), f"mesaj dict değil: {item!r}"
    for key in MESSAGE_FIELDS:
        assert key in item, f"mesajda {key} yok: {item!r}"
    assert _is_int(item["id"]) and item["id"] >= 1, f"mesaj.id: {item['id']!r}"
    assert isinstance(item["date"], str) and item["date"], f"mesaj.date: {item['date']!r}"
    assert item["sender_id"] is None or _is_int(item["sender_id"]), f"mesaj.sender_id: {item['sender_id']!r}"
    assert isinstance(item["text"], str), f"mesaj.text str değil: {item['text']!r}"
    reply_to = item["reply_to"]
    assert reply_to is None or isinstance(reply_to, (dict, int)), f"mesaj.reply_to: {reply_to!r}"
    media = item["media"]
    assert isinstance(media, dict), f"mesaj.media nesne olmalı: {media!r}"
    for key in ("type", "document", "has_photo"):
        assert key in media, f"mesaj.media.{key} yok: {media!r}"
    assert media["type"] is None or isinstance(media["type"], str), f"media.type: {media['type']!r}"
    assert isinstance(media["has_photo"], bool), f"media.has_photo bool değil: {media!r}"
    document = media["document"]
    if document is not None:
        assert isinstance(document, dict), f"media.document dict değil: {document!r}"
        for key in ("id", "size", "name", "mime"):
            assert key in document, f"media.document.{key} yok: {document!r}"
        assert _is_int(document["size"]), f"media.document.size int değil: {document!r}"
    return item


def _assert_messages_envelope(data, *, expected_ids=None, limit=None):
    assert isinstance(data, dict), f"messages data dict değil: {data!r}"
    assert set(data.keys()) == {"items", "count"}, (
        f"messages yanıt şekli değişmemeli ({{items, count}}); gelen anahtarlar: {sorted(data)}"
    )
    items = data["items"]
    assert isinstance(items, list), f"messages.items list değil: {data!r}"
    assert _is_int(data["count"]), f"messages.count int değil: {data['count']!r}"
    assert data["count"] == len(items), f"messages.count ({data['count']}) != len(items) ({len(items)})"
    if limit is not None:
        assert len(items) <= limit, f"limit={limit} aşıldı: {len(items)}"
    for idx, item in enumerate(items):
        assert_message_item(item)
    if expected_ids is not None:
        assert [item["id"] for item in items] == expected_ids, (
            f"mesaj ID'leri {expected_ids} beklendi, gelen {[item['id'] for item in items]}"
        )
    return items


# ===========================================================================
# 1) TOPIC LİSTESİ
# ===========================================================================
def test_topics_list_regular_show(api):
    """Regular Show: 9 öğe (General id=1 + 8 sezon), count=8, chat forum."""
    resp = api.get(f"/v1/chats/{RS_CHAT}/topics", params={"account": "test"})
    data = assert_ok(resp)
    assert_topics_data(data, chat_id=int(RS_CHAT), count=8, length=9)
    items = data["items"]
    ids = [item["id"] for item in items]
    assert ids == RS_TOPIC_ORDER, f"topic sırası (Telegram) {RS_TOPIC_ORDER} beklendi, gelen {ids}"
    titles = {item["id"]: item["title"] for item in items}
    assert titles == RS_TOPIC_TITLES, f"topic başlıkları beklenmedik: {titles}"
    tops = {item["id"]: item["top_message"] for item in items}
    assert tops == RS_TOP_MESSAGES, f"topic top_message değerleri beklenmedik: {tops}"
    general = next(item for item in items if item["id"] == 1)
    assert general["title"] == "General", f"General başlığı: {general['title']!r}"
    assert general["top_message"] == 1, f"General top_message: {general['top_message']!r}"
    # icon_color / date alanları tüm öğelerde dolu (veri gözlemi; tip validatörü yukarıda)
    for item in items:
        assert item["date"] is not None, f"topic.date null geldi (id={item['id']}): {item!r}"
        assert isinstance(item["icon_color"], int) and item["icon_color"] >= 0, (
            f"icon_color: {item['icon_color']!r}"
        )


def test_topics_list_regular_show_default_account(api):
    """`account` verilmezse varsayılan hesap (test) kullanılır; aynı liste döner."""
    data = assert_ok(api.get(f"/v1/chats/{RS_CHAT}/topics"))
    assert_topics_data(data, chat_id=int(RS_CHAT), count=8, length=9)
    assert [item["id"] for item in data["items"]] == RS_TOPIC_ORDER


def test_topics_list_regular_show_q_filter(api):
    """`q=Sezon 07` yalnız eşleşen konuyu (180) döndürür; q büyük/küçük harf duyarsız."""
    data = assert_ok(
        api.get(f"/v1/chats/{RS_CHAT}/topics", params={"account": "test", "q": "Sezon 07"})
    )
    assert_topics_data(data, chat_id=int(RS_CHAT), count=1, length=1)
    assert data["items"][0]["id"] == 180
    assert data["items"][0]["title"] == "🎬 Sezon 07"
    # küçük harfli arama da aynı sonucu verir
    lower = assert_ok(
        api.get(f"/v1/chats/{RS_CHAT}/topics", params={"account": "test", "q": "sezon 07"})
    )
    assert [item["id"] for item in lower["items"]] == [180]
    assert lower["count"] == 1


def test_topics_list_q_empty_and_no_match(api):
    """`q=""` yok sayılır (tam liste); eşleşmeyen q → boş items, count=0."""
    empty_q = assert_ok(
        api.get(f"/v1/chats/{RS_CHAT}/topics", params={"account": "test", "q": ""})
    )
    assert_topics_data(empty_q, chat_id=int(RS_CHAT), count=8, length=9)
    assert [item["id"] for item in empty_q["items"]] == RS_TOPIC_ORDER
    no_match = assert_ok(
        api.get(
            f"/v1/chats/{RS_CHAT}/topics",
            params={"account": "test", "q": "qa-boyle-bir-konu-basligi-yok-zzzz"},
        )
    )
    assert_topics_data(no_match, chat_id=int(RS_CHAT), count=0, length=0)
    assert no_match["items"] == []


def test_topics_list_limit(api):
    """`limit=3` en fazla 3 öğe döndürür; `count` Telegram'ın toplam sayısıdır (8)."""
    data = assert_ok(
        api.get(f"/v1/chats/{RS_CHAT}/topics", params={"account": "test", "limit": 3})
    )
    assert_topics_data(data, chat_id=int(RS_CHAT), count=8, length=3)
    assert [item["id"] for item in data["items"]] == [180, 154, 117]
    one = assert_ok(
        api.get(f"/v1/chats/{RS_CHAT}/topics", params={"account": "test", "limit": 1})
    )
    assert_topics_data(one, chat_id=int(RS_CHAT), count=8, length=1)
    assert one["items"][0]["id"] == 180


@pytest.mark.parametrize("limit", [0, 101, -1, "abc"])
def test_topics_list_limit_validation(api, limit):
    """CONTRACT §10.1: `limit` 1..100; dışı/geçersiz → 422 VALIDATION_ERROR zarfı."""
    resp = api.get(f"/v1/chats/{RS_CHAT}/topics", params={"account": "test", "limit": limit})
    assert_error(resp, status=422, code="VALIDATION_ERROR", retryable=False)


def test_topics_list_adventure_time(api):
    """Adventure Time: 13 öğe (General + Extras + 11 sezon), count=12."""
    data = assert_ok(
        api.get(f"/v1/chats/{AT_CHAT}/topics", params={"account": "test"})
    )
    assert_topics_data(data, chat_id=int(AT_CHAT), count=12, length=13)
    items = data["items"]
    ids = [item["id"] for item in items]
    assert ids == AT_TOPIC_ORDER, f"AT topic sırası {AT_TOPIC_ORDER} beklendi, gelen {ids}"
    titles = {item["id"]: item["title"] for item in items}
    assert titles == AT_TOPIC_TITLES, f"AT topic başlıkları beklenmedik: {titles}"
    # Task-11'de öne çıkan kimlikler
    for topic_id, token in (
        (316, "Extras"),
        (300, "Sezon 00"),
        (285, "Sezon 10"),
        (2, "Sezon 01"),
        (30, "Sezon 02"),
        (58, "Sezon 03"),
        (86, "Sezon 04"),
        (114, "Sezon 05"),
        (168, "Sezon 06"),
        (213, "Sezon 07"),
        (240, "Sezon 08"),
        (269, "Sezon 09"),
    ):
        assert topic_id in titles, f"AT listesinde topic {topic_id} yok: {ids}"
        assert token in titles[topic_id], f"topic {topic_id} başlığında {token!r} yok: {titles[topic_id]!r}"
    general = next(item for item in items if item["id"] == 1)
    assert general["title"] == "General"


def test_topics_list_non_forum_400(api):
    """Forum olmayan sohbet ve `me`: 400 NOT_A_FORUM, retryable=false."""
    for chat in (NON_FORUM_CHAT, "me"):
        resp = api.get(f"/v1/chats/{chat}/topics", params={"account": "test"})
        body = assert_error(resp, status=400, code="NOT_A_FORUM", retryable=False)
        message = body["error"]["message"]
        assert "forum" in message.lower(), f"{chat}: NOT_A_FORUM mesajı: {message!r}"
        assert "Sohbet forum grubu değil" in message, (
            f"{chat}: CONTRACT §10.4 mesajı 'Sohbet forum grubu değil' bekleniyordu: {message!r}"
        )


@pytest.mark.parametrize(
    "path",
    [
        f"/v1/chats/{UNKNOWN_CHAT}/topics",
        f"/v1/chats/{UNKNOWN_USERNAME}/topics",
        f"/v1/chats/{UNKNOWN_CHAT}/topics/180",
        f"/v1/chats/{UNKNOWN_USERNAME}/topics/180",
    ],
)
def test_topics_unknown_chat(api, path):
    """Bilinmeyen sohbet hedefi mevcut çözümleme hatasını korur: 400/404 zarfı."""
    resp = api.get(path, params={"account": "test"})
    body = assert_error(resp, status=(400, 404), codes=("TARGET_INVALID", "NOT_FOUND"), retryable=False)
    assert isinstance(body["error"]["message"], str) and body["error"]["message"]


@pytest.mark.parametrize(
    "path,params",
    [
        (f"/v1/chats/{RS_CHAT}/topics", {"account": "yok"}),
        (f"/v1/chats/{RS_CHAT}/topics/180", {"account": "yok"}),
        ("/v1/messages", {"chat": RS_CHAT, "topic": 154, "limit": 3, "account": "yok"}),
    ],
)
def test_topics_unknown_account_404(api, path, params):
    """`account=yok` → 404 ACCOUNT_UNKNOWN (yeni uçlarda da mevcut hesap kuralı)."""
    resp = api.get(path, params=params)
    assert_error(resp, status=404, code="ACCOUNT_UNKNOWN", retryable=False)


# ===========================================================================
# 2) TEK KONU (DETAIL)
# ===========================================================================
def test_topic_detail_regular_show_180(api):
    """`/topics/180` → 200; `topic.title="🎬 Sezon 07"`, `top_message=256`, chat forum."""
    resp = api.get(f"/v1/chats/{RS_CHAT}/topics/180", params={"account": "test"})
    data = assert_ok(resp)
    assert isinstance(data, dict), f"topic detail data dict değil: {data!r}"
    assert set(data.keys()) == {"chat", "topic"}, f"topic detail anahtarları: {sorted(data)}"
    assert_chat_profile(data["chat"], chat_id=int(RS_CHAT), is_forum=True)
    topic = assert_topic_item(data["topic"], where="detail.topic")
    assert topic["id"] == 180, f"topic.id: {topic['id']!r}"
    assert topic["title"] == "🎬 Sezon 07", f"topic.title: {topic['title']!r}"
    assert topic["top_message"] == 256, f"topic.top_message: {topic['top_message']!r}"
    # Detay öğesi listedeki aynı konuyla alan alan aynı olmalı (tek kaynak: Telegram)
    listing = assert_ok(api.get(f"/v1/chats/{RS_CHAT}/topics", params={"account": "test"}))
    listed = next(item for item in listing["items"] if item["id"] == 180)
    for key in TOPIC_FIELDS:
        assert topic[key] == listed[key], (
            f"detail.topic.{key}={topic[key]!r} liste öğesiyle uyuşmuyor: {listed[key]!r}"
        )


def test_topic_detail_regular_show_154(api):
    """`/topics/154` → 200; `"🎬 Sezon 06"`, `top_message=255`."""
    data = assert_ok(api.get(f"/v1/chats/{RS_CHAT}/topics/154", params={"account": "test"}))
    assert_chat_profile(data["chat"], chat_id=int(RS_CHAT), is_forum=True)
    topic = assert_topic_item(data["topic"], where="detail.topic")
    assert topic["id"] == 154
    assert topic["title"] == "🎬 Sezon 06"
    assert topic["top_message"] == 255


def test_topic_detail_general(api):
    """`/topics/1` → General (id=1, top_message=1); General listeyle tutarlı."""
    data = assert_ok(api.get(f"/v1/chats/{RS_CHAT}/topics/1", params={"account": "test"}))
    topic = assert_topic_item(data["topic"], where="detail.topic")
    assert topic["id"] == 1
    assert topic["title"] == "General"
    assert topic["top_message"] == 1


def test_topic_detail_not_found_404(api):
    """`/topics/999999` → 404 TOPIC_NOT_FOUND, retryable=false, mesaj sözleşmeye uygun."""
    resp = api.get(f"/v1/chats/{RS_CHAT}/topics/999999", params={"account": "test"})
    body = assert_error(resp, status=404, code="TOPIC_NOT_FOUND", retryable=False)
    message = body["error"]["message"]
    assert "Forum konusu bulunamadı" in message, (
        f"CONTRACT §10.4 mesajı 'Forum konusu bulunamadı' bekleniyordu: {message!r}"
    )


@pytest.mark.parametrize("topic_id", ["abc", "0", "-5", "1.5"])
def test_topic_detail_invalid_id_422(api, topic_id):
    """`topic_id` int >= 1 olmalı; `abc`/0/-5 → 422 VALIDATION_ERROR zarfı (FastAPI)."""
    resp = api.get(f"/v1/chats/{RS_CHAT}/topics/{topic_id}", params={"account": "test"})
    assert_error(resp, status=422, code="VALIDATION_ERROR", retryable=False)


def test_topic_detail_non_forum_400(api):
    """Forum olmayan sohbet ve `me` için detay ucu: 400 NOT_A_FORUM."""
    for chat, topic_id in ((NON_FORUM_CHAT, 180), ("me", 1)):
        resp = api.get(f"/v1/chats/{chat}/topics/{topic_id}", params={"account": "test"})
        body = assert_error(resp, status=400, code="NOT_A_FORUM", retryable=False)
        assert "Sohbet forum grubu değil" in body["error"]["message"]


# ===========================================================================
# 3) MESAJLAR + `topic` FİLTRESİ
# ===========================================================================
def test_messages_topic_154(api):
    """`topic=154&limit=3` → [255, 254, 179]; her mesajın reply_to'su 154 (Sezon 06)."""
    data = assert_ok(
        api.get(
            "/v1/messages",
            params={"chat": RS_CHAT, "account": "test", "topic": 154, "limit": 3},
        )
    )
    items = _assert_messages_envelope(data, expected_ids=[255, 254, 179], limit=3)
    for item in items:
        targets = reply_targets(item)
        assert 154 in targets, f"mesaj {item['id']} reply_to'su 154 değil: {item['reply_to']!r}"
        assert targets <= {154}, f"mesaj {item['id']} reply_to'sunda başka konu var: {item['reply_to']!r}"
    assert "S06E09" in items[0]["text"], f"255 metni Sezon 06 değil: {items[0]['text'][:80]!r}"
    assert "S06E28" in items[2]["text"], f"179 metni Sezon 06 değil: {items[2]['text'][:80]!r}"


def test_messages_topic_180(api):
    """`topic=180&limit=3` → [256, 216, 215]; her mesajın reply_to'su 180 (Sezon 07)."""
    data = assert_ok(
        api.get(
            "/v1/messages",
            params={"chat": RS_CHAT, "account": "test", "topic": 180, "limit": 3},
        )
    )
    items = _assert_messages_envelope(data, expected_ids=[256, 216, 215], limit=3)
    for item in items:
        targets = reply_targets(item)
        assert 180 in targets, f"mesaj {item['id']} reply_to'su 180 değil: {item['reply_to']!r}"
        assert targets <= {180}, f"mesaj {item['id']} reply_to'sunda başka konu var: {item['reply_to']!r}"
        assert "S07" in item["text"], f"mesaj {item['id']} metni Sezon 07 değil: {item['text'][:60]!r}"


def test_messages_topic_2(api):
    """`topic=2&limit=3` → [247, 13, 12]; her mesajın reply_to'su 2 (Sezon 01)."""
    data = assert_ok(
        api.get(
            "/v1/messages",
            params={"chat": RS_CHAT, "account": "test", "topic": 2, "limit": 3},
        )
    )
    items = _assert_messages_envelope(data, expected_ids=[247, 13, 12], limit=3)
    for item in items:
        targets = reply_targets(item)
        assert 2 in targets, f"mesaj {item['id']} reply_to'su 2 değil: {item['reply_to']!r}"
        assert targets <= {2}, f"mesaj {item['id']} reply_to'sunda başka konu var: {item['reply_to']!r}"
        assert "S01" in item["text"], f"mesaj {item['id']} metni Sezon 01 değil: {item['text'][:60]!r}"


def test_messages_topic_pagination_offset_id(api):
    """`topic=154&offset_id=179&limit=3` → sonraki sayfa [178, 177, 176]; hepsi 154."""
    data = assert_ok(
        api.get(
            "/v1/messages",
            params={
                "chat": RS_CHAT,
                "account": "test",
                "topic": 154,
                "limit": 3,
                "offset_id": 179,
            },
        )
    )
    items = _assert_messages_envelope(data, expected_ids=[178, 177, 176], limit=3)
    for item in items:
        assert 154 in reply_targets(item), f"mesaj {item['id']} reply_to: {item['reply_to']!r}"
    assert all(item["id"] < 179 for item in items), "offset_id=179 ile daha eski mesajlar beklendi"


def test_messages_without_topic_unchanged(api):
    """`topic` yoksa davranış eski gibi: [256, 255, 254] (farklı konular karışık) ve aynı şekil."""
    data = assert_ok(
        api.get("/v1/messages", params={"chat": RS_CHAT, "account": "test", "limit": 3})
    )
    items = _assert_messages_envelope(data, expected_ids=[256, 255, 254], limit=3)
    # 256 → konu 180, 255/254 → konu 154: filtresiz listede birden fazla konu görünür
    assert 180 in reply_targets(items[0]), f"256 reply_to: {items[0]['reply_to']!r}"
    assert 154 in reply_targets(items[1]) and 154 in reply_targets(items[2])
    topics_seen = set().union(*(reply_targets(item) for item in items))
    assert {154, 180} <= topics_seen, f"filtresiz listede konular: {topics_seen}"


def test_messages_topic_non_forum_400(api):
    """`topic` forum olmayan sohbette / `me`'de: 400 NOT_A_FORUM, retryable=false."""
    for chat, topic in ((NON_FORUM_CHAT, 154), ("me", 1)):
        resp = api.get(
            "/v1/messages",
            params={"chat": chat, "account": "test", "topic": topic, "limit": 3},
        )
        body = assert_error(resp, status=400, code="NOT_A_FORUM", retryable=False)
        assert "forum" in body["error"]["message"].lower()
        assert "Sohbet forum grubu değil" in body["error"]["message"]


@pytest.mark.parametrize("topic", [0, -1, "abc"])
def test_messages_topic_validation_422(api, topic):
    """`topic` int >= 1 olmalı; 0/-1/abc → 422 VALIDATION_ERROR zarfı."""
    resp = api.get(
        "/v1/messages",
        params={"chat": RS_CHAT, "account": "test", "topic": topic, "limit": 3},
    )
    assert_error(resp, status=422, code="VALIDATION_ERROR", retryable=False)


def test_messages_topic_errors_request_id(api):
    """Hata zarfında request_id + X-Request-ID başlığı yeni uçlarda da tutarlı."""
    rid = "qa-topics-err-0001"
    resp = api.get(
        f"/v1/chats/{RS_CHAT}/topics/999999",
        params={"account": "test"},
        headers={"X-Request-ID": rid},
    )
    body = assert_error(resp, status=404, code="TOPIC_NOT_FOUND", retryable=False)
    assert body["request_id"] == rid, f"X-Request-ID yankılanmadı: {body['request_id']!r}"
    assert resp.headers.get("x-request-id") == rid

    rid2 = "qa-topics-err-0002"
    resp = api.get(
        f"/v1/chats/{NON_FORUM_CHAT}/topics",
        params={"account": "test"},
        headers={"X-Request-ID": rid2},
    )
    body = assert_error(resp, status=400, code="NOT_A_FORUM", retryable=False)
    assert body["request_id"] == rid2
    assert resp.headers.get("x-request-id") == rid2


# ===========================================================================
# 4) AUTH / SALT OKUNURLUK
# ===========================================================================
@pytest.mark.parametrize(
    "path",
    [
        f"/v1/chats/{RS_CHAT}/topics",
        f"/v1/chats/{RS_CHAT}/topics/180",
        f"/v1/messages?chat={RS_CHAT}&topic=154&limit=3",
    ],
)
def test_topics_require_auth_401(http, path):
    """Anahtarsız istek (X-API-Key/Bearer yok): 401 UNAUTHORIZED zarfı."""
    resp = http.get(path)
    assert_error(resp, status=401, code="UNAUTHORIZED", retryable=False)


def test_topics_bearer_auth_allowed(bearer):
    """`Authorization: Bearer <key>` yeni topic uçlarında da geçerli."""
    data = assert_ok(bearer.get(f"/v1/chats/{RS_CHAT}/topics", params={"account": "test"}))
    assert_topics_data(data, chat_id=int(RS_CHAT), count=8, length=9)
    detail = assert_ok(bearer.get(f"/v1/chats/{RS_CHAT}/topics/180", params={"account": "test"}))
    assert detail["topic"]["id"] == 180


@pytest.mark.parametrize(
    "method,path",
    [
        ("PUT", f"/v1/chats/{RS_CHAT}/topics"),
        ("PATCH", f"/v1/chats/{RS_CHAT}/topics"),
        ("DELETE", f"/v1/chats/{RS_CHAT}/topics"),
        ("POST", f"/v1/chats/{RS_CHAT}/topics/180"),
        ("DELETE", f"/v1/chats/{RS_CHAT}/topics/180"),
    ],
)
def test_topics_unsupported_method_not_allowed(api, method, path):
    """Topic uçlarında tanımsız metotlar (POST create / PATCH edit hariç) 405 zarfı döner."""
    resp = api.request(method, path, json={} if method in ("POST", "PUT", "PATCH") else None)
    assert resp.status_code == 405, f"{method} {path}: 405 beklendi, gelen {resp.status_code}"
    assert_error(resp, status=405)


# ===========================================================================
# 5) OPENAPI: 40 PATH / 46 İŞLEM, YENİ ŞEMALAR, `/v1/messages` `topic` PARAMETRESİ
# ===========================================================================
OLD_PATHS = {
    "/v1/health",
    "/v1/accounts",
    "/v1/accounts/{account}",
    "/v1/uploads",
    "/v1/messages",
    "/v1/jobs",
    "/v1/jobs/{job_id}",
    "/v1/jobs/{job_id}/wait",
    "/v1/jobs/{job_id}/cancel",
    "/v1/jobs/{job_id}/retry",
    "/v1/chats",
    "/v1/chats/{chat}",
}
TOPIC_LIST_PATH = "/v1/chats/{chat}/topics"
TOPIC_DETAIL_PATH = "/v1/chats/{chat}/topics/{topic_id}"
TOPIC_PATHS = (TOPIC_LIST_PATH, TOPIC_DETAIL_PATH)
# CONTRACT §11–§16 (feature eki): 8 yeni path; §18 (forward) 1; §19 (albums) 1;
# Wave 1: accounts/session 7, message actions 3, chat admin 5, bulk forward 1.
# Toplam: 12 eski + 2 topic + 26 feature = 40 path.
# İşlem sayısı: 12 eski path (13 işlem; /v1/accounts artık GET+POST → 14) + topic 2 GET
# + topic yeni POST/PATCH (2) + feature 10 + accounts/session 7 + message actions 3
# + chat admin 5 + bulk forward 1 = 46 işlem.
FEATURE_PATHS = {
    "/v1/search",
    "/v1/uploads/precheck",
    "/v1/downloads",
    "/v1/forward",
    "/v1/forward/bulk",
    "/v1/albums",
    "/v1/webhooks",
    "/v1/webhooks/{webhook_id}",
    "/v1/webhooks/{webhook_id}/test",
    "/v1/webhooks/{webhook_id}/deliveries",
    "/v1/jobs/{job_id}/events",
    "/v1/accounts/{account}/remove",
    "/v1/accounts/{account}/status",
    "/v1/accounts/{account}/login/send-code",
    "/v1/accounts/{account}/login/verify",
    "/v1/accounts/{account}/login/qr/start",
    "/v1/accounts/{account}/login/qr/{login_id}",
    "/v1/accounts/{account}/logout",
    "/v1/messages/edit",
    "/v1/messages/delete",
    "/v1/messages/react",
    "/v1/chats/join",
    "/v1/chats/leave",
    "/v1/chats/{chat}/participants",
    "/v1/chats/{chat}/invite",
    "/v1/chats/{chat}/pin",
}
FEATURE_METHODS = {
    "/v1/search": {"get"},
    "/v1/uploads/precheck": {"post"},
    "/v1/downloads": {"post"},
    "/v1/forward": {"post"},
    "/v1/forward/bulk": {"post"},
    "/v1/albums": {"post"},
    "/v1/webhooks": {"get", "post"},
    "/v1/webhooks/{webhook_id}": {"get", "patch"},
    "/v1/webhooks/{webhook_id}/test": {"post"},
    "/v1/webhooks/{webhook_id}/deliveries": {"get"},
    "/v1/jobs/{job_id}/events": {"get"},
    "/v1/accounts/{account}/remove": {"post"},
    "/v1/accounts/{account}/status": {"get"},
    "/v1/accounts/{account}/login/send-code": {"post"},
    "/v1/accounts/{account}/login/verify": {"post"},
    "/v1/accounts/{account}/login/qr/start": {"post"},
    "/v1/accounts/{account}/login/qr/{login_id}": {"get"},
    "/v1/accounts/{account}/logout": {"post"},
    "/v1/messages/edit": {"post"},
    "/v1/messages/delete": {"post"},
    "/v1/messages/react": {"post"},
    "/v1/chats/join": {"post"},
    "/v1/chats/leave": {"post"},
    "/v1/chats/{chat}/participants": {"get"},
    "/v1/chats/{chat}/invite": {"post"},
    "/v1/chats/{chat}/pin": {"post"},
}
TOTAL_PATHS = 40
TOTAL_OPERATIONS = 46


def _openapi_doc(http) -> dict:
    resp = http.get("/openapi.json")
    assert resp.status_code == 200, f"/openapi.json HTTP {resp.status_code}"
    doc = resp.json()
    assert isinstance(doc, dict) and isinstance(doc.get("paths"), dict)
    return doc


def test_openapi_has_40_paths_with_topic_and_feature_paths(http):
    """CONTRACT §10–§19 + Wave 1: toplam 40 path / 46 işlem; eski 12 + topic 2 + feature 26 path korunur."""
    doc = _openapi_doc(http)
    paths = doc["paths"]
    expected = OLD_PATHS | set(TOPIC_PATHS) | FEATURE_PATHS
    assert len(expected) == TOTAL_PATHS, f"beklenen path kümesi 40 olmalı: {len(expected)}"
    assert len(paths) == TOTAL_PATHS, f"40 path beklendi, gelen {len(paths)}: {sorted(paths)}"
    assert set(paths) == expected, (
        f"path kümesi beklenmedik: eksik={sorted(expected - set(paths))}, "
        f"fazla={sorted(set(paths) - expected)}"
    )
    op_count = sum(len(ops) for ops in paths.values() if isinstance(ops, dict))
    assert op_count == TOTAL_OPERATIONS, (
        f"46 işlem beklendi, gelen {op_count}: "
        f"{ {p: sorted(ops) for p, ops in paths.items() if isinstance(ops, dict)} }"
    )
    # HTTP DELETE metodu yoktur; mesaj silme POST /v1/messages/delete ile yapılır.
    all_methods = {m.lower() for ops in paths.values() if isinstance(ops, dict) for m in ops}
    assert "delete" not in all_methods, f"OpenAPI'de HTTP DELETE metodu olmamalı: {sorted(all_methods)}"
    # Feature path'leri: beklenen metotlar + güvenlik gereksinimi (auth zorunlu).
    for path, methods in FEATURE_METHODS.items():
        ops = paths[path]
        assert isinstance(ops, dict) and set(ops) == methods, (
            f"{path}: metotlar {sorted(ops)} != beklenen {sorted(methods)}"
        )
        for method in methods:
            assert "security" in ops[method], f"{method.upper()} {path}: güvenlik gereksinimi yok"
    # Mevcut path'lere eklenen metotlar da korunur ve güvenlik ister.
    assert set(paths["/v1/accounts"]) == {"get", "post"}
    assert "security" in paths["/v1/accounts"]["post"]
    assert set(paths[TOPIC_LIST_PATH]) == {"get", "post"}
    assert set(paths[TOPIC_DETAIL_PATH]) == {"get", "patch"}
    for path in TOPIC_PATHS:
        for method in paths[path]:
            assert "security" in paths[path][method], f"{method.upper()} {path}: güvenlik gereksinimi yok"
    # Mesaj silme POST ucu vardır; ayrı HTTP DELETE operasyonu yoktur.
    assert "post" in paths["/v1/messages/delete"]
    assert "security" in paths["/v1/messages/delete"]["post"]
    # SSE yanıtı `text/event-stream` olarak belgelenmiş olmalı (CONTRACT §16.3).
    sse_ok = paths["/v1/jobs/{job_id}/events"]["get"]["responses"].get("200", {})
    sse_content = sse_ok.get("content", {}) if isinstance(sse_ok, dict) else {}
    assert any("text/event-stream" in key for key in sse_content), (
        f"SSE 200 yanıtı text/event-stream içermeli: {sorted(sse_content)}"
    )
    assert "get" in paths[TOPIC_LIST_PATH] and "get" in paths[TOPIC_DETAIL_PATH]

    list_op = paths[TOPIC_LIST_PATH]["get"]
    list_params = {p["name"]: p for p in list_op.get("parameters", [])}
    assert list_params["chat"]["in"] == "path" and list_params["chat"].get("required") is True
    assert "account" in list_params and list_params["account"]["in"] == "query"
    assert "q" in list_params and list_params["q"]["in"] == "query"
    limit_schema = list_params["limit"]["schema"]
    assert limit_schema.get("type") == "integer", f"limit şeması: {limit_schema}"
    assert (limit_schema.get("minimum"), limit_schema.get("maximum")) == (1, 100), (
        f"limit aralığı 1..100 olmalı: {limit_schema}"
    )
    assert list_params["limit"].get("required") is False
    assert list_op["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/TopicsEnvelope"
    }

    detail_op = paths[TOPIC_DETAIL_PATH]["get"]
    detail_params = {p["name"]: p for p in detail_op.get("parameters", [])}
    assert detail_params["chat"]["in"] == "path" and detail_params["chat"].get("required") is True
    assert detail_params["topic_id"]["in"] == "path" and detail_params["topic_id"].get("required") is True
    topic_id_schema = detail_params["topic_id"]["schema"]
    assert topic_id_schema.get("type") == "integer" and topic_id_schema.get("minimum") == 1, (
        f"topic_id şeması int>=1 olmalı: {topic_id_schema}"
    )
    assert "account" in detail_params and detail_params["account"]["in"] == "query"
    assert detail_op["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/TopicDetailEnvelope"
    }
    # Hata yanıtları ErrorEnvelope şemasına bağlı
    for status in ("400", "401", "404"):
        assert detail_op["responses"][status]["content"]["application/json"]["schema"] == {
            "$ref": "#/components/schemas/ErrorEnvelope"
        }, f"detail {status} yanıtı ErrorEnvelope değil"


def test_openapi_has_topic_schemas(http):
    """Yeni şemalar: TopicItem, TopicsData, TopicsEnvelope, TopicDetailData, TopicDetailEnvelope."""
    doc = _openapi_doc(http)
    schemas = (doc.get("components") or {}).get("schemas") or {}
    for name in (
        "TopicItem",
        "TopicsData",
        "TopicsEnvelope",
        "TopicDetailData",
        "TopicDetailEnvelope",
    ):
        assert name in schemas, f"OpenAPI şeması eksik: {name} (mevcut: {sorted(schemas)})"

    topic = schemas["TopicItem"]
    props = topic.get("properties") or {}
    expected_types = {
        "id": "integer",
        "title": "string",
        "top_message": "integer",
        "unread_count": "integer",
        "closed": "boolean",
        "pinned": "boolean",
        "hidden": "boolean",
        "icon_color": "integer",
    }
    for key, typ in expected_types.items():
        assert key in props, f"TopicItem.{key} yok: {sorted(props)}"
        assert props[key].get("type") == typ, f"TopicItem.{key} tipi {typ} değil: {props[key]}"
    assert "date" in props, f"TopicItem.date yok: {sorted(props)}"
    date_branches = props["date"].get("anyOf") or [props["date"]]
    assert {b.get("type") for b in date_branches} == {"string", "null"}, (
        f"TopicItem.date string|null olmalı: {props['date']}"
    )
    required = set(topic.get("required") or [])
    assert {"id", "title", "top_message"} <= required, f"TopicItem required: {required}"

    topics_data = schemas["TopicsData"]
    for key in ("chat", "items", "count"):
        assert key in (topics_data.get("properties") or {}), f"TopicsData.{key} yok"
    assert {"chat", "items", "count"} <= set(topics_data.get("required") or [])
    assert topics_data["properties"]["items"]["items"] == {"$ref": "#/components/schemas/TopicItem"}
    assert topics_data["properties"]["chat"] == {"$ref": "#/components/schemas/ChatProfile"}

    detail_data = schemas["TopicDetailData"]
    for key in ("chat", "topic"):
        assert key in (detail_data.get("properties") or {}), f"TopicDetailData.{key} yok"
    assert {"chat", "topic"} <= set(detail_data.get("required") or [])
    assert detail_data["properties"]["topic"] == {"$ref": "#/components/schemas/TopicItem"}

    assert schemas["TopicsEnvelope"]["properties"]["data"] == {"$ref": "#/components/schemas/TopicsData"}
    assert schemas["TopicDetailEnvelope"]["properties"]["data"] == {
        "$ref": "#/components/schemas/TopicDetailData"
    }
    chat_schema = schemas["ChatProfile"]
    assert "is_forum" in (chat_schema.get("properties") or {}), "ChatProfile.is_forum şemada yok"
    assert chat_schema["properties"]["is_forum"].get("type") == "boolean"


def test_openapi_messages_topic_parameter(http):
    """`GET /v1/messages` opsiyonel `topic` (integer, min 1) query parametresi alır; yanıt şekli aynı."""
    doc = _openapi_doc(http)
    op = doc["paths"]["/v1/messages"]["get"]
    params = {p["name"]: p for p in op.get("parameters", [])}
    assert "topic" in params, f"/v1/messages topic parametresi yok: {sorted(params)}"
    topic_param = params["topic"]
    assert topic_param["in"] == "query", f"topic parametresi query değil: {topic_param}"
    assert topic_param.get("required") is False, "topic opsiyonel olmalı"
    schema = topic_param["schema"]
    branches = schema.get("anyOf") or [schema]
    int_branches = [b for b in branches if b.get("type") == "integer"]
    assert int_branches, f"topic şeması integer değil: {schema}"
    assert any(b.get("minimum") == 1 for b in int_branches), f"topic minimum 1 değil: {schema}"
    # Eski parametreler korunur
    for name in ("chat", "account", "limit", "offset_id"):
        assert name in params, f"/v1/messages eski parametresi kaybolmuş: {name}"
    assert params["chat"].get("required") is True
    assert op["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/MessagesEnvelope"
    }, "/v1/messages 200 yanıt şekli değişmemeli (MessagesEnvelope)"
    assert "topic" not in (doc["components"]["schemas"].get("MessagesData", {}).get("properties") or {}), (
        "MessagesData yanıt şekline ek alan eklenmemeli"
    )


# ===========================================================================
# 6) REGRESYON (yeni ek mevcut davranışları bozmadı)
# ===========================================================================
def test_regression_health(http):
    """`GET /v1/health` anahtarsız 200; `name="TG AI Panel"`, status ok, sürüm 0.1.0."""
    resp = http.get("/v1/health")
    data = assert_ok(resp)
    assert data.get("name") == "TG AI Panel", f"health.name: {data.get('name')!r}"
    assert data.get("status") == "ok", f"health.status: {data.get('status')!r}"
    assert data.get("version") == "0.1.0", f"health.version: {data.get('version')!r}"
    assert data.get("default_account") == "test"
    for key in ("time", "uptime_s", "aes_backend", "cryptg", "accounts", "jobs"):
        assert key in data, f"health.{key} yok: {sorted(data)}"


def test_regression_chats_list(api):
    """`GET /v1/chats` eski davranışında: items/count, limit ≤ 5."""
    data = assert_ok(api.get("/v1/chats", params={"account": "test", "limit": 5}))
    items = data.get("items")
    assert isinstance(items, list) and len(items) <= 5, f"chats.items: {data!r}"
    assert data.get("count") == len(items), f"chats.count ({data.get('count')}) != len(items) ({len(items)})"
    for item in items:
        for key in ("id", "title", "type", "username", "unread", "last_message_date"):
            assert key in item, f"chat öğesinde {key} yok: {item!r}"


def test_regression_messages_me(api):
    """`GET /v1/messages?chat=me&limit=3` (topic'siz) eski şekilde çalışır."""
    data = assert_ok(
        api.get("/v1/messages", params={"chat": "me", "account": "test", "limit": 3})
    )
    items = _assert_messages_envelope(data, limit=3)
    assert len(items) <= 3


def test_regression_openapi_200(http):
    """`/openapi.json` anahtarsız 200; OpenAPI 3.x, info.version=0.1.0."""
    resp = http.get("/openapi.json")
    assert resp.status_code == 200, f"/openapi.json HTTP {resp.status_code}"
    doc = resp.json()
    assert str(doc.get("openapi", "")).startswith("3."), f"openapi: {doc.get('openapi')!r}"
    assert (doc.get("info") or {}).get("version") == "0.1.0"


def test_regression_auth_401(http):
    """Mevcut korumalı uç `GET /v1/chats` anahtarsız 401 UNAUTHORIZED döner."""
    resp = http.get("/v1/chats")
    assert_error(resp, status=401, code="UNAUTHORIZED", retryable=False)
