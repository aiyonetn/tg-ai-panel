"""Canlı API: gerçek gönderimler — SADECE `test` hesabı, SADECE `me` (Kaydedilenler).

Bu modüldeki gerçek mesajlar küçüktür (<= ~50 KB) ve silinmez (v0.1'de silme yok).
Her mesajın caption/metni `TGAPI QA <token>-...` ile işaretlenir; QA-RAPORU.md'de listelenir.
"""
from __future__ import annotations

import json
import time
import warnings
from datetime import datetime

import pytest

from qa_helpers import (
    assert_error,
    assert_job_shape,
    assert_ok,
    list_messages,
    messages_containing,
    new_messages_since,
    snapshot_messages,
    unique_id,
    wait_idle,
    wait_job,
)

pytestmark = [pytest.mark.integration]

TARGET = "me"
ACCOUNT = "test"


@pytest.fixture(autouse=True)
def _ensure_account_idle(api):
    wait_idle(api, timeout=90.0)
    yield


def _ts(value: str) -> datetime:
    assert isinstance(value, str) and value, f"ISO zaman damgası değil: {value!r}"
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    assert parsed.tzinfo is not None
    return parsed


def _real_upload(api, file_path, *, caption: str, max_before: int, **extra):
    """Gerçek upload job'ı oluşturur, terminale kadar bekler; (job, result) döndürür."""
    body = {
        "account": ACCOUNT,
        "file_path": str(file_path),
        "target": TARGET,
        "dry_run": False,
        "caption": caption,
    }
    body.update(extra)
    resp = api.post("/v1/uploads", json=body)
    job = assert_ok(resp, statuses=(202,))
    assert_job_shape(job)
    assert job["kind"] == "upload" and job["account"] == ACCOUNT, f"job: {job['kind']}/{job['account']}"
    assert job["request"].get("target") == TARGET, f"job.request.target: {job['request']!r}"
    final = wait_job(api, job["id"], timeout=120)
    assert final["status"] == "done", (
        f"gerçek upload done olmadı: {final['status']} error={final.get('error')} result={final.get('result')}"
    )
    assert final["error"] is None, f"done job'da error: {final['error']}"
    result = final["result"]
    assert isinstance(result, dict), f"result dict değil: {result!r}"
    return final, result


def _assert_common_upload_result(result: dict, *, local_size: int, name_hint: str) -> dict:
    """Upload sonucunun ortak alanları (CONTRACT §4.3)."""
    for key in (
        "message_id",
        "chat_id",
        "topic",
        "document",
        "local_size",
        "verification",
        "upload_seconds",
        "send_seconds",
        "total_seconds",
        "avg_mb_s",
        "flood_waits",
        "retries",
    ):
        assert key in result, f"upload result'ta {key} yok: {json.dumps(result, ensure_ascii=False)[:600]}"
    assert isinstance(result["message_id"], int) and result["message_id"] > 0, f"message_id: {result['message_id']!r}"
    assert isinstance(result["chat_id"], int), f"chat_id: {result['chat_id']!r}"
    assert result["topic"] is None, f"topic verilmedi ama topic={result['topic']!r}"
    assert result["local_size"] == local_size, f"local_size: {result['local_size']!r} != {local_size}"
    assert result.get("dry_run") in (None, False), f"gerçek upload'da dry_run: {result.get('dry_run')!r}"

    doc = result["document"]
    assert isinstance(doc, dict), f"document dict değil: {doc!r}"
    for key in ("id", "size", "mime_type", "name", "has_video_attribute", "has_thumbnail"):
        assert key in doc, f"document.{key} yok: {doc!r}"
    assert doc["id"] not in (None, 0, ""), f"document.id: {doc['id']!r}"
    assert doc["size"] == local_size, f"document.size {doc['size']!r} != local_size {local_size}"
    assert isinstance(doc["mime_type"], str) and doc["mime_type"], f"mime_type: {doc['mime_type']!r}"
    assert isinstance(doc["name"], str) and doc["name"], f"document.name: {doc['name']!r}"
    assert name_hint in doc["name"], f"document.name {doc['name']!r} {name_hint!r} içermiyor"
    assert isinstance(doc["has_video_attribute"], bool), f"has_video_attribute bool değil: {doc!r}"
    assert isinstance(doc["has_thumbnail"], bool), f"has_thumbnail bool değil: {doc!r}"

    ver = result["verification"]
    assert isinstance(ver, dict), f"verification dict değil: {ver!r}"
    assert ver.get("size_ok") is True, f"verification.size_ok true olmalı: {ver!r}"
    assert ver.get("remote_size") == local_size, f"verification.remote_size: {ver.get('remote_size')!r}"
    assert "topic_ok" in ver, f"verification.topic_ok yok: {ver!r}"
    assert ver["topic_ok"] is None, f"topic yokken topic_ok null olmalı: {ver.get('topic_ok')!r}"
    assert ver.get("reply_to") in (None, {}), f"topic yokken reply_to boş olmalı: {ver.get('reply_to')!r}"

    for key in ("upload_seconds", "send_seconds", "total_seconds"):
        val = result.get(key)
        assert isinstance(val, (int, float)) and val >= 0, f"{key}: {val!r}"
    assert result["total_seconds"] >= result["upload_seconds"] - 0.01, "total_seconds < upload_seconds"
    assert result["total_seconds"] >= result["send_seconds"] - 0.01, "total_seconds < send_seconds"
    assert isinstance(result["avg_mb_s"], (int, float)) and result["avg_mb_s"] >= 0, f"avg_mb_s: {result['avg_mb_s']!r}"
    for key in ("flood_waits", "retries"):
        assert isinstance(result[key], int) and result[key] >= 0, f"{key}: {result[key]!r}"
    return doc


def _assert_message_listed(api, *, message_id: int, token: str, max_before: int, local_size: int, name_hint: str):
    new = new_messages_since(api, max_before)
    hits = [m for m in new if int(m["id"]) == message_id]
    assert hits, (
        f"Gönderilen mesaj (id={message_id}) `me` listesinde yok; yeni id'ler: {[m['id'] for m in new]}"
    )
    msg = hits[0]
    assert token in json.dumps(msg, ensure_ascii=False), f"mesajda token yok: {json.dumps(msg, ensure_ascii=False)[:500]}"
    assert msg["reply_to"] in (None, {}), f"topic'siz mesajda reply_to: {msg['reply_to']!r}"
    media = msg["media"]
    assert isinstance(media, dict), f"belge mesajında media nesnesi yok: {media!r}"
    assert media["has_photo"] is False, f"belge mesajında has_photo true: {media!r}"
    doc = media["document"]
    assert isinstance(doc, dict), f"mesaj medya belgesi yok: {media!r}"
    assert doc["size"] == local_size, f"mesaj document.size {doc['size']!r} != {local_size}"
    assert name_hint in str(doc.get("name")), f"mesaj document.name: {doc.get('name')!r}"
    return msg


# ---------------------------------------------------------------------------
# Gerçek küçük dosya -> me (kabul kriteri §8.4)
# ---------------------------------------------------------------------------
def test_real_small_file_to_me(api, make_file, run_token):
    size = 2048
    token = f"TGAPI QA {run_token}-small"
    caption = f"{token} — unicode: Ğüşiöç İı 日本語 🚀📦"
    max_before, _ = snapshot_messages(api)
    path = make_file(f"small_{run_token}.bin", size)

    final, result = _real_upload(
        api, path, caption=caption, max_before=max_before, concurrency=4, part_size_kb=512,
    )
    doc = _assert_common_upload_result(result, local_size=size, name_hint=f"small_{run_token}.bin")
    assert doc["has_video_attribute"] is False, f".bin dokümanında video attribute olmamalı: {doc!r}"
    assert doc["has_thumbnail"] is False, f".bin dokümanında kapak olmamalı: {doc!r}"
    assert final["progress"]["bytes_done"] == size
    assert final["progress"]["parts_done"] == 1
    assert final["progress"]["parts_total"] == 1
    assert final["progress"]["in_flight"] == 0

    msg = _assert_message_listed(
        api, message_id=result["message_id"], token=token, max_before=max_before,
        local_size=size, name_hint=f"small_{run_token}.bin",
    )
    assert msg["id"] == result["message_id"]
    assert msg["media"]["type"] == "document", f".bin dokümanı media.type: {msg['media']!r}"
    assert token in msg["text"], f"caption mesaj text'inde yok: {msg['text']!r}"
    assert "Ğüşiöç" in msg["text"] and "日本語" in msg["text"], f"unicode caption bozulmuş: {msg['text']!r}"
    assert len(new_messages_since(api, max_before)) == 1, "tek upload tek mesaj oluvermelidir"


# ---------------------------------------------------------------------------
# Video: as=auto / as=video -> video attribute + thumbnail; as=document -> yok
# ---------------------------------------------------------------------------
def test_video_auto_video_attribute_and_thumbnail(api, make_mp4, run_token):
    mp4 = make_mp4("clip.mp4")
    if mp4 is None:
        pytest.skip("ffmpeg yok; video testi atlandı")
    size = mp4.stat().st_size
    token = f"TGAPI QA {run_token}-video-auto"
    caption = f"{token} — video auto"
    max_before, _ = snapshot_messages(api)

    final, result = _real_upload(
        api, mp4, caption=caption, max_before=max_before, **{"as": "auto", "thumbnail": "auto"},
    )
    doc = _assert_common_upload_result(result, local_size=size, name_hint="clip.mp4")
    assert doc["has_video_attribute"] is True, f"as=auto video attribute beklenirken false: {doc!r}"
    assert doc["has_thumbnail"] is True, f"as=auto thumbnail (auto) beklenirken false: {doc!r}"
    assert doc["mime_type"].startswith("video/"), f"video mime_type: {doc['mime_type']!r}"
    msg = _assert_message_listed(
        api, message_id=result["message_id"], token=token, max_before=max_before,
        local_size=size, name_hint="clip.mp4",
    )
    assert msg["media"]["type"] == "video", f"video mesajı media.type video olmalı: {msg['media']!r}"
    assert token in msg["text"]
    assert len(new_messages_since(api, max_before)) == 1


def test_video_as_video_attribute_and_thumbnail(api, make_mp4, run_token):
    mp4 = make_mp4("clip.mp4")
    if mp4 is None:
        pytest.skip("ffmpeg yok; video testi atlandı")
    size = mp4.stat().st_size
    token = f"TGAPI QA {run_token}-video-as"
    caption = f"{token} — video as=video"
    max_before, _ = snapshot_messages(api)

    final, result = _real_upload(
        api, mp4, caption=caption, max_before=max_before,
        **{"as": "video", "thumbnail": "auto", "supports_streaming": True},
    )
    doc = _assert_common_upload_result(result, local_size=size, name_hint="clip.mp4")
    assert doc["has_video_attribute"] is True, f"as=video video attribute beklenirken false: {doc!r}"
    assert doc["has_thumbnail"] is True, f"as=video thumbnail (auto) beklenirken false: {doc!r}"
    assert doc["mime_type"].startswith("video/"), f"video mime_type: {doc['mime_type']!r}"
    msg = _assert_message_listed(
        api, message_id=result["message_id"], token=token, max_before=max_before,
        local_size=size, name_hint="clip.mp4",
    )
    assert msg["media"]["type"] == "video", f"video mesajı media.type video olmalı: {msg['media']!r}"
    assert token in msg["text"]
    assert len(new_messages_since(api, max_before)) == 1


def test_video_as_document_no_video_attribute_long_unicode_caption(api, make_mp4, run_token):
    """as=document + thumbnail=none: video attribute yok; uzun (unicode) caption (~900 karakter) korunur."""
    mp4 = make_mp4("clip.mp4")
    if mp4 is None:
        pytest.skip("ffmpeg yok; video testi atlandı")
    size = mp4.stat().st_size
    token = f"TGAPI QA {run_token}-video-doc"
    long_caption = f"{token} — " + ("Uzun caption dayanıklılık: Ğüşiöç İı 日本語 🎬🚀 " * 18)
    assert 700 < len(long_caption) < 1024, f"caption uzunluğu: {len(long_caption)}"
    max_before, _ = snapshot_messages(api)

    final, result = _real_upload(
        api, mp4, caption=long_caption, max_before=max_before,
        **{"as": "document", "thumbnail": "none"},
    )
    doc = _assert_common_upload_result(result, local_size=size, name_hint="clip.mp4")
    assert doc["has_video_attribute"] is False, f"as=document'te video attribute false olmalı: {doc!r}"
    # thumbnail="none": backend kapak göndermez (birim test: prepare_media thumb=None); ancak Telegram
    # sunucusu video/mp4 belgeye kendi kapak önizlemesini ekleyebiliyor (gözlem: has_thumbnail=true).
    # Bu yüzden canlı testte yalnızca tip doğrulanır; "none" davranışı test_unit_upload_engine'de katı test edilir.
    assert isinstance(doc["has_thumbnail"], bool), f"has_thumbnail bool değil: {doc!r}"
    msg = _assert_message_listed(
        api, message_id=result["message_id"], token=token, max_before=max_before,
        local_size=size, name_hint="clip.mp4",
    )
    assert msg["media"]["type"] == "document", f"as=document mesajı media.type document olmalı: {msg['media']!r}"
    assert token in msg["text"]
    assert "Ğüşiöç" in msg["text"] and "日本語" in msg["text"] and "🎬" in msg["text"], "uzun unicode caption bozulmuş"
    assert len(msg["text"]) >= 700, f"uzun caption kırpılmış: {len(msg['text'])} karakter"
    assert len(new_messages_since(api, max_before)) == 1


def test_garbage_mp4_as_video_rejected(api, make_garbage_mp4, run_token):
    """Geçersiz video + as=video -> VIDEO_METADATA_FAILED (400 ya da failed job); mesaj oluşmaz."""
    token = f"TGAPI QA {run_token}-badvideo"
    max_before, _ = snapshot_messages(api)
    path = make_garbage_mp4(f"bozuk_{run_token}.mp4")
    body = {
        "account": ACCOUNT,
        "file_path": str(path),
        "target": TARGET,
        "dry_run": False,
        "caption": token,
        "as": "video",
    }
    resp = api.post("/v1/uploads", json=body)
    failed_job = None
    if resp.status_code in (200, 201, 202):
        job = assert_ok(resp, statuses=(202,))
        assert_job_shape(job)
        final = wait_job(api, job["id"], timeout=60)
        assert final["status"] == "failed", (
            f"bozuk video as=video: failed beklendi, gelen {final['status']} result={final.get('result')!r}"
        )
        assert final["result"] is None, "failed job'da result olmamalı"
        err = final["error"]
        assert isinstance(err, dict), f"failed job error: {err!r}"
        assert err.get("code") == "VIDEO_METADATA_FAILED", f"error.code: {err.get('code')!r}"
        assert isinstance(err.get("retryable"), bool)
        failed_job = final
    else:
        assert_error(resp, status=400, code="VIDEO_METADATA_FAILED", retryable=False)

    new = new_messages_since(api, max_before)
    assert not messages_containing(new, token), f"VIDEO_METADATA_FAILED olmasına rağmen mesaj oluştu: {new}"

    if failed_job is not None:
        # failed job retry: yeni job (aynı istek) -> yine failed; mesaj yok
        retry_resp = api.post(f"/v1/jobs/{failed_job['id']}/retry")
        retry_job = assert_ok(retry_resp, statuses=(200, 202))
        assert_job_shape(retry_job)
        assert retry_job["id"] != failed_job["id"], "failed retry aynı job'ı döndürdü"
        assert retry_job["request"] == failed_job["request"], "failed retry isteği aynı değil"
        again = wait_job(api, retry_job["id"], timeout=60)
        assert again["status"] == "failed", f"retry edilen bozuk video failed olmalı: {again['status']}"
        assert again["error"]["code"] == "VIDEO_METADATA_FAILED", f"retry error: {again['error']!r}"
        new = new_messages_since(api, max_before)
        assert not messages_containing(new, token), "failed retry sonrası mesaj oluştu"


# ---------------------------------------------------------------------------
# send_message: unicode + uzun mesaj + idempotency (tek gerçek mesaj)
# ---------------------------------------------------------------------------
def test_send_message_me_unicode_long_and_idempotency(api, run_token):
    token = f"TGAPI QA {run_token}-send"
    max_before, _ = snapshot_messages(api)
    unicode_part = "Türkçe: Ğüşiöç İı, 日本語, العربية, emoji 🚀📦✅ — satır sonu testi\n"
    long_text = (
        f"{token}\n"
        + unicode_part
        + ("Uzun mesaj dayanıklılık testi — 0123456789 abcdefghijklmnopqrstuvwxyz. " * 30)
        + "SON"
    )
    assert 1500 < len(long_text) < 4096, f"metin uzunluğu: {len(long_text)}"
    key = f"qa-send-{run_token}-{unique_id()}"
    body = {"account": ACCOUNT, "target": TARGET, "text": long_text, "idempotency_key": key}

    first_resp = api.post("/v1/messages", json=body)
    job = assert_ok(first_resp, statuses=(202,))
    assert_job_shape(job)
    assert job["kind"] == "send_message", f"job.kind: {job['kind']!r}"
    assert job["account"] == ACCOUNT
    assert "progress" in job, "send_message job'da progress alanı bulunmalı (CONTRACT §4.3)"
    assert job["idempotency_key"] == key, f"job.idempotency_key: {job['idempotency_key']!r}"

    # Aynı anahtar + aynı gövde -> aynı job (200 + replay); ikinci mesaj oluşmamalı
    replay_resp = api.post("/v1/messages", json=body)
    replay = assert_ok(replay_resp, statuses=(200,))
    assert replay["id"] == job["id"], f"send_message idempotent replay farklı job: {replay['id']} != {job['id']}"
    assert replay_resp.headers.get("x-idempotent-replay", "").lower() == "true", (
        f"X-Idempotent-Replay: true başlığı yok: {dict(replay_resp.headers)}"
    )

    # Aynı anahtar + farklı gövde -> 409 IDEMPOTENCY_CONFLICT (mesaj oluşmamalı)
    conflict = api.post("/v1/messages", json=dict(body, text=f"{token} FARKLI GOVDE"))
    assert_error(conflict, status=409, code="IDEMPOTENCY_CONFLICT", retryable=False)

    final = wait_job(api, job["id"], timeout=60)
    assert final["status"] == "done", f"send_message job: {final['status']} error={final.get('error')}"
    assert final["error"] is None
    result = final["result"]
    assert isinstance(result, dict), f"send_message result dict değil: {result!r}"
    for key_name in ("message_id", "chat_id", "topic", "date", "reply_to"):
        assert key_name in result, f"send_message result'ta {key_name} yok: {result!r}"
    assert isinstance(result["message_id"], int) and result["message_id"] > 0
    assert isinstance(result["chat_id"], int)
    assert result["topic"] is None, f"topic: {result['topic']!r}"
    _ts(result["date"])
    assert result["reply_to"] in (None, {}), f"topic'siz reply_to: {result['reply_to']!r}"

    new = new_messages_since(api, max_before)
    hits = [m for m in new if int(m["id"]) == result["message_id"]]
    assert hits, (
        f"send_message mesajı (id={result['message_id']}) `me` listesinde yok; yeni id'ler: {[m['id'] for m in new]}"
    )
    msg = hits[0]
    text = msg["text"]
    assert token in text, f"mesaj metninde token yok: {text[:120]!r}"
    for frag in ("Ğüşiöç", "日本語", "العربية", "🚀", "📦"):
        assert frag in text, f"unicode parça {frag!r} mesajda yok"
    assert text.strip().endswith("SON"), f"uzun mesaj sonu gelmemiş: {text[-40:]!r}"
    assert len(text) >= 1500, f"uzun mesaj kırpılmış: {len(text)} karakter"
    assert isinstance(msg["media"], dict), f"metin mesajında media nesnesi olmalı: {msg['media']!r}"
    assert msg["media"]["type"] is None, f"metin mesajında media.type null olmalı: {msg['media']!r}"
    assert msg["media"]["has_photo"] is False, f"metin mesajında has_photo: {msg['media']!r}"
    assert msg["media"]["document"] is None, f"metin mesajında document olmamalı: {msg['media']!r}"
    assert msg["reply_to"] in (None, {})
    ours = messages_containing(new, run_token)
    assert len(ours) == 1, (
        f"idempotent send_message + 409 çakışma yalnızca 1 QA mesajı oluşturmalı; "
        f"QA mesaj id'leri: {[m['id'] for m in ours]} (tüm yeni id'ler: {[m['id'] for m in new]})"
    )
    if len(new) > 1:
        warnings.warn(
            f"`me`'de QA dışı yeni mesaj(lar) var (başka süreç): id={[m['id'] for m in new if run_token not in json.dumps(m, ensure_ascii=False)]}",
            stacklevel=2,
        )


# ---------------------------------------------------------------------------
# send_message doğrulamaları (mesaj oluşmaz)
# ---------------------------------------------------------------------------
def test_send_message_missing_target(api, run_token):
    token = f"TGAPI QA {run_token}-send-notarget"
    resp = api.post("/v1/messages", json={"account": ACCOUNT, "text": token})
    assert_error(resp, status=(400, 422), codes=("VALIDATION_ERROR", "TARGET_INVALID"), retryable=False)


def test_send_message_missing_or_empty_text(api, run_token):
    token = f"TGAPI QA {run_token}-send-notext"
    resp = api.post("/v1/messages", json={"account": ACCOUNT, "target": TARGET})
    assert_error(resp, status=(400, 422), codes=("VALIDATION_ERROR",), retryable=False)
    resp = api.post("/v1/messages", json={"account": ACCOUNT, "target": TARGET, "text": ""})
    assert_error(resp, status=(400, 422), codes=("VALIDATION_ERROR",), retryable=False)


def test_send_message_invalid_parse_mode(api, run_token):
    token = f"TGAPI QA {run_token}-send-parse"
    resp = api.post("/v1/messages", json={"account": ACCOUNT, "target": TARGET, "text": token, "parse_mode": "markdown"})
    assert_error(resp, status=422, code="VALIDATION_ERROR", retryable=False)


def test_send_message_topic_without_target(api, run_token):
    token = f"TGAPI QA {run_token}-send-topic"
    resp = api.post("/v1/messages", json={"account": ACCOUNT, "text": token, "topic": 513})
    assert_error(resp, status=(400, 422), codes=("VALIDATION_ERROR", "TARGET_INVALID"), retryable=False)


def test_send_message_unknown_account(api, run_token):
    token = f"TGAPI QA {run_token}-send-account"
    resp = api.post("/v1/messages", json={"account": "qa-olmayan-hesap", "target": TARGET, "text": token})
    assert_error(resp, status=404, code="ACCOUNT_UNKNOWN", retryable=False)


def test_send_message_invalid_target(api, run_token):
    """Çözülemeyen hedef: TARGET_INVALID (400) / NOT_FOUND (404) ya da failed job; `me`'ye mesaj gitmez."""
    token = f"TGAPI QA {run_token}-send-badtarget"
    max_before, _ = snapshot_messages(api)
    resp = api.post(
        "/v1/messages",
        json={"account": ACCOUNT, "target": "@tgapi_qa_no_such_user_zzz", "text": token},
    )
    if resp.status_code in (200, 201, 202):
        job = assert_ok(resp, statuses=(202,))
        final = wait_job(api, job["id"], timeout=60)
        assert final["status"] == "failed", f"geçersiz hedef: failed beklendi, gelen {final['status']}"
        assert final["error"]["code"] in ("TARGET_INVALID", "NOT_FOUND"), f"error: {final['error']!r}"
    else:
        assert_error(resp, status=(400, 404), codes=("TARGET_INVALID", "NOT_FOUND"), retryable=False)
    new = new_messages_since(api, max_before)
    assert not messages_containing(new, token), "geçersiz hedefe rağmen `me`'ye mesaj oluştu"
