"""Canlı API: mesaj iletme / forward (`POST /v1/forward`) testleri — CONTRACT §18.

Kapsam:
- Auth: anahtarsız `POST /v1/forward` → 401 `UNAUTHORIZED`.
- Doğrulama 422 `VALIDATION_ERROR`: kaynak yok; `message_link` + `chat`/`message_id`
  birlikte; `chat` var `message_id` yok; `message_id` var `chat` yok;
  `drop_media_captions=true` + `hide_author=false` (`details.field=drop_media_captions`);
  `topic=0`; bilinmeyen ek alan (`extra="forbid"`); `target` yok.
- `message_link` geçersiz → 400 `LINK_INVALID`; `target` biçimi geçersiz →
  400 `TARGET_INVALID`; bilinmeyen hesap → 404 `ACCOUNT_UNKNOWN`.
- 202 `JobEnvelope` (`kind="forward"`, `idempotency_key`), idempotent replay 200 +
  `X-Idempotent-Replay: true`, farklı gövde aynı anahtar → 409 `IDEMPOTENCY_CONFLICT`.
- `me` → `me` gerçek forward'lar (3 yeni `me` mesajı):
  1. düz metin (`hide_author=false`),
  2. `hide_author=true` (`verification.author_hidden=true`),
  3. caption'lı küçük medya + `hide_author=true` + `drop_media_captions=true`
     (`verification.caption_dropped=true`, yeni mesajda caption/metin boş).
  `result` alanları §18'e göre doğrulanır (`message_id`, `chat_id`, `topic`,
  `date`, `source`, `hide_author`, `drop_media_captions`, `forwarded_from`,
  `verification`) ve yeni mesaj `GET /v1/messages?chat=me` listesinde bulunur.
- Kaynak mesaj yok (`message_id=999999999`) → job `failed` `MESSAGE_NOT_FOUND`
  (retryable=false, result null).
- `GET /v1/jobs?kind=forward` filtresi; failed forward job için
  `POST /v1/jobs/{id}/retry` → yeni `kind="forward"` job (idempotency_key
  `retry:<id>`, aynı istek) yine `MESSAGE_NOT_FOUND` ile failed olur.

Kurallar: yalnız `test` hesabı ve `me` hedefi; gruplara YAZILMAZ; `a` hesabı
kullanılmaz; Telegram'dan silme yoktur. Mesaj oluşturan fixture'lar
`run_token`'a bağlı deterministik idempotency anahtarı kullanır: aynı
`TGAPI_QA_TOKEN` ile tekrar koşuda yeni `me` mesajı oluşturmaz (replay 200).
Fixture'lar mevcut `me` mesajlarının (ör. 480/483/484) sabit ID'sine bağımlı
değildir; `GET /v1/messages?chat=me` listesinden uygun kaynağı seçer.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

import pytest

from qa_helpers import (
    assert_error,
    assert_job_shape,
    assert_ok,
    list_messages,
    unique_id,
    wait_job,
)

pytestmark = [pytest.mark.integration]

ACCOUNT = "test"
TARGET = "me"
MISSING_MESSAGE_ID = 999999999
# QA'nın ilk feature koşusundan sonraki `me` ID'si; test kaynakları bu aralıkta aranır
# (yeni forward çıktıları > 484 olur; onları tekrar kaynak seçmeyiz).
STABLE_MAX_ID = 484
AUTHOR_KEYS = ("from_id", "from_name", "channel_post", "post_author")
FORWARD_RESULT_KEYS = (
    "message_id",
    "chat_id",
    "topic",
    "date",
    "source",
    "hide_author",
    "drop_media_captions",
    "forwarded_from",
    "verification",
)


# ---------------------------------------------------------------------------
# Hazırlık fixture'ları
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session")
def forward_live(api):
    """`POST /v1/forward` canlı mı? Boş gövde 404 → skip; canlıda 422 beklenir."""
    resp = api.post("/v1/forward", json={})
    if resp.status_code == 404:
        pytest.skip("Forward ucu (/v1/forward) henüz canlı değil (404)")
    assert resp.status_code == 422, f"forward probe beklenmedik: HTTP {resp.status_code} {resp.text[:300]}"
    return True


# ---------------------------------------------------------------------------
# Yardımcılar
# ---------------------------------------------------------------------------
def _media_of(msg: dict[str, Any]) -> dict[str, Any]:
    media = msg.get("media")
    return media if isinstance(media, dict) else {}


def _is_text_only(msg: dict[str, Any]) -> bool:
    media = _media_of(msg)
    return media.get("type") is None and media.get("document") is None and bool((msg.get("text") or "").strip())


def _me_messages(api, *, limit: int = 100) -> list[dict[str, Any]]:
    return list_messages(api, chat="me", account=ACCOUNT, limit=limit)


def _find_text_source(api) -> dict[str, Any]:
    """`me`'deki mevcut salt metin mesajı (medyasız); sabit ID'ye bağımlı değil."""
    items = _me_messages(api)
    stable = [m for m in items if int(m["id"]) <= STABLE_MAX_ID]
    candidates = [m for m in stable if _is_text_only(m)]
    assert candidates, f"me'de {STABLE_MAX_ID} ve altı ID'lerde medyasız metin mesajı bulunamadı"
    preferred = [m for m in candidates if "TGAPI" in (m.get("text") or "")]
    return max(preferred or candidates, key=lambda m: int(m["id"]))


def _find_caption_media_source(api) -> dict[str, Any]:
    """`me`'deki caption'lı küçük medya mesajı (ör. 480/484 video); sabit ID'ye bağımlı değil."""
    items = _me_messages(api)
    stable = [m for m in items if int(m["id"]) <= STABLE_MAX_ID]
    candidates = []
    for msg in stable:
        media = _media_of(msg)
        doc = media.get("document")
        typ = media.get("type")
        if not (msg.get("text") or "").strip():
            continue
        if typ is None and doc is None:
            continue
        size = doc.get("size") if isinstance(doc, dict) else None
        if isinstance(size, int) and size > 200_000:
            continue  # küçük medya tercih et (büyük dosya forward'ına gerek yok)
        candidates.append(msg)
    assert candidates, f"me'de {STABLE_MAX_ID} ve altı ID'lerde caption'lı küçük medya mesajı bulunamadı"
    videos = [m for m in candidates if _media_of(m).get("type") == "video"]
    return max(videos or candidates, key=lambda m: int(m["id"]))


def _assert_iso_datetime(value: Any, field: str) -> None:
    assert isinstance(value, str) and value, f"{field} ISO zaman damgası değil: {value!r}"
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    assert parsed.tzinfo is not None, f"{field} saat dilimi bilgisi içermiyor: {value!r}"


def _assert_forward_result(
    result: Any,
    *,
    source_msg: dict[str, Any],
    hide_author: bool,
    drop_media_captions: bool,
    label: str = "forward",
) -> None:
    """CONTRACT §18 `result` alanlarını doğrular."""
    assert isinstance(result, dict), f"{label}: result dict değil: {result!r}"
    for key in FORWARD_RESULT_KEYS:
        assert key in result, f"{label}: result.{key} yok: {sorted(result)}"
    mid = result["message_id"]
    assert isinstance(mid, int) and not isinstance(mid, bool) and mid > 0, f"{label}: result.message_id: {mid!r}"
    assert mid > int(source_msg["id"]), (
        f"{label}: yeni mesaj ID'si ({mid}) kaynak mesaj ID'sinden ({source_msg['id']}) büyük olmalı"
    )
    assert isinstance(result["chat_id"], int) and not isinstance(result["chat_id"], bool), (
        f"{label}: result.chat_id: {result['chat_id']!r}"
    )
    assert result["topic"] is None, f"{label}: me hedefinde result.topic null olmalı: {result['topic']!r}"
    _assert_iso_datetime(result["date"], f"{label}.result.date")
    src = result["source"]
    assert isinstance(src, dict), f"{label}: result.source dict değil: {src!r}"
    for key in ("chat", "message_id", "message_link", "topic"):
        assert key in src, f"{label}: result.source.{key} yok: {sorted(src)}"
    assert src["message_id"] == int(source_msg["id"]), (
        f"{label}: source.message_id {src['message_id']!r} != kaynak {source_msg['id']!r}"
    )
    assert src["message_link"] is None, f"{label}: chat+message_id kaynağında source.message_link null olmalı: {src['message_link']!r}"
    assert src["topic"] is None, f"{label}: source.topic null olmalı: {src['topic']!r}"
    chat = src["chat"]
    assert isinstance(chat, dict), f"{label}: source.chat dict değil: {chat!r}"
    assert isinstance(chat.get("id"), int) and not isinstance(chat.get("id"), bool), f"{label}: source.chat.id: {chat.get('id')!r}"
    assert isinstance(chat.get("title"), str) and chat["title"], f"{label}: source.chat.title: {chat.get('title')!r}"
    assert isinstance(chat.get("type"), str) and chat["type"], f"{label}: source.chat.type: {chat.get('type')!r}"
    assert "username" in chat and (chat["username"] is None or isinstance(chat["username"], str)), (
        f"{label}: source.chat.username: {chat.get('username')!r}"
    )
    assert chat["id"] == result["chat_id"], (
        f"{label}: me→me forward'da source.chat.id ({chat['id']}) == result.chat_id ({result['chat_id']}) olmalı"
    )
    assert result["hide_author"] is hide_author, f"{label}: hide_author {hide_author} beklendi, gelen {result['hide_author']!r}"
    assert result["drop_media_captions"] is drop_media_captions, (
        f"{label}: drop_media_captions {drop_media_captions} beklendi, gelen {result['drop_media_captions']!r}"
    )
    ff = result["forwarded_from"]
    if ff is not None:
        assert isinstance(ff, dict), f"{label}: forwarded_from dict|null olmalı: {ff!r}"
        for key in ("from_id", "from_name", "date", "channel_post", "post_author"):
            assert key in ff, f"{label}: forwarded_from.{key} yok: {sorted(ff)}"
        if ff.get("from_id") is not None:
            assert isinstance(ff["from_id"], int) and not isinstance(ff["from_id"], bool), (
                f"{label}: forwarded_from.from_id: {ff['from_id']!r}"
            )
        if ff.get("date") is not None:
            assert isinstance(ff["date"], str) and ff["date"], f"{label}: forwarded_from.date: {ff['date']!r}"
    ver = result["verification"]
    assert isinstance(ver, dict), f"{label}: verification dict değil: {ver!r}"
    for key in ("author_hidden", "caption_dropped"):
        assert key in ver, f"{label}: verification.{key} yok: {sorted(ver)}"
    if hide_author:
        assert isinstance(ver["author_hidden"], bool), (
            f"{label}: hide_author=true iken verification.author_hidden bool olmalı: {ver['author_hidden']!r}"
        )
        derived = ff is None or all(ff.get(key) is None for key in AUTHOR_KEYS)
        assert ver["author_hidden"] is derived, (
            f"{label}: verification.author_hidden ({ver['author_hidden']!r}) forwarded_from ({ff!r}) ile tutarsız "
            f"(§18 kuralına göre {derived!r} olmalı)"
        )
        assert ver["author_hidden"] is True, (
            f"{label}: hide_author=true sonrası orijinal gönderen gizlenmeli; forwarded_from={ff!r}"
        )
    else:
        assert ver["author_hidden"] is None, (
            f"{label}: hide_author=false iken verification.author_hidden null olmalı: {ver['author_hidden']!r}"
        )
    if drop_media_captions:
        assert isinstance(ver["caption_dropped"], bool), (
            f"{label}: drop_media_captions=true iken verification.caption_dropped bool olmalı: {ver['caption_dropped']!r}"
        )
        assert ver["caption_dropped"] is True, (
            f"{label}: drop_media_captions=true sonrası caption/metin boş olmalı (caption_dropped false)"
        )
    else:
        assert ver["caption_dropped"] is None, (
            f"{label}: drop_media_captions=false iken verification.caption_dropped null olmalı: {ver['caption_dropped']!r}"
        )


def _create_forward_job(api, body: dict[str, Any]) -> tuple[Any, dict[str, Any]]:
    """`POST /v1/forward`: 202 (yeni) veya 200 (idempotent replay) job döndürür."""
    resp = api.post("/v1/forward", json=body)
    job = assert_ok(resp, statuses=(200, 202))
    assert_job_shape(job)
    assert job["kind"] == "forward", f"forward job.kind: {job.get('kind')!r}"
    assert job["account"] == ACCOUNT, f"forward job.account: {job.get('account')!r}"
    if resp.status_code == 200:
        assert resp.headers.get("x-idempotent-replay", "").lower() == "true", (
            f"200 yanıtında X-Idempotent-Replay: true yok: {dict(resp.headers)}"
        )
    if body.get("idempotency_key"):
        assert job["idempotency_key"] == body["idempotency_key"], (
            f"job.idempotency_key: {job.get('idempotency_key')!r} != {body['idempotency_key']!r}"
        )
    return resp, job


def _retry_if_failed(api, job: dict[str, Any]) -> dict[str, Any]:
    """Aynı `run_token` ile tekrar koşuda önceki başarısız job replay edildiyse retry et."""
    if job["status"] not in ("failed", "canceled"):
        return job
    resp = api.post(f"/v1/jobs/{job['id']}/retry")
    retried = assert_ok(resp, statuses=(200, 202))
    assert_job_shape(retried)
    assert retried["kind"] == "forward", f"retry job.kind: {retried.get('kind')!r}"
    return retried


def _find_new_me_message(api, message_id: int) -> dict[str, Any]:
    items = _me_messages(api)
    matches = [m for m in items if int(m["id"]) == int(message_id)]
    assert len(matches) == 1, (
        f"forward sonucu message_id={message_id} me listesinde tek olarak bulunamadı: "
        f"{[(m['id'], (m.get('text') or '')[:40]) for m in items[:10]]!r}"
    )
    return matches[0]


# ---------------------------------------------------------------------------
# Kaynak mesajlar (salt okunur seçim)
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session")
def source_text(api, forward_live) -> dict[str, Any]:
    return _find_text_source(api)


@pytest.fixture(scope="session")
def source_media(api, forward_live) -> dict[str, Any]:
    return _find_caption_media_source(api)


# ---------------------------------------------------------------------------
# Auth + doğrulama + hata kodları (mesaj oluşturmaz)
# ---------------------------------------------------------------------------
def test_forward_requires_auth_401(http, forward_live):
    """Anahtarsız `POST /v1/forward` → 401 `UNAUTHORIZED` zarfı."""
    resp = http.post(
        "/v1/forward",
        json={"account": ACCOUNT, "chat": "me", "message_id": 1, "target": TARGET},
    )
    assert_error(resp, status=401, code="UNAUTHORIZED", retryable=False)


@pytest.mark.parametrize(
    "case_id,body,details_field",
    [
        ("kaynak-yok", {"account": ACCOUNT, "target": TARGET}, None),
        (
            "ikisi-birlikte",
            {
                "account": ACCOUNT,
                "message_link": "https://t.me/c/3930719892/256",
                "chat": "me",
                "message_id": 256,
                "target": TARGET,
            },
            None,
        ),
        ("chat-var-message_id-yok", {"account": ACCOUNT, "chat": "me", "target": TARGET}, None),
        ("message_id-var-chat-yok", {"account": ACCOUNT, "message_id": 1, "target": TARGET}, None),
        (
            "drop-media-captions-hide-author-olmadan",
            {
                "account": ACCOUNT,
                "chat": "me",
                "message_id": 1,
                "target": TARGET,
                "drop_media_captions": True,
            },
            "drop_media_captions",
        ),
        ("topic-0", {"account": ACCOUNT, "chat": "me", "message_id": 1, "target": TARGET, "topic": 0}, None),
        (
            "bilinmeyen-alan",
            {"account": ACCOUNT, "chat": "me", "message_id": 1, "target": TARGET, "bilinmeyen_alan": "x"},
            None,
        ),
        ("target-yok", {"account": ACCOUNT, "chat": "me", "message_id": 1}, None),
    ],
)
def test_forward_validation_422(api, forward_live, case_id, body, details_field):
    """CONTRACT §18 doğrulama: 422 `VALIDATION_ERROR` (retryable=false); job/mesaj oluşmaz."""
    resp = api.post("/v1/forward", json=body)
    error_body = assert_error(resp, status=422, code="VALIDATION_ERROR", retryable=False)
    if details_field is not None:
        details = error_body["error"].get("details")
        assert isinstance(details, dict), f"{case_id}: details dict beklendi (§18): {error_body['error']!r}"
        assert details.get("field") == details_field, (
            f"{case_id}: details.field {details_field!r} beklendi: {details!r}"
        )


@pytest.mark.parametrize(
    "link",
    ["https://example.com/x", "not-a-link", "https://t.me/c/0/256"],
)
def test_forward_link_invalid_400(api, forward_live, link):
    """Geçersiz `message_link` → 400 `LINK_INVALID` (retryable=false); job oluşmaz."""
    resp = api.post("/v1/forward", json={"account": ACCOUNT, "message_link": link, "target": TARGET})
    assert_error(resp, status=400, code="LINK_INVALID", retryable=False)


def test_forward_target_invalid_400(api, forward_live, source_text):
    """Çözülemeyen/geçersiz `target` → 400 `TARGET_INVALID` (retryable=false); job/mesaj yok."""
    resp = api.post(
        "/v1/forward",
        json={
            "account": ACCOUNT,
            "chat": "me",
            "message_id": int(source_text["id"]),
            "target": "gecersiz hedef!!",
        },
    )
    assert_error(resp, status=400, code="TARGET_INVALID", retryable=False)


def test_forward_account_unknown_404(api, forward_live, source_text):
    """Bilinmeyen hesap → 404 `ACCOUNT_UNKNOWN` (retryable=false); job oluşmaz."""
    resp = api.post(
        "/v1/forward",
        json={
            "account": "yok_boyle_hesap_qa",
            "chat": "me",
            "message_id": int(source_text["id"]),
            "target": TARGET,
        },
    )
    assert_error(resp, status=404, code="ACCOUNT_UNKNOWN", retryable=False)


# ---------------------------------------------------------------------------
# Gerçek forward'lar: me → me (her biri en fazla 1 yeni me mesajı)
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session")
def text_forward(api, forward_live, source_text, run_token) -> dict[str, Any]:
    """Düz metin forward'ı (`hide_author=false`); mevcut me metin mesajı → me."""
    body = {
        "account": ACCOUNT,
        "chat": "me",
        "message_id": int(source_text["id"]),
        "target": TARGET,
        "idempotency_key": f"fwd-{run_token}-text",
    }
    _resp, job = _create_forward_job(api, body)
    job = _retry_if_failed(api, job)
    final = wait_job(api, job["id"], timeout=90)
    return {"job": job, "final": final, "source": source_text, "body": body}


@pytest.fixture(scope="session")
def hide_author_forward(api, forward_live, source_text, run_token) -> dict[str, Any]:
    """`hide_author=true` metin forward'ı; mevcut me metin mesajı → me."""
    body = {
        "account": ACCOUNT,
        "chat": "me",
        "message_id": int(source_text["id"]),
        "target": TARGET,
        "hide_author": True,
        "idempotency_key": f"fwd-{run_token}-hide",
    }
    _resp, job = _create_forward_job(api, body)
    job = _retry_if_failed(api, job)
    final = wait_job(api, job["id"], timeout=90)
    return {"job": job, "final": final, "source": source_text, "body": body}


@pytest.fixture(scope="session")
def media_forward(api, forward_live, source_media, run_token) -> dict[str, Any]:
    """`hide_author=true` + `drop_media_captions=true`; caption'lı küçük medya → me."""
    body = {
        "account": ACCOUNT,
        "chat": "me",
        "message_id": int(source_media["id"]),
        "target": TARGET,
        "hide_author": True,
        "drop_media_captions": True,
        "idempotency_key": f"fwd-{run_token}-media",
    }
    _resp, job = _create_forward_job(api, body)
    job = _retry_if_failed(api, job)
    final = wait_job(api, job["id"], timeout=90)
    return {"job": job, "final": final, "source": source_media, "body": body}


def test_forward_text_me_to_me(api, text_forward):
    """`me` metin mesajı → `me`: 202 job `kind=forward` → done; result §18 alanları; yeni mesaj listede."""
    job = text_forward["job"]
    final = text_forward["final"]
    source = text_forward["source"]
    assert final.get("status") == "done", (
        f"düz metin forward done olmadı: status={final.get('status')!r} error={final.get('error')!r}"
    )
    assert final.get("kind") == "forward", f"forward job.kind: {final.get('kind')!r}"
    assert final.get("error") is None, f"done job'da error null olmalı: {final.get('error')!r}"
    result = final.get("result")
    _assert_forward_result(result, source_msg=source, hide_author=False, drop_media_captions=False, label="text")
    # GET /v1/jobs/{id}: aynı sonuç
    live = assert_ok(api.get(f"/v1/jobs/{job['id']}"))
    assert live.get("status") == "done", f"GET job status: {live.get('status')!r}"
    assert live.get("result") == result, "GET /v1/jobs/{id} result, wait sonucuyla aynı olmalı"
    # Yeni mesaj me listesinde: ID = result.message_id, metin kaynakla aynı
    new_msg = _find_new_me_message(api, int(result["message_id"]))
    assert (new_msg.get("text") or "") == (source.get("text") or ""), (
        f"forward edilen metin kaynakla aynı değil: yeni={new_msg.get('text')!r} kaynak={source.get('text')!r}"
    )


def test_forward_hide_author_true(api, hide_author_forward):
    """`hide_author=true`: done; `verification.author_hidden=true`; yeni mesajda metin korunur."""
    job = hide_author_forward["job"]
    final = hide_author_forward["final"]
    source = hide_author_forward["source"]
    assert final.get("status") == "done", (
        f"hide_author forward done olmadı: status={final.get('status')!r} error={final.get('error')!r}"
    )
    assert final.get("kind") == "forward"
    result = final.get("result")
    _assert_forward_result(result, source_msg=source, hide_author=True, drop_media_captions=False, label="hide_author")
    ver = result["verification"]
    assert ver.get("author_hidden") is True, f"verification.author_hidden: {ver.get('author_hidden')!r}"
    assert ver.get("caption_dropped") is None, f"caption_dropped (drop=false) null olmalı: {ver.get('caption_dropped')!r}"
    live = assert_ok(api.get(f"/v1/jobs/{job['id']}"))
    assert live.get("status") == "done" and live.get("result") == result
    new_msg = _find_new_me_message(api, int(result["message_id"]))
    assert (new_msg.get("text") or "") == (source.get("text") or ""), (
        "hide_author=true metin forward'ında metin korunmalı"
    )


def test_forward_media_drop_media_captions(api, media_forward):
    """`hide_author=true` + `drop_media_captions=true`: medya korunur, caption/metin boş; verification true."""
    job = media_forward["job"]
    final = media_forward["final"]
    source = media_forward["source"]
    src_text = (source.get("text") or "").strip()
    assert src_text, f"kaynak medya mesajında caption/metin yok (kaynak id={source['id']})"
    assert _media_of(source).get("document") is not None or _media_of(source).get("type") is not None, (
        f"kaynak mesaj medya değil: {source!r}"
    )
    assert final.get("status") == "done", (
        f"drop_media_captions forward done olmadı: status={final.get('status')!r} error={final.get('error')!r}"
    )
    assert final.get("kind") == "forward"
    result = final.get("result")
    _assert_forward_result(result, source_msg=source, hide_author=True, drop_media_captions=True, label="media")
    ver = result["verification"]
    assert ver.get("caption_dropped") is True, f"verification.caption_dropped: {ver.get('caption_dropped')!r}"
    assert ver.get("author_hidden") is True, f"verification.author_hidden: {ver.get('author_hidden')!r}"
    live = assert_ok(api.get(f"/v1/jobs/{job['id']}"))
    assert live.get("status") == "done" and live.get("result") == result
    new_msg = _find_new_me_message(api, int(result["message_id"]))
    assert not (new_msg.get("text") or "").strip(), (
        f"drop_media_captions=true ama yeni mesajda caption/metin var: {new_msg.get('text')!r}"
    )
    new_media = _media_of(new_msg)
    assert new_media.get("document") is not None or new_media.get("type") is not None, (
        f"drop_media_captions sonrası medya kaybolmuş: {new_msg!r}"
    )
    src_doc = _media_of(source).get("document")
    new_doc = new_media.get("document")
    if isinstance(src_doc, dict) and isinstance(new_doc, dict) and isinstance(src_doc.get("size"), int):
        assert new_doc.get("size") == src_doc.get("size"), (
            f"forward edilen medya boyutu kaynakla aynı olmalı: {new_doc.get('size')!r} != {src_doc.get('size')!r}"
        )


# ---------------------------------------------------------------------------
# Hata: kaynak mesaj yok + retry
# ---------------------------------------------------------------------------
def test_forward_source_not_found_job_failed(api, forward_live):
    """Olmayan kaynak mesaj → 202 job `kind=forward` → failed `MESSAGE_NOT_FOUND` (retryable=false, result null)."""
    resp = api.post(
        "/v1/forward",
        json={"account": ACCOUNT, "chat": "me", "message_id": MISSING_MESSAGE_ID, "target": TARGET},
    )
    job = assert_ok(resp, statuses=(202,))
    assert_job_shape(job)
    assert job["kind"] == "forward", f"forward job.kind: {job.get('kind')!r}"
    assert job["idempotency_key"] is None
    assert job["status"] in ("queued", "running", "failed"), f"ilk job.status: {job.get('status')!r}"
    final = wait_job(api, job["id"], timeout=90)
    assert final.get("status") == "failed", (
        f"olmayan kaynak forward'ı failed olmalı: status={final.get('status')!r} result={final.get('result')!r}"
    )
    err = final.get("error")
    assert isinstance(err, dict), f"MESSAGE_NOT_FOUND error: {err!r}"
    assert err.get("code") == "MESSAGE_NOT_FOUND", f"error.code: {err.get('code')!r}"
    assert err.get("retryable") is False, f"MESSAGE_NOT_FOUND retryable=false olmalı: {err!r}"
    assert final.get("result") is None, f"failed job'da result null olmalı: {final.get('result')!r}"


def test_forward_failed_job_retry(api, forward_live):
    """Failed forward job retry → yeni `kind=forward` job (idempotency_key `retry:<id>`, aynı istek); yine failed."""
    job = assert_ok(
        api.post(
            "/v1/forward",
            json={"account": ACCOUNT, "chat": "me", "message_id": MISSING_MESSAGE_ID, "target": TARGET},
        ),
        statuses=(202,),
    )
    assert job["kind"] == "forward"
    failed = wait_job(api, job["id"], timeout=90)
    assert failed.get("status") == "failed", f"kaynak yok job'ı failed olmalı: {failed.get('status')!r}"
    err = failed.get("error")
    assert isinstance(err, dict) and err.get("code") == "MESSAGE_NOT_FOUND", f"error: {err!r}"

    retry_resp = api.post(f"/v1/jobs/{job['id']}/retry")
    retried_job = assert_ok(retry_resp, statuses=(202,))
    assert_job_shape(retried_job)
    assert retried_job["id"] != job["id"], "retry aynı job ID'sini döndürdü"
    assert retried_job["kind"] == "forward", f"retry job.kind: {retried_job.get('kind')!r}"
    assert retried_job["account"] == ACCOUNT
    assert retried_job["idempotency_key"] == f"retry:{job['id']}", (
        f"retry idempotency_key: {retried_job.get('idempotency_key')!r}"
    )
    assert retried_job["request"] == failed["request"], (
        f"retry isteği kaynakla aynı değil:\nkaynak={failed['request']}\nretry={retried_job['request']}"
    )
    if "source_job_id" in retried_job:
        assert retried_job["source_job_id"] == job["id"], (
            f"retry source_job_id: {retried_job.get('source_job_id')!r} != {job['id']!r}"
        )
    retried = wait_job(api, retried_job["id"], timeout=90)
    assert retried.get("status") == "failed", (
        f"kaynağı olmayan retry job'ı failed olmalı: status={retried.get('status')!r}"
    )
    rerr = retried.get("error")
    assert isinstance(rerr, dict) and rerr.get("code") == "MESSAGE_NOT_FOUND", f"retry error: {rerr!r}"
    assert rerr.get("retryable") is False
    assert retried.get("result") is None, f"failed retry job'da result null olmalı: {retried.get('result')!r}"


# ---------------------------------------------------------------------------
# Idempotency + jobs filtresi
# ---------------------------------------------------------------------------
def test_forward_idempotency_replay_and_conflict(api, forward_live):
    """Aynı anahtar + aynı gövde → 200 replay + `X-Idempotent-Replay: true`; farklı gövde → 409 `IDEMPOTENCY_CONFLICT`.

    Kaynak bilinçli olarak olmayan mesaj (999999999): job failed olur, yeni `me` mesajı oluşmaz.
    """
    key = f"fwd-idem-{unique_id()}"
    base = {
        "account": ACCOUNT,
        "chat": "me",
        "message_id": MISSING_MESSAGE_ID,
        "target": TARGET,
        "idempotency_key": key,
    }
    first_resp = api.post("/v1/forward", json=base)
    job = assert_ok(first_resp, statuses=(202,))
    assert_job_shape(job)
    assert job["kind"] == "forward", f"idempotent forward kind: {job.get('kind')!r}"
    assert job["idempotency_key"] == key, f"job.idempotency_key: {job.get('idempotency_key')!r}"

    replay_resp = api.post("/v1/forward", json=base)
    replay = assert_ok(replay_resp, statuses=(200,))
    assert replay.get("id") == job["id"], f"replay farklı job döndürdü: {replay.get('id')!r} != {job['id']!r}"
    assert replay_resp.headers.get("x-idempotent-replay", "").lower() == "true", (
        f"X-Idempotent-Replay: true başlığı yok: {dict(replay_resp.headers)}"
    )
    assert replay.get("kind") == "forward" and replay.get("idempotency_key") == key

    conflict_resp = api.post("/v1/forward", json={**base, "message_id": MISSING_MESSAGE_ID - 1})
    assert_error(conflict_resp, status=409, code="IDEMPOTENCY_CONFLICT", retryable=False)

    final = wait_job(api, job["id"], timeout=90)
    assert final.get("status") == "failed", (
        f"olmayan kaynak idempotent forward'ı failed olmalı: status={final.get('status')!r}"
    )
    err = final.get("error")
    assert isinstance(err, dict) and err.get("code") == "MESSAGE_NOT_FOUND", f"error: {err!r}"
    assert err.get("retryable") is False
    assert final.get("result") is None


def test_forward_jobs_kind_filter(api, text_forward):
    """`GET /v1/jobs?kind=forward` yalnız forward job'larını döner; oluşan forward job'ı listede (done)."""
    job_id = str(text_forward["job"]["id"])
    all_fwd = assert_ok(api.get("/v1/jobs", params={"kind": "forward", "account": ACCOUNT, "limit": 100}))
    items = all_fwd.get("items")
    assert isinstance(items, list) and items, f"kind=forward listesi boş: {all_fwd!r}"
    assert isinstance(all_fwd.get("count"), int) and all_fwd["count"] >= len(items)
    assert all(j.get("kind") == "forward" for j in items), (
        f"kind=forward filtresi karışık: {sorted({j.get('kind') for j in items})}"
    )
    assert job_id in [j["id"] for j in items], f"forward job'ı ({job_id}) kind=forward listesinde yok"
    done_fwd = assert_ok(
        api.get("/v1/jobs", params={"kind": "forward", "status": "done", "account": ACCOUNT, "limit": 100})
    )
    done_items = done_fwd.get("items")
    assert isinstance(done_items, list) and done_items, f"kind=forward&status=done listesi boş: {done_fwd!r}"
    assert all(j.get("kind") == "forward" and j.get("status") == "done" for j in done_items), (
        f"kind=forward&status=done filtresi karışık: "
        f"{[(j.get('kind'), j.get('status')) for j in done_items[:10]]!r}"
    )
    assert job_id in [j["id"] for j in done_items], f"forward job'ı ({job_id}) done listesinde yok"
    mine = [j for j in done_items if j["id"] == job_id][0]
    assert (mine.get("result") or {}).get("message_id") == (text_forward["final"].get("result") or {}).get("message_id")
